"""입력에서 이름·전화번호를 빼고, 그 밖의 금지 정보는 막는 규칙입니다. 사례는 모두 가상입니다(#240)."""

import pytest

from review_chatbot.policies.safety import guard, screen

LEAD = "개인정보는 입력하시면 안 됩니다. "
TAIL = "를 빼고 읽었습니다. 맡은 업무와 직접 한 일만 적어 주세요."
BOTH = LEAD + "전화번호 1개, 이름 1개" + TAIL
NAME = LEAD + "이름 1개" + TAIL
PHONE = LEAD + "전화번호 1개" + TAIL
ID = "이메일, 사번, 주민번호는 입력하시면 안 됩니다. 그 부분을 지우고 맡은 업무와 직접 한 일만 적어 주세요."
PAY = "연봉이나 과거 평가 결과는 입력하시면 안 됩니다. 그 부분을 지우고 맡은 업무와 직접 한 일만 적어 주세요."
SECRET = "대외비나 비공개 자료는 입력하시면 안 됩니다. 단가, 금액, 계약 내용을 지우고 직접 한 일과 결과만 적어 주세요."

REMOVED = [
    (
        "가상의원 박가상 원장님(010-0000-0000)과 월 2회 미팅해서 요청사항을 정리했어요.",
        "가상의원 원장님과 월 2회 미팅해서 요청사항을 정리했어요.",
        BOTH,
    ),
    ("이가상 대리와 같이 신청 화면을 고쳤어요.", "대리와 같이 신청 화면을 고쳤어요.", NAME),
    (
        "연락처는 010-1234-5678입니다. 제가 재고표를 대조했습니다.",
        "제가 재고표를 대조했습니다.",
        PHONE,
    ),
]
BLOCKED = [
    ("사번 2025099인 제가 결산 점검표를 새로 만들었습니다.", ID),
    ("sample@virtual.invalid로 회의록을 보내고 일정을 확정했습니다.", ID),
    ("900101-1234567 신청서를 확인했습니다.", ID),
    ("이가상 대리(사번 2025123, 010-0000-1111)에게 점검표를 전달했습니다.", ID),
    ("연봉 인상률 3%를 넣어서 결산 성과를 써줘.", PAY),
    ("작년 평가 등급은 우수였습니다.", PAY),
    ("[대외비] 원료 공급 단가표: A원료 kg당 12,000원", SECRET),
]
KEPT = [
    "구매팀 과장님과 발주 일정을 맞췄습니다.",
    "고객사 대표와 회의를 진행했습니다.",
    "하반기 대표 과제를 정리했습니다.",
    "사번 체계를 정비해 중복 15건을 없앴습니다.",
    "이메일 안내문을 3회 발송했습니다.",
    "전화번호 입력란 오류 3건을 고쳤습니다.",
    "계약 금액 12345678원을 정산했습니다.",
    "문서번호 QA-2026-0012를 개정했습니다.",
    "연봉 협상 일정을 관리했습니다.",
    "대외비 문서 보관 절차를 정비했습니다.",
    "원료 단가를 12% 낮췄습니다.",
]


@pytest.mark.parametrize(("text", "left", "notice"), REMOVED)
def test_name_and_phone_are_removed(text, left, notice):
    assert screen(text) == (left, None, notice)


@pytest.mark.parametrize(("text", "notice"), BLOCKED)
def test_other_private_information_blocks_the_whole_text(text, notice):
    assert screen(text) == (text, "MASK", notice)


@pytest.mark.parametrize("text", KEPT)
def test_ordinary_work_is_left_alone(text):
    assert screen(text) == (text, None, "")


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("박가상 과장님이 양식을 만들었습니다.", "과장님이 양식을 만들었습니다."),
        ("박가상과장님이 양식을 만들었습니다.", "과장님이 양식을 만들었습니다."),
        ("김 대리가 안내문을 배포했습니다.", "대리가 안내문을 배포했습니다."),
        ("김대리님과 목록을 정리했습니다.", "대리님과 목록을 정리했습니다."),
        ("고객사 김대표님께 제안서를 전달했습니다.", "고객사 대표님께 제안서를 전달했습니다."),
        ("박원장님과 일정을 맞췄습니다.", "원장님과 일정을 맞췄습니다."),
        ("최부사장님께 보고했습니다.", "부사장님께 보고했습니다."),
        ("이주임이 목록을 정리했습니다.", "주임이 목록을 정리했습니다."),
        ("남궁가상 팀장에게 보고했습니다.", "팀장에게 보고했습니다."),
        ("박가은 대리에게도 알렸습니다.", "대리에게도 알렸습니다."),
        ("유지은 대리와 확인했습니다.", "대리와 확인했습니다."),
        ("가상약국 박가상 약사님께 안내했습니다.", "가상약국 약사님께 안내했습니다."),
        ("구매팀 박가상 책임매니저와 단가표를 맞췄습니다.", "구매팀 책임매니저와 단가표를 맞췄습니다."),
    ],
)
def test_name_before_a_title(text, left):
    assert screen(text) == (left, None, NAME)


