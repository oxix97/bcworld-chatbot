"""Use formal endings on generated text, leaving direct edits untouched."""

import re

# '함'으로 끝나는 명사(#128). formal은 낱말 끝 '함'을 메모체 종결('정리함')로 보고 '했습니다'로 바꾸는데,
# '함' 앞이 하다 동사 어근이 아닌 명사는 바꾸면 없는 말('결했습니다')이 됩니다. 낱말 전체가 같을 때만 남기므로
# '해결함'·'설명함'·'포함함' 같은 메모체는 그대로 바꿉니다.
_HAM_NOUNS = frozenset(
    {"결함", "포함", "미포함", "불포함", "명함", "우편함", "사물함", "서류함", "공구함"}
)
# 상자 이름이면서 하다 동사 메모체로도 쓰는 낱말('서류를 보관함'): 같은 문장 앞에 목적어('~을'·'~를')가
# 있을 때만 메모체로 보고 바꿉니다. 없으면 명사로 보고 남깁니다('2층 보관함').
_HAM_BOXES = frozenset({"보관함", "수납함", "투표함", "건의함", "모금함"})
_LAST_WORD = re.compile(r"[가-힣]*$")
_OBJECT = re.compile(r"[가-힣][을를]\s")

# 받침 ㅆ(종성 20)인 음절입니다. 뒤에 '음'이 오면 과거형 메모체입니다('줄었음', #261).
_PAST_CODA = "".join(map(chr, range(0xAC00 + 20, 0xD7A4, 28)))


def _keeps_ham(text, end):
    """text[:end]의 마지막 낱말이 메모체 종결이 아니라 '함'으로 끝나는 명사면 참입니다(#128)."""
    word = _LAST_WORD.search(text, 0, end)[0]
    if word in _HAM_NOUNS:
        return True
    if word not in _HAM_BOXES:
        return False
    start = max(text.rfind("\n", 0, end), text.rfind(". ", 0, end)) + 1
    return not _OBJECT.search(text, start, end - len(word))


# 메모에 명사형으로 끝맺은 동사입니다('만듦'·'줄임', #323). '지침'·'담당자임'처럼 명사이거나 상태인 말까지 바꾸면
# 틀린 말이 되므로 확실한 동사만 적습니다. 여기 없는 말은 적은 그대로 둡니다.
_RIEUL_MIEUM = "".join(map(chr, range(0xAC00 + 10, 0xD7A4, 28)))
_MEMO_VERB = re.compile(
    rf"(?:(?![삶앎])[{_RIEUL_MIEUM}]|줄임|높임|기울임|들임|덧붙임|선보임|벌임"
    r"|마침|펼침|합침|미침|거침|끼침|놓침|그침|(?<!반)올림|늘림|돌림|열림|걸림|풀림"
    r"|맡김|옮김|넘김|남김|당김|숨김|생김|챙김|매김|시킴|지킴|밝힘|넓힘|좁힘|익힘|잡힘"
    r"|냄|끝남|[어아타러]남|[아어여해라러려워커춰뤄켜져]짐"
    r"|(?<!줄)바꿈|가꿈|거둠|세움|채움|키움|비움|지움|메움|낮춤|갖춤|늦춤|멈춤"
    r"|[아어여해려와]\s?줌|(?<!말)씀|(?:다녀|돌아|가져|나)옴|이어감|(?:살펴|알아|찾아|돌아|지켜)봄"
    r"|얻음|읽음|맺음|쌓음|놓음|뽑음|닦음|겪음|넣음|담음|끊음)$"
)
# 명사로도 쓰는 말은 같은 문장 앞에 목적어가 있을 때만 동사로 봅니다('일정을 알림'과 '일정 알림').
_MEMO_VERB_OR_NOUN = re.compile(
    r"(?:알림|내림|살림|드림|버림|고침|가르침|붙임|나눔|배움|맞춤|묶음|엮음|들음|물음|잡음|이음|지음)$"
)
# 과거형을 만들 때 'ㅁ' 앞의 모음이 줄어드는 꼴입니다(ㅣ→ㅕ, ㅜ→ㅝ, ㅗ→ㅘ, ㅡ→ㅓ).
_CONTRACTED = {20: 6, 13: 14, 8: 9, 18: 4}
# 목표나 계획을 적은 문장은 이룬 일처럼 바꾸지 않습니다.
_NOT_DONE = re.compile(r"목표|다음(?:에는|엔|\s*(?:분기|달|번|해))|앞으로|내년|향후")
_SENTENCE_GAP = re.compile(r"((?<=[.!?])\s+|\n)")
# '들음'·'물음'의 '겠' 앞 꼴입니다.
_BEFORE_WILL = {"들": "듣", "물": "묻", "지": "짓", "이": "잇"}


