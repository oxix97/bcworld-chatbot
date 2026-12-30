import re

from ..domain.models import DOWNWARD_STAGES, SELF_STAGE, C, Experience, Feedback
from ..policies import ai_grounding, goal_items, safety
from ..policies import shortfall as shortfall_policy
from ..policies.grounding import (
    LIST_MARK,
    QUANTITY,
    UNIT_PATTERN,
    bindings,
    same_item,
    source_bindings,
    token,
)
from ..policies.questions import (
    MULTIPLE_TASKS_MESSAGE,
    SHORTFALL_GAPS,
    has_multiple_tasks,
    is_shortfall,
    read_limit,
    read_unit,
    updated_direction,
)
from ..policies.writing import (
    formal,
    observed,
    observed_own_sentences,
    polite_sentence,
    unique_sentences,
)
from .goal_reading import find_actuals, read_goal
from .schemas import ActualValue, Analysis, Draft, LinePlace, SplitResult
from .splitter import (
    CONCRETE_VERB_RE,
    NOT_MODIFYING,
    OTHER_ACTOR,
    PERSONAL_ACTOR_RE,
    RESULT_SIGNAL_RE,
    TEAM_ACTOR_RE,
    acted,
    close_clause,
    close_clauses,
    extract_goal_actual,
    is_past,
    names_other,
    not_own_action,
    split_action_and_result,
    split_actor_clauses,
    split_memo_text,
)
from .titles import (
    ACTION_CORE,
    CONTEXT_PREFIX,
    FORBIDDEN_TITLE,
    MAKE_ACTION,
    clean_title_target,
    fit_title,
)

# 역량 이름 → 본인 행동(action)에서 찾는 근거 키워드. data/competencies.json의 active와 같은 키를 유지합니다.
COMPETENCY_EVIDENCE: dict[str, str] = {
    "문제해결능력": "원인|반려|분석|확인표|지연",
    "전문성": "기준|지침|규격|대조|회계|세무",
    "커뮤니케이션": "공유|설명|조율|협의|회의록|소통",
    "도전성": "처음|새로운|새 방식|새 도구|도입|시도|시범|자동화",
    "책임감": "기한|끝까지|마무리|후속|재확인|인계",
    "조직문화개선": "온보딩|회고|팀 규칙|일하는 방식|협업 방식|칭찬|분위기",
    "Integrity": "규정|절차를 지켜|사실대로|있는 그대로|투명|이해충돌|원칙",
}
_SKILL_ANSWER = "제안|파악|분석|대조|확인|전달|공유"

_SITUATION_ISSUE = re.compile(
    r"(.+?)(?:의\s+)?(누락|반려|오류|중복|지연)(?:이|가|\s|을|를|$)"
)
_CHECKLIST_FILLER = {"사실", "원래", "실제로", "해당", "그", "기존"}
_EMPTY_RESPONSE_RE = re.compile(
    r"^(?:(?:따로|별도로?|딱히|특별히)\s*)?"
    r"(?:(?:시도한|한|취한|진행한)\s*(?:일|대응|조치|보완(?:\s*조치)?|건|것)(?:은|는|이|가)?\s*"
    r"(?:따로\s*|별도로?\s*)?(?:없(?:어요|습니다|었습니다|음)?|하지\s*못했(?:어요|습니다))"
    r"|(?:대응|보완(?:\s*조치)?|조치)(?:은|는|을|를)?\s*(?:따로\s*|별도로?\s*)?"
    r"(?:없(?:어요|습니다|었습니다|음)?|하지\s*못했(?:어요|습니다)|못\s*했(?:어요|습니다))"
    r"|없(?:어요|습니다|었습니다|음)?)[.]?$"
)
_UNKNOWN_ANSWER_RE = re.compile(r"모르겠|잘\s*모르")
_SHORTFALL_CAUSE_RE = shortfall_policy.CAUSE_RE
_SHORTFALL_PLAN_RE = shortfall_policy.PLAN_RE
_SHORTFALL_RESPONSE_RE = shortfall_policy.RESPONSE_RE
_SELF_ACTOR = "제가|저는"
_EVALUEE_ACTOR = "피평가자가|피평가자는|피평가자도"
# 본인 행동 판정에 더하는 하다 동사 어근(#120). 어근 바로 뒤(또는 '을·를' 뒤)에 과거·연결 활용 어미가 붙을 때만
# 행동으로 본다. '전달받'·'배치된'·'관리하는'·'점검할'·'공유하지'·'관리해야'·'공유하고 싶'·'관리를 함께'와
# 같은 문장 안에 '예정'·'계획'·'겠'이 뒤따르는 계획 문장은 행동으로 보지 않는다.
_HADA_ACTION = (
    r"(?:점검|관리|전달|공유|배치|배분|안내|요청|발송|연락|진행|처리|등록|입력|보고|조사|접수"
    r"|대응|조치|정비|도입|변경|자동화|검증|협의|소통|설명|제안|파악|준비|지원|인계|마무리|기록"
    r"|예약|보완|삭제|교체|제거|차단|코칭|중재|문서화|위임|수립|구축|설계|운영|개발|재편|신설"
    r"|분산|투입|시도)"
    r"(?:(?:을|를)\s*)?(?:했|하였|해(?!야)|하고(?!\s*싶|자)|하여|함(?!께))"
    r"(?!.*(?:예정|계획|겠))"
)
_EVALUEE_SUBJECT = re.compile(r"피평가자(?:가|는|도)\s")
_EVALUATOR_HEAD = re.compile(r"^(?:제가|저는)\s+(.+)$")
_TEAM_HEAD = re.compile(r"^(?:팀은|팀이|팀에서)\s")
_OWN_INTRO = "제가 맡은 부분은 다음과 같습니다. "
_SELF_HEADS = ("제가 ", "저는 ")
_QTY_RE = rf"(\d+(?:,\d+)*(?:\.\d+)?)\s*({UNIT_PATTERN})?"
_SHORTFALL_CORRECT_KW = re.compile(r"정정|수정|변경|바꿔|아니라")
_SHORTFALL_CORRECT_GOAL_RE = re.compile(rf"목표(?:를|는|은|가)?\s*{_QTY_RE}")
_SHORTFALL_CORRECT_ACTUAL_RE = re.compile(
    rf"(?:실적|실제)(?:을|를|은|는|이|가)?\s*{_QTY_RE}"
)


def _drop_self_head(text: str) -> str:
    """맨 앞의 '제가'·'저는'만 뗍니다. 다른 사람의 주어는 그 사람의 일로 읽히게 남깁니다."""
    return re.sub(rf"^(?:{_SELF_ACTOR})\s+", "", text)


def _own_facts(x) -> str:
    return x.model_copy(update={"team_action": ""}).facts


def _sentence(text: str) -> str:
    cleaned = text.strip().rstrip(".")
    return f"{cleaned}." if cleaned else ""


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def _is_empty_response(text: str) -> bool:
    return bool(_EMPTY_RESPONSE_RE.fullmatch(text.strip()))


def _fill_shortfall_sentence(x, sentence: str) -> bool:
    cleaned = _sentence(sentence)
    if not cleaned:
        return False
    if _is_empty_response(sentence):
        x.response = ""
        x.empty_response = True
        return True
    if not x.cause and _SHORTFALL_CAUSE_RE.search(sentence):
        x.cause = cleaned
        return True
    if not x.plan and _SHORTFALL_PLAN_RE.search(sentence):
        x.plan = cleaned
        return True
    if (
        not x.response
        and not x.empty_response
        and _SHORTFALL_RESPONSE_RE.search(sentence)
    ):
        x.response = cleaned
        x.empty_response = False
        return True
    return False


