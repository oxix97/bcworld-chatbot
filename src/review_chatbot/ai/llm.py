import json
import logging
import ssl
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from functools import cache
from threading import RLock
from time import monotonic, sleep
from typing import Any

import httpx
from pydantic import ValidationError

from ..domain.models import (
    DOWNWARD_STAGES,
    GOAL_NAME_MAX,
    SELF_STAGE,
    C,
    Experience,
    Feedback,
)
from ..policies import ai_grounding, goal_items
from ..policies import shortfall as shortfall_policy
from ..policies.questions import MULTIPLE_TASKS_MESSAGE, is_shortfall, updated_direction
from ..policies.safety import guard
from ..policies.writing import closed, observed, unique_sentences
from .config import EXTERNAL_MODEL_BLOCKED, ProviderError, Settings
from .goal_reading import checked_goal, name_without_values, read_goal
from .mock import MockAIClient
from .prompts import (
    APP_RESULTS,
    DOWNWARD_EXTRACT,
    DOWNWARD_OVERALL,
    DOWNWARD_REVISE,
    DOWNWARD_SPLIT,
    DOWNWARD_SYSTEM,
    EXTRACT,
    EXTRACT_ACTUALS,
    EXTRACT_GOAL,
    EXTRACT_IMPORTED,
    EXTRACT_ITEMS,
    OVERALL,
    READ_GOALS,
    RETRY,
    REVISE,
    SELF_SPLIT,
    SORT_LINES,
    SPLIT,
    SYSTEM,
)
from .providers import PROVIDERS
from .providers.base import Call
from .response_format import read_answer, wire_schema
from .schemas import (
    Analysis,
    CardAnalysis,
    Draft,
    GoalAnalysis,
    GoalDrafts,
    LinePlaces,
    Message,
    Revision,
    SplitResult,
    WorkItem,
)
from .splitter import has_goal_line, linked_goal, validate_split_result

logger = logging.getLogger(__name__)
CONNECTION_FAILED = (
    "AI 연결 실패 또는 시간 초과로 작성하지 못했습니다. 잠시 후 다시 시도하세요."
)
SESSION_LIMIT_REACHED = (
    "이 리뷰에서 쓸 수 있는 AI 호출을 모두 사용했습니다. "
    "작성한 내용은 그대로이며 직접 편집할 수 있습니다."
)
DAILY_LIMIT_REACHED = (
    "오늘 쓸 수 있는 AI 호출을 모두 사용했습니다. "
    "작성한 내용은 그대로입니다. 내일 다시 시도하세요."
)
NO_COMPETENCY_COMMENT = "역량 문안을 만들지 못했습니다. 직접 수행한 행동을 보완해 주세요."
# AI의 답에서 업무로 옮기는 칸과, 다음 요청에 앞의 내용으로 보내는 칸입니다.
FACTS = (
    "situation",
    "task",
    "team_action",
    "action",
    "result",
    "goal",
    "actual",
    "unit",
    "cause",
    "response",
    "empty_response",
    "plan",
    "conflict",
)
PREVIOUS = {*FACTS, "contribution", "asked"}
# 목표 카드에서는 앱이 정하므로 AI에 보내지도, AI의 답으로 바꾸지도 않는 칸입니다(#306).
CARD_CELLS = {"goal", "actual", "unit"}
# httpx의 제한 시간은 전체 시간이 아니어서, 별도 스레드에서 보내고 남은 시간만 기다립니다.
# 웹 서버가 동시에 처리하는 요청 수(40)와 같습니다.
SENDERS = ThreadPoolExecutor(max_workers=40)
# shortcut: 프로세스 메모리에 세므로 다시 시작하면 0입니다. 워커를 늘리면 공유 저장소로 옮깁니다.
daily: dict[str, Any] = {"day": date.min, "sent": 0}
# count_call이 잠근 채로 count_daily를 불러 다시 잠글 수 있어야 합니다.
daily_lock = RLock()


def today() -> date:
    # 서버 이미지에 시간대 자료가 없을 수 있어 한국 시간을 UTC+9로 고정합니다.
    return datetime.now(timezone(timedelta(hours=9))).date()


@cache
def ssl_context() -> ssl.SSLContext:
    """인증서 묶음을 읽는 데 시간이 걸려, 겹친 요청이 서로 기다리지 않게 한 번만 읽습니다."""
    return httpx.create_ssl_context()


