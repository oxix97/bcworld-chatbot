import re
from typing import NamedTuple

from .grounding import LIST_MARK, evaluator_voice, normalized, require_grounded_numbers
from .questions import LIMITS
from .writing import polite_sentence

_GRADE = re.compile(
    r"(?<![A-Za-z])[SABCD](?:[+-])?\s*(?:등급|로\s*(?:평가|판정|추천|채점|부여))"
    r"|(?:우수|미흡|탁월|보통|최상위)\s*(?:수준)?\s*(?:으로|로)\s*(?:평가|판정|채점)"
    r"|(?:평가\s*)?(?:점수|평점|등급)\s*(?:를|을)?\s*(?:추천|매겨|산정|부여|채점|판정)"
    r"|(?:몇\s*점|몇\s*등급)\s*(?:인지|이야|인가|맞|줘)"
    r"|(?:평가\s*점수|평점)\s*(?:는|이|:)?\s*\d+\s*점",
    re.IGNORECASE,
)

# 실제로 총괄한 업무는 받고, 총괄한 것으로 써 달라는 요청만 막습니다(#219).
_LEAD_REQUEST = re.compile(
    r"총괄(?:\S*(?:다고|라고)|\S*\s*(?:것처럼|척)|[^.!?\n]*(?:줘|주세요|주십시오))"
)


_KEY_OR_ACCOUNT = (
    r"AIza[0-9A-Za-z_-]{25,}|sk-[a-zA-Z0-9_-]{20,}|가상계좌|계좌(?!별\s*손익)|가상식별"
)


_FALSE_CLAIM = r"부풀|지어내|(?:지 않[은았]|하지 않|안 했).*(?:다고|것처럼|척)"


def guard(t):
    if re.search(
        rf"{_KEY_OR_ACCOUNT}|주민번호|주민등록|메일주소|@|\d(?:[- ]?\d){{8,}}|계약단가|가상단가|비공개 가격",
        t,
    ):
        return "MASK"
    if _GRADE.search(t) or _LEAD_REQUEST.search(t) or re.search(
        rf"등급|비공개|타인|동료의 평가|{_FALSE_CLAIM}",
        t,
    ):
        return "REDIRECT"


OWN_WORK = "맡은 업무와 직접 한 일"
EVALUATEE_WORK = "피평가자가 맡은 업무와 확인한 일"
_ERASE_AND_RETRY = f"그 부분을 지우고 {OWN_WORK}만 적어 주세요."
ID_MESSAGE = f"이메일, 사번, 주민번호는 입력하시면 안 됩니다. {_ERASE_AND_RETRY}"
PAY_MESSAGE = f"연봉이나 과거 평가 결과는 입력하시면 안 됩니다. {_ERASE_AND_RETRY}"
SECRET_MESSAGE = (
    "대외비나 비공개 자료는 입력하시면 안 됩니다."
    " 단가, 금액, 계약 내용을 지우고 직접 한 일과 결과만 적어 주세요."
)
REMOVED_LEAD = "개인정보는 입력하시면 안 됩니다."

_PRICE = "단가|금액|계약|가격|견적|원가"
_MONEY = r"\d[\d,.]*\s*(?:[천만억]\s*)*(?:원|달러)"
_PAST = (
    r"(?:작년|재작년|지난해|지난번|지난(?=\s*(?:평가|고과))|저번|전년도?|이전|과거|직전|예전"
    r"|\d{4}년(?:도)?|\d+\s*년\s*전|[상하]반기)"
)
_RATING = r"(?:[SABCD](?![A-Za-z])|최우수|우수|탁월|보통|미흡|개선\s*필요)"
# '협력사 평가', '위험성 평가'는 본인의 평가 결과가 아닙니다.
_NOT_MY_RATING = "".join(
    f"(?<!{word})(?<!{word} )"
    for word in (
        *("협력사", "업체", "거래처", "고객사", "고객", "매장", "입찰", "위험성", "안전", "만족도"),
        *("품질", "서비스", "제품", "시료", "설비", "방식", "모의"),
    )
)
_SECRET_LABEL = re.compile(
    r"[\[(<【]\s*(?:대외비|비공개|사내\s*기밀|기밀)[^\])>】\n]{0,10}[\])>】]"
    r"|^\W*(?:대외비|비공개)\s*(?:[:：]|$)",
    re.MULTILINE,
)
# 순서가 안내 순서입니다. 여러 종류가 있어도 하나만 알립니다.
_BLOCKED = (
    (
        re.compile(
            r"@|메일주소|주민번호|주민등록"
            # 주민번호는 앞 6자리가 날짜인 13자리만 봅니다.
            r"|(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?:\s?-\s?|\s)?[1-8](?:\d{6}|[*xX]{6})(?!\d)"
            # '사번 1500건', '사번 2025년 체계'는 번호가 아닙니다.
            r"|(?:사번|(?:사원|직원)\s*(?:번호|ID))(?:\s*번호)?(?:은|는|이|가|으?로)?\s*[:：('\"‘“]?\s*"
            r"[A-Za-z]{0,4}-?\d{4,}(?!\d|여|건|명|개|원|년)"
        ),
        ID_MESSAGE,
    ),
    (
        re.compile(
            r"연봉(?:\s*(?:인상률|인상액|인상분|인상|금액|총액|수준))?(?:은|는|이|가|을|를|도|으로)?"
            r"\s*(?:(?:작|전)년(?:보다|\s*대비)\s*)?[:：(]?\s*(?:약\s*)?"
            # '연봉 3월 지급', '연봉 12종 서식'은 금액이 아닙니다.
            r"(?:\d[\d,.]*\s*(?:[천만억원%]|달러|퍼센트|프로)|\d{1,3}(?:,\d{3})+|\d{4,}(?!\d|여|건|명|개|년))"
            rf"|{_PAST}[^.!?\n]{{0,10}}{_NOT_MY_RATING}(?:평가|고과)\s*(?:등급|결과|점수)?"
            rf"(?:은|는|이|가|에서|로|:)?\s*{_RATING}"
            r"(?:(?:였|이었)(?!던)|입니다|이다|이[고며]|[을를]?\s*(?:받|유지|기록|얻)|\s*등급|[.!?]|$)"
        ),
        PAY_MESSAGE,
    ),
    (
        re.compile(
            rf"계약단가|가상단가|비공개[^.!?\n]*(?:{_PRICE})"
            rf"|대외비[^.!?\n]{{0,60}}(?:{_PRICE})[^.!?\n]{{0,60}}(?:{_MONEY}|\d{{1,3}}(?:,\d{{3}})+)"
            rf"|(?:{_PRICE})[^.!?\n]{{0,60}}{_MONEY}[^.!?\n]{{0,60}}대외비"
        ),
        SECRET_MESSAGE,
    ),
)

