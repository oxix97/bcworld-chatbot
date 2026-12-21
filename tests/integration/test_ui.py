import pytest
from streamlit.testing.v1 import AppTest

from review_chatbot.domain.models import C, O, P
from review_chatbot.ui.chat import EXAMPLES


@pytest.mark.parametrize("iteration", range(3))
def test_demo(iteration):
    a = AppTest.from_file("../../app.py", default_timeout=10).run()

    def click(label):
        next(b for b in a.button if b.label == label).click().run()
        assert not a.exception and all(
            "부분 초안" in w.value or "연결 항목" in w.value or "임시 요약" in w.value
            for w in a.warning
        ), [w.value for w in a.warning]

    def page(k):
        a.radio[0].set_value(k).run()
        assert not a.exception and a.radio[0].value == k

    click("셀프 평가 시작하기")
    for i in range(2):
        page(P[i])
        for t in EXAMPLES[i][: 4 if not i else 1]:
            click(t)
        click("문안 확정")
        page(C[i])
        click(P[i] + " 활용")
        if i == 0:
            assert not a.text_area
            a.chat_input[0].set_value("저는 반복된 누락 원인을 분석했습니다.").run()
            page(P[i])
            click("문안 확정")
            page(C[i])
        a.text_area[0].set_value("취소 테스트")
        click("취소")
        click("문안 확정")
        assert a.session_state["review"].count == i + 1
    def complete_partial_overall():
        # 성과 2개·역량 2개만 확정했으므로 종합은 임시 요약이고 '문안 확정' 대신 '현재 내용으로 완료'만 나옵니다.
        assert any("임시 요약" in w.value for w in a.warning)
        assert not any(b.label == "문안 확정" for b in a.button)
        click("현재 내용으로 완료")

    page(O)
    click("종합 생성")
    complete_partial_overall()
    page(P[1])
    click(EXAMPLES[1][1])
    click("문안 확정")
    page(C[1])
    click("문안 확정")
    page(O)
    click("종합 생성")
    complete_partial_overall()
    page("최종 검토")
    assert (
        len(a.code) == 5 and "1건" in a.code[-1].value and "2건" not in a.code[-1].value
    )
    click("새 리뷰 · 초기화")
    assert not a.session_state["review"].experiences
