"""#60 중간발표 사용 가이드와 시연 화면 문구 대조 검증.

웹에는 별도 테스트 러너가 없어 가이드의 화면 문구를 web/src/main.tsx 소스 문자열과,
가이드의 시연 수치·순서를 실제 API 응답과 대조한다.
"""

import json
import re
from pathlib import Path
from runpy import run_path

from fastapi.testclient import TestClient

from review_chatbot.ai.prompts import DOWNWARD_QUESTIONS
from review_chatbot.api import app

URL = "/api/review"
ROOT = Path(__file__).resolve().parents[2]
GUIDE_PATH = ROOT / "docs" / "user-guide.md"
GUIDE = GUIDE_PATH.read_text(encoding="utf-8")
MAIN_TSX = (ROOT / "web" / "src" / "main.tsx").read_text(encoding="utf-8")
REVISE_TSX = (ROOT / "web" / "src" / "goal" / "ReviseBox.tsx").read_text(encoding="utf-8")
SOURCES = f"{MAIN_TSX}\n{REVISE_TSX}"
GRADE_NOTE = "등급은 본인이 선택합니다. AI는 추천하지 않습니다."
TABLE_HEADING = "## 화면 문구 대조표"
FLOW_HEADINGS = (
    "## 1. 작성 방식 선택",
    "## 2. 실적 붙여넣기",
    "## 3. 업무별 분류 확인",
    "## 4. 부족한 내용 답하기",
    "## 5. 목표 미달성 가이드",
    "## 6. 초안 확정",
    "## 7. 종합평가",
    "## 8. 최종 검토",
)
STEPS = {str(n) for n in range(1, 9)} | {"부록", "하향"}
# #70 하향 평가 시연과 역량 7개 행동 기준
DOWNWARD_HEADING = "## 하향 평가 시연"
FIRST_STAGE_HEADING = "### 하향 1차: 붙여넣기로 시연"
SECOND_STAGE_HEADING = "### 하향 2차: 1차 의견과 대화로 시연"
APPENDIX_HEADING = "## 부록. 대화형으로 시작할 때"
COMPETENCY_HEADING = "### 역량 7개와 가상 행동 기준"
DOWNWARD_GRADE_NOTE = "등급은 평가자가 선택합니다. AI는 추천하지 않습니다."
# 셀프 문체 판정은 tests/integration/test_downward_flows.py와 같은 기준이다.
SELF_VOICE = re.compile(r"(?<![가-힣])(?:제가|저는|저도|저의)(?![가-힣])")
TOP_LEVEL = re.compile(r"^(?:export )?(?:async )?(?:function|const|type) ", re.MULTILINE)
LOCATION = re.compile(r"`(\w+)` L(\d+) · `(.+)`")
PLACEHOLDER = re.compile(r"\$?\{[^}]*\}")
FENCE = re.compile(r"^\s*```(\w*)\n(.*?)^\s*```", re.MULTILINE | re.DOTALL)
# 시연 범위를 밝히는 부정문 안의 '제출'만 허용한다.
ALLOWED_SUBMIT = (
    "실제 평가 제출이 아닙니다",
    "실제 평가 제출을 지원하지 않습니다",
)
FORBIDDEN = ("저장", "가입", "로그인", "제출")


def source_block(identifier: str) -> str:
    """main.tsx와 ReviseBox.tsx의 최상위 function/const/type 선언 하나의 소스 구간을 반환한다."""
    head = re.search(
        rf"^(?:export )?(?:async )?(?:function|const|type) {re.escape(identifier)}\b",
        SOURCES,
        re.MULTILINE,
    )
    assert head is not None, f"화면 코드에 {identifier} 선언이 없습니다."
    tail = TOP_LEVEL.search(SOURCES, head.end())
    return SOURCES[head.start() : tail.start() if tail else len(SOURCES)]


def flatten(text: str) -> str:
    """JSX 줄바꿈과 {" "} 공백을 한 칸으로 합친다."""
    return re.sub(r"\s+", " ", text.replace('{" "}', " "))


def snippet_pattern(snippet: str) -> re.Pattern:
    """원문 조각의 {expr}/${expr} 자리를 임의 문자열로 바꾼 정규식."""
    parts = PLACEHOLDER.split(snippet)
    return re.compile(".+?".join(re.escape(part) for part in parts))