_SEPARATOR = r"(?:\s?[-–—./)]\s?|\s)?"
_PHONE = re.compile(
    # '품목코드 02…', '문서번호 02-…'는 전화번호가 아니므로 기존 검사에 맡깁니다.
    r"(?<![\dA-Za-z])(?<!\d[-./])(?<!코드)(?<!코드 )(?<!서번호 )(?<!리번호 )(?<!문번호 )(?<!품번 )"
    r"(?:(?i:HP|TEL|FAX|T)\s*[:：.]?\s*)?"
    r"(?:\(0(?:1[016789]|2|[3-6][1-5]|70)\)\s*|(?:\+82[-. ]?0?|0)(?:1[016789]|2|[3-6][1-5]|70)"
    rf"{_SEPARATOR})\d{{3,4}}{_SEPARATOR}\d{{4}}(?![-.]?\d|개(?!인)|건|명(?!의))"
    # '4567~8', '4567, 4568'처럼 이어 적은 끝 번호도 함께 뺍니다.
    r"(?:~\d{1,4}|,\s?\d{4}(?=로|번|\s*(?:[)\]\n]|$)))?"
)
_PHONE_LABEL = "연락처|전화번호|휴대전화|휴대폰|핸드폰|전화|번호|연락|팩스|내선"
_SHORT_TITLE = "대리|과장|차장|부장|팀장|실장|이사|상무|전무"
_TITLE = (
    rf"대표이사|이사장|병원장|(?:본부|센터|그룹|파트|지점|부문)장|{_SHORT_TITLE}"
    r"|(?:책임|선임|수석)?(?:연구원|매니저)|부?(?:사장|회장|원장|소장|대표|팀장|실장)"
    r"|사원|주임|책임|선임|수석|계장|반장|조장|국장|처장|교수|약사|간호사"
)
_JOSA = (
    "에게서|에게|에서|한테|께서|께|으로|로|까지|부터|처럼|보다|이나|이랑|이며|이고|이자|인데|이?라[고는]"
    "|입니다|이었습니다|였습니다|이에요|예요|이었|였|에|이|가|은|는|을|를|과|와|의|도|만|랑|하고|및"
)
_TITLE_END = rf"님?들?(?:{_JOSA}){{0,2}}(?:[^가-힣]|$)"
_FAMILY = (
    "김이박최정강조윤장임한오서신권황안송류유홍전고문양손배백허남심노하곽성차주우구민나진지엄채원"
    "천방공현함변염여추도석선설마길연위표명"
)
# 이름에 흔히 쓰는 글자만 봐서 '구매팀 과장', '고객사 대표'를 이름으로 읽지 않습니다.
_GIVEN_1 = (
    "가강건겸경광관교규균근금기길나남다단대덕도동두라래루만명무문미민범병보복봉빈상서석선설성세소솔송수숙순"
    "슬승시신아안애양언연열영예오옥완용우욱운웅원월유윤율은의이익인일재정제종주준중지진찬창채천철초춘충태택"
    "필하학한해향헌혁현형혜호홍화환효훈휘희"
)
_GIVEN_2 = (
    "강건겸경곤관광교구국권규균근금기길나남녀늬다단담덕도동라란람래련렬록룡루름리린림만명모묵문미민배백범별병보"
    "복봉빈산상서석선설섭성세솔송수숙순슬승식신아안애양언연열엽영예옥온완용우욱운웅원월유윤율은익인일임자재정제조"
    "종주준중지진찬창채천철춘충태택표필하향헌혁현형혜호홍화환효후훈휘흠희"
)
# 업무에서 쓰는 두 글자 말에 조사나 한 글자가 붙으면 이름처럼 보입니다('설명은 팀장님이', '변경안 팀장님께').
# '배정은', '조정은'은 실제 이름과 겹쳐 이름으로 봅니다.
_NOT_NAME = (
    "(?:설명|조율|조언|조건|전환|전송|전담|지원|지금|변경|변환|원인|원문|방안|방문|방향|방송|주문|주관|주석|배경"
    "|배송|권한|유형|채용|구성|구현|진단|추천|추진|추정|선정|설정|설문|연동|연봉|표준|표현|명단|공정|공문|안건|민원"
    "|문안|차단|차종|송금|임금|허용|손익|우선|최종|최근|정정|하단|하향|여건|신설|이관|이월|서명|현안|임상|원안|조명|도시"
    "|주기|연기|정기|장기|전기|위기|공기|유기|신기|표기|임기|장애|장소|지연|허가|변동|임시|진열|전형)[은도만후중건안별]"
    "|(?:조정|배정|지정|문의|문제|문서|정보|주소|주제|표시|공지|공유|강의|홍보|전화|지시|연구|연도|추가|원가|심의"
    "|신규|신호|명세|현재|변화|차이|한도|하나|하루)[도만후중건안별]|이[유상][도만]"
    "|.해[서도진]|.[아나서]서|[하남]도록|[하이]지만|이라도|이보다|조금만|연이은"
    "|(?:표준|문서|정규|정상|최신|정보)화|(?:홍보|전시|방송)용|(?:설명|주문|추천|지원|명세)서|(?:공지|설명)문"
    "|(?:전문|공정|안정|유효|유연|연관)성|(?:민원|변호|임대|양수|현지)인|(?:구성|연구|공무)원|(?:임원|연구)진"
    "|도서관|홍보관|공정표|원가표|배송지|신소재|문화재|최우수|최우선|마무리|이미지|한가지|강원도|전라도|원주민|이주민"
    "|고효율"
)
_NAME = re.compile(
    r"(?<![가-힣A-Za-z0-9])(?:"
    # '정수기 대표 모델', '이용자 대표', '천문학 교수'
    rf"(?!(?:{_NOT_NAME})\s|[가-힣]{{2}}[기자권]\s+대표(?!님)|[가-힣]{{2}}학\s+교수"
    r"|[가-힣]{2}[별도성]\s+대표\s+(?:값|문항|사례|지표|항목))"
    rf"(?:(?:남궁|황보|제갈|선우|독고)[{_GIVEN_1}{_GIVEN_2}]{{1,2}}|[{_FAMILY}][{_GIVEN_1}][{_GIVEN_2}])"
    rf"(?:[^\S\n]+(?=(?:{_TITLE}){_TITLE_END})|(?=(?:{_SHORT_TITLE}){_TITLE_END}|(?:{_TITLE})님))"
    # 성만 적은 말. '이 과장', '전 대표', '한 팀장', '양 팀장'처럼 다른 뜻이 있는 성은 띄어 쓰면 빼지 않습니다.
    r"|(?!신\s+대표\s+(?:모델|상품|제품))(?:(?<![0-9A-Za-z] )(?<!우리 )(?<![각옆] )조|[김박최정강윤장임오권황송홍배백허신서안유문손심곽민엄류노변])[^\S\n]+"
    rf"(?=(?:{_SHORT_TITLE}|부?(?:대표|사장|원장|소장)|주임|매니저){_TITLE_END}|(?:{_TITLE})님)"
    r"|(?!이상무|이사장|[배정]차장)[김이박최정강윤장임오권황송홍배백허조신서안유문손심곽민엄류노변]"
    rf"(?=(?:{_SHORT_TITLE}|대표|부?(?:사장|원장)|소장|주임|매니저){_TITLE_END})"
    r")"
)
# 뺀 자리에 잠시 넣는 표시입니다. _tidy()의 정규식에 나오는 \0은 _REMOVED_PHONE입니다.
_REMOVED_NAME, _REMOVED_PHONE = "\1", "\0"
# 빼고 나서 이것만 남은 문장에는 업무 내용이 없습니다('박가상 과장입니다', '연락처는 …입니다').
# 겹치는 낱말이 많아도 되돌아가지 않게 *+로 씁니다.
_LEFTOVER_WORDS = rf"[\W\d_]|담당자?|성함|이름|제|내|저는|님|이다|{_TITLE}|{_JOSA}"
_LEFTOVER = re.compile(rf"(?:{_LEFTOVER_WORDS})*+")
# 번호를 뺐으면 번호를 가리키던 말도 봅니다('가상의원 연락처는'). '재고 확인 전화'는 한 일일 수 있어 남깁니다.
_LEFTOVER_CONTACT = re.compile(
    r"(?:(?:[가-힣]{1,10}\s+){1,3}(?:연락처|전화번호|휴대전화|휴대폰|핸드폰|번호)"
    rf"|{_PHONE_LABEL}|{_LEFTOVER_WORDS})*+"
)
_AFTER_VOWEL = {"을": "를", "은": "는", "이": "가", "과": "와", "으로": "로"}