def real_transport(ready: bool) -> httpx.BaseTransport:
    """실제 전송기는 글 작성과 임베딩 모두 여기에서만 만듭니다."""
    if not ready:
        raise ProviderError(EXTERNAL_MODEL_BLOCKED)
    return httpx.HTTPTransport(verify=ssl_context())


def check_transport(ready: bool, transport: httpx.BaseTransport | None) -> None:
    """가짜 전송기이거나, 켜는 조건이 모두 맞을 때만 통과합니다."""
    if type(transport) is httpx.MockTransport:
        return
    if transport is None or not ready:
        raise ProviderError(EXTERNAL_MODEL_BLOCKED)


def goal_item(item: WorkItem) -> WorkItem:
    """끝나지 않은 일의 글은 비우고, 문장이 둘 다 없으면 행동과 결과로 채웁니다."""
    texts = ("action", "result", "team_action", "achievement", "comment")
    if item.unfinished:
        return item.model_copy(update=dict.fromkeys(texts, ""))
    if item.achievement.strip() or item.comment.strip():
        return item
    return item.model_copy(
        update={
            "achievement": closed(item.team_action, item.result),
            "comment": closed(item.action),
        }
    )


def short_number(x: Experience, a: GoalAnalysis, text: str) -> int:
    """목표·실적 수치를 적은 원문 번호입니다. 찾을 수 없으면 0입니다."""
    if not (a.goal.strip() or a.actual.strip()):
        return 0
    if a.short_number:
        source = (
            f"{goal_items.source_of(x, a.short_number)}\n{text}"
            if 1 <= a.short_number <= len(x.memo_units)
            else ""
        )
        ai_grounding.check_goal_fields(a.goal, a.actual, a.unit, source)
        return a.short_number
    sources = [(n, x.said[n - 1]) for n in range(1, len(x.memo_units) + 1)]
    if x.short_number:
        # 답에서 고친 수치는 원문에 없으므로 앞서 찾은 번호는 답까지 봅니다.
        sources.append((x.short_number, f"{goal_items.source_of(x, x.short_number)}\n{text}"))
    for number, source in sources:
        try:
            ai_grounding.check_goal_fields(a.goal, a.actual, a.unit, source)
        except ai_grounding.FactError:
            continue
        return number
    return 0


def linked_payload(x: Experience) -> dict[str, object]:
    """AI에 참고로만 보내는 연결 목표입니다. 목표 카드의 목표값과 기준값은 보내지 않습니다(#306)."""
    goal: dict[str, object] = {"name": x.goal_name, "off_goal": x.off_goal}
    if x.goal_id and x.goal_name:
        goal["name"] = name_without_values(x.goal_name, x.goal, x.unit)
        if x.goal:
            goal |= {"direction": x.direction, "kind": x.goal_kind}
    return goal


def previous_facts(x: Experience) -> dict[str, object]:
    return x.model_dump(include=PREVIOUS - CARD_CELLS if x.goal_id else PREVIOUS)


def copy_facts(x: Experience, a: Analysis) -> None:
    """AI가 정리한 사실을 업무에 옮깁니다. 목표 카드의 목표·실적 칸은 앱의 값을 둡니다(#306)."""
    for attr in FACTS:
        if not (x.goal_id and attr in CARD_CELLS):
            setattr(x, attr, getattr(a, attr))


def count_daily(limit: int) -> None:
    """하루 한도가 남았을 때만 실제로 보낼 요청 하나를 셉니다."""
    with daily_lock:
        day = today()
        if daily["day"] != day:
            daily.update(day=day, sent=0)
        if daily["sent"] >= limit:
            raise ProviderError(DAILY_LIMIT_REACHED)
        daily["sent"] += 1


def send(client: httpx.Client, call: Call, deadline: float) -> httpx.Response:
    """답이 조금씩 오더라도 deadline에는 기다리기를 멈춥니다."""
    future = SENDERS.submit(
        client.post,
        call.url,
        headers=call.headers,
        json=call.body,
        timeout=max(deadline - monotonic(), 0.001),
    )
    try:
        return future.result(timeout=deadline - monotonic())
    except TimeoutError:
        future.cancel()
        raise