def _keep_activity(x, sentence: str) -> None:
    """원인·대응·계획이 아닌 본인 문장을 버리지 않고 본인 행동에 원문 순서대로 둡니다(#156)."""
    for clause in split_actor_clauses(sentence):
        if (
            (TEAM_ACTOR_RE.search(clause) and not PERSONAL_ACTOR_RE.search(clause))
            or not_own_action(clause, False)
            or _UNKNOWN_ANSWER_RE.search(clause)
            or _SHORTFALL_PLAN_RE.search(clause)
        ):
            continue
        kept = (polite_sentence(x.action), _sentence(clause))
        x.action = unique_sentences(" ".join(filter(None, kept)))


def _correct_value(x, field: str, match: re.Match[str], is_limit: bool) -> None:
    """낮을수록 좋은 목표에서 다른 단위로 고친 값은 단위를 붙여 두어 서로 견주지 않게 합니다(#305)."""
    number, unit = match[1], token(match[2] or read_unit(match.string[match.end(1) :]))
    x.unit = x.unit or match[2] or ""
    other_unit = unit not in ("", token(x.unit))
    setattr(x, field, number + unit if is_limit and other_unit else number)


def _apply_shortfall_correction(x, raw: str) -> bool:
    if not (x.goal or x.actual) or not _SHORTFALL_CORRECT_KW.search(raw):
        return False
    updated = False
    if match := _SHORTFALL_CORRECT_GOAL_RE.search(raw):
        before = x.model_copy()
        limit = read_limit(raw[match.end() :], match[2] or x.unit)[1]
        keeps_limit = x.direction and not match[2]
        _correct_value(x, "goal", match, bool(limit or keeps_limit))
        x.direction = updated_direction(before, x, raw)
        x.conflict = False
        updated = True
    if match := _SHORTFALL_CORRECT_ACTUAL_RE.search(raw):
        _correct_value(x, "actual", match, bool(x.direction))
        x.conflict = False
        updated = True
    _keep_shortfall_subject(x)
    return updated


def _keep_shortfall_subject(x) -> None:
    """목표 미달 문장은 업무 이름을 task에서도 찾으므로, 이름으로 쓰지 않는 업무 문장을 뺍니다(#268)."""
    if is_shortfall(x):
        x.task = " ".join(s for s in _sentences(x.task) if x.duties.get(s, True))


def _derive_title(x) -> str:
    sit = x.situation.strip().split(". ")[0]
    if x.duties and _is_own_duty(sit) and polite_sentence(sit) not in x.task:
        sit = ""  # 뒤에서 바로잡은 업무입니다(#268).
    act = x.action.strip().split(". ")[0]
    candidate = ""
    if (
        sit
        and not re.search(r"제가|저는", sit)
        and (m := _SITUATION_ISSUE.search(CONTEXT_PREFIX.sub("", sit)))
    ):
        target = clean_title_target(m[1])
        candidate = fit_title(target, f"{m[2]} 개선")
    if not candidate and act:
        if m := ACTION_CORE.search(act):
            target = clean_title_target(m[1])
            candidate = fit_title(target, m[2])
        elif "팀이 만든" not in x.facts and (m := MAKE_ACTION.search(act)):
            target = clean_title_target(m[1])
            candidate = fit_title(target, "작성")
    if (
        len(candidate) < 2
        or safety.guard(candidate)
        or FORBIDDEN_TITLE.search(candidate)
    ):
        return "업무 수행 내역"
    return candidate


def _shortfall_title(x) -> str:
    target = clean_title_target(shortfall_policy.subject(x))
    target = re.sub(r"\s*(?:완료|달성)$", "", target)
    candidate = fit_title(target, "")
    if (
        len(candidate) < 2
        or safety.guard(candidate)
        or FORBIDDEN_TITLE.search(candidate)
    ):
        return "업무 수행 내역"
    return candidate


AMBIGUOUS_COUNT_MESSAGE = (
    "같은 단위 수치가 여러 개입니다. ‘○{unit}이 아니라 △{unit}으로 정정합니다.’처럼 "
    "바꿀 수치를 함께 적어 주세요."
)


MISSING_COUNT_MESSAGE = (
    "앞에 적은 내용에 고칠 {unit} 수치가 없습니다. "
    "서로 맞지 않는 수치를 앞에 적은 것과 같은 단위로 정정해 주세요."
)
UNREADABLE_COUNT_MESSAGE = (
    "정정할 수치를 읽지 못했습니다. ‘3{unit}으로 정정합니다.’처럼 다시 적어 주세요."
)
MONEY_UNIT_MESSAGE = (
    "정정할 금액을 앞에 적은 값과 맞추지 못해 바꾸지 않았습니다. "
    "앞에 적은 값과 같은 단위로 ‘3만원으로 정정합니다.’처럼 다시 적어 주세요."
)
# 잘못 쓴 수치('1,50건')까지 통째로 잡아, QUANTITY가 끝까지 읽었는지 견줍니다.
_WRITTEN_RE = re.compile(rf"\d[\d.,]*[ \t]*(?P<unit>{UNIT_PATTERN})")


def _quantities(text: str, unit: str) -> list[str]:
    """text에 적힌 그 단위의 수치를 적힌 표기 그대로 돌려줍니다."""
    return [m[0] for m in QUANTITY.finditer(text) if token(m["unit"]) == unit]


def _count_message(template: str, unit: str) -> str:
    """안내 문구에 단위를 넣고 조사를 단위의 받침에 맞춥니다(#213)."""
    code = ord(unit[-1]) - 0xAC00
    final = code % 28 if 0 <= code < 11172 else 0
    message = template.format(unit=unit)
    if not final:
        message = message.replace("이 아니라", "가 아니라")
    if final in (0, 8):  # 받침이 없거나 ㄹ
        message = message.replace("으로 정정", "로 정정")
    return message


def _correct_count(x, text: str, unit: str) -> None:
    """정정 문장이 가리킨 같은 단위 수치 하나만 행동·결과에서 바꿉니다(#96).

    충돌한 업무에 그 단위 수치가 없으면 충돌을 풀지 않도록 거절합니다(#263).

    'A이 아니라 B'면 A를, 같은 단위 수치가 하나면 그 값을, 'OO B로 정정'이면 근거 대조와
    같은 항목 이름(OO)에 묶인 값을 바꿉니다. 대상을 하나로 정할 수 없으면 거절합니다.
    """
    fields: tuple[str, ...] = ("action", "result")
    if x.conflict and not any(_quantities(getattr(x, key), unit) for key in fields):
        # 충돌은 이 칸들의 수치로도 생기므로 여기서도 찾아 바꿉니다(#263).
        fields = ("team_action", "cause", "response", "plan")
    present = list(
        dict.fromkeys(
            token(v) for key in fields for v in _quantities(getattr(x, key), unit)
        )
    )
    if not present:
        if x.conflict:
            raise ValueError(_count_message(MISSING_COUNT_MESSAGE, unit))
        return
    written = [w[0] for w in _WRITTEN_RE.finditer(text) if token(w["unit"]) == unit]
    if written[-1:] != _quantities(text, unit)[-1:]:
        raise ValueError(_count_message(UNREADABLE_COUNT_MESSAGE, unit))
    named = _REPLACED_RE.search(text)
    if named and token(named["unit"]) != unit:
        named = None
    new = named["new"] if named else _quantities(text, unit)[-1]
    if named and token(named["old"]) in present:
        targets = [token(named["old"])]
    elif len(present) == 1:
        targets = present
    else:
        labels = {
            label for v, label, _ in bindings(text)[0] if v == token(new) and label
        }
        targets = [
            v
            for v in present
            if any(
                item[0] == v and any(same_item(item[1], label) for label in labels)
                for key in fields
                for item in bindings(getattr(x, key))[0]
            )
        ]
    if len(targets) != 1:
        raise ValueError(_count_message(AMBIGUOUS_COUNT_MESSAGE, unit))

    def replaced(value: str) -> str:
        return QUANTITY.sub(lambda m: new if token(m[0]) == targets[0] else m[0], value)

    changed = {
        item
        for key in fields
        for item in source_bindings(getattr(x, key))[0]
        if item[0] == targets[0]
    }
    for key in fields:
        setattr(x, key, replaced(getattr(x, key)))

    # 상황·책임은 값·항목·기간이 같은 수치가 있는 문장만 바꿉니다(#209).
    def same_replaced(value: str) -> str:
        parts = re.split(r"((?<=[.!?])\s+)", value)
        return "".join(
            replaced(p) if source_bindings(p)[0] & changed else p for p in parts
        )

    x.situation, x.task = same_replaced(x.situation), same_replaced(x.task)
    x.duties = {same_replaced(duty): names for duty, names in x.duties.items()}


