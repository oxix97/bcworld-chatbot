"""AI를 켠 경로에서 목표의 방향을 읽는지 봅니다. 외부 요청은 없고 사례는 모두 가상입니다(#305)."""

import httpx
from provider_fakes import OpenAIFake

from review_chatbot.ai.config import Settings
from review_chatbot.ai.llm import LLMClient
from review_chatbot.ai.schemas import MemoUnit
from review_chatbot.domain.models import Experience, P
from review_chatbot.policies import questions
from review_chatbot.services.review import ReviewService

FAKE = OpenAIFake()
MEMO = "월 마감 처리 시간 단축: 목표 2시간 이하, 실적 2.5시간. 제가 점검표를 만들어 적용했습니다."
MISSED = "목표 2시간 이하 대비 실적은 2.5시간으로 목표에 미치지 못했습니다."


def work(s):
    return s.r.experiences[s.r.entries[P[0]].source]


def live(*answers):
    queue = iter(answers)

    def handler(_):
        return FAKE.answer(next(queue))

    config = Settings(provider="openai", key="test-only", retries=0)
    return ReviewService(client=LLMClient(config, httpx.MockTransport(handler)))


FIELDS = {
    "situation": "", "cause": "", "response": "", "empty_response": False, "plan": "",
    "contribution": "", "title": "월 마감 처리", "competencies": [], "feedback": "",
    "conflict": False, "reject": False, "goal": "2", "actual": "2.5", "unit": "시간",
}  # fmt: skip


def test_ai_chat_reads_the_direction_from_the_answer():
    one = {
        **FIELDS, "task": "", "team_action": "", "action": "점검표를 만들었습니다.", "result": "",
        "multiple": False, "achievement": "", "comment": "점검표를 만들었습니다.",
    }  # fmt: skip
    s = live(one, {**one, "cause": "담당자가 부족했습니다."})
    s.run(P[0], text="월 마감 처리 목표 2시간 이하, 실적 2.5시간입니다. 제가 점검표를 만들었습니다.")
    assert questions.is_shortfall(work(s)) and work(s).asked == ["원인"]
    s.run(P[0], text="담당자가 부족했습니다.")
    assert work(s).direction == "이하" and work(s).cause
    assert MISSED in s.r.entries[P[0]].body


def test_ai_goal_work_reads_the_direction_from_its_source():
    item = {
        "number": 2, "action": "점검표를 만들었습니다.", "result": "", "team_action": "",
        "achievement": "", "comment": "점검표를 만들었습니다.", "unfinished": False,
    }  # fmt: skip
    s = live({**FIELDS, "items": [item], "short_number": 2})
    quotes = ["안내문 2시간 이상 정비함", MEMO]
    x = s.ai.analyze_case(Experience(
        goal_name="마감", memo_units=[MemoUnit(quote=q) for q in quotes], said=[*quotes, ""],
    ))  # fmt: skip
    assert x.direction == "이하" and questions.is_shortfall(x)
