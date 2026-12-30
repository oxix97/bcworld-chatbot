"""목표를 먼저 적는 화면(#307)의 문구를 소스로 확인합니다."""

import re
from pathlib import Path

from review_chatbot.services.review import KEPT_REPLY

WEB = Path(__file__).resolve().parents[2] / "web" / "src"
SCREENS = [
    path
    for path in [*sorted((WEB / "goal").glob("*.tsx")), WEB / "goal" / "model.ts"]
    if ".test." not in path.name
]


def sources() -> str:
    return "\n".join(
        re.sub(r"\s+", " ", path.read_text(encoding="utf-8")) for path in SCREENS
    )


def test_goal_screens_do_not_promise_saving_or_submission():
    source = sources()
    for word in ("저장", "가입", "추천 등급"):
        assert word not in source
    notice = "실제 평가로 제출되지 않습니다"
    assert notice in source
    assert "제출" not in source.replace(notice, "")


def test_goal_screens_keep_grade_notes():
    source = sources()
    assert "등급은 본인이 선택합니다. AI는 추천하지 않습니다." in source
    assert "등급은 평가자가 선택합니다. AI는 추천하지 않습니다." in source


def test_goal_screens_tell_provider_only_when_live():
    source = sources()
    guarded = re.findall(r'data\.provider !== "mock" && [^;{}]*\{[^{}]*\}[^{}]*전송됩니다', source)
    assert guarded and len(guarded) == source.count("전송됩니다")
    # 제공자 이름은 서버가 알려 준 값만 씁니다.
    assert not re.search("openai|gemini", source, re.IGNORECASE)


def test_goal_screens_open_by_default_except_preview():
    main = " ".join((WEB / "main.tsx").read_text(encoding="utf-8").split())
    assert re.search(
        r'import\.meta\.env\.MODE !== "preview" && showsGoalScreens\(window\.location\.search\)'
        r" \? \( <GoalApp [^>]*/> \) : \( <App /> \)",
        main,
    )


def test_goal_app_asks_before_leaving_with_unsent_text():
    app = " ".join((WEB / "goal" / "GoalApp.tsx").read_text(encoding="utf-8").split())
    assert "if (now.current.leaving) event.preventDefault();" in app
    assert 'window.addEventListener("beforeunload", ask);' in app
    assert 'window.removeEventListener("beforeunload", ask);' in app


def test_goal_app_moves_to_current_screens_on_old_server():
    # 화면이 서버보다 먼저 올라가면 새 명령이 없는 서버를 만납니다.
    app = " ".join((WEB / "goal" / "GoalApp.tsx").read_text(encoding="utf-8").split())
    assert 'if (isOldServer(opened)) return window.location.replace("?ui=old");' in app