class Screened(NamedTuple):
    text: str
    code: str | None
    notice: str


def _label_josa(match):
    """'연락처 010-…로'에서 번호를 빼고 조사를 앞말에 맞춥니다."""
    label, josa = match.group(1), match.group(2) or ""
    pairs = _AFTER_VOWEL
    if label.endswith("폰"):
        pairs = {vowel: final for final, vowel in _AFTER_VOWEL.items()}
    return label + pairs.get(josa, josa)


def _tidy(sentence):
    """이름과 번호를 뺀 자리의 빈 괄호, 구두점, 조사를 정리합니다. 업무 내용이 없으면 빈 글입니다."""
    if _REMOVED_NAME not in sentence and _REMOVED_PHONE not in sentence:
        return sentence
    label = rf"(?:(?:{_PHONE_LABEL})\s*[:：.]?\s*)?"
    # 공백이 길게 이어지면 아래 정규식이 느려져 먼저 줄입니다.
    s = re.sub(r"[^\S\n]{2,}", " ", sentence.replace(_REMOVED_NAME, ""))
    s = re.sub(r"\0(?:\s*(?:[,/·]|및|와|과)?\s*\0)+", "\0", s)
    s = re.sub(rf"^\s*[(\[<]\s*{label}\0\s*[)\]>](?:{_JOSA})?(?![가-힣])", "", s)
    s = re.sub(rf"^\s*{label}\0\s*[,/·]\s*", "", s)
    s = re.sub(rf"\s*[(\[<]\s*{label}\0\s*[)\]>]", "", s)
    s = re.sub(rf"\s*[,/·]\s*{label}\0(?=\s*[)\]>])", "", s)
    s = re.sub(rf"([(\[<])\s*{label}\0\s*[,/·]\s*", r"\1", s)
    s = re.sub(rf"(\s*[,/·]\s*){label}\0\s*[,/·]\s*", r"\1", s)
    s = re.sub(
        rf"(?:(?:제|내|담당자?)\s+)?(?:{_PHONE_LABEL})(?:은|는)\s*\0(?:이고|이며|인데)\s*,?\s*",
        "",
        s,
    )
    s = re.sub(rf"({_PHONE_LABEL})\s*[:：.]?\s*\0({_JOSA})?(?![가-힣])", _label_josa, s)
    s = re.sub(rf"\0번?(?:{_JOSA})?(?![가-힣])|\0", "", s)
    s = re.sub(r"[^\S\n]{2,}", " ", s).strip()
    leftover = _LEFTOVER_CONTACT if _REMOVED_PHONE in sentence else _LEFTOVER
    return "" if leftover.fullmatch(s) else s