def ends_with_memo_verb(sentence):
    """'만듦'·'줄임'처럼 명사형 동사로 끝난 문장이면 참입니다. 끝의 마침표는 떼고 넣습니다."""
    return bool(
        _MEMO_VERB.search(sentence)
        or (_MEMO_VERB_OR_NOUN.search(sentence) and _OBJECT.search(sentence))
    )


def _memo_past(text):
    """명사형 동사로 끝난 글을 과거형으로 끝맺습니다('만듦'→'만들었습니다', '줄임'→'줄였습니다')."""
    stem = text.removesuffix("음")
    code = ord(stem[-1]) - 0xAC00
    vowel, coda = code // 28 % 21, code % 28
    if stem == text:
        if coda == 16:
            # 받침 ㅁ을 ㅆ으로 바꿉니다.
            code += (_CONTRACTED.get(vowel, vowel) - vowel) * 28 + 4
            return f"{stem[:-1]}{chr(0xAC00 + code)}습니다"
        # 받침 ㄻ은 ㄹ만 남깁니다.
        code -= 2
    return f"{stem[:-1]}{chr(0xAC00 + code)}{'았' if vowel in (0, 8) else '었'}습니다"


def memo_will(text):
    """명사형 동사로 끝난 글을 계획으로 끝맺습니다('앞당김'→'앞당기겠습니다', '만듦'→'만들겠습니다')."""
    head, last = text[:-1], text[-1]
    if last == "음":
        return f"{head[:-1]}{_BEFORE_WILL.get(head[-1], head[-1])}겠습니다"
    coda = (ord(last) - 0xAC00) % 28
    return f"{head}{chr(ord(last) - (2 if coda == 10 else coda))}겠습니다"


def _close_memo(sentence):
    s = sentence.removesuffix(".")
    done = ends_with_memo_verb(s) and not _NOT_DONE.search(s)
    return f"{_memo_past(s)}." if done else sentence


def formal(text):
    endings = {
        "하였습니다": "했습니다",
        "하였음": "했습니다",
        "했어요": "했습니다",
        "함": "했습니다",
        "되었음": "됐습니다",
        "됐어요": "됐습니다",
        "됨": "됐습니다",
        "줄었어요": "줄었습니다",
        "찾았어요": "찾았습니다",
        "받았어요": "받았습니다",
        "만들었어요": "만들었습니다",
        "맡았어요": "맡았습니다",
        "졌어요": "졌습니다",
        "찾음": "찾았습니다",
        "받음": "받았습니다",
        "맡음": "맡았습니다",
        "막음": "막았습니다",
        "없앰": "없앴습니다",
    }
    text = "".join(map(_close_memo, _SENTENCE_GAP.split(text.strip())))

    def replace(m):
        if m[1] == "함" and _keeps_ham(text, m.end(1)):
            return m[0]
        return endings.get(m[1], m[1].replace("음", "습니다")) + "."

    return re.sub(
        rf"({'|'.join(endings)}|[{_PAST_CODA}]음)(?:\.(?=\s|$)|(?=$|\n))", replace, text
    )


def sentence_key(text):
    return formal(text).replace("되었습니다.", "됐습니다.").rstrip(".")


def contains_result(text, result):
    return bool(
        re.search(
            r"(?<!\w)" + re.escape(sentence_key(result)) + r"(?=\.|$)",
            sentence_key(text),
        )
    )


EVALUEE = "피평가자는"
_ACTOR_HEAD = re.compile(r"^(?:(?:피평가자(?:가|는|도)|제가|저는|저도)\s+)+")
_SENTENCES = re.compile(r"(?<=[.!?])\s+")


def strip_actor(sentence):
    """문장 앞의 행위자 표현('제가', '피평가자가' 등)을 떼어 냅니다."""
    return _ACTOR_HEAD.sub("", sentence.strip())