_COUNT_RE = re.compile(r"(\d+)(건|시간|분)(?!이 아니라)")
_CORRECTION_RE = re.compile("정정|고쳐|아니라|수정|바꿔|변경")
_COUNT_UNITS = {"건", "시간", "분"}
# 그 밖의 단위는 업무를 적은 문장일 수 있어, 정정하는 말이 분명할 때만 정정입니다(#213).
_REPLACED_RE = re.compile(
    rf"(?P<old>{QUANTITY.pattern.replace('?P<unit>', '?:')})\s*(?:이|가)?\s*아니라\s*"
    rf"(?P<new>{QUANTITY.pattern})"
)
_REQUEST_RE = re.compile(
    rf"{QUANTITY.pattern}\s*(?:으로|로)\s*"
    r"(?:정정(?:합니다|했습니다|해\s*주세요)?|(?:수정|변경)(?:합니다|해\s*주세요)"
    r"|(?:바꿔|고쳐)\s*주세요)[.!]?$"
)


def _corrected_unit(text: str) -> str:
    """정정하려는 수치의 단위입니다. 정정이 아니면 빈 값입니다."""
    text = text.strip()
    if not _OWN_ACTOR_RE.search(text):
        named = _REPLACED_RE.search(text)
        if named and _quantities(named["old"], token(named["unit"])):
            return token(named["unit"])
        if request := _REQUEST_RE.search(text):
            return token(request["unit"])
    count = _COUNT_RE.search(text)
    return count[2] if count and _CORRECTION_RE.search(text) else ""


# '3만 원'·'3천원'처럼 QUANTITY가 읽지 못하는 표기까지 잡습니다.
_MONEY = r"\d[\d,.]*\s*[천백십만억]*\s*원"
_MONEY_CORRECTION_RE = re.compile(
    rf"{_MONEY}\s*(?:이|가)?\s*아니라\s*{_MONEY}"
    rf"|{_REQUEST_RE.pattern.replace(QUANTITY.pattern, _MONEY)}"
)


def _reject_unmatched_money(x, text: str) -> None:
    """금액 정정인데 단위가 달라 바꿀 값을 찾지 못하면 거절합니다(#218).

    환산하지 않습니다. '5만원'을 '30000원'으로 바꾸면 근거 대조가 같은 항목으로 읽지 못합니다."""
    if (
        not _OWN_ACTOR_RE.search(text)
        and _MONEY_CORRECTION_RE.search(text.strip())
        and re.search(_MONEY, f"{x.action} {x.result}")
    ):
        raise ValueError(MONEY_UNIT_MESSAGE)


def _count_conflicts(x, count: re.Match, stage) -> bool:
    """메시지의 수치가 앞 사실의 같은 단위 수치와 다르면 참입니다.

    본인 주어가 있고 항목 이름이 앞 사실의 어느 항목과도 다르면 새 행동의 수치입니다(#218)."""
    # 하향 평가에서 팀 행동·평가자 지원(team_action)의 수치는 피평가자 수치와 견주지 않습니다(#139).
    own = (
        " ".join(filter(None, (x.action, x.result, x.cause, x.response, x.plan)))
        if stage in DOWNWARD_STAGES
        else x.facts
    )
    if not re.search(r"\d+" + count[2], own) or count[0] in own:
        return False
    new = {label for value, label, _ in bindings(count.string)[0] if value == count[0]}
    recorded = {
        label for value, label, _ in source_bindings(own)[0] if value.endswith(count[2])
    }
    return not (
        _OWN_ACTOR_RE.search(count.string)
        and all(new)
        and not any(same_item(a, b) or same_item(b, a) for a in new for b in recorded)
    )


# 여러 문장 입력(#193)에서 문장을 나누는 기준입니다.
_NOT_EVIDENCE_RE = re.compile(
    r"\?$|주세요|바랍니다|부탁(?:드|해|합)|겠|예정(?!표|서|일)|계획(?!을|를|표|서)|모르"
)
_HADA_END_RE = re.compile(r"하(?:고|며)$")
_LEADING_CONJUNCTION_RE = re.compile(r"^(?:그리고|또한|그래서|이후)[\s,]+")
_OTHER_ACTOR_RE = re.compile(rf"(?:^|\s){OTHER_ACTOR}")
# splitter.split_actor_clauses가 나누지 않는 문장(본인 주어 없음)도 다른 주어 앞의 연결 어미에서 나눕니다.
_OTHER_ACTOR_SPLIT_RE = re.compile(rf"(?<=[고며데만나])\s+(?={OTHER_ACTOR}{NOT_MODIFYING})")
# '지수가 …했고 제가 …'처럼 목록에 없는 이름의 일도 떼도록 본인 주어 앞에서도 나눕니다(#211).
_OWN_ACTOR_SPLIT_RE = re.compile(
    rf"(?<=[고며데만나])\s+(?=(?:{_SELF_ACTOR}|{_EVALUEE_ACTOR})\s)"
)
# 이름처럼 목록에 없는 주어도 있어, 주어 조사가 보이는 문장은 본인 행동으로 잇지 않고 결과로 둡니다.
# shortcut: '같은'·'많이'도 걸립니다. 형태소 분석을 들이면 좁힙니다.
_MAYBE_SUBJECT_RE = re.compile(r"[가-힣](?:이|가|은|는|께서|에서)\s")
_SITUATION_RE = re.compile("결산|증빙|전표|보고서|정산|마감|서식|회계|누락|재고|반려|담당")
_DUTY_RE = re.compile(r"(?:담당했|담당하였|담당이었|맡았|맡게 됐|책임졌|책임을 졌)[가-힣]*[.]?$")
# 셀프에서만 더 읽는 끝말입니다. '급수 업무가 아니라 안내 업무였습니다'는 바로잡는 말일 때만 읽습니다.
_SELF_DUTY_RE = re.compile(
    r"(?:(?:하는|[을를]\s\S+는|업무가\s아니(?:라|고)\s.*(?<![운한은]))\s업무(?:였|이었)|맡게 되었)"
    r"[가-힣]*[.]?$"
)
# 목록에 없는 이름도 주어일 수 있어, 주어로 보이는 말이 있으면 본인이 맡은 업무로 보지 않습니다(#268).
# 부정형 전방탐색은 주어가 아닌 낱말('평가 업무', '만족도 조사')과 꾸미는 말('확인하는 업무')입니다.
# shortcut: 표에 없는 낱말은 주어로 봅니다. 그때는 전처럼 맡은 업무를 다시 묻습니다.
_OTHER_SUBJECT_RE = re.compile(
    # 이·가·께서
    r"(?:^|\s)(?!(?:같이|많이|없이|종이|놀이|높이|길이|어린이"
    r"|\S*(?:평가|추가|휴가|허가|증가|참가|단가|원가))\s)\S+(?:이|가|께서)\s(?!아니)"
    # 은·는
    r"|(?:^|(?<![을를])\s)(?!(?:많은|작은|같은|받은|맡은|남은|높은|낮은|늦은|있는|없는"
    r"|올해는|지난해는|사실은|실은|정확히는|실제로는|\S*(?:에는|에서는|때는))\s"
    r"|\S{2,}(?:하는|되는)\s(?:업무|일|역할|작업)(?:[을를도]|였|이었)"
    r"|(?:(?<=맡은\s)|(?<=제\s)|(?<=주요\s)|(?<=주된\s))(?:업무는|일은|역할은)\s)\S+(?:은|는)\s"
)
# '지수도 안내문을', '협력사에서'처럼 결과 문장에서도 다른 사람의 일로 보는 말입니다.
_OUTSIDER_RE = re.compile(
    r"(?:^|\s)(?!(?:지도|제도|온도|습도|속도|진도|빈도|정도|태도|한도|각도|밀도|강도|용도|별도"
    r"|(?:만족|완성|신뢰|참여|선호|숙련|난이|안내|\S*년|\S*연)도)\s)\S+도\s(?:\S*[^고며\s]\s)*?\S+[을를]\s"
    r"|(?:협력\S*|외주\S*|거래처|고객사|(?:다른|옆|타)\s?\S+)에서\s"
)
# 결과 문장의 '확인하는 시간을', '찾은 누락을'은 주어가 아니라 꾸미는 말입니다.
_MODIFIER_RE = re.compile(
    r"\s?(?:\S{2,}(?:하는|되는)|\S*않[은는]|걸리는|기다리는|빠지는|드는|쓰는|생기는|남는|찾는|만드는|늘어나는"
    r"|찾은|적은|넣은|모은|묶은|쌓은)\s"
)
_FREE_SUBJECT_RE = re.compile(NOT_MODIFYING)
# 본인이 찾거나 줄인 결과입니다. '누락이 발견됐습니다'처럼 저절로 생긴 일은 상황으로 둡니다.
_FOUND_RE = re.compile(r"(?:찾았|찾아냈|발견했|발견하였|줄였|단축했|없앴|막았)[가-힣]*[.]?$")
_PASSIVE_RE = re.compile(r"됐|되었|졌|줄었|늘었|받았")


