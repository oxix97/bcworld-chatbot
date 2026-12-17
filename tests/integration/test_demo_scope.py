from streamlit.testing.v1 import AppTest


def test_streamlit_home_discloses_demo_boundaries():
    app = AppTest.from_file("../../app.py", default_timeout=10).run()
    assert not app.exception
    text = " ".join(element.proto.body for element in app.get("html"))
    for label in ("시연 범위 안내", "사내 계정 인증", "현재 화면 세션", "외부 DB", "Lemonbase", "Works", "실제 평가 제출"):
        assert label in text


def test_streamlit_final_does_not_claim_submission():
    app = AppTest.from_file("../../app.py", default_timeout=10).run()
    next(b for b in app.button if b.label == "셀프 평가 시작하기").click().run()
    app.radio[0].set_value("최종 검토").run()
    assert not app.exception
    assert any("실제 평가 제출이 아닙니다" in caption.value for caption in app.caption)