def test_goal_styles_do_not_touch_current_screens():
    css = (WEB / "goal" / "goal.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    classes = re.findall(r"\.([A-Za-z][\w-]*)", css)
    assert classes and all(name.startswith("goal-") for name in classes)
    selectors = [s.strip() for s in re.findall(r"([^{};]+)\{", css)]
    for selector in selectors:
        if not selector.startswith("@"):
            assert all(part.strip().startswith(".goal-") for part in selector.split(","))


def named_colors() -> tuple[dict[str, str], str]:
    """이름을 붙인 색과, 이름을 정한 곳을 뺀 goal.css입니다."""
    shared = (WEB / "style.css").read_text(encoding="utf-8").split("\nbody {", 1)[1].split("}", 1)[0]
    before, rest = (WEB / "goal" / "goal.css").read_text(encoding="utf-8").split(".goal-app {", 1)
    own, after = rest.split("}", 1)
    return dict(re.findall(r"--([\w-]+): (#[0-9a-f]{6});", shared + own)), before + after


def test_goal_styles_use_named_colors():
    # 같은 색을 여러 곳에 적으면 하나를 바꿀 때 다른 곳이 어긋납니다.
    _, css = named_colors()
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", re.sub(r"\(#\d+\)", "", css))


def test_design_doc_lists_the_same_colors():
    doc = (WEB.parents[1] / "DESIGN.md").read_text(encoding="utf-8")
    listed = dict(re.findall(r'^  ([\w-]+): "(#[0-9a-f]{6})"$', doc.split("---", 2)[1], re.MULTILINE))
    colors, _ = named_colors()
    assert listed == colors


def test_goal_screens_know_the_kept_answer_reply():
    # 화면은 이 말로 시작하는 답을 보고 반영하지 못한 답을 알립니다.
    model = (WEB / "goal" / "model.ts").read_text(encoding="utf-8")
    assert f'"{KEPT_REPLY}"' in model


def test_goal_messages_stay_on_screen():
    # 긴 화면의 맨 아래 버튼을 눌러도 안내와 처리 중 표시가 보여야 합니다.
    css = (WEB / "goal" / "goal.css").read_text(encoding="utf-8")
    rule = css.split(".goal-messages {", 1)[1].split("}", 1)[0]
    assert "position: sticky" in rule


def test_goal_bars_let_go_on_short_screens():
    # 400%로 확대하면 높이가 256px 남짓이라, 막대를 모두 붙이면 글이 보이지 않습니다.
    css = (WEB / "goal" / "goal.css").read_text(encoding="utf-8")
    # 좁은 화면에서 버튼 막대를 붙이는 규칙보다 뒤에 있어야 이깁니다.
    narrow, short = css.split("@media (max-height: 480px) {", 1)
    assert "@media (max-width: 640px) {" in narrow
    assert ".goal-steps,\n  .goal-actions {\n    position: static;" in short
    # 안내는 화면 아래에서 누른 버튼의 까닭이라 계속 붙어 있습니다.
    assert "top: 0;" in short.split(".goal-messages {", 1)[1].split("}", 1)[0]


def test_goal_notice_can_be_closed_except_expiry():
    app = " ".join((WEB / "goal" / "GoalApp.tsx").read_text(encoding="utf-8").split())
    button = app.split("{told && !expired && ( <button", 1)[1].split("</button>", 1)[0]
    # 만료 경고는 닫는 대신 시간을 늘립니다. 안내가 하나 더 붙으면 확대했을 때 글을 가립니다.
    assert 'aria-label={warning ? undefined : "안내 닫기"}' in button
    assert "onClick={warning ? keep : clear}" in button
    # 경고가 떠 있을 때 누른 버튼이 실패해도 까닭이 가려지지 않습니다.
    assert 'const told = [warning, notice, changes].filter(Boolean).join("\\n");' in app


def test_goal_app_keeps_expiry_notice_and_rescued_text():
    app = " ".join((WEB / "goal" / "GoalApp.tsx").read_text(encoding="utf-8").split())
    # 만료되면 단계를 옮겨도 막힌 까닭이 보여야 합니다.
    assert "if (!keepNotice && !expired) clear();" in app
    # 갈 곳이 없어진 글은 사용자가 '지우기'를 누를 때만 지웁니다.
    assert app.count('rescue("")') == 1
    assert 'onClick={() => rescue("")}' in app


def test_goal_app_shows_refusal_on_top_when_the_form_is_gone():
    app = " ".join((WEB / "goal" / "GoalApp.tsx").read_text(encoding="utf-8").split())
    # 고치는 칸이 닫혔으면 거절된 까닭을 화면 위에 보여 줍니다.
    assert "if (!refuse?.(reason)) tell(refusedText(latest.current!, key, job.body, reason));" in app
    # 덧붙인 안내는 까닭 아래 줄에 나옵니다.
    css = (WEB / "goal" / "goal.css").read_text(encoding="utf-8")
    assert "white-space: pre-line" in css.split(".goal-messages {", 1)[1].split("}", 1)[0]


def test_goal_app_drops_unsent_card_text_after_sorting():
    app = " ".join((WEB / "goal" / "GoalApp.tsx").read_text(encoding="utf-8").split())
    # 고치던 목표는 지운다고 안내하지 않았고, 정리한 뒤에도 카드에 보입니다.
    assert "ids.forEach((id) => changeDraft(id, ({ goal }) => ({ goal })))" in app


def test_number_refusal_hint_matches_the_server_message():
    # 서버의 문구가 바뀌면 화면이 덧붙이는 안내가 조용히 사라집니다.
    reason = "수치의 항목과 기간을 입력한 근거 그대로"
    server = WEB.parents[1] / "src" / "review_chatbot" / "policies" / "grounding.py"
    assert reason in server.read_text(encoding="utf-8")
    model = (WEB / "goal" / "model.ts").read_text(encoding="utf-8")
    assert f'reason.indexOf("{reason}")' in model
    # 실제 AI를 쓸 때는 다른 문구로 거절합니다.
    reason = "입력하지 않은 수치입니다: "
    assert f'ValueError(f"{reason}' in server.with_name("ai_grounding.py").read_text(encoding="utf-8")
    assert f'reason.includes("{reason}")' in model


def test_goal_app_keeps_live_regions_in_place():
    # 상자와 글이 함께 생기면 읽지 않는 화면 읽기 프로그램이 있어, 상자는 늘 두고 글만 바꿉니다.
    app = " ".join((WEB / "goal" / "GoalApp.tsx").read_text(encoding="utf-8").split())
    assert '<div className="goal-messages"> <div role="alert"> {told && ' in app
    assert '<div role="status"> {busy && ' in app
    # 응답이 이어져도 안내가 쌓이지 않게, 마지막으로 지운 때와 견주어 새로 씁니다.
    assert "change(changeNotice(base.current!, next, " in app


def test_refused_goal_cells_match_the_server_message():
    # 서버의 문구가 바뀌면 화면이 고칠 칸을 조용히 놓칩니다.
    server = WEB.parents[1] / "src" / "review_chatbot" / "services" / "goal_cards.py"
    source = server.read_text(encoding="utf-8")
    assert 'raise ValueError(f"{name}에는 숫자만 적어 주세요. {advice}")' in source
    model = (WEB / "goal" / "model.ts").read_text(encoding="utf-8")
    for cell, name in (("target", "목표값"), ("baseline", "기준값")):
        assert f'("{cell}", "{name}", ' in source
        assert f'["{name}에는", "{cell}"]' in model
    assert 'raise ValueError(f"실적에는 숫자만 적어 주세요.{unit}")' in source
    assert '["실적에는", "actual"]' in model