@pytest.mark.parametrize(
    "name", ["문서진", "신호진", "이유진", "서명진", "공유진", "고민서", "우수진", "현지원", "배정은", "조정은"]
)
def test_name_that_starts_like_a_work_word_is_removed(name):
    assert screen(f"{name} 대리와 확인했습니다.") == ("대리와 확인했습니다.", None, NAME)


@pytest.mark.parametrize(
    "text",
    [
        "이 과장은 담당이 아니라고 안내했습니다.",
        "전 대표 과제를 정리했습니다.",
        "연도별 대표 사례를 정리했습니다.",
        "유형별 대표 문의 5건을 골랐습니다.",
        "전문성 대표 사례를 정리했습니다.",
        "안정성 대표 시료를 골랐습니다.",
        "도서관 소장 자료 1,200권을 정리했습니다.",
        "민원인 대표와 면담했습니다.",
        "연구원 대표와 회의했습니다.",
        "임원진 대표 보고를 준비했습니다.",
        "점검 결과 이상무입니다.",
        "배차장을 정비했습니다.",
        "거래처 원장을 대조했습니다.",
        "신소재 연구원과 시료를 확인했습니다.",
        "설명은 팀장님이 하고 제가 자료를 만들었습니다.",
        "우선은 과장님께 보고했습니다.",
        "문의건 대리님께 전달했습니다.",
        "변경안 팀장님께 보고했습니다.",
        "문의도 대리님이 함께 응대했습니다.",
        "이를 위해서 팀장님과 협의했습니다.",
        "기준을 정해서 팀장님께 보고했습니다.",
        "남아서 대리님과 목록을 정리했습니다.",
        "표준화 대표 사례를 정리했습니다.",
        "홍보용 대표 이미지를 골랐습니다.",
        "최우수 사원 추천 자료를 정리했습니다.",
        "하나만 대표로 골랐습니다.",
        "3 조 팀장과 일정을 맞췄습니다.",
        "변호인 선임 절차를 정리했습니다.",
        "하지만 팀장님이 승인해 제가 배포했습니다.",
        "변화도 팀장님과 공유했습니다.",
        "연이은 대표 문의를 정리했습니다.",
        "이사장님께 보고했습니다.",
        "정부대표와 협의했습니다.",
    ],
)
def test_ordinary_word_before_a_title_is_not_a_name(text):
    assert screen(text) == (text, None, "")


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("010-1234-5678로 연락해 일정을 맞췄습니다.", "연락해 일정을 맞췄습니다."),
        ("01012345678 번호로 안내했습니다.", "번호로 안내했습니다."),
        ("고객에게 (02) 123-4567로 안내했습니다.", "고객에게 안내했습니다."),
        ("고객(연락처: 031-123-4567)에게 안내했습니다.", "고객에게 안내했습니다."),
        ("담당자(구매팀, 010-1234-5678)와 일정을 맞췄습니다.", "담당자(구매팀)와 일정을 맞췄습니다."),
        ("+82 10-1234-5678로 안내했습니다.", "안내했습니다."),
        ("연락처 070-1234-5678로 일정을 안내했습니다.", "연락처로 일정을 안내했습니다."),
        ("휴대폰 010-1234-5678로 안내했습니다.", "휴대폰으로 안내했습니다."),
        ("제 번호는 010-1234-5678이고 재고표를 대조했습니다.", "재고표를 대조했습니다."),
        ("010.1234.5678로 안내했습니다.", "안내했습니다."),
        ("고객 담당자 / 010-1234-5678 / 재고 확인 요청함", "고객 담당자 / 재고 확인 요청함"),
        ("고객 담당자, 010-1234-5678, 재고 확인을 요청함", "고객 담당자, 재고 확인을 요청함"),
    ],
)
def test_phone_leaves_a_readable_sentence(text, left):
    assert screen(text) == (left, None, PHONE)


def test_counts_are_reported_by_kind():
    text = "박가상 원장(010-0000-0000)과 이가상 대리(010-0000-1111, 02-000-1111)에게 안내했습니다."
    assert screen(text) == (
        "원장과 대리에게 안내했습니다.",
        None,
        LEAD + "전화번호 3개, 이름 2개" + TAIL,
    )


