import re
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[2]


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


def test_web_home_uses_method_cards_and_collapsed_demo_scope():
    main_tsx = (ROOT / "web/src/main.tsx").read_text(encoding="utf-8")
    style_css = (ROOT / "web/src/style.css").read_text(encoding="utf-8")

    assert 'export type StartMethod = "paste" | "chat";' in main_tsx
    assert "function selectStartMethod(method: StartMethod)" in main_tsx
    assert "function backToStartMethod()" in main_tsx

    for label in ("기존 실적 자료로 시작하기", "추천", "AI와 대화하며 시작하기"):
        assert label in main_tsx

    assert '{mode === "chat" && key !== overall && (' in main_tsx
    assert "home || (mode === \"chat\"" not in main_tsx
    assert "{!startScreen && (\n        <aside" in main_tsx

    details_match = re.search(
        r'<details className="note scopeNotice">(.*?)</details>',
        main_tsx,
        re.DOTALL,
    )
    assert details_match is not None
    details_block = details_match.group(0)
    assert "<details className=\"note scopeNotice\" open" not in details_block
    for label in (
        "시연 범위 안내",
        "사내 계정 인증",
        "현재 웹 세션",
        "외부 DB",
        "Lemonbase",
        "Works",
        "실제 평가 제출",
    ):
        assert label in details_block

    assert "#layout.home" in style_css
    assert "240px minmax(0, 1fr)" in style_css


def test_web_home_consolidates_mock_badge_and_avoids_misleading_copy():
    main_tsx = (ROOT / "web/src/main.tsx").read_text(encoding="utf-8")

    assert "시연용 평가" not in main_tsx
    footer_match = re.search(r"<footer>(.*?)</footer>", main_tsx, re.DOTALL)
    assert footer_match is not None
    assert 'className="modeBadge"' in footer_match.group(1)

    start_section = re.search(
        r"function StartScreen\b.*?function App\b",
        main_tsx,
        re.DOTALL,
    )
    assert start_section is not None
    handoff_cleaned = re.sub(
        r'<div className="scopeBody">.*?</div>',
        "",
        start_section.group(0),
        flags=re.DOTALL,
    )
    for forbidden in (
        "회원가입",
        "로그인",
        "최종 제출",
        "평가 제출하기",
        "저장하기",
        "영구 저장",
    ):
        assert forbidden not in handoff_cleaned


DOWNWARD_SCOPE = "하향 평가 배정·열람 권한은 시연 범위가 아닙니다."


def test_web_scope_notice_adds_downward_boundary_and_keeps_existing_copy():
    main_tsx = (ROOT / "web/src/main.tsx").read_text(encoding="utf-8")
    details = re.search(
        r'<details className="note scopeNotice">(.*?)</details>', main_tsx, re.DOTALL
    )
    assert details is not None
    block = re.sub(r"\s+", " ", details.group(0))
    assert DOWNWARD_SCOPE in block
    for label in ("사내 계정 인증", "현재 웹 세션", "외부 DB", "Lemonbase", "Works", "실제 평가 제출"):
        assert label in block, label
    assert "작성 완료는 이 화면의 검토 상태이며 실제 평가 제출이 아닙니다." in main_tsx
    assert "하향 평가는 시연 범위에 포함되지 않습니다." not in main_tsx


def test_streamlit_home_discloses_downward_boundary():
    app = AppTest.from_file("../../app.py", default_timeout=10).run()
    assert not app.exception
    text = " ".join(element.proto.body for element in app.get("html"))
    assert DOWNWARD_SCOPE in text