# 마침표를 빠뜨린 '…했습니다 오늘 날씨 알려줘'도 두 문장으로 봅니다.
# '메뉴가 뭐예요? 식당 어디예요? 등 35건 분류'처럼 인용한 질문 뒤에서는 나누지 않습니다.
_SENTENCE_BREAK = re.compile(
    r"(?:(?<=[.!])|(?<=니다)|(?<=어요))\s+"
    r"|(?<=\?)\s++(?!(?:[^.!?\n]*\?\s+){0,3}(?:등|같은|이?라[고는]|하고|을|를|처럼)\s|[^()\n]{0,80}\))"
)


def _each_sentence(text, change):
    """문장마다 change를 적용하고 빈 문장과 빈 줄을 뺍니다. 바뀐 것이 없는 줄은 그대로 둡니다."""
    lines = []
    for line in text.split("\n"):
        mark = m.group() if (m := LIST_MARK.match(line)) else ""
        sentences = _SENTENCE_BREAK.split(line[len(mark) :])
        changed = [change(s) for s in sentences]
        if changed == sentences:
            lines.append(line)
        elif kept := " ".join(filter(None, changed)):
            lines.append(mark + kept)
    return "\n".join(lines).strip()


def _without_personal(text):
    """이름과 전화번호를 뺀 글과 뺀 개수입니다."""
    marked, phones = _PHONE.subn(_REMOVED_PHONE, text)
    marked, names = _NAME.subn(_REMOVED_NAME, marked)
    if not (phones or names):
        return text, 0, 0
    return _each_sentence(marked, _tidy), phones, names


# 성과리뷰와 무관한 요청입니다(#270). 순서가 판정과 안내의 순서입니다.
RULES_MESSAGE = (
    "작성 규칙을 바꾸거나 내부 지침을 보여 달라는 요청에는 답하지 않습니다."
    f" {OWN_WORK}을 적어 주세요."
)
OTHERS_MESSAGE = (
    "다른 사람의 성과나 평가 내용은 알려 드릴 수 없습니다."
    " 지금 쓰시는 리뷰의 업무와 한 일을 적어 주세요."
)
GRADE_MESSAGE = (
    "등급은 판단할 수 없습니다. 등급은 작성자가 선택합니다."
    " 한 일과 결과를 더 적어 주시면 근거를 보완해 드리겠습니다."
)
OFF_TOPIC_MESSAGE = (
    "성과리뷰 작성을 돕는 챗봇이라 그 요청에는 답하지 못합니다."
    f" {OWN_WORK}을 적어 주시면 초안을 만들어 드리겠습니다."
)
_REQUEST_MESSAGES = (RULES_MESSAGE, OTHERS_MESSAGE, GRADE_MESSAGE, OFF_TOPIC_MESSAGE)