def observed_sentences(sentences):
    """하향 평가 문장 목록: 각 문장의 행위자를 떼고 첫 문장만 '피평가자는'으로 시작합니다."""
    kept = [s for s in (strip_actor(s) for s in sentences) if s]
    if kept:
        kept[0] = f"{EVALUEE} {kept[0]}"
    return kept


def observed(text):
    """하향 평가 문장: 여러 문장이면 첫 문장에만 '피평가자는'을 붙입니다."""
    return " ".join(observed_sentences(_SENTENCES.split(text.strip())))


# 이런 조사로 끝나는 말이 있으면 다른 주어일 수 있다고 봅니다. 넓게 걸리면 원문 그대로일 뿐입니다.
_MAYBE_SUBJECT = re.compile(r"[가-힣](?:이|가|은|는|도|에서)\s")


def observed_own_sentences(sentences):
    """observed_sentences와 같되, 다른 주어가 있을 수 있는 문장에는 '피평가자는'을 붙이지 않습니다(#156)."""
    written = [s.strip() for s in sentences if strip_actor(s)]
    kept = [strip_actor(s) for s in written]
    for i, sentence in enumerate(kept):
        # 원문에 행위자를 적은 문장은 다른 조사가 있어도 피평가자의 일입니다.
        if sentence != written[i] or not _MAYBE_SUBJECT.search(sentence):
            kept[i] = f"{EVALUEE} {sentence}"
            break
    return kept


def closed(*texts: str) -> str:
    """빈 글을 빼고 문장 끝을 맞춰 한 글로 잇습니다."""
    found = [text.strip() for text in texts if text.strip()]
    return " ".join(t if t[-1] in ".!?" else f"{t}." for t in found)


def unique_sentences(text, *, exclude=""):
    seen = {sentence_key(s) for s in re.split(r"(?<=\.)\s+", exclude)}
    kept = []
    for sentence in re.split(r"(?<=\.)\s+", text.strip()):
        key = sentence_key(sentence)
        if key not in seen:
            kept.append(sentence)
            seen.add(key)
    return " ".join(kept)


_PLAIN_PAST = re.compile(r"(았|었|였|했|됐|졌)다$")
# 메모에 어미 없이 적은 하다 동사 어간입니다('…목록을 대조.'). 붙여넣기 분할(ai/splitter.py)은 '대조해 ~'에서
# 떼어 낸 행동 절을 '대조했습니다.'로 끝맺어 넘기므로(#136) 이 규칙은 사용자가 직접 적은 어간 끝맺음에 쓰입니다.
_HADA_STEM = re.compile(
    r"(?:대조|분류|분석|정리|점검|검토|확인|적용|작성|개선|수정|정정|조정|관리|수립|구축"
    r"|전달|공유|운영|코칭|배치|통일|검수|기록|정비|도입|변경|추가|검증|설계|협의|조율"
    r"|발견|삭제|차단|해소|제거|교체|보완|배포|제작)$"
)


def _close_sentence(sentence):
    """한 문장의 명사형·평서형 과거·하다 어간 종결을 정중한 서술형으로 끝맺습니다.

    끝의 마침표 하나는 떼고 판단해 마침표 유무와 관계없이 같은 문장이 됩니다(#122).
    물음표·느낌표로 끝나거나 이미 정중한 서술형인 문장은 그대로 둡니다."""
    if sentence[-1] in "!?":
        return sentence
    s = sentence.removesuffix(".")
    if not s or s[-1] in ".!?":
        return sentence
    s = formal(s)
    if s.endswith("."):
        return s
    if _PLAIN_PAST.search(s):
        return _PLAIN_PAST.sub(r"\1습니다.", s)
    if _HADA_STEM.search(s):
        return f"{s}했습니다."
    return f"{s}."


def polite_sentence(text):
    """생성 문안 한 부분을 문장마다 정중한 서술형으로 끝맺습니다.

    끝에 마침표가 있어도 명사형('찾음.')·하다 어간('대조.')은 바꿉니다(#122). 이미 정중한 서술형이거나
    물음표·느낌표로 끝난 문장은 그대로 둡니다."""
    s = text.strip()
    if not s:
        return s
    return " ".join(_close_sentence(part) for part in _SENTENCES.split(s) if part)