def _ends_with_action(clause: str) -> bool:
    words = clause.rstrip(".!").split()
    tail = " ".join(words[-2:] if words[-1].startswith(("했", "하였")) else words[-1:])
    if _PASSIVE_RE.search(tail):
        return False
    return bool(
        CONCRETE_VERB_RE.search(RESULT_SIGNAL_RE.sub("", tail))
        or re.search(_HADA_ACTION, tail)
    )


def _actor_clauses(sentence: str) -> list[str]:
    """한 문장을 주어가 바뀌는 연결 어미에서 나눕니다."""
    return [
        clause.rstrip(".! ")
        for piece in split_actor_clauses(sentence)
        for part in _OTHER_ACTOR_SPLIT_RE.split(piece)
        for clause in _OWN_ACTOR_SPLIT_RE.split(part)
    ]


def _has_other_subject(text: str) -> bool:
    return bool(
        names_other(text) or _OTHER_SUBJECT_RE.search(text) or _OUTSIDER_RE.search(text)
    )


def _done_by_other(sentence: str) -> bool:
    """다른 사람이 낸 결과면 참입니다. '문의가 줄었습니다'처럼 사람이 한 일이 아니면 거짓입니다."""
    if not (acted(sentence) or _FOUND_RE.search(sentence) or _DUTY_RE.search(sentence)):
        return False
    return bool(names_other(sentence) or _OUTSIDER_RE.search(sentence)) or any(
        not _MODIFIER_RE.fullmatch(m[0]) and _FREE_SUBJECT_RE.match(sentence, m.end() - 1)
        for m in _OTHER_SUBJECT_RE.finditer(sentence)
    )


def _own_clause(sentence: str) -> str:
    """'급수는 지수가 맡았고 저는 안내를 맡았습니다'에서 본인의 업무를 적은 뒤 절만 남깁니다."""
    lead = re.match(r"(.*(?:맡|담당)\S*(?:\s않\S*)?(?:고|며|지만|는데)\s)\S", sentence)
    if lead and (
        _DENIED_DUTY_RE.search(lead[1])
        or (_has_other_subject(lead[1]) and not _OWN_ACTOR_RE.search(lead[1]))
    ):
        return sentence[lead.end(1) :]
    return sentence


def _is_own_duty(sentence: str) -> bool:
    """본인이 맡은 업무를 적은 문장이면 참입니다. 주어가 없으면 본인의 업무로 봅니다."""
    sentence = _own_clause(sentence.rstrip("! "))
    if not (_DUTY_RE.search(sentence) or _SELF_DUTY_RE.search(sentence)):
        return False
    *own, rest = _OWN_ACTOR_RE.split(sentence)
    # 주어 없는 '민지 담당이었습니다'는 누구의 담당인지 알 수 없습니다.
    if rest.startswith("아니") or (not own and "담당이었" in rest):
        return False
    return not _has_other_subject(rest)


def _own_duties(task: str) -> list[str]:
    return [s for s in _sentences(polite_sentence(task)) if _is_own_duty(s)]


def _duty_text(sentence: str) -> str:
    """초안에 쓸 업무 문장입니다. '사실은 급수가 아니라' 같은 바로잡는 앞말을 뗍니다."""
    text = polite_sentence(sentence).replace("였어요.", "였습니다.")
    text = re.sub(r"^(?:사실은|실은|정확히는|실제로는)\s+", "", text)
    if _ADDED_DUTY_RE.search(text):
        return text
    text = re.sub(r"^.*(?:아니(?:라|고)|(?:업무|일)\s(?:말고|대신))\s+", "", _own_clause(text))
    return text if _is_own_duty(text) else re.sub(r"업무(?:였|이었)습니다", "업무를 맡았습니다", text)


def _found_by_self(sentence: str) -> str:
    """본인이 찾은 결과면 행위자를 뗀 문장을, 아니면 빈 문자열을 돌려줍니다."""
    body = _drop_self_head(sentence)
    if (
        not _FOUND_RE.search(body)
        or _MAYBE_SUBJECT_RE.search(body)
        or _has_other_subject(body)
    ):
        return ""
    return _sentence(body)


def _record_duty(x, sentences: dict[str, bool], text: str) -> None:
    """맡은 업무를 task에 잇습니다. 메시지(text)가 바로잡는 말이면 앞에 적은 업무를 바꿉니다.

    sentences의 값은 #268 전에도 task에 넣던 문장인지입니다. 그런 문장만 목표 미달 문장의 업무 이름이 됩니다."""
    named = any(sentences.values())
    before = _own_duties(x.task)
    # 목표 문장처럼 업무가 아닌 글은 전처럼 업무 이름이 되는 문장을 적을 때만 바꿉니다.
    others = [s for s in _sentences(polite_sentence(x.task)) if not named and s not in before]
    corrects = _CORRECTS_RE.search(text) or any(map(_REPLACED_DUTY_RE.search, sentences))
    if corrects and not _ADDED_DUTY_RE.search(text):
        x.action = " ".join(
            s for s in _sentences(x.action) if not _is_own_duty(polite_sentence(s))
        )
        before = []
    new = {
        d: names
        for d, names in ((_duty_text(s), names) for s, names in sentences.items())
        # 앞 업무를 줄여 다시 적은 '안내 업무를 맡았습니다'는 겹치므로 넣지 않습니다.
        if names or not any(_words(d) <= _words(b) for b in before)
    }
    x.duties = {d: x.duties.get(d, True) and not named for d in before} | {
        d: names or x.duties.get(d, False) for d, names in new.items() if _is_own_duty(d)
    }
    x.task = " ".join(dict.fromkeys([*before, *others, *new]))


def _correct_duty_count(x, text: str) -> bool:
    """맡은 업무에만 적힌 수치를 바로잡습니다. 업무 문장도 초안에 나옵니다(#268).

    더 기록할 행동이 없는 문장이면 참입니다."""
    if x.goal or not _own_duties(x.task):
        return False
    if named := _REPLACED_RE.search(text):
        old, new = token(named["old"]), named["new"]
    elif request := _REQUEST_RE.search(text):
        unit = token(request["unit"])
        new = _quantities(request[0], unit)[0]
        label = _words(text[: request.start()]) - {""}
        found = {token(q) for q in _quantities(x.task, unit)}
        other_item = label and not label & _words(x.task)
        if len(found) != 1 or _quantities(x.facts, unit) or other_item:
            return False
        old = found.pop()
    else:
        return False

    def has_old(value: str) -> bool:
        return any(token(m[0]) == old for m in QUANTITY.finditer(value))

    def corrected(value: str) -> str:
        return QUANTITY.sub(lambda m: new if token(m[0]) == old else m[0], value)

    if has_old(x.facts) or not has_old(x.task):
        return False
    x.situation, x.task = corrected(x.situation), corrected(x.task)
    x.duties = {corrected(duty): names for duty, names in x.duties.items()}
    return not _ends_with_action(text)