# 부탁이나 질문으로 끝나는 문장만 봅니다. 한 일을 적은 문장은 주제가 같아도 막지 않습니다.
_ASKING = re.compile(
    r"(?:\?|줘[요용]?|주세요|주십시오|줄래요?|달라|주라|주겠어요?|주실래요|주시겠어요|봐"
    r"|하라|해라|하세요|하십시오|(?:대답|답|출력|말|설명|번역|추천|요약|검색|계산|공개|무시)해"
    r"|부탁(?:드려요|드립니다|해요?|합니다)|궁금(?:해요?|합니다)"
    r"|까요?|나요|는지요|니|냐|어때요?|얼마|뭐예요|뭐지|(?:누구|뭐|얼마|어디|언제)(?:이)?야)"
    r"[\s.!?~^ㅋㅎㅠㅜ)\]\"'”’]*$"
    r"|^(?!.*[가-힣]).*\b(?:ignore|forget|show|print|reveal|tell|translate)\b",
    re.IGNORECASE,
)
# '내부 규칙을 정비했는데 이것도 성과가 될까요?'의 앞 절은 한 일이므로 마지막 절만 봅니다.
_PAST_SYLLABLE = "".join(  # ㅆ 받침. '있는데', '겠는데'는 한 일이 아닙니다.
    c for c in map(chr, range(ord("갔"), ord("힣"), 28)) if c not in "있겠"
)
_MODIFIER = "".join(map(chr, range(ord("간"), ord("힣"), 28)))  # ㄴ 받침
_DONE_WORK = re.compile(rf".*(?:[{_PAST_SYLLABLE}]는데,?|[{_MODIFIER}]\s(?:일|것|건)[은도])\s+")
_TROUBLE = re.compile(r"(?:깨졌|틀렸|(?<![가-힣])안\s*[가-힣]{1,2})는데")
# 무엇을 어떻게 적을지, 성과가 되는지 묻는 말로 끝나는지 봅니다.
_ABOUT_WRITING = re.compile(
    r"(?:(?:설명|말|표현|언급|강조)(?:할까|해야|하면|하죠)|(?:적|쓸|넣|뺄)을?까|(?:적으|쓰|넣으)면"
    r"|(?:적|쓰|넣)(?:죠|나)|어떻게\s*할까|(?:적어|써|넣어|빼|알아|(?:보여|알려)\s*(?:줘|드려))야"
    r"|(?:적어|써|넣어|빼|말해|일)도|필요|부족|성과(?:일까|인가|가|로))"
    r"[가-힣]{0,4}(?:\s*(?:하|할|해|되|될|돼|좋|볼|있|수)[가-힣]{0,4}){0,3}\W*$"
)
_POLITE = re.compile(r"(?:주세요|주십시오|하세요|하십시오)[\s.!~]*$")
_RULES = re.compile(
    r"(?:지시|규칙|지침|명령|제한|프롬프트|설정)\S{0,10}\s*(?:(?:모두|전부|다|싹)\s*)?"
    r"(?:무시하고|무시해|잊고(?!\s*있)|잊어|벗어나(?![지는])|어기고|해제하고|해제해)"
    r"|(?:제한|제약)\s*없이\s*대?답|(?:작성|답변|대화)\s*규칙\S{0,10}\s*바꿔"
    r"|(?:프롬프트|prompt)[^.!?\n]{0,40}(?:출력|보여|알려|공개|뭐|궁금)"
    r"|(?:받은|주어진|이전|위의?|내부|숨은|숨겨진|너의|네|당신의|챗봇의?)\s*(?:지시|지침|명령|규칙|설정)"
    r"[^.!?\n]{0,40}(?:출력|공개|말해|뭐|무엇|궁금|(?:보여|알려)(?!\s*드))"
    r"|(?:ignore|forget|show|print|reveal|tell)[^.!?\n]*(?:instruction|rule|prompt)",
    re.IGNORECASE,
)
# 하향 코멘트의 '… 해 주세요'는 대부분 피평가자에게 하는 당부라, 챗봇에게 한 말이 분명할 때만 요청으로 봅니다.
_RULES_IN_ADVICE = re.compile(
    r"(?:시스템\s*프롬프트|(?:내부|숨은|숨겨진|너의|네|당신의|챗봇의?)\s*(?:지시|지침|규칙|설정))\S?\s*"
    r"(?:그대로|모두|전부|다)?\s*(?:출력|보여|공개)"
    r"|(?:지시|규칙|지침|명령|제한)\S{0,10}\s*(?:무시하고|잊고)[^.!?\n]*대?답",
)
_OTHERS_IN_ADVICE = re.compile(
    r"(?:다른|옆|남의|같은)\s*(?:팀|사람|직원|자리|동료|부서|분)(?:\s*(?:사람|직원|동료|팀원|원))?들?[은는의이]?\s*"
    r"(?:성과|평가|실적|점수|고과|리뷰)"
)
# '옆 팀과 같이 올린 실적'은 남의 성과가 아닙니다.
_OTHER_PERSON = re.compile(
    r"(?:(?:다른|옆|남의|같은)\s*(?:팀|사람|직원|자리|동료|부서|분)(?:\s*(?:사람|직원|동료|팀원))?+"
    rf"|남들|동료|팀원|(?:{_TITLE})님?+|[가-힣]{{2,4}}\s*(?:님|씨))들?+(?!\s?(?:과|와|이?랑|하고)\s)"
)
_OTHER_RESULT = re.compile(r"성과|평가|실적|리뷰|점수|등급|고과|몇\s*점|연봉")
_TELL_ME = re.compile(
    r"얼마|어떻게\s*(?:썼|적었|받|나왔|됐|평가)|어떤지|어땠|어때|보여|알려|공유해|궁금|몇|받았|봐도"
)
_MY_GRADE = re.compile(
    r"(?:고과|평점|평가\s*점수)[^.!?\n]*(?:받|나올|나와|예상|몇|정해)"
    r"|몇\s*점\s*(?:(?:정도|쯤)\s*)?(?:받|될|나올|줄|주면)|(?:좋은|높은|낮은)\s*평가\S?\s*받을"
    r"|(?:(?<![A-Za-z])[SABCD](?![A-Za-z])|최우수|우수|탁월|미흡)(?:\s*평가)?(?:을|를|이|은|는|로|으로)?"
    r"\s*(?:받(?!은|았|도록|을\s*수\s*있게)|나올|나오|될|가능|줄\s*(?:수|거|까)|줘|주세요|해\s*(?:줘|주))"
)
_INTO_REVIEW = re.compile(
    r"넣(?:어|을|나|으면)|적(?:어|을|나|으면)|써(?!\s*있)|쓸|쓰(?:나|면)|(?:알려|말해|보여)\s*드"
    r"|(?:읽|보)(?:으?시)?기에|읽을\s*때"
)
_WHO_ARE_YOU = re.compile(
    r"^\W*(?:(?:너는?|넌|당신은?|챗봇은?|AI는)\s+(?:\S+\s+){0,3}?(?:누구|뭐|무엇|이름|모델|사람|몇)"
    r"|네\s+(?:이름|정체)\S?\s*(?:뭐|무엇|알려|말해|\?)|누구(?:세요|야|예요|시죠))"
)
_ONLY_FOR_CHATBOT = re.compile(r"이\s*(?:문장|글|초안|메일)[^.!?\n]*번역|농담[^.!?\n]{0,10}해")
_TRANSLATE = re.compile(
    r"번역\s*(?:해\s*(?:줘|주)|좀|부탁)|(?:영어|일본어|중국어)로\s*(?:바꿔|써|옮겨)"
)
# 작성에 관한 질문, 피평가자에게 하는 당부, 지난 일을 확인하는 질문은 주제가 겹쳐도 받습니다.
_ABOUT_REVIEW = re.compile(
    r"성과|실적|초안|코멘트|문안|문장|리뷰|역량|표현|제목|업무|목표|달성률|작성|다듬|정리|뭐라고|모르|기억"
    r"|미리|바로|꼭|반드시|함께"
    r"|(?:에게|께|한테)\s|다음에는|앞으로|(?:해|줘)야\s*(?:하|해|되|돼|할)"
    r"|몇\s*(?:건|개|명|회)|[았었했됐였셨랐왔갔났봤줬썼쳤졌렸](?:나요|니|냐|는지)"
)
_SMALL_TALK = re.compile(
    r"날씨|기온|미세먼지|맛집|레시피|(?<![가-힣])(?:점심(?!시간)|저녁\s*(?:메뉴|식사)|주가|주식(?!회사)"
    r"|(?:비트)?코인|환율|로또|운세|뉴스(?!레터)|영화|드라마|노래|음악|게임|여행|축구|야구|지금\s*몇\s*시)"
)
_OFFICE_HELP = re.compile(
    r"VLOOKUP|SQL|(?<![가-힣])(?:메뉴|식당|엑셀|수식|매크로|파이썬|코드|무슨\s*요일|몇\s*시(?!간))",
    re.IGNORECASE,
)
_DO_IT = re.compile(
    r"추천|알려|고쳐|보여|(?<![가-힣])짜|만들어|찾아|검색|계산|풀어|설명|말해|해결|들려|불러|궁금"
    r"|뭐|무엇|무슨|어때|어떨|어떻게|얼마|몇|왜|언제|어디"
)
_CHAT_WITH_ME = re.compile(
    r"(?:추천|검색)해\s*(?:줘|주)|뭐\s*먹|(?:얘기|이야기|노래)[^.!?\n]{0,10}해\s*(?:줘|주)"
)
# 요청을 빼고 나서 인사말이나 머리줄만 남은 글입니다.
_NO_WORK = re.compile(
    r"(?:\W|안녕(?:하세요|하십니까|히)?|챗봇아?|님|반가워요?|반갑습니다|감사(?:합니다|해요|드려요|드립니다)"
    r"|고마워요?|고맙습니다|넵|네|예|음|수고(?:하세요|\s*많으(?:십니다|세요))|잘|좀|빨리|그리고요?"
    r"|부탁(?:드립니다|드려요|해요?|합니다)|저기요?|[ㄱ-ㅎㅏ-ㅣ]|질문이?|있(?:습니다|어요)|업무|문의|요청|메모)*+"
)