def table_rows() -> list[tuple[str, str, str, str, str]]:
    """대조표 행을 (단계, 가이드 표현, 식별자, 원문 조각, 일치 여부)로 반환한다."""
    table = GUIDE[GUIDE.index(TABLE_HEADING) :]
    rows = []
    for line in table.splitlines():
        if not line.startswith("| ") or line.startswith("| 단계 ") or "---" in line:
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        assert len(cells) == 4, line
        step, guide, location, verdict = cells
        assert guide.startswith("`") and guide.endswith("`"), line
        found = LOCATION.fullmatch(location)
        assert found is not None, line
        rows.append((step, guide[1:-1], found.group(1), found.group(3), verdict))
    return rows


def guide_body() -> str:
    """대조표 앞의 본문에서 코드 블록을 뺀 텍스트."""
    body = GUIDE[: GUIDE.index(TABLE_HEADING)]
    return FENCE.sub("", body)


def example_lines() -> list[str]:
    lines = []
    for lang, content in FENCE.findall(GUIDE):
        if lang == "text":
            lines += [line.strip() for line in content.splitlines() if line.strip()]
    return lines


def paste_demo_lines() -> list[str]:
    found = re.search(
        r"export const PASTE_DEMO_EXAMPLE = \[(.*?)\]\.join", MAIN_TSX, re.DOTALL
    )
    assert found is not None
    return re.findall(r'"([^"]*)"', found.group(1))


def paste_downward_lines() -> list[str]:
    found = re.search(
        r"export const PASTE_DOWNWARD_DEMO_EXAMPLE = \[(.*?)\]\.join", MAIN_TSX, re.DOTALL
    )
    assert found is not None
    return re.findall(r'"([^"]*)"', found.group(1))


def chips(identifier: str) -> dict[str, str]:
    return dict(
        re.findall(r'label: "([^"]+)",\s*text: "([^"]+)"', source_block(identifier))
    )


def section(start: str, end: str) -> str:
    return GUIDE[GUIDE.index(start) : GUIDE.index(end)]


def quoted(text: str) -> str:
    """서버 응답 문구는 코드 글꼴이 아니라 큰따옴표로 인용한다(대조표는 main.tsx 원문만 싣는다)."""
    return f'"{text}"'


def send(client, key, op, text="", source=""):
    res = client.post(
        URL, json={"key": key, "op": op, "text": text, "source": source}
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_gitignore_and_readme_track_user_guide():
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "!/docs/user-guide.md" in ignore
    assert "(docs/user-guide.md)" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_user_guide_follows_demo_flow_order():
    positions = [GUIDE.index(heading) for heading in FLOW_HEADINGS]
    assert positions == sorted(positions)
    # #70 하향 평가 시연은 셀프 평가 8단계 뒤, 부록 앞에 둔다.
    assert positions[-1] < GUIDE.index(DOWNWARD_HEADING) < GUIDE.index(APPENDIX_HEADING)
    assert GUIDE.index(FIRST_STAGE_HEADING) < GUIDE.index(SECOND_STAGE_HEADING)
    assert GUIDE.index("## 부록. 대화형으로 시작할 때") < GUIDE.index(TABLE_HEADING)


def test_user_guide_new_screen_buttons_exist():
    """#308 새 화면 절에서 굵게 쓴 버튼 이름은 새 화면 코드에 있다(목록 항목의 제목은 뺀다)."""
    part = section("## 새 화면으로 쓰기", "## 옛 화면 시연 순서")
    names = {name for name in re.findall(r"\*\*([^*]+)\*\*", part) if not name.endswith(":")}
    source = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "web/src/goal").glob("*.ts*"))
    assert len(names) >= 10
    assert {name for name in names if name not in source} == set()


def test_user_guide_table_matches_main_tsx():
    rows = table_rows()
    assert len(rows) >= 100
    for step, guide, identifier, snippet, verdict in rows:
        assert step in STEPS, (step, guide)
        assert verdict == "일치", (guide, verdict)
        assert snippet in flatten(source_block(identifier)), (guide, identifier, snippet)
        assert snippet_pattern(snippet).fullmatch(guide), (guide, snippet)


def test_user_guide_quotes_only_compared_screen_strings():
    compared = {guide for _, guide, *_ in table_rows()}
    quoted = set(re.findall(r"`([^`\n]+)`", guide_body()))
    assert quoted, "가이드 본문에 화면 문구가 없습니다."
    assert quoted - compared == set()
    assert compared - quoted == set()