def _mixes_actors(text: str) -> bool:
    """본인 주어가 있고, 나눈 절 가운데 다른 사람만 나오는 절이 있으면 참입니다(#211)."""
    return bool(_OWN_ACTOR_RE.search(text)) and any(
        names_other(clause) and not _OWN_ACTOR_RE.search(clause)
        for clause in _actor_clauses(text)
    )


def _record_sentences(x, sentences: list[str], stage):
    """한 메시지의 여러 문장을 행동·결과·상황·책임·팀 행동으로 나누어 기록합니다(#193)."""
    text = " ".join(sentences)
    if _apply_shortfall_correction(x, text):
        return x
    downward = stage in DOWNWARD_STAGES
    actor = _EVALUEE_ACTOR if downward else _SELF_ACTOR
    actor_re = re.compile(rf"(^|\s)(?:{actor})\s+")
    if x.facts:
        for sentence in sentences:
            unit = _corrected_unit(sentence)
            if (
                unit
                and not actor_re.search(sentence)
                # 바꿀 수치가 없으면 정정이 아닙니다. 나머지 문장을 버리지 않습니다.
                and _quantities(f"{x.action} {x.result}", unit)
            ):
                _correct_count(x, sentence, unit)
                x.conflict = False
                return x
            _reject_unmatched_money(x, sentence)
    if any(_count_conflicts(x, count, stage) for count in _COUNT_RE.finditer(text)):
        x.conflict = True
        return x

    answering = bool(x.asked) and x.asked[-1] in C
    anchored = bool(x.action)
    # 맡은 업무를 밝힌 뒤에는 주어 없는 행동도 본인의 일로 봅니다(#268).
    on_duty = not downward and bool(_own_duties(x.task))
    situation, team, action, result = [], [], [], []
    task: dict[str, bool] = {}
    for sentence in sentences:
        unfinished = _NOT_EVIDENCE_RE.search(sentence.rstrip(".! "))
        for clause in close_clauses(_actor_clauses(sentence), sentence):
            clause = _HADA_END_RE.sub("했습니다", clause.rstrip("."))
            if _NOT_EVIDENCE_RE.search(clause.rstrip("! ")) or not is_past(clause):
                continue
            # 예정·질문이 섞인 문장은 과거형으로 쓴 절만 근거입니다. 끝맺으며 만든 과거형은 뺍니다(#211).
            if unfinished and clause.split()[-1].removesuffix("습니다") not in sentence:
                continue
            clause = f"{clause}."
            own = bool(actor_re.search(clause))
            if not own and names_other(clause):
                team.append(clause)
                continue
            body = _LEADING_CONJUNCTION_RE.sub("", clause)
            body = actor_re.sub(r"\1", body, count=1)
            duty = not downward and _is_own_duty(clause)
            told = bool(own and _DUTY_RE.search(clause))
            if not answering and (duty or told):
                task[body] = told
                if not own and not anchored:
                    situation.append(body)
                on_duty = on_duty or duty
            elif own or (
                (anchored or (on_duty and not _has_other_subject(body)))
                and not _MAYBE_SUBJECT_RE.search(body)
                and _ends_with_action(body)
            ):
                done, outcome = split_action_and_result(body.rstrip("."))
                action.append(done)
                result.append(outcome)
            elif anchored or (not downward and _found_by_self(body)):
                result.append(body)
            else:
                situation.append(body)
            anchored = anchored or own or bool(action)

    def joined(*parts: str) -> str:
        return unique_sentences(" ".join(map(polite_sentence, filter(None, parts))))

    if action:
        x.action = joined(x.action if answering else "", *action)
    if any(result):
        x.result = joined(x.result if answering else "", *result)
    if team:
        x.team_action = joined(x.team_action, *team)
    if task and downward:
        x.task = joined(*task)
    elif task:
        _record_duty(x, task, text)
    if situation and not x.situation:
        x.situation = joined(*situation)
    return x


# 나누어 보낸 행동(#201)에서 앞 내용을 바로잡는 말입니다. '수정'·'변경'은 업무 행동으로도 쓰여 넣지 않습니다.
_REPLACE_RE = re.compile(
    r"아니라|아니고|아닙니다|아니에요|정정|바로잡|잘못\s?(?:적|썼|말|입력했)|사실(?:은|,)"
    r"|(?:정확히|정확하게|실제로)는|한 일은|빼\s?주|담당이|그건\s|(?<!지)(?<=[가-힣])만\s"
)
# 업무 문장과 따로 적어도 앞에 적은 업무를 바꾸는 말입니다. '전표 정정 업무'와 '40건으로 정정합니다'는 뺍니다(#268).
_CORRECTS_RE = re.compile(
    r"(?<!로\s)정정(?:합니다|하겠|할게|해\s?주)|바로잡(?:습|겠|을게|아\s?주)"
    r"|잘못\s?(?:적었|썼|말했|말씀|입력했)(?!던)"
)
# 업무 문장 안에서 앞 업무를 바꾸는 말, 앞 업무에 더하는 말, 업무를 부정하는 말입니다(#268).
_REPLACED_DUTY_RE = re.compile(
    r"아니라|아니고|(?:사실|실)은\s|(?:정확히|정확하게|실제로)는|(?<!지)(?<=[가-힣])만\s"
    r"|(?:업무|일)\s(?:말고|대신)"
)
_ADDED_DUTY_RE = re.compile(
    r"뿐(?:만)?\s아니라|도\s(?:\S+\s)?(?:맡|담당)|아니(?:라|고)\s(?:제가|저는)\s"
)
_DENIED_DUTY_RE = re.compile(
    r"(?:맡|담당하|책임지)지(?:는|도)?\s않|안\s맡|맡은 적(?:이|은)?\s없|담당이\s아니"
)
# '확인표 만든 건 팀이고'처럼 한 사람을 뒤에 밝힌 말입니다.
_DOER_LAST_RE = re.compile(r"(?:건|것은|사람은)\s(?!제가|저)\S+(?:고|며|지만|데|니다)(?:[\s.]|$)")
_OWN_ACTOR_RE = re.compile(rf"(?:^|\s)(?:{_SELF_ACTOR}|{_EVALUEE_ACTOR})\s")
# 목록에 없는 이름도 잡습니다: 주어 뒤에 행동 동사가 오는 절('지수가 만들었고').
_SOMEONE_ACTED_RE = re.compile(
    r"[가-힣](?:이|가|께서|에서)\s(?:.*\s)?"
    rf"(?:\S*(?:{CONCRETE_VERB_RE.pattern}|만든)(?!되|돼|됐|된)|했|맡|한\s(?:것|일[이입]))"
)


def _clauses(text: str) -> list[str]:
    return [
        clause
        for sentence in _sentences(text)
        for clause in re.split(r"(?<=[고며만데])\s+", sentence)
    ]


def _parts_before_own_actor(text: str) -> list[str]:
    """절마다 본인 주어 앞부분을 돌려줍니다. 본인 주어가 없는 절은 전체입니다."""
    return [_OWN_ACTOR_RE.split(clause)[0] for clause in _clauses(text)]


def _names_other_actor(text: str) -> bool:
    """메시지에 본인이 아닌 누군가가 일을 했다고 적혀 있으면 참입니다."""
    if TEAM_ACTOR_RE.search(text) or _OTHER_ACTOR_RE.search(text):
        return True
    return any(map(_SOMEONE_ACTED_RE.search, _parts_before_own_actor(text)))