class LLMClient:
    """앱의 규칙, 제한 시간, 한도, 재시도를 맡는 공통 클라이언트입니다."""

    uses_user_text = True
    validate = staticmethod(ai_grounding.validate)

    def __init__(self, config: Settings, transport: httpx.BaseTransport):
        check_transport(config.live_ready, transport)
        self.adapter = PROVIDERS[config.provider]
        self.provider = self.adapter.name
        self.provider_name = self.adapter.label
        self.config = config
        self.transport = transport
        self.last_model = config.model
        self.deadline = 0.0
        self.rejected: dict[str, str] | None = None
        self.usage = {
            "attempts": 0,
            "elapsed_ms": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "thinking_tokens": 0,
        }

    def retry(self, error: ai_grounding.FactError) -> bool:
        """사실 검사에 막힌 요청을 이유와 함께 다시 보낼 수 있으면 준비합니다(#231).

        남은 시간과 호출 한도 안에서만 다시 보냅니다."""
        with daily_lock:
            sent = daily["sent"] if daily["day"] == today() else 0
        if (
            monotonic() >= self.deadline
            or self.usage["attempts"] >= self.config.session_limit
            or sent >= self.config.daily_limit
        ):
            return False
        # 민감정보로 읽히는 글은 보내지 않습니다.
        reason = "입력하지 않은 내용입니다." if guard(str(error)) == "MASK" else str(error)
        text = "" if guard(error.text) == "MASK" else error.text
        self.rejected = {"reason": reason, "text": text}
        return True

    def count_call(self):
        """두 한도가 모두 남았을 때만 실제로 보낼 요청 하나를 셉니다."""
        with daily_lock:
            if self.usage["attempts"] >= self.config.session_limit:
                raise ProviderError(SESSION_LIMIT_REACHED)
            count_daily(self.config.daily_limit)
            self.usage["attempts"] += 1

    def ask(self, task, payload, schema, *, purpose="analysis", stage=SELF_STAGE):
        transport = self.transport
        cfg = self.config
        check_transport(cfg.live_ready, transport)
        rejected, self.rejected = self.rejected, None
        if rejected:
            # 종합평가는 목록을 보냅니다.
            payload = payload if isinstance(payload, dict) else {"items": payload}
            payload = {**payload, "rejected": rejected}
            task += "\n" + RETRY
        text = json.dumps(payload, ensure_ascii=False)
        system = DOWNWARD_SYSTEM if stage in DOWNWARD_STAGES else SYSTEM
        if guard(text) == "MASK":
            raise ValueError("민감정보를 제거하세요.")
        wire = wire_schema(schema)
        start = monotonic()
        # 다시 쓰는 요청은 처음 요청의 남은 시간을 이어 씁니다.
        deadline = self.deadline if rejected else start + cfg.timeout
        self.deadline = deadline
        try:
            with httpx.Client(transport=transport, trust_env=False) as client:
                model = cfg.model
                for attempt in range(cfg.retries + 1 + int(bool(cfg.fallback))):
                    if monotonic() >= deadline:
                        raise ProviderError(CONNECTION_FAILED)
                    self.last_model = model
                    model_used = model
                    call = self.adapter.request(
                        model=model,
                        level=cfg.level,
                        key=cfg.key.get_secret_value(),
                        system=system + "\n" + task,
                        text=text,
                        schema_name=schema.__name__,
                        schema=wire,
                    )
                    self.count_call()
                    wait = 0.5 * 2**attempt
                    started = monotonic()
                    status = "transport_error"
                    log_level = logging.WARNING
                    try:
                        response = send(client, call, deadline)
                        status = response.status_code
                    except (httpx.TransportError, TimeoutError):
                        if (
                            model != cfg.model
                            or attempt >= cfg.retries
                            or deadline - monotonic() < wait
                        ):
                            raise ProviderError(CONNECTION_FAILED) from None
                    else:
                        if response.is_success:
                            answer = self.parse(response.json(), schema)
                            log_level = logging.INFO
                            return answer
                        if (
                            response.status_code == 429
                            and cfg.fallback
                            and model == cfg.model
                            and model != cfg.fallback
                        ):
                            model = cfg.fallback
                            continue
                        if (
                            model != cfg.model
                            or response.status_code
                            not in (408, 429, 500, 502, 503, 504, 529)
                            or attempt >= cfg.retries
                            or deadline - monotonic() < wait
                        ):
                            raise ProviderError(
                                "현재 AI 요청이 많습니다. 잠시 후 다시 시도하세요."
                                if status == 429
                                else "AI 서비스에 연결할 수 없습니다. 잠시 후 다시 시도하세요."
                            )
                    finally:
                        logger.log(
                            log_level,
                            "ai provider=%s purpose=%s model=%s attempt=%d status=%s elapsed_ms=%d",
                            self.provider,
                            purpose,
                            model_used,
                            attempt + 1,
                            status,
                            round((monotonic() - started) * 1000),
                        )
                    sleep(wait)
        except (
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            AttributeError,
            ValidationError,
            httpx.HTTPError,
        ):
            raise ProviderError(
                "AI 응답을 확인할 수 없어 기존 내용을 유지했습니다. 다시 시도하세요."
            ) from None
        finally:
            self.usage["elapsed_ms"] += round((monotonic() - start) * 1000)

    def parse(self, data, schema):
        reply = self.adapter.read(data)
        self.usage["input_tokens"] += reply.input_tokens
        self.usage["output_tokens"] += reply.output_tokens
        self.usage["thinking_tokens"] += reply.thinking_tokens
        if not reply.complete:
            raise ProviderError("AI 답변이 중단됐습니다. 잠시 후 다시 시도하세요.")
        return read_answer(reply.text, schema)

    def split_memo(self, text, *, stage=SELF_STAGE):
        if not text.strip():
            return SplitResult(cases=[])
        downward = stage in DOWNWARD_STAGES
        result = self.ask(
            SPLIT + "\n" + (DOWNWARD_SPLIT if downward else SELF_SPLIT),
            {"input": text},
            SplitResult,
            purpose="split",
            stage=stage,
        )
        for case in result.cases:
            if case.goal_name not in text or len(case.goal_name) > GOAL_NAME_MAX:
                case.goal_name = ""
            case.goal_name = " ".join(case.goal_name.split())
            # 메모에 그 이름의 목표 줄 없이 업무명을 목표로 적은 답은 비운 것으로 봅니다(#287).
            copied = case.goal_name == case.title.strip() and not has_goal_line(text, case.goal_name)
            if not case.goal_name or copied:
                case.goal_name = linked_goal(text, case.source_quote)
            try:
                ai_grounding.check_goal_fields(
                    case.goal, case.actual, case.unit, case.source_quote
                )
            except ai_grounding.FactError:
                # 칸 하나 때문에 메모 전체를 버리지 않습니다. 업무별 분석에서 다시 읽습니다.
                case.goal = case.actual = case.unit = ""
        return validate_split_result(
            result, text, downward=downward, ai_written=True
        )

    def read_goals(self, lines):
        answer = self.ask(
            READ_GOALS,
            {"goals": [{"number": n, "text": line} for n, line in enumerate(lines, 1)]},
            GoalDrafts,
            purpose="goals",
        )
        if answer.reject:
            raise ValueError("실제 업무의 목표를 입력하세요.")
        drafts = {draft.number: draft for draft in answer.goals}
        # 번호가 빠진 줄도 목표에서 빠지지 않게 규칙으로 읽습니다.
        return [
            checked_goal(drafts[n], line) if n in drafts else read_goal(line)
            for n, line in enumerate(lines, 1)
        ]

    def sort_lines(self, goals, lines, *, stage=SELF_STAGE):
        return self.ask(
            SORT_LINES,
            {
                "goals": [
                    {"number": n, "name": name_without_values(goal.name, goal.target, goal.unit)}
                    for n, goal in enumerate(goals, 1)
                ],
                "lines": [{"number": n, "text": line} for n, line in enumerate(lines, 1)],
            },
            LinePlaces,
            purpose="sort",
            stage=stage,
        ).places

    def needs_analysis(self, x):
        return x.analysis is None

    def analyze_case(self, x, *, stage=SELF_STAGE):
        return self.extract_evidence(x, x.source_quote, stage=stage, imported=True)

    def extract_evidence(self, x, text, *, stage=SELF_STAGE, imported=False):
        if x.memo_units:
            return self._extract_goal(x, "" if imported else text, stage)
        downward = stage in DOWNWARD_STAGES
        payload: dict[str, object] = {
            "previous": previous_facts(x),
            "input": text,
        }
        if x.goal_name or x.off_goal:
            payload["linked_goal"] = linked_payload(x)
        a = self.ask(
            EXTRACT
            + ("\n" + DOWNWARD_EXTRACT if downward else "")
            + ("\n" + EXTRACT_IMPORTED if imported else ""),
            payload,
            Analysis,
            stage=stage,
        )
        if a.reject:
            raise ValueError("실제로 수행한 업무를 입력하세요.")
        if a.multiple and not imported:
            raise ValueError(MULTIPLE_TASKS_MESSAGE)
        if a.conflict:
            x.conflict = True
            return x
        if a.empty_response and a.response.strip():
            raise ValueError("별도 대응이 없는 경우 대응 내용을 비워 주세요.")
        ai_grounding.check_goal_fields(
            a.goal,
            a.actual,
            a.unit,
            f"{ai_grounding.user_text(x) or x.facts}\n{x.goal}{x.unit}\n{x.actual}{x.unit}\n{text}",
        )
        if a.action and not all(v.strip() for v in [a.comment, a.title, a.achievement]):
            a.title = a.title.strip() or "업무 수행 내역"
            a.achievement = a.achievement.strip() or a.result
            a.comment = a.comment.strip() or a.action
        if a.action and any(
            note.reason and not note.comment.strip()
            for note in a.competencies.values()
        ):
            raise ProviderError(NO_COMPETENCY_COMMENT)
        before = x.model_copy()
        earlier = ai_grounding.user_text(x)
        copy_facts(x, a)
        if not x.goal_id:
            x.direction = updated_direction(before, x, text, earlier)
            x.actual = ai_grounding.written_actual(x, f"{earlier}\n{text}")
        # 칸에 적은 기여는 이번 답변에 없어도 남깁니다. 지우기는 칸에서만 합니다.
        x.contribution = a.contribution or x.contribution
        x.analysis = a
        return x

    def _extract_goal(self, x: Experience, text: str, stage) -> Experience:
        """목표 하나의 원문을 번호마다 정리합니다(#289).

        목표 카드의 실적은 후보만 받고, 어느 값을 쓸지는 goal_items.fill_actual이 정합니다(#306)."""
        units = len(x.memo_units)
        # 아직 반영하지 못한 답은 said에도 있지만 이번 답(text)과 함께 보냅니다.
        answers = [a for a in x.said[units + 1 :] if f"\n{a}\n" not in f"\n{text}\n"]
        payload: dict[str, object] = {
            "previous": previous_facts(x) | {"items": [item.model_dump() for item in x.items]},
            "sources": [
                {"number": n, "text": source} for n, source in enumerate(x.said[:units], 1)
            ],
            "period": x.said[units],
            "answers": answers,
            "input": text,
        }
        if x.goal_name or x.off_goal:
            payload["linked_goal"] = linked_payload(x)
        a: CardAnalysis | GoalAnalysis = self.ask(
            EXTRACT
            + ("\n" + DOWNWARD_EXTRACT if stage in DOWNWARD_STAGES else "")
            + "\n"
            + (f"{EXTRACT_ITEMS}\n{EXTRACT_ACTUALS}" if x.goal_id else EXTRACT_GOAL),
            payload,
            CardAnalysis if x.goal_id else GoalAnalysis,
            stage=stage,
        )
        if a.reject:
            raise ValueError("실제로 수행한 업무를 입력하세요.")
        if x.goal_id and x.actual_by_user and not text:
            # 새 답이 없으면 어느 실적이 맞는지 사용자가 이미 정했습니다. 적은 실적은 보내지 않아 AI는 모릅니다.
            a.conflict = False
        if a.conflict:
            x.conflict = True
            return x
        if a.empty_response and a.response.strip():
            raise ValueError("별도 대응이 없는 경우 대응 내용을 비워 주세요.")
        number = 0
        if isinstance(a, GoalAnalysis):
            number = short_number(x, a, text)
            if not number:
                a.goal = a.actual = a.unit = ""
        x.items = [goal_item(item) for item in a.items]
        items = goal_items.used(x)
        action = closed(*(item.action for item in items))
        if action and any(
            note.reason and not note.comment.strip() for note in a.competencies.values()
        ):
            raise ProviderError(NO_COMPETENCY_COMMENT)
        x.analysis = Analysis(
            **a.model_dump(exclude={"items", "short_number", "actuals"}),
            task="",
            team_action=closed(*(item.team_action for item in items)),
            action=action,
            result=closed(*(item.result for item in items)),
            multiple=False,
            achievement="",
            comment="",
        )
        before = x.model_copy()
        copy_facts(x, x.analysis)
        if isinstance(a, CardAnalysis):
            x.actuals, x.actual_guessed = a.actuals, False
        else:
            x.short_number = number
            source = goal_items.source_of(x, number) if number else ""
            x.direction = updated_direction(before, x, text, source)
            x.actual = ai_grounding.written_actual(x, f"{source}\n{text}")
        x.contribution = a.contribution or x.contribution
        if not x.goal_name:
            x.title = a.title
        return x

    def recommend_competencies(self, x):
        if not x.analysis or not x.action:
            return []
        notes = x.analysis.competencies
        return [k for k in C if k in notes and notes[k].reason]

    def generate_performance(self, x, *, stage=SELF_STAGE):
        a = x.analysis
        downward = stage in DOWNWARD_STAGES
        if x.memo_units:
            return goal_items.draft(x, downward=downward)
        if is_shortfall(x):
            return shortfall_policy.draft(
                x, x.title or (a.title.strip() if a else ""), downward=downward
            )
        if a is None:
            body = unique_sentences(
                observed(x.action) if downward and x.action else x.action or x.facts
            )
            achievement = unique_sentences(
                " ".join(filter(None, [x.team_action, x.result])) or x.facts,
                exclude=body,
            )
            if not achievement:
                achievement = unique_sentences(x.result or x.facts)
            return Draft(
                body=body,
                title=x.title or "업무 수행 내역",
                achievement=achievement,
            )
        achievement = unique_sentences(a.achievement)
        comment = unique_sentences(a.comment, exclude=achievement)
        if not comment:
            comment = unique_sentences(x.action or a.comment or x.facts)
            achievement = unique_sentences(achievement, exclude=comment)
            if not achievement:
                achievement = unique_sentences(x.result, exclude=comment)
        title = a.title.strip() or "업무 수행 내역"
        return Draft(body=comment, title=title, achievement=achievement)

    def generate_competency(self, x, key, *, stage=SELF_STAGE):
        a = x.analysis
        return Draft(body=a.competencies[key].comment)

    def generate_feedback(self, x, gap, *, stage=SELF_STAGE):
        return Feedback(
            evidence=x.action,
            suggestion=x.analysis.feedback
            if x.analysis
            else "업무 사례를 먼저 작성하세요.",
        )

    def review_feedback(self, x, body, key, *, stage=SELF_STAGE):
        answer = self.ask(
            "항목에 맞게 문안의 구체성, 사실 일치와 개인 기여를 검토한다. 잘한 점과 보완할 근거를 간결한 평서문으로 제시한다.",
            {"area": key, "facts": x.facts, "draft": body},
            Message,
            purpose="feedback",
            stage=stage,
        )
        return Feedback(evidence=x.action, suggestion=answer.body)

    def generate_overall(self, items, *, stage=SELF_STAGE, goals=False):
        task = OVERALL + ("\n" + DOWNWARD_OVERALL if stage in DOWNWARD_STAGES else "")
        if goals:
            task += "\n" + APP_RESULTS
        return Draft(
            body=self.ask(task, items, Message, purpose="overall", stage=stage).body
        )

    def revise_draft(self, body, facts="", instruction="", *, stage=SELF_STAGE, goals=False):
        downward = stage in DOWNWARD_STAGES
        a = self.ask(
            REVISE
            + ("\n" + DOWNWARD_REVISE if downward else "")
            + ("\n" + APP_RESULTS if goals else ""),
            {"draft": body, "facts": facts, "request": instruction},
            Revision,
            purpose="revision",
            stage=stage,
        )
        return Draft(body=a.body, reason=a.reason)


def create_client(config: Settings) -> MockAIClient | LLMClient:
    """켜는 조건이 하나라도 빠지면 Mock입니다."""
    if config.live_ready:
        return LLMClient(config, real_transport(config.live_ready))
    return MockAIClient()
