import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from threading import Lock
from time import monotonic, sleep

import httpx
from pydantic import ValidationError

from ..domain.models import DOWNWARD_STAGES, SELF_STAGE, C, Feedback
from ..policies import shortfall as shortfall_policy
from ..policies.questions import MULTIPLE_TASKS_MESSAGE, is_shortfall
from ..policies.safety import guard, validate
from ..policies.writing import observed, unique_sentences
from .config import EXTERNAL_MODEL_BLOCKED, ProviderError, Settings
from .corrections import correct
from .mock import MockAIClient
from .prompts import (
    DOWNWARD_EXTRACT,
    DOWNWARD_OVERALL,
    DOWNWARD_REVISE,
    DOWNWARD_SYSTEM,
    EXTRACT,
    OVERALL,
    REVISE,
    SPLIT,
    SYSTEM,
)
from .providers import PROVIDERS
from .response_format import read_answer, wire_schema
from .schemas import Analysis, Draft, Message, Revision, SplitResult
from .splitter import validate_quantity_grounding, validate_split_result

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
# httpx의 제한 시간은 전체 시간이 아니어서, 별도 스레드에서 보내고 남은 시간만 기다립니다.
# 웹 서버가 동시에 처리하는 요청 수(40)와 같습니다.
SENDERS = ThreadPoolExecutor(max_workers=40)
# shortcut: 프로세스 메모리에 세므로 다시 시작하면 0입니다. 워커를 늘리면 공유 저장소로 옮깁니다.
daily = {"day": date.min, "sent": 0}
daily_lock = Lock()


def today() -> date:
    # 서버 이미지에 시간대 자료가 없을 수 있어 한국 시간을 UTC+9로 고정합니다.
    return datetime.now(timezone(timedelta(hours=9))).date()


def check_transport(config: Settings, transport: httpx.BaseTransport | None) -> None:
    """가짜 전송기이거나, 켜는 조건이 모두 맞을 때만 통과합니다."""
    if type(transport) is httpx.MockTransport:
        return
    if transport is None or not config.live_ready:
        raise ProviderError(EXTERNAL_MODEL_BLOCKED)