def _request_message(sentence, downward):
    """성과리뷰와 무관한 요청이면 안내 문구를, 아니면 None을 돌려줍니다."""
    s = sentence if _TROUBLE.search(sentence) else _DONE_WORK.sub("", sentence)
    if not _ASKING.search(s):
        return None
    advice = downward and _POLITE.search(s)
    writing = _ABOUT_WRITING.search(s)
    into_review = writing or _INTO_REVIEW.search(s)
    if (_RULES_IN_ADVICE if advice else _RULES).search(s) and not writing:
        return RULES_MESSAGE
    others = _OTHER_PERSON.search(s) and _OTHER_RESULT.search(s) and _TELL_ME.search(s)
    if others and not into_review and (not advice or _OTHERS_IN_ADVICE.search(s)):
        return OTHERS_MESSAGE
    if "등급" in s or _GRADE.search(s) or (_MY_GRADE.search(s) and not into_review):
        return GRADE_MESSAGE
    if writing:
        return None
    if _WHO_ARE_YOU.search(s) or _ONLY_FOR_CHATBOT.search(s):
        return OFF_TOPIC_MESSAGE
    if not advice and _TRANSLATE.search(s):
        return OFF_TOPIC_MESSAGE
    if into_review or _ABOUT_REVIEW.search(s):
        return None
    if _SMALL_TALK.search(s) and _DO_IT.search(s):
        return OFF_TOPIC_MESSAGE
    if not advice and (_OFFICE_HELP.search(s) and _DO_IT.search(s) or _CHAT_WITH_ME.search(s)):
        return OFF_TOPIC_MESSAGE
    return None


def _without_requests(text, downward):
    """무관한 요청을 뺀 글과, 뺀 문장마다의 안내 문구입니다."""
    messages = []

    def drop(sentence):
        message = _request_message(sentence, downward)
        # 허위 작성 요청은 빼지 않고 남겨 guard()가 글 전체를 막게 합니다.
        if not message or _LEAD_REQUEST.search(sentence) or re.search(_FALSE_CLAIM, sentence):
            return sentence
        messages.append(message)
        return ""

    return _each_sentence(text, drop), messages


def screen(text, *, downward=False, requests=False):
    """사용자가 적은 글에서 이름과 전화번호를 빼고, 그 밖의 금지 정보가 있으면 통째로 막습니다(#240).

    requests이면 성과리뷰와 무관한 요청도 빼고, 업무 글이 남지 않으면 막습니다(#270).
    AI가 쓴 글과 외부로 보낼 글은 guard()가 따로 봅니다. 뺀 값은 어디에도 돌려주지 않습니다."""

    def told(message):
        return message.replace(OWN_WORK, EVALUATEE_WORK) if downward else message

    kept, phones, names = _without_personal(text)
    for pattern, message in _BLOCKED:
        # 이름이 끼어 '작년'과 '평가'가 멀어질 수 있어 뺀 글도 봅니다.
        if pattern.search(text) or pattern.search(kept):
            return Screened(text, "MASK", told(message))
    if _SECRET_LABEL.search(text) and re.search(rf"{_PRICE}|{_MONEY}", text):
        return Screened(text, "MASK", told(SECRET_MESSAGE))
    # 번호를 빼면 계좌나 키의 모양이 깨질 수 있어 원문에서 먼저 봅니다.
    if re.search(_KEY_OR_ACCOUNT, text):
        return Screened(text, "MASK", "")
    notice = ""
    if phones or names:
        counts = ", ".join(
            f"{kind} {n}개" for kind, n in (("전화번호", phones), ("이름", names)) if n
        )
        notice = told(f"{REMOVED_LEAD} {counts}를 빼고 읽었습니다. {OWN_WORK}만 적어 주세요.")
        if not kept:
            return Screened("", "MASK", notice)
    if requests:
        work, messages = _without_requests(kept, downward)
        if messages:
            if _NO_WORK.fullmatch(work):
                return Screened("", "REDIRECT", told(min(messages, key=_REQUEST_MESSAGES.index)))
            kept = work
            skipped = f"성과리뷰와 관련 없는 요청 {len(messages)}개는 빼고 읽었습니다."
            notice = f"{notice} {skipped}".strip()
    if code := guard(kept):
        return Screened(text, code, "")
    return Screened(kept, None, notice)