def test_user_guide_examples_are_virtual_cases():
    demo = json.loads((ROOT / "data" / "demo_examples.json").read_text(encoding="utf-8"))
    # tests/integration에서는 evals 패키지 경로가 잡히지 않아 파일을 직접 실행해 읽는다.
    cases = run_path(str(ROOT / "evals" / "kpi_cases.py"))
    corpus_v2 = cases["corpus_v2"]
    # #70 하향 시연 예시는 v3 평가셋의 하향 사례(입력 문장과 가상 1차 의견)에서만 가져온다.
    downward = [c for c in cases["corpus_v3"]() if c.get("stage") in ("하향 1차", "하향 2차")]
    shortfall_turns = {
        turn
        for case in corpus_v2()
        if case["case_type"] == "shortfall"
        for turn in case["turns"]
    }
    allowed = set(paste_demo_lines()) | shortfall_turns
    allowed |= {text for texts in demo.values() for text in texts}
    allowed |= {turn for case in downward for turn in case["turns"]}
    allowed |= {case["reference"] for case in downward if case["reference"]}
    lines = example_lines()
    assert set(paste_demo_lines()) <= set(lines)
    assert lines and set(lines) <= allowed


def test_user_guide_notes_downward_paste_example():
    """#107 가이드는 셀프 흐름이지만 하향 단계의 예시가 피평가자 관찰 문체로 바뀐다는 점을 알린다."""
    assert "export const PASTE_DOWNWARD_DEMO_EXAMPLE = [" in MAIN_TSX
    section = GUIDE[GUIDE.index("## 2. 실적 붙여넣기") : GUIDE.index("## 3. 업무별 분류 확인")]
    assert "피평가자 관찰 문체" in section
    # 하향 예시 원문은 가이드 예시 블록에 싣지 않는다(예시 블록은 셀프 흐름만 대조한다).
    assert "가상 종이공방 하반기 관찰 메모" not in example_lines()


def test_user_guide_notes_downward_classify_label():
    """#112 가이드는 셀프 흐름이지만 하향 단계 분류 카드의 행동 행이 피평가자 기준으로 바뀐다는 점을 알린다."""
    section = GUIDE[GUIDE.index("## 3. 업무별 분류 확인") : GUIDE.index("## 4. 부족한 내용 답하기")]
    assert "피평가자 행동" in section
    # 대조표는 main.tsx 원문만 싣는다. 치환으로 만든 표시 문구는 코드 글꼴로 쓰지 않는다.
    assert "`피평가자 행동`" not in GUIDE


def test_user_guide_notes_downward_answer_chips():
    """#114 가이드는 셀프 흐름이지만 하향 단계 답변 칩이 피평가자 관찰 문체로 바뀐다는 점을 알린다."""
    assert "const downwardAnswerChips" in MAIN_TSX
    section = GUIDE[GUIDE.index("## 4. 부족한 내용 답하기") : GUIDE.index("## 5. 목표 미달성 가이드")]
    assert "피평가자 관찰 문체" in section
    # 하향 칩 원문은 가이드에 싣지 않는다(대조표와 예시는 셀프 흐름만 대조한다).
    assert "피평가자가 직접 원인을 파악해" not in GUIDE


def test_user_guide_notes_downward_paste_guide_copy():
    """#115 가이드는 셀프 흐름이지만 하향 단계의 붙여넣기 안내 문구가 피평가자·평가자 기준으로 바뀐다는 점을 알린다."""
    section = GUIDE[GUIDE.index("## 2. 실적 붙여넣기") : GUIDE.index("## 3. 업무별 분류 확인")]
    for phrase in ("피평가자가 직접 한 일과 결과", "피평가자가 직접 수행한 행동", "평가자가 등급을 선택"):
        assert phrase in section, phrase
    # 대조표는 카드 제목만 대조한다. 하향 안내 문장은 코드 글꼴로 쓰지 않는다.
    assert "`피평가자가 직접 한 일과 결과`" not in GUIDE