def _words(sentence: str) -> set[str]:
    return {
        re.sub(r"(?<=.)(?:으로|을|를|이|가|은|는|도|에|의|로)$", "", word.strip(".,!?"))
        for word in sentence.split()
    }


def _raises_earlier_topic(text: str, action: str) -> bool:
    """앞 행동의 낱말을 화제(은/는)로 다시 꺼내면 참입니다('확인표는 지수 담당이었고')."""
    return any(
        re.search(r"[가-힣](?:은|는)(?:\s|$)", part) and _words(part) & _words(action)
        for part in _parts_before_own_actor(text)
    )


def _keep_earlier_action(x, action: str, result: str, text: str) -> None:
    """나누어 보낸 행동·결과를 앞 내용 뒤에 잇습니다(#201).

    action·result는 이 메시지를 처리하기 전 값입니다. 정정인지 헷갈리면 새 값을 그대로 둡니다.
    """
    if (
        not action
        or x.action == action
        or x.action.startswith(polite_sentence(action))
        or is_shortfall(x)
        or re.sub(r"\d", "", x.action) == re.sub(r"\d", "", action)
        or _REPLACE_RE.search(text)
        or _names_other_actor(text)
        or _raises_earlier_topic(text, action)
    ):
        return

    def joined(earlier: str, new: str) -> str:
        added = [_words(sentence) for sentence in _sentences(new)]
        kept = [
            sentence
            for sentence in _sentences(polite_sentence(earlier))
            if not any(_words(sentence) <= words for words in added)
        ]
        return unique_sentences(" ".join([*kept, polite_sentence(new)]))

    x.action = joined(action, x.action)
    if result and x.result != result:
        x.result = joined(result, x.result)


def _drop_replaced_claim(x, action: str) -> None:
    """정정으로 버린 행동 문장과 낱말이 겹치는 본인 상황·책임 문장은 비웁니다(#205).

    action은 이 메시지를 처리하기 전 값입니다.
    """
    if is_shortfall(x) or re.sub(r"\d", "", x.action) == re.sub(r"\d", "", action):
        return
    new = _sentences(polite_sentence(x.action))
    dropped = [_words(s) for s in _sentences(polite_sentence(action)) if s not in new]
    for field in ("situation", "task"):
        value = getattr(x, field)
        words = _words(polite_sentence(value))
        if _OWN_ACTOR_RE.search(value) and any(claim & words for claim in dropped):
            setattr(x, field, "")


_ITEM_RE = re.compile(
    r"([가-힣]+?)(?:(?:\s(?:업무|일|작업|역할))?(?:은|는|을|를)\s|(?=\s[가-힣]+\s(?:건|것은|사람은)\s))"
)


def _disowned_clauses(text: str, action: str) -> list[str]:
    """본인의 업무가 아니라고 밝힌 절입니다. 바로잡는 말 없이 '안내문은 팀이 만들었습니다'만 적으면 뺍니다."""
    corrects = _REPLACE_RE.search(text) or _raises_earlier_topic(text, action)
    disowned = []
    for clause in _clauses(text):
        others = _OWN_ACTOR_RE.split(clause)[0]
        if _DENIED_DUTY_RE.search(clause):
            disowned.append(clause)
        elif (
            _DOER_LAST_RE.search(others)
            or "담당이" in others
            or (_names_other_actor(others) and (corrects or "맡" in others))
        ):
            disowned.append(others)
    return disowned


def _drop_disowned_duty(x, action: str, task: str, text: str) -> None:
    """앞에서 맡았다고 적은 업무를 '확인표는 팀이 만들었고 저는 분류만'처럼 바로잡거나 부정하면 비웁니다(#268).

    action·task는 이 메시지를 처리하기 전 값입니다. 하향 평가에는 duties가 없어 바뀌지 않습니다."""
    if is_shortfall(x) or not x.duties:
        return
    told = " ".join(_disowned_clauses(text, action))
    items = set(_ITEM_RE.findall(told))
    # '열쇠 관리는 맡지 않았습니다'가 '화분 관리'까지 지우지 않게 낱말이 가장 많이 겹치는 업무만 비웁니다.
    shared = {
        _drop_self_head(s): len(_words(told) & _words(s))
        for s in _own_duties(task)
        if items & _words(s)
    }
    if not shared:
        return
    dropped = {duty for duty, count in shared.items() if count == max(shared.values())}
    for field in ("situation", "task", "action"):
        kept = [
            s
            for s in _sentences(getattr(x, field))
            if _drop_self_head(polite_sentence(s)) not in dropped
        ]
        setattr(x, field, " ".join(kept))
    x.duties = {d: names for d, names in x.duties.items() if _drop_self_head(d) not in dropped}


def _settle_action(x, action: str, result: str, task: str, text: str) -> None:
    _keep_earlier_action(x, action, result, text)
    _drop_replaced_claim(x, action)
    _drop_disowned_duty(x, action, task, text)


def _downward_support(x, raw: str) -> str:
    """하향 입력에서 평가자 지원('제가 ~')과 팀 행동('팀은 ~') 문장을 team_action으로 옮기고,
    피평가자 관찰 문장만 돌려줍니다."""
    kept = []
    for sent in re.split(r"(?<=[.!?])\s+", raw):
        s = sent.strip()
        if not s:
            continue
        if _EVALUEE_SUBJECT.search(s):
            kept.append(s)
            continue
        if m := _EVALUATOR_HEAD.match(s):
            other = _sentence(formal(f"평가자는 {m[1].rstrip('.')}."))
        elif _TEAM_HEAD.match(s):
            other = _sentence(formal(s))
        else:
            kept.append(s)
            continue
        if other not in x.team_action:
            x.team_action = " ".join(filter(None, (x.team_action, other)))
    return " ".join(kept)


def _downward_facts(x) -> str:
    """하향 초안 본문: 피평가자 행동 → 확인한 결과 → 팀 행동·평가자 지원 순서.

    붙여넣기 메모는 부분마다 마침표가 없어(예: '…대조', '누락 2건을 찾음') 한 절로 이어지면
    근거 대조가 수치를 다른 항목에 묶습니다. 부분마다 정중한 서술형 문장으로 끝맺습니다(#101).
    """
    action = (
        " ".join(observed_own_sentences(_sentences(x.action)))
        if is_shortfall(x)
        else observed(x.action)
    )
    parts = (action, x.result, x.team_action)
    return unique_sentences(" ".join(filter(None, map(polite_sentence, parts))))