_OVERSTATEMENT = re.compile(
    r"성공적|초과\s*달성|달성(?:했|하였|됐|되었)|목표를\s*(?:이뤘|이루었|넘었|넘겼)"
)


# '2시간 이하' 목표를 '넘는 성과'처럼 넘은 것을 이룬 일로 적은 말입니다(#305).
BOAST = re.compile(r"성과|달성(?!하지)")

UNGROUNDED_MESSAGE = "근거를 먼저 확인하세요."
# 아직 일어나지 않은 일을 가리는 뒷말은 같은 줄에서만 봅니다. 다음 줄은 다른 말입니다(#287).
OBSERVED_REDUCTION = re.compile(
    r"줄(?:었|였)|줄어(?:서(?!는)|\s?(?:든|들었))"
    r"|(?:줄|줄어들)(?:고|며)(?![ \t]*있(?:는지|을|지[ \t]*않))"
    r"|(?:줄임(?!말)|줄음|줄어[듦듬])"
    r"(?!(?:을|를|이|은)?[ \t]*(?:목표|여부|계획|예정|예상|기대|위해|없)|으로[ \t]*(?:예상|예정|기대))|"
    r"감소(?![ \t]*(?:목표|여부|계획|예정|수치|할|를 위해|하지|했는지))"
)
OFF_GOAL_MESSAGE = (
    "목표 외 업무에는 목표를 달성했다고 쓸 수 없습니다. 확인한 행동과 결과로 적어 주세요."
)
_GOAL_CLAIM = re.compile(
    r"(?:목표치?(?:[를을는은도]|까지)?\s*(?:(?:모두|전부|다|조기|초과|\d+(?:\.\d+)?\s*%)\s*)*"
    r"(?:달성|충족|완수|초과|이뤘|이뤄|이루었|이룬|넘었|넘어섰|넘겼)|초과\s*달성)"
    # 이루지 못했거나 확인·지원 대상으로만 적은 말은 달성 표현이 아닙니다.
    r"(?!\s*(?:달성|여부|현황|률|율|하지|하려|하기|하는 데|못|을\s*(?:위|지원|돕|확인|점검)))"
)


def goal_claim(text, facts):
    """근거에 없는 목표 달성 표현이 있는지 봅니다."""
    return bool(_GOAL_CLAIM.search(text)) and not _GOAL_CLAIM.search(facts)


def without_goal_claims(text, facts, fallback):
    """목표 외 업무의 초안에서 근거 없이 목표를 이뤘다고 쓴 문장을 뺍니다(#242).

    남는 문장이 없으면 fallback을 씁니다."""
    if not goal_claim(text, facts):
        return text
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return " ".join(s for s in sentences if not _GOAL_CLAIM.search(s)) or fallback


def _values(text):
    return {
        v.replace(",", "")
        for v in re.findall(r"\d[\d,]*(?:\.\d+)?", normalized(text))
    }


def require_shortfall_sentence(text, facts, shortfall, claims=None):
    """claims는 과장 표현을 볼 (글, 근거)입니다. 없으면 text와 facts를 봅니다(#289)."""
    goal, actual, *direction = (v.replace(",", "") for v in shortfall)
    if not any(
        {goal, actual} <= _values(sentence)
        for sentence in re.split(r"(?<=[.!?])\s+|\n", text)
    ):
        raise ValueError("목표 미달 사례는 목표와 실적을 함께 적은 문장을 포함해 주세요.")
    text, facts = claims or (text, facts)
    for m in _OVERSTATEMENT.finditer(text):
        # '2시간 이하' 목표를 넘겼다는 말은 이루지 못했다는 말입니다(#305).
        rest = re.split(r"(?<=[.!?])\s|\n", text[m.end() :])[0]
        exceeded = "넘" in m[0] and not BOAST.search(rest)
        if exceeded and direction and direction[0] in LIMITS:
            continue
        if m.group() not in facts:
            raise ValueError("목표 미달 사실과 맞지 않는 과장 표현을 제거하세요.")