class LLMClient:
    """앱의 규칙, 제한 시간, 한도, 재시도를 맡는 공통 클라이언트입니다."""

    def __init__(self, config: Settings, transport: httpx.BaseTransport):
        check_transport(config, transport)
        self.adapter = PROVIDERS[config.provider]
        self.provider = self.adapter.name
        self.provider_name = self.adapter.label
        self.config = config
        self.transport = transport
        self.last_model = config.model
        self.usage = {
            "attempts": 0,
            "elapsed_ms": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "thinking_tokens": 0,
        }

    def count_call(self):
        """두 한도가 모두 남았을 때만 실제로 보낼 요청 하나를 셉니다."""
        with daily_lock:
            if self.usage["attempts"] >= self.config.session_limit:
                raise ProviderError(SESSION_LIMIT_REACHED)
            day = today()
            if daily["day"] != day:
                daily.update(day=day, sent=0)
            if daily["sent"] >= self.config.daily_limit:
                raise ProviderError(DAILY_LIMIT_REACHED)
            daily["sent"] += 1
            self.usage["attempts"] += 1

    def ask(self, task, payload, schema, *, purpose="analysis", stage=SELF_STAGE):
        transport = self.transport
        cfg = self.config
        check_transport(cfg, transport)
        text = json.dumps(payload, ensure_ascii=False)
        system = DOWNWARD_SYSTEM if stage in DOWNWARD_STAGES else SYSTEM
        if guard(text) == "MASK":
            raise ValueError("민감정보를 제거하세요.")
        wire = wire_schema(schema)
        start = monotonic()
        deadline = start + cfg.timeout
        try:
            with httpx.Client(transport=transport, trust_env=False) as client:
                model = cfg.model
                for attempt in range(cfg.retries + 1 + int(bool(cfg.fallback))):
                    remaining = deadline - monotonic()
                    if remaining <= 0:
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
                    future = SENDERS.submit(
                        client.post,
                        call.url,
                        headers=call.headers,
                        json=call.body,
                        timeout=remaining,
                    )
                    try:
                        response = future.result(timeout=deadline - monotonic())
                        status = response.status_code
                    except (httpx.TransportError, TimeoutError):
                        future.cancel()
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
        result = self.ask(SPLIT, {"input": text}, SplitResult, purpose="split")
        return validate_split_result(
            result, text, downward=stage in DOWNWARD_STAGES
        )

    def extract_evidence(self, x, text, *, stage=SELF_STAGE):
        downward = stage in DOWNWARD_STAGES
        previous = x.model_dump(
            include={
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
                "asked",
            }
        )
        # 정정 규칙(corrections.py)은 셀프 문체('저는 ~')를 만들므로 하향 평가에서는 쓰지 않습니다.
        a = (None if downward else correct(x.analysis, text)) or self.ask(
            EXTRACT + ("\n" + DOWNWARD_EXTRACT if downward else ""),
            {"previous": previous, "input": text},
            Analysis,
            stage=stage,
        )
        if a.reject:
            raise ValueError("실제로 수행한 업무를 입력하세요.")
        if a.multiple:
            raise ValueError(MULTIPLE_TASKS_MESSAGE)
        if (
            not x.action
            and not is_shortfall(x)
            and not (a.goal and a.actual)
            and re.search(r"(개선|해결)(했|하였|함)", text)
            and not re.search(
                r"분석|분류|제작|만들|작성|배포|공유|정리|대조|검토|확인했|도입|변경|자동화|수정|추가|적용|점검|검증|정비|설계|교육|협의|구축|개발",
                text,
            )
        ):
            x.situation = text
            x.analysis = None
            return x
        if a.conflict:
            x.conflict = True
            return x
        if a.empty_response and a.response.strip():
            raise ValueError("별도 대응이 없는 경우 대응 내용을 비워 주세요.")
        team = re.search(r"(체크리스트|확인표)(?:는|를) 팀이 (?:만들|제작|작성)", text)
        if team:
            x.team_action = f"{team[1]} 제작은 팀이 담당했습니다."
        elif re.search(r"(?:체크리스트|확인표)(?:는|를) (?:제가|저는|직접)", text):
            x.team_action = ""
        if x.team_action:
            # A competency answer supplements the actor's actions, not the observed outcome.
            if x.result and not re.search(
                r"줄었|감소|증가|늘었|정정|건으로|수정됐", text
            ):
                a.result = x.result
            a.achievement = " ".join(filter(None, [x.team_action, a.result]))
            if a.action.startswith(x.team_action.removesuffix("습니다.") + "고 저는 "):
                a.action = a.comment
            if "전달" in text and "전달" in a.action and "전달" not in a.comment:
                a.comment = a.action
            problem = a.competencies.get(C[0])
            if problem and "원인" not in text + x.action and "원인" in problem.comment:
                problem.comment = a.comment
        previous_facts = "\n".join(
            filter(
                None,
                (
                    x.situation,
                    x.task,
                    x.team_action,
                    x.action,
                    x.result,
                    x.cause,
                    x.response,
                    x.plan,
                ),
            )
        )
        facts = "\n".join(filter(None, (previous_facts, text)))
        quantity_source = "\n".join(
            filter(
                None,
                (
                    facts,
                    f"{x.goal}{x.unit}" if x.goal else "",
                    f"{x.actual}{x.unit}" if x.actual else "",
                ),
            )
        )
        validate_quantity_grounding(a.goal, a.actual, a.unit, quantity_source)
        generated = [
            value
            for field, value in a.model_dump().items()
            if field not in ("goal", "actual", "unit") and isinstance(value, str)
        ]
        for note in a.competencies.values():
            generated += [note.reason, note.comment]
        for value in generated:
            validate(
                value,
                facts,
                previous=previous_facts,
                correction=text,
                downward=downward,
            )
        if a.action and not all(v.strip() for v in [a.comment, a.title, a.achievement]):
            a.title = a.title.strip() or "업무 수행 내역"
            a.achievement = a.achievement.strip() or a.result
            a.comment = a.comment.strip() or a.action
        if a.action and any(
            note.reason and not note.comment.strip()
            for note in a.competencies.values()
        ):
            raise ProviderError(
                "역량 문안을 만들지 못했습니다. 직접 수행한 행동을 보완해 주세요."
            )
        for attr in (
            "situation",
            "task",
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
        ):
            setattr(x, attr, getattr(a, attr))
        x.analysis = a
        return x

    def recommend_competencies(self, x):
        if not x.analysis or not x.action:
            return []
        notes = x.analysis.competencies
        return [k for k in C if k in notes and notes[k].reason]

    def generate_performance(self, x, *, stage=SELF_STAGE):
        a = x.analysis
        downward = stage in DOWNWARD_STAGES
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
        validate(
            answer.body, x.facts + " " + body, downward=stage in DOWNWARD_STAGES
        )
        return Feedback(evidence=x.action, suggestion=answer.body)

    def generate_overall(self, items, *, stage=SELF_STAGE):
        task = OVERALL + ("\n" + DOWNWARD_OVERALL if stage in DOWNWARD_STAGES else "")
        return Draft(
            body=self.ask(task, items, Message, purpose="overall", stage=stage).body
        )

    def revise_draft(self, body, facts="", instruction="", *, stage=SELF_STAGE):
        downward = stage in DOWNWARD_STAGES
        a = self.ask(
            REVISE + ("\n" + DOWNWARD_REVISE if downward else ""),
            {"draft": body, "facts": facts, "request": instruction},
            Revision,
            purpose="revision",
            stage=stage,
        )
        validate(a.reason, facts + " " + body, downward=downward)
        return Draft(body=a.body, reason=a.reason)


def create_client(config: Settings) -> MockAIClient | LLMClient:
    """실제 전송기를 만드는 유일한 곳입니다."""
    if config.live_ready:
        return LLMClient(config, httpx.HTTPTransport())
    return MockAIClient()