def test_user_guide_shows_five_stages_and_progress_count():
    """#43 가이드의 단계 이름 순서와 진행 문구의 항목 수가 화면·API와 맞는다."""
    section = GUIDE[GUIDE.index("## 4. 부족한 내용 답하기") : GUIDE.index("## 5. 목표 미달성 가이드")]
    labels = ("경험 입력", "성과 정리", "역량 정리", "종합평가", "최종 검토")
    positions = [section.index(f"`{label}`") for label in labels]
    assert positions == sorted(positions)
    for old in ("`성과 작성`", "`역량 작성`", "`종합 작성`", "`전체 작성 현황`", "네 단계"):
        assert old not in GUIDE, old
    client = TestClient(app)
    total = len(client.get(URL).json()["review"]["entries"])
    assert f"`작성할 평가 항목 {total}개`" in GUIDE
    assert f"`평가 항목 {total}개 중 1개 완료`" in GUIDE


def test_user_guide_states_scope_and_grade_principle():
    for phrase in (
        GRADE_NOTE,
        "실제 평가 제출이 아닙니다",
        "Mock",
        "가상 사례",
        "외부 모델로 전송하지 않습니다",
        "임시 보관",
    ):
        assert phrase in GUIDE, phrase
    assert GRADE_NOTE in source_block("GRADE_NOTE")
    rest = GUIDE
    for phrase in ALLOWED_SUBMIT:
        rest = rest.replace(phrase, "")
    for word in FORBIDDEN:
        assert word not in rest, word


def test_user_guide_demo_numbers_match_api():
    client = TestClient(app)
    client.get(URL)
    data = send(client, "성과 1", "import", "\n".join(paste_demo_lines()))
    imports = data["imports"]
    slots = {item["slot"]: item for item in imports}
    assigned = [slots[slot] for slot in ("성과 1", "성과 2")]
    remaining = sum(item["expected_questions"] for item in assigned)
    rate = data["achievement_rates"]["성과 2"]

    assert f"`AI가 메모를 업무 {len(imports)}건으로 나눴습니다`" in GUIDE
    assert f"`부족한 내용만 답하기 · {remaining}개`" in GUIDE
    assert f"`남은 질문 1/{remaining}`" in GUIDE
    for item in imports:
        assert f"| {item['title']} | {item['slot']} |" in GUIDE, item["title"]
    assert slots["성과 2"]["is_shortfall"] is True
    assert rate == {
        "goal": 40.0,
        "actual": 28.0,
        "unit": "명",
        "rate": 70.0,
        "shortfall": True,
    }
    assert "`목표 40명 · 실적 28명`" in GUIDE
    assert "`달성률` 70%" in GUIDE