class MockAIClient:
    uses_user_text = False
    validate = staticmethod(safety.validate)

    def retry(self, error: ValueError) -> bool:
        return False

    def split_memo(self, text: str, *, stage=SELF_STAGE) -> SplitResult:
        return split_memo_text(text, downward=stage in DOWNWARD_STAGES)

    def read_goals(self, lines):
        return [read_goal(line) for line in lines]

    def sort_lines(self, goals, lines, *, stage=SELF_STAGE):
        """목표 이름과 겹치는 낱말이 가장 많은 목표를 고릅니다. 없거나 여럿이면 -1입니다."""
        names = [ai_grounding._words(goal.name) for goal in goals]
        places = []
        for number, line in enumerate(lines, 1):
            shared = [len(name & ai_grounding._words(line)) for name in names]
            best = max(shared)
            sure = best and shared.count(best) == 1
            places.append(LinePlace(number=number, goal=shared.index(best) + 1 if sure else -1))
        return places

    def needs_analysis(self, x):
        return bool(x.goal_id and x.memo_units) and x.analysis is None

    def analyze_case(self, x, *, stage=SELF_STAGE):
        """목표 카드의 줄을 정중한 문장으로만 바꿔 정리합니다. 답은 마지막 줄에 잇습니다(#306)."""
        if not (x.goal_id and x.memo_units):
            return x
        before = x.model_copy()
        downward = stage in DOWNWARD_STAGES
        units = len(x.memo_units)
        lines, answers = x.said[:units], [*filter(None, x.said[units + 1 :])]
        # 답에서 읽은 실적은 줄 번호가 0입니다.
        sources = [*enumerate(lines, 1), *((0, answer) for answer in answers)]
        x.actuals = [
            ActualValue(
                number=n, value=value, unit=unit, kind=kind, of="이룬 값", quote=quote
            )
            for n, source in sources
            for value, unit, kind, quote in find_actuals(source, x.unit)
        ]
        x.actual_guessed = False
        # 실적을 읽은 줄인지에 따라 문장을 쓰는 칸이 다릅니다.
        goal_items.fill_actual(before, x)
        x.items = [goal_items.own_words(x, n, downward=downward) for n in range(1, units + 1)]
        for answer in answers:
            goal_items.add_to_item(x.items[-1], goal_items.own_item(x, 0, answer, downward=downward))
        x.analysis = Analysis(
            situation="", task="", action="", result="", conflict=False, multiple=False,
            reject=False, competencies={}, title="", achievement="", comment="", feedback="",
        )  # fmt: skip
        goal_items.join_items(x)
        x.analysis.title = _derive_title(x)
        return x

    def extract_evidence(self, x, text, *, stage=SELF_STAGE):
        if not x.goal_id:
            return self._read_answer(x, text, stage)
        before = x.model_copy(deep=True)
        x = self._read_answer(x, text, stage)
        # 목표는 목표 목록의 것만 씁니다(#306).
        kept = ["goal", "unit", "direction"]
        if before.memo_units:
            kept += ["situation", "task", "team_action", "action", "result", "actual"]
        for cell in kept:
            setattr(x, cell, getattr(before, cell))
        reasons = ("cause", "response", "empty_response", "plan")
        if (
            not before.memo_units
            or x.conflict
            or any(getattr(x, cell) != getattr(before, cell) for cell in reasons)
        ):
            return x
        x.said = ai_grounding.said_after(before, x, text, downward=stage in DOWNWARD_STAGES)
        return self.analyze_case(x, stage=stage)

    def _read_answer(self, x, text, stage):
        raw = text.strip()
        action, result, task = x.action, x.result, x.task
        if has_multiple_tasks(raw):
            raise ValueError(MULTIPLE_TASKS_MESSAGE)
        raw = LIST_MARK.sub("", raw)
        actor = _SELF_ACTOR
        downward = stage in DOWNWARD_STAGES
        if downward:
            actor = _EVALUEE_ACTOR
            raw = _downward_support(x, raw)
        else:
            sentences = _sentences(raw)
            rest = [s for s in sentences if not _correct_duty_count(x, s)]
            raw = raw if rest == sentences else " ".join(rest)
        if not raw:
            return x
        t = raw.split(". ")[0].rstrip(".")
        find = lambda pattern: re.search(pattern, t)
        if "팀이 만들" in t and "반려 사유" in t:
            cm = re.search(r"(?:([가-힣A-Za-z0-9]+)\s+)?확인표", t)
            mod = cm[1] if cm and cm[1] and cm[1] not in _CHECKLIST_FILLER else ""
            checklist = f"{mod} 확인표" if mod else "확인표"
            tail = re.split(rf"(?:제가\s*한\s*일은|한\s*일은|{actor})\s+", t)[-1]
            rm = re.search(r"^(.+?)\s+반려 사유", tail)
            target = rm[1].strip() if rm else ""
            x.action = (
                f"{target} 반려 사유를 분류했습니다."
                if target
                else "반려 사유를 분류했습니다."
            )
            x.result = (
                f"팀이 만든 {checklist}를 통해 " + x.result
                if x.result and "팀이 만든" not in x.result
                else x.result
            )
            _drop_replaced_claim(x, action)
            _drop_disowned_duty(x, action, task, text)
            return x
        sentences = _sentences(raw)
        if (
            (len(sentences) > 1 or _mixes_actors(raw))
            and not is_shortfall(x)
            and not all(extract_goal_actual(raw)[:2])
        ):
            _record_sentences(x, sentences, stage)
            _settle_action(x, action, result, task, text)
            return x
        if (
            x.asked
            and x.asked[-1] in C
            and (
                find(_SKILL_ANSWER)
                or find(COMPETENCY_EVIDENCE.get(x.asked[-1], _SKILL_ANSWER))
            )
        ):
            # 메모체로 끝난 행동 절('…다시 전달함')을 먼저 끝맺어 답변과 한 문장으로 붙지 않게 합니다(#151).
            x.action = f"{polite_sentence(x.action)} {t}."
            return x
        goal, actual, unit = extract_goal_actual(raw)
        if goal and actual:
            before = x.model_copy()
            x.goal, x.actual, x.unit = goal, actual, unit
            x.direction = updated_direction(before, x, raw)
            x.conflict = False
            _keep_shortfall_subject(x)
            if not x.situation:
                # 앞선 활동 문장이 업무명 자리에 들어가지 않게 목표·실적이 적힌 문장을 씁니다(#156).
                goals = [s.rstrip(".") for s in _sentences(raw) if any(extract_goal_actual(s))]
                x.situation = goals[0] if goals and is_shortfall(x) else t
            if is_shortfall(x):
                for sent in re.split(r"(?<=[.!?])\s+", raw):
                    if (
                        sent.strip()
                        and extract_goal_actual(sent) == ("", "", "")
                        and not _fill_shortfall_sentence(x, sent)
                    ):
                        _keep_activity(x, sent.strip())
                return x
        if _apply_shortfall_correction(x, raw):
            return x
        if is_shortfall(x) and x.asked and x.asked[-1] in SHORTFALL_GAPS:
            if _UNKNOWN_ANSWER_RE.search(raw):
                return x
            last_gap = x.asked[-1]
            if last_gap == "원인" and not x.cause:
                x.cause = _sentence(raw)
                return x
            if last_gap == "대응" and not x.response and not x.empty_response:
                if _is_empty_response(raw):
                    x.response = ""
                    x.empty_response = True
                else:
                    x.response = _sentence(raw)
                    x.empty_response = False
                return x
            if last_gap == "계획" and not x.plan:
                x.plan = _sentence(raw)
                return x
        if is_shortfall(x):
            if _UNKNOWN_ANSWER_RE.search(raw):
                return x
            if _is_empty_response(raw):
                x.response = ""
                x.empty_response = True
                return x
            if _fill_shortfall_sentence(x, raw):
                return x
            if not x.asked or x.asked[-1] not in C:
                if not x.cause:
                    x.cause = _sentence(raw)
                    return x
                if not x.response and not x.empty_response:
                    x.response = _sentence(raw)
                    x.empty_response = False
                    return x
                if not x.plan:
                    x.plan = _sentence(raw)
                    return x
            if _SHORTFALL_PLAN_RE.search(raw):
                x.plan = _sentence(raw)
                return x
            if _SHORTFALL_CAUSE_RE.search(raw):
                x.cause = _sentence(raw)
                return x
            if _SHORTFALL_RESPONSE_RE.search(raw):
                x.response = _sentence(raw)
                x.empty_response = False
                return x
        unit = _corrected_unit(t)
        # 건·시간·분 밖의 단위는 바꿀 수치가 없으면 정정으로 보지 않습니다.
        if (
            unit
            and x.facts
            and (unit in _COUNT_UNITS or _quantities(f"{x.action} {x.result}", unit))
        ):
            _correct_count(x, t, unit)
            x.conflict = False
            return x
        _reject_unmatched_money(x, t)
        n = _COUNT_RE.search(t)
        if n and _count_conflicts(x, n, stage):
            x.conflict = True
            return x
        duty = not downward and not is_shortfall(x) and _is_own_duty(t)
        if duty:
            _record_duty(x, {t: "담당" in t and "담당자" not in t}, t)
        elif (
            find("담당|목표")
            and "담당자" not in t
            and not (goal and actual)
            and "미달" not in t
            and not is_shortfall(x)
            and (downward or not _DENIED_DUTY_RE.search(t))
        ):
            # 셀프의 맡은 업무는 남기되, 전처럼 이 문장이 목표 미달 문장의 업무 이름이 되게 합니다(#268).
            kept = [] if downward else _own_duties(x.task)
            x.task = " ".join([*kept, t])
            x.duties = dict.fromkeys(x.duties, False)
        if all(
            word in t
            for word in ("반려 사유", "확인표", "분류", "자주 빠지는 서류", "만들")
        ):
            x.action = formal(re.split(rf"(?:{actor}) ", t)[-1].rstrip(".") + ".")
        elif "전표" in t and "대조" in t and n and "중복" in t and "요청" in t:
            compared = re.search(r"(전표(?:와|과)\s*[가-힣A-Za-z0-9\s]+?[을를])\s*대조", t)
            dup = re.search(
                r"(중복(?:\s*(?:등록|입력|전표))?)\s*" + re.escape(n[0]), t
            )
            x.action = (
                f"{compared[1]} 대조했습니다." if compared else "전표를 대조했습니다."
            )
            x.result = (
                f"{dup[1] if dup else '중복'} {n[0]}을 찾아 정정을 요청했습니다."
            )
        elif duty and x.action and _REPLACE_RE.search(t):
            pass  # 업무를 바로잡는 말은 앞에 적은 행동을 바꾸지 않습니다(#268).
        elif find(rf"{actor}|직접") and find(
            "적용|대조|통일|정리|작성|검수|만들|분류|분석|확인|찾아|추가|수정|제작|개선|검토|배포|고쳐|바꿔"
            # 우선순위를 정하고·정했·정해, 일정을 조율(#118). '일정하게'·'정해진'은 행동으로 보지 않는다.
            r"|(?<!일)정[하했해](?![진져])|조율"
            rf"|{_HADA_ACTION}"
        ):
            a = re.split(rf"(?:{actor}) ", t)[-1]
            parts = re.split(
                r"(?<=해) |(?<=바꿔) |(?<=배포한 뒤) |(?<=고쳐) |(?<=했고) |(?<=바꾸고) ",
                a,
                maxsplit=1,
            )
            if len(parts) == 2 and find(
                "줄|찾았|됐|졌|가능|없앴|정정|수정|구분|발견|확인했|받았"
            ):
                x.action = (
                    re.sub("해$", "했습니다", close_clause(parts[0]).rstrip("."))
                    .replace("배포한 뒤", "배포했습니다")
                    .replace("바꿔", "바꿨습니다")
                    .replace("고쳐", "고쳤습니다")
                    + "."
                )
                x.result = parts[1] + "."
            else:
                x.action = a + "."
        elif not duty and x.action and find("발견|줄|감소|단축|됐|졌|가능|찾았|없어"):
            x.result = t + "."
        elif not downward and (found := _found_by_self(t)):
            x.result = found
        background = t
        if not (downward or duty) and (x.action, x.result) != (action, result):
            # 본인 행동·결과만 적은 문장은 상황이 아닙니다. 본인 주어 앞에 배경을 적었으면 상황으로 둡니다(#268).
            own = _OWN_ACTOR_RE.search(t)
            background = t[: own.start()] if own else ""
        if _SITUATION_RE.search(background) and not x.situation:
            x.situation = t
        _settle_action(x, action, result, task, text)
        return x

    def recommend_competencies(self, x):
        return [
            k
            for k in C
            if (pattern := COMPETENCY_EVIDENCE.get(k)) and re.search(pattern, x.action)
        ]

    def generate_performance(self, x, *, stage=SELF_STAGE):
        downward = stage in DOWNWARD_STAGES
        if x.goal_id and x.items:
            return goal_items.draft(x, downward=downward)
        if is_shortfall(x):
            return shortfall_policy.draft(x, _shortfall_title(x), downward=downward)
        if downward:
            return Draft(
                title=_derive_title(x),
                achievement=polite_sentence(x.result or observed(x.action)),
                body=_downward_facts(x),
            )
        # '분류 업무를 맡았습니다'처럼 행동 칸에 들어간 업무 문장도 업무로 한 번만 씁니다.
        duties = list(
            dict.fromkeys(
                _drop_self_head(_duty_text(s))
                for s in _own_duties(x.task) + _own_duties(x.action)
            )
        )
        actions = [
            s for s in _sentences(Experience(action=x.action).facts)
            if not _is_own_duty(polite_sentence(s))
        ]
        result = Experience(result=x.result).facts
        own_result = " ".join(
            s
            for s in _sentences(result)
            if not (_done_by_other(s) or _DENIED_DUTY_RE.search(s) or _CORRECTS_RE.search(s))
        )
        achievement = own_result or _drop_self_head(" ".join(actions or duties)) or x.facts
        team = polite_sentence(x.team_action)
        if "팀이 만든" in x.result:
            own = x.action if x.action.startswith(_SELF_HEADS) else "저는 " + x.action
            body = [*duties, own]
        elif duties:
            # 본인 문장이 '제가'로 이어지도록 팀의 일은 맨 뒤에 둡니다(#268).
            first, *rest = actions or duties
            if not (
                _OWN_ACTOR_RE.search(first)
                or _SELF_DUTY_RE.search(first)
                or _has_other_subject(first)
            ):
                first = f"제가 {first}"
            body = [*(duties if actions else []), first, *rest, result, team]
        else:
            # 팀의 일이 '제가 맡은 부분'으로 읽히지 않게 소개 문구 앞에 둡니다(#203).
            own = _own_facts(x)
            # '제가'로 시작하면 소개 문구 없이도 본인의 일로 읽힙니다. 붙이면 '제가'가 겹칩니다(#261).
            intro = "" if not own or own.startswith(_SELF_HEADS) else _OWN_INTRO
            body = [team, intro + own]
        return Draft(
            title=_derive_title(x),
            achievement=achievement,
            body=" ".join(filter(None, body)),
        )

    def generate_competency(self, x, key, *, stage=SELF_STAGE):
        if stage in DOWNWARD_STAGES:
            return Draft(body=f"{key} 관련 관찰 내용입니다. " + _downward_facts(x))
        # 붙여넣기 미달 사례는 대응 절이 본인 행동과 대응에 함께 있어 같은 문장을 한 번만 씁니다(#151).
        # "관련 행동입니다." 바로 뒤에 팀의 일이 오지 않게 맨 뒤에 둡니다(#203).
        return Draft(
            body=unique_sentences(
                f"{key} 관련 행동입니다. {_own_facts(x)} {polite_sentence(x.team_action)}"
            )
        )

    def generate_overall(self, items, *, stage=SELF_STAGE, goals=False):
        return Draft(
            body=" ".join(dict.fromkeys(items)).replace(_OWN_INTRO, "")
        )

    def generate_feedback(self, x, gap, *, stage=SELF_STAGE):
        if "교육" in x.action:
            if stage in DOWNWARD_STAGES:
                return Feedback(
                    suggestion="피평가자가 학습 내용을 업무에 어떻게 적용했는지 확인하셨나요?"
                )
            return Feedback(suggestion="학습 내용을 업무에 어떻게 적용했나요?")
        if "가능해" in x.action:
            return Feedback(evidence=x.action, suggestion="관찰된 변화가 확인됩니다.")
        if "초안" in x.action and "%" in x.action:
            return Feedback(suggestion="초안 수치를 확인된 근거와 대조하세요.")
        return Feedback(
            evidence=x.action,
            suggestion=f"{gap} 근거 보완 권장" if gap else "작성 근거 충분",
        )

    def review_feedback(self, x, body, key, *, stage=SELF_STAGE):
        from ..policies.questions import missing

        return self.generate_feedback(
            x,
            missing(x, key if key in C else None, self.recommend_competencies(x)),
            stage=stage,
        )

    def revise_draft(self, body, facts="", instruction="", *, stage=SELF_STAGE, goals=False):
        return Draft(
            body=body.replace(_OWN_INTRO, "", 1).replace("했습니다.", "하였습니다.")
        )