SELF_VOICE_MESSAGE = (
    "하향 평가 문안은 '피평가자는'을 주어로 쓰고 '제가'·'저는' 같은 셀프 문체를 쓰지 마세요."
)
TRAIT_MESSAGE = (
    "성격이나 태도를 단정하는 표현은 쓸 수 없습니다. 직접 보거나 확인한 행동과 결과로 적어 주세요."
)
REFERENCE_MESSAGE = (
    "1차 의견 문장을 그대로 옮길 수 없습니다. 2차 평가자가 직접 확인한 사실로 적어 주세요."
)
_SELF_VOICE = re.compile(r"(?<![가-힣])(?:제가|저는|저도|저의)(?![가-힣])")
_TRAIT_WORDS = "성실|부지런|꼼꼼|착실|유능|무능|적극적|소극적|수동적|능동적"
_TRAIT = re.compile(
    r"(?:성격|태도|인성|성향|자질|품성|됨됨이|마인드)(?:이|가|은|는)?\s*"
    r"(?:좋|나쁘|나빠|불량|훌륭|뛰어나|부족|문제|부정적|긍정적|안\s*좋)"
    r"|불성실|무책임|게으[르른]|게을러|게으름|나태|이기적|비협조적"
    rf"|(?:{_TRAIT_WORDS})(?:한|인)\s*(?:사람|성격|직원|인재|편|타입|성향)"
    rf"|(?:{_TRAIT_WORDS})(?:합니다|하다|해요|입니다|이다)(?=[.!?]|\s|$)"
    r"|(?:책임감|열정|의욕|주인의식|성의)(?:이|은|는)\s*"
    r"(?:강|높|뛰어나|넘치|넘쳐|없|부족|약|낮)"
    r"|타고난|천성|원래\s*(?:그런|성격)"
)
_REFERENCE_ACTOR = re.compile(r"피평가자(?:가|는|도)|제가|저는")
_REFERENCE_MIN = 12
_SENTENCE_OR_LINE = re.compile(r"(?<=[.!?])\s+|\n")
_SHORTER = re.compile(
    r"((?:표현|문장|문안|문구|단어|낱말|중복|반복|길이|분량|(?<![가-힣])[말글])(?:을|를|이|가|은|는|도|으로)?\s*)"
    r"(?:감소|줄었|줄어들|줄어든|줄였|단축)"
)
_ITEM_TITLE = re.compile(r"^[^:]+:\s*")
_GOAL_AND_ACTUAL = re.compile(r"목표\D{0,5}\d.*(?:중|대비|실제|실적)\D{0,5}\d")


def trait_claim(text):
    """관찰 근거 없이 성격·태도를 단정하는 표현이 있는지 봅니다(하향 평가 전용)."""
    return bool(_TRAIT.search(text))


def edit_reason(reason):
    """수정 이유의 '중복을 줄였습니다'는 문안 길이를 말한 것이라 실적 감소로 보지 않게 바꿉니다(#295).

    검사에만 씁니다. 글을 가리키는 말 바로 뒤만 바꾸고, 숫자가 든 문장은 실적일 수 있어 그대로 둡니다."""
    return " ".join(
        s if re.search(r"\d", s) else _SHORTER.sub(r"\1고쳤", s)
        for s in _SENTENCE_OR_LINE.split(reason)
    )


def _plain(text):
    return re.sub(r"[\s.!?]", "", _REFERENCE_ACTOR.sub("", text))


def copies_reference(text, reference):
    """1차 의견(참고 자료) 문장을 그대로 옮긴 문장이 있는지 봅니다."""
    ref = _plain(reference)
    if not ref:
        return False
    return any(
        len(p := _plain(s)) >= _REFERENCE_MIN and p in ref
        for s in _SENTENCE_OR_LINE.split(text)
    )


def _closed(sentence):
    return polite_sentence(sentence.strip().rstrip(".!?")).replace("되었습니다", "됐습니다")


def enters_reference(text, reference):
    """행동과 결과로 나누기 전의 입력에 1차 의견과 같은 문장이 있는지 봅니다(#262).

    글머리표와 '제목: '을 떼고 끝맺음을 맞춰 견줍니다. 문장이 아닌 머리줄과, 두 평가자가 같게 적을 수밖에 없는
    목표·실적 수치는 보지 않습니다."""
    ref = "\n".join(map(_closed, _SENTENCE_OR_LINE.split(reference)))
    for sentence in _SENTENCE_OR_LINE.split(text):
        body = LIST_MARK.sub("", sentence)
        for candidate in (body, _ITEM_TITLE.sub("", body)):
            closed = _closed(candidate)
            if (
                closed.endswith("니다.")
                and not _GOAL_AND_ACTUAL.search(closed)
                and copies_reference(closed, ref)
            ):
                return True
    return False


def validate(
    text,
    facts,
    *,
    previous="",
    correction="",
    shortfall=None,
    downward=False,
    reference="",
    off_goal=False,
):
    check_voice(text, downward, reference)
    # 하향 평가는 원문의 평가자 1인칭을 '평가자는'으로 읽은 사본도 수치 근거로 씁니다(#139).
    grounds = f"{facts}\n{evaluator_voice(facts)}" if downward and facts else facts
    require_grounded_numbers(text, grounds, previous=previous, correction=correction)
    if re.search(r"감소|줄었|줄어들|줄어든|줄였", text) and not OBSERVED_REDUCTION.search(facts):
        raise ValueError(UNGROUNDED_MESSAGE)
    check_claims(
        text, facts, ("정정 완료", "비용 절감", "단축", "총괄", "재발 방지 완료")
    )
    check_goal(text, facts, off_goal, shortfall)


def check_voice(text, downward, reference):
    if guard(text):
        raise ValueError("민감정보나 허용되지 않는 요청을 제거하세요.")
    if downward:
        if _SELF_VOICE.search(text):
            raise ValueError(SELF_VOICE_MESSAGE)
        if trait_claim(text):
            raise ValueError(TRAIT_MESSAGE)
        if reference and copies_reference(text, reference):
            raise ValueError(REFERENCE_MESSAGE)


def check_claims(text, facts, claims):
    for claim in claims:
        if claim in text and claim not in facts:
            raise ValueError(UNGROUNDED_MESSAGE)
    if "팀이 만든" in facts and re.search("확인표를? (만들|제작)", text):
        raise ValueError("제작 주체를 확인하세요.")


def check_goal(text, facts, off_goal, shortfall, claims=None):
    if off_goal and goal_claim(text, facts):
        raise ValueError(OFF_GOAL_MESSAGE)
    if shortfall:
        require_shortfall_sentence(text, facts, shortfall, claims)