def test_user_guide_demo_script_reaches_final_review():
    """가이드 5~7단계의 클릭 순서를 API로 재현하면 시연 다섯 항목이 확정되고 나머지 역량 다섯 개는 비어 있다."""
    chip = {
        label: text
        for label, text in re.findall(
            r'label: "([^"]+)",\s*text: "([^"]+)"', source_block("answerChips")
        )
    }
    client = TestClient(app)
    client.get(URL)
    send(client, "성과 1", "import", "\n".join(paste_demo_lines()))
    for label in ("사전 안내 지연", "사전 안내 앞당기기"):
        assert f"`{label}`" in GUIDE
        send(client, "성과 2", "chat", chip[label])
    draft = send(client, "성과 2", "grade", "B")
    assert [s["label"] for s in draft["draft_segments"]["성과 2"]] == [
        "목표·실적",
        "원인",
        "대응",
        "계획",
    ]
    body = draft["review"]["entries"]["성과 2"]["body"]
    assert f"> {body}" in GUIDE
    send(client, "성과 2", "confirm")
    plan = send(client, "성과 1", "confirm")["competency_recommendations"]
    # 가이드 6단계 3번(#50): 성과 두 개를 확정하면 역량 표가 나오고, 문제해결능력만 질문 필요다.
    assert plan["counts"] == {"ready": 0, "ask": 1, "none": 6}
    assert len(plan["items"]) == 7
    first = plan["items"][0]
    assert (first["competency"], first["status"], first["source"]) == ("문제해결능력", "ask", "성과 1")
    assert "문제해결능력만 성과 1 경험으로 `질문 필요`이고 나머지 여섯 역량은 `근거 없음`" in GUIDE
    # '추천대로 역량 초안 만들기'는 근거 없음이 아니고 아직 연결하지 않은 역량을 link_all로 보낸다.
    chosen = [i["competency"] for i in plan["items"] if i["status"] != "none"]
    linked = send(client, "역량 전체", "link_all", "\n".join(chosen))
    assert linked["review"]["entries"]["문제해결능력"]["turns"][-1]["action"] == "ASK"
    send(client, "문제해결능력", "chat", chip["반복 원인 분석"])
    send(client, "문제해결능력", "confirm")
    send(client, "전문성", "link", "", "성과 2")
    send(client, "전문성", "chat", chip["업무 기준 대조"])
    state = send(client, "전문성", "confirm")
    entries = state["review"]["entries"]
    # 역량 답변으로 근거가 바뀐 성과는 '다시 확인'으로 돌아간다(가이드 6단계 6번).
    assert entries["성과 1"]["status"] == "NEEDS_REVIEW"
    assert entries["성과 2"]["status"] == "NEEDS_REVIEW"
    send(client, "성과 1", "confirm")
    send(client, "성과 2", "confirm")
    overall = send(client, "종합평가", "overall")
    # 가이드 7단계 2번: 성과 2개·역량 2개만 확정했으므로 종합은 임시 요약이고 '확정'은 거절된다.
    assert overall["review"]["entries"]["종합평가"]["quality"] == "PARTIAL"
    assert overall["overall_scope"]["partial"] is True
    assert overall["overall_scope"]["items"] == ["성과 1", "성과 2", "문제해결능력", "전문성"]
    assert len(overall["overall_scope"]["pending"]) == 5
    # 가이드 7단계 3·4번(#51): 반영 항목 표와 첫 미확정 항목으로 가는 주 버튼.
    scope = overall["overall_scope"]
    for key in scope["items"]:
        assert key in GUIDE, key
    after = overall["review"]["entries"]
    # 화면 규칙과 같이 성과·역량 순서에서 확정하지 않은 첫 항목을 고른다.
    first = next(k for k in after if k != "종합평가" and after[k]["status"] != "CONFIRMED")
    assert first == "커뮤니케이션"
    assert f"`{first} 마무리하기`" in GUIDE
    res = client.post(URL, json={"key": "종합평가", "op": "confirm", "text": "", "source": ""})
    assert res.status_code == 400
    final = send(client, "종합평가", "accept")
    entries = final["review"]["entries"]
    demo = ("성과 1", "성과 2", "문제해결능력", "전문성", "종합평가")
    assert all(
        entries[k]["status"] == "CONFIRMED" and not entries[k]["proposal"] for k in demo
    )
    # 가이드 6단계 6번: 나머지 역량 다섯 개는 비워 두므로 최종 검토는 미완료 안내를 보여 준다.
    rest = [k for k in entries if k not in demo]
    assert len(rest) == 5
    assert all(entries[k]["status"] == "EDITING" and not entries[k]["body"] for k in rest)
    assert entries["성과 2"]["grade"] == "B"
    # 가이드 8단계(#52): 진행 링·바로가기·체크리스트 값이 시연 상태와 맞는다.
    pending = [
        k for k in entries if entries[k]["status"] != "CONFIRMED" or entries[k]["proposal"]
    ]
    total, done = len(entries), len(entries) - len(pending)
    graded = sum(bool(entries[k]["grade"]) for k in entries)
    assert pending == rest
    assert f"`평가 항목 {total}개 중 {done}개 완료`" in GUIDE
    assert f"`남은 항목 {len(pending)}개`" in GUIDE
    # 최종 검토 바로가기와 종합평가 화면의 마무리 버튼은 같은 항목을 가리킨다.
    assert pending[0] == first
    assert f"`{pending[0]} 바로 마무리하기`" in GUIDE
    assert f"`{total - done}개 남음`" in GUIDE
    assert f"`본인 선택 {graded}/{total}`" in GUIDE


def test_user_guide_drops_week4_only_expressions():
    """#70 4주차(셀프 평가·활성 역량 2개) 기준 표현이 남지 않는다."""
    for old in ("4주차", "활성 역량 2개", "시연 역량 2개", "역량 2개", "이 가이드는 셀프 평가 흐름입니다"):
        assert old not in GUIDE, old


def test_user_guide_lists_seven_competencies_with_criteria():
    """#70 역량 7개의 이름과 가상 행동 기준이 서버 역량 정의(data/competencies.json)와 같다."""
    criteria = TestClient(app).get(URL).json()["criteria"]
    part = section(COMPETENCY_HEADING, "## 7. 종합평가")
    rows = re.findall(r"^\| ([^|`]+?) \| ([^|`]+?) \|$", part, re.MULTILINE)
    assert rows[0] == ("역량", "가상 행동 기준")
    assert rows[1:] == list(criteria["active"].items())
    assert len(rows[1:]) == 7 and not criteria["inactive"]
    assert criteria["version"] in part
    # 역량 화면 오른쪽 카드 제목과 함께 안내한다(문구 자체는 대조표가 확인한다).
    assert "`행동평가기준 · 예시`" in part