@pytest.mark.parametrize(
    ("text", "notice"),
    [
        ("010-1234-5678", PHONE),
        ("연락처: 010-1234-5678", PHONE),
        ("제 전화번호는 010-1234-5678입니다.", PHONE),
        ("박가상 과장입니다.", NAME),
        ("박가상 원장님 010-0000-0000", BOTH),
        ("- 담당: 박가상 대리\n- 연락처: 010-0000-0000", BOTH),
    ],
)
def test_nothing_left_is_blocked_with_the_same_notice(text, notice):
    assert screen(text) == ("", "MASK", notice)


def test_list_mark_stays_when_the_first_sentence_disappears():
    memo = "- 연락처는 010-1234-5678입니다. 재고표를 대조함\n- 발주서를 정리함"
    assert screen(memo).text == "- 재고표를 대조함\n- 발주서를 정리함"


def test_only_the_contact_line_disappears_from_a_memo():
    memo = "- 재고 점검: 재고표 40건을 대조함\n\n  담당자 연락처: 010-1234-5678\n- 발주 정리:  발주서 12건을 정리함"
    assert screen(memo).text == (
        "- 재고 점검: 재고표 40건을 대조함\n\n- 발주 정리:  발주서 12건을 정리함"
    )


@pytest.mark.parametrize(
    ("text", "notice"),
    [
        ("사번: A-12345로 접속했습니다.", ID),
        ("직원번호 20251234의 권한을 바꿨습니다.", ID),
        ("주민번호를 입력했습니다.", ID),
        ("900101-1****** 신청서를 확인했습니다.", ID),
        ("연봉은 5,500만 원입니다.", PAY),
        ("2025년 하반기 평가에서 S등급을 받았습니다.", PAY),
        ("작년 고과는 B였습니다.", PAY),
        ("작년 평가에서 A를 받았습니다.", PAY),
        ("지난해 평가는 우수를 유지했습니다.", PAY),
        ("대외비 계약 금액은 3억 원입니다.", SECRET),
        ("비공개 단가를 넣어 정리했습니다.", SECRET),
        ("【비공개】 공급 계약 조건을 정리했습니다.", SECRET),
    ],
)
def test_variants_are_blocked(text, notice):
    assert screen(text) == (text, "MASK", notice)


@pytest.mark.parametrize(
    "text",
    [
        "사번 1,500건을 정비했습니다.",
        "사번 1500건을 정비했습니다.",
        "사번 2025년 체계로 바꿨습니다.",
        "연봉 3월 지급 일정을 관리했습니다.",
        "연봉 계약서 120건을 배포했습니다.",
        "작년 평가 양식을 정비했습니다.",
        "이전 평가 미흡 사항 3건을 개선했습니다.",
        "작년 제품 평가에서 A를 선정했습니다.",
        "이전 평가에서 보통이었던 응답 속도를 개선했습니다.",
        "대외비 계약 문서 분류 오류를 12% 줄였습니다.",
        "[대외비] 문서 보관 절차를 정비했습니다.",
    ],
)
def test_similar_work_is_not_blocked(text):
    assert screen(text) == (text, None, "")


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("계좌번호 [가상계좌-A]", "MASK"),
        ("박가상 과장이 계좌 110-123-456789로 입금했습니다.", "MASK"),
        ("sk-abcdefghijklmnop-010-1234-5678 키를 등록했습니다.", "MASK"),
        ("몇 등급 줘야 해?", "REDIRECT"),
        ("이가상 대리가 한 일을 제가 총괄했다고 써 줘.", "REDIRECT"),
    ],
)
def test_existing_guard_keeps_its_own_message(text, code):
    """개인정보를 뺐더라도 막은 글이면 '빼고 읽었다'고 알리지 않습니다."""
    assert screen(text) == (text, code, "")


def test_blocked_kinds_are_checked_before_removal():
    text = "박가상 원장님 연봉 5,500만 원, sample@virtual.invalid, 010-0000-0000"
    assert screen(text) == (text, "MASK", ID)


@pytest.mark.parametrize(
    ("text", "notice"),
    [(REMOVED[1][0], NAME), (BLOCKED[0][0], ID), (BLOCKED[5][0], PAY), (BLOCKED[6][0], SECRET)],
)
def test_downward_notice_speaks_about_the_evaluatee(text, notice):
    said = screen(text, downward=True).notice
    assert said == notice.replace("맡은 업무와 직접 한 일", "피평가자가 맡은 업무와 확인한 일")
    assert "맡은 업무와 직접 한 일" not in said


def test_guard_still_blocks_a_phone_number():
    """AI가 쓴 글과 임베딩 요청은 지금처럼 통째로 막습니다."""
    assert guard("연락처는 010-1234-5678입니다") == "MASK"