def test_user_guide_downward_section_states_scope_and_grade_principle():
    """#70 하향 평가는 평가자 등급 선택, 배정·열람 권한 범위 밖, 피평가자 이름·사번 미입력을 밝힌다."""
    assert DOWNWARD_GRADE_NOTE in source_block("DOWNWARD_GRADE_NOTE")
    part = section(DOWNWARD_HEADING, APPENDIX_HEADING)
    principles = section("## 시연 범위와 원칙", "## 시연 준비")
    for phrase in (
        f"`{DOWNWARD_GRADE_NOTE}`",
        "`하향 평가 배정·열람 권한은 시연 범위가 아닙니다.`",
        "`피평가자 이름·사번은 입력하지 마세요.`",
    ):
        assert phrase in part, phrase
    assert f"`{DOWNWARD_GRADE_NOTE}`" in principles
    assert "`피평가자 이름·사번은 입력하지 마세요.`" in principles
    # 이슈의 흐름 순서: 역할 → 단계 → 관찰 사례 입력 → 질문 → 초안 확정 → 역량 연결 → 종합 → 최종 검토
    first = section(FIRST_STAGE_HEADING, SECOND_STAGE_HEADING)
    order = (
        "`직책자`",
        "`하향 1차`",
        "`예시 불러오기`",
        "`목표에 미치지 못한 원인으로 확인하신 사실은 무엇인가요?`",
        "`확정하고 다음으로`",
        "`역량별 경험 연결`",
        "`커뮤니케이션 마무리하기`",
        "`피평가자 · 하향 1차 평가`",
    )
    positions = [first.index(token) for token in order]
    assert positions == sorted(positions)


def test_user_guide_first_stage_paste_demo_matches_api():
    """#70 하향 1차 붙여넣기 시연을 API로 재현하면 가이드의 분류·질문·초안·역량 질문이 나온다."""
    chip = {**chips("answerChips"), **chips("downwardAnswerChips")}
    part = section(FIRST_STAGE_HEADING, SECOND_STAGE_HEADING)
    client = TestClient(app)
    client.get(URL)
    send(client, "성과 1", "role", "직책자")
    assert send(client, "성과 1", "stage", "하향 1차")["stage"] == "하향 1차"
    data = send(client, "성과 1", "import", "\n".join(paste_downward_lines()))
    # 분류 결과는 셀프 시연(3단계 표)과 같다.
    for item in data["imports"]:
        assert f"| {item['title']} | {item['slot']} |" in GUIDE, item["title"]
    remaining = sum(
        item["expected_questions"] for item in data["imports"] if item["slot"] != "사용 안 함"
    )
    assert f"`부족한 내용만 답하기 · {remaining}개`" in part
    # 첫 미달 질문은 화면(shortfallSteps.downwardQuestion)이 서버 DOWNWARD_QUESTIONS와 같은 문구로 보여 주고, 다음 질문부터 서버 응답이다.
    assert f"`{DOWNWARD_QUESTIONS['원인']}`" in part
    turns = []
    for label in ("사전 안내 지연", "사전 안내 앞당기기"):
        assert f"`{label}`" in part
        data = send(client, "성과 2", "chat", chip[label])
        turns.append(data["review"]["entries"]["성과 2"]["turns"][-1])
    assert turns[0]["action"] == "ASK" and quoted(turns[0]["reply"]) in part
    assert turns[1]["action"] == "DRAFT"
    send(client, "성과 2", "grade", "B")
    body = send(client, "성과 2", "confirm")["review"]["entries"]["성과 2"]["body"]
    assert f"> {body}" in part
    plan = send(client, "성과 1", "confirm")["competency_recommendations"]
    assert plan["counts"] == {"ready": 0, "ask": 1, "none": 6}
    chosen = [item["competency"] for item in plan["items"] if item["status"] != "none"]
    assert chosen == ["문제해결능력"]
    linked = send(client, "역량 전체", "link_all", "\n".join(chosen))
    asked = linked["review"]["entries"]["문제해결능력"]["turns"][-1]
    assert asked["action"] == "ASK" and quoted(asked["reply"]) in part
    send(client, "문제해결능력", "chat", chip["반복 원인 분석"])
    send(client, "문제해결능력", "confirm")
    asked = send(client, "전문성", "link", "", "성과 2")["review"]["entries"]["전문성"]["turns"][-1]
    assert asked["action"] == "ASK" and quoted(asked["reply"]) in part
    send(client, "전문성", "chat", chip["업무 기준 대조"])
    entries = send(client, "전문성", "confirm")["review"]["entries"]
    assert entries["성과 1"]["status"] == entries["성과 2"]["status"] == "NEEDS_REVIEW"
    send(client, "성과 1", "confirm")
    send(client, "성과 2", "confirm")
    assert send(client, "종합평가", "overall")["overall_scope"]["partial"] is True
    entries = send(client, "종합평가", "accept")["review"]["entries"]
    first = next(k for k in entries if k != "종합평가" and entries[k]["status"] != "CONFIRMED")
    assert f"`{first} 마무리하기`" in part
    # 하향 초안에는 셀프 문체가 없고, 등급은 평가자가 고른 성과 2에만 있다.
    bodies = [item["body"] for item in entries.values() if item["body"]]
    assert len(bodies) == 5 and not any(SELF_VOICE.search(text) for text in bodies)
    assert {k: item["grade"] for k, item in entries.items() if item["grade"]} == {"성과 2": "B"}


def test_user_guide_second_stage_chat_demo_matches_api():
    """#70 하향 2차: 1차 의견은 참고 자료로만 쓰고, 가이드의 입력 순서대로 질문과 초안이 나온다."""
    part = section(SECOND_STAGE_HEADING, APPENDIX_HEADING)
    lines = [
        line.strip()
        for lang, content in FENCE.findall(part)
        if lang == "text"
        for line in content.splitlines()
        if line.strip()
    ]
    reference, *turns = lines
    client = TestClient(app)
    client.get(URL)
    send(client, "성과 1", "role", "직책자")
    send(client, "성과 1", "stage", "하향 2차")
    data = send(client, "성과 1", "reference", reference)
    assert data["review"]["reference"] == reference
    assert data["role_change_allowed"] is False
    copied = reference.split(": ", 1)[1]
    res = client.post(URL, json={"key": "성과 1", "op": "chat", "text": copied, "source": ""})
    assert res.status_code == 400 and quoted(res.json()["detail"]) in part
    for index, turn in enumerate(turns):
        data = send(client, "성과 1", "chat", turn)
        last = data["review"]["entries"]["성과 1"]["turns"][-1]
        if index < len(turns) - 1:
            assert last["action"] == "ASK" and quoted(last["reply"]) in part, turn
    assert last["action"] == "DRAFT"
    body = data["review"]["entries"]["성과 1"]["body"]
    assert f"> {body}" in part
    assert copied not in body and not SELF_VOICE.search(body)


def test_user_guide_notes_downward_chat_examples():
    """#143 하향 단계 대화 예시(가상 예시 · 순서대로 클릭)가 피평가자 관찰 문체로 바뀐다는 점을 안내한다."""
    with TestClient(app) as client:
        self_examples = client.get(URL).json()["examples"]
        self_texts = {text for items in self_examples.values() for text in items}
        assert any(SELF_VOICE.search(text) for text in self_texts)
        send(client, "성과 1", "role", "직책자")
        for stage in ("하향 1차", "하향 2차"):
            down_examples = send(client, "성과 1", "stage", stage)["examples"]
            down_texts = {text for items in down_examples.values() for text in items}
            assert down_texts and not any(SELF_VOICE.search(text) for text in down_texts)
            assert any("피평가자가" in text for text in down_texts)
    part = section(DOWNWARD_HEADING, APPENDIX_HEADING)
    appendix = section(APPENDIX_HEADING, TABLE_HEADING)
    assert "`가상 예시 · 순서대로 클릭`" in part
    assert "피평가자 관찰 문체" in part
    assert "하향 시연에는 쓰지" not in part
    assert "피평가자 관찰 문체" in appendix
    # 하향 2차 시연 블록은 여전히 SHF-12이며 셀프 대화 예시를 쓰지 않는다.
    used = {
        line.strip()
        for lang, content in FENCE.findall(part)
        if lang == "text"
        for line in content.splitlines()
    }
    assert not used & self_texts
