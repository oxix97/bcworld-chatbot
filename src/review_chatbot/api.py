import logging
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import token_urlsafe
from time import monotonic
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from .ai.config import ProviderError, Settings
from .ai.goal_reading import copied_text
from .ai.llm import create_client
from .ai.providers import PROVIDERS
from .domain.models import (
    ALL_COMPETENCIES,
    IMPORT_SLOTS,
    STAGES,
    WRITING_ROLES,
    C,
    Goal,
    O,
    WorkLine,
    criteria,
)
from .examples import examples_for
from .services import goal_cards
from .services.review import ReviewService, RoleChangeLocked

# 앱의 INFO 로그는 서버 화면에 나오지 않아 uvicorn의 로그로 남깁니다.
server_log = logging.getLogger("uvicorn.error")
settings = Settings()


@asynccontextmanager
async def lifespan(app):
    """설정은 서버가 시작될 때만 읽습니다. 모듈을 불러오기만 하면 Mock입니다."""
    global settings
    settings = Settings.load()
    if settings.live_ready:
        server_log.info(
            "외부 AI 전송 켜짐: %s · %s · %s",
            PROVIDERS[settings.provider].label,
            settings.model,
            settings.level,
        )
    elif settings.live:
        server_log.warning(
            "AI_LIVE가 켜져 있지만 %s 설정이 없어 Mock으로 동작합니다.",
            ", ".join(settings.missing),
        )
    else:
        server_log.info("Mock으로 동작합니다. 외부로 전송하지 않습니다.")
    yield


app = FastAPI(lifespan=lifespan)
pending: set[str] = set()


@app.exception_handler(ProviderError)
async def provider_error(req, exc):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


sessions: dict[str, tuple[float, ReviewService]] = {}


class Command(BaseModel):
    key: str
    op: Literal[
        "chat",
        "role",
        "stage",
        "reference",
        "link",
        "link_all",
        "new",
        "feedback",
        "skip",
        "edit",
        "grade",
        "confirm",
        "accept",
        "overall",
        "apply",
        "keep",
        "revise",
        "import",
        "assign",
        "merge",
        "analyze",
        "group",
        "goal",
        "contribution",
        "goals_read",
        "goals",
        "sort",
        "lines",
        "leave",
        "reopen",
        "confirm_all",
        "actual",
        "extend",
    ]
    text: str = Field(default="", max_length=3000)
    source: str = ""
    # 목록 전체를 바꾸는 명령에만 보냅니다(#306).
    goals: list[Goal] | None = None
    lines: list[WorkLine] | None = None


def current(req, res, reset=False):
    now = monotonic()
    for k, (ts, _) in list(sessions.items()):
        if now - ts > 3600:
            del sessions[k]
    sid = req.cookies.get("bc_review", "")
    if sid in pending:
        raise HTTPException(
            409, "이전 요청을 처리 중입니다. 완료될 때까지 기다려 주세요."
        )
    if reset:
        sessions.pop(sid, None)
    if sid not in sessions:
        if req.method == "POST" and not reset:
            raise HTTPException(
                409,
                "세션이 만료됐습니다. 새로고침하면 작성 내용이 사라집니다. 먼저 내용을 복사하고 새 리뷰를 시작하세요.",
                headers={"X-Review-Expired": "1"},
            )
        if len(sessions) >= 100:
            raise HTTPException(503, "현재 사용자가 많습니다. 잠시 후 새로고침하세요.")
        sid = token_urlsafe()
        res.set_cookie("bc_review", sid, httponly=True, samesite="strict")
        sessions[sid] = (now, ReviewService(client=create_client(settings)))
    s = sessions[sid][1]
    sessions[sid] = (now, s)
    res.headers["Cache-Control"] = "no-store"
    return s


def view(s, notice=""):
    slots = s.r.slots
    return {
        "notice": notice,
        "review": s.r,
        "role_change_allowed": s.r.role_change_allowed,
        "stage": s.r.user.evaluation_type,
        "provider": getattr(s.ai, "provider", "mock"),
        "provider_name": getattr(s.ai, "provider_name", "Mock"),
        "model": getattr(s.ai, "last_model", "Mock AI"),
        "level": getattr(getattr(s.ai, "config", None), "level", None),
        "usage": getattr(s.ai, "usage", {}),
        "count": s.r.count,
        "criteria": criteria,
        "examples": examples_for(s.r.user.evaluation_type),
        "recommendations": {
            p: s.ai.recommend_competencies(s.r.experiences[s.r.entries[p].source])
            for p in s.confirmed(slots)
        },
        "evidence_sources": {k: s.evidence_sources(k) for k in slots + C},
        "remaining_questions": {k: s.remaining_questions(k) for k in slots + C},
        "achievement_rates": {k: s.achievement_rate(k) for k in slots + C},
        "draft_segments": {k: s.draft_segments(k) for k in slots + C},
        "overall_scope": s.overall_scope(),
        "competency_recommendations": s.competency_recommendations(),
        "imports": s.imports_view(),
        "missing_items": {k: s.missing_items(k) for k in slots},
        "pending_analysis": s.pending_analysis(),
        "pending_works": s.pending_works(),
        "goals_text": copied_text(s.r.goals),
        "cards": goal_cards.cards(s),
    }


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/api/review")
async def read(req: Request, res: Response):
    return view(current(req, res))


@app.delete("/api/review")
async def reset(req: Request, res: Response):
    return view(current(req, res, True))


@app.post("/api/review")
async def update(c: Command, req: Request, res: Response):
    s = current(req, res)
    k, op = c.key, c.op
    slots = s.r.slots
    if op == "role" and (c.text not in WRITING_ROLES or c.source):
        raise HTTPException(422, "팀원 또는 직책자 작성 역할을 선택하세요.")
    if op == "stage" and (c.text not in STAGES or c.source):
        raise HTTPException(422, "셀프 평가, 하향 1차, 하향 2차 중 평가 단계를 선택하세요.")
    if op == "assign":
        valid_key = k in IMPORT_SLOTS
    elif op in ("link_all", "confirm_all"):
        valid_key = k == ALL_COMPETENCIES
    elif op in ("goals_read", "goals", "sort", "lines"):
        # 리뷰 전체를 바꾸는 명령은 첫 성과로 보냅니다.
        valid_key = k == slots[0]
    else:
        valid_key = k in s.r.entries
    if (
        not valid_key
        or (
            c.text
            and op
            not in (
                "chat",
                "edit",
                "grade",
                "role",
                "stage",
                "reference",
                "import",
                "merge",
                "link_all",
                "goal",
                "contribution",
                "revise",
                "goals_read",
                "sort",
                "confirm_all",
                "actual",
            )
        )
        or (c.goals is not None) != (op == "goals")
        or (c.lines is not None) != (op == "lines")
        or (c.source and op not in ("link", "assign", "merge", "goal", "group", "analyze"))
        or (op == "overall" and k != O)
        or (op in ("new", "link") and k not in C)
        or (
            op in ("import", "merge", "analyze", "group", "goal", "contribution")
            and k not in slots
        )
        or (op == "link" and c.source not in slots)
        or (op in ("assign", "group") and not c.source)
        or (op == "merge" and (not c.source or not c.text.strip()))
        or (op == "grade" and c.text not in ["", *"SABCD"])
    ):
        raise HTTPException(400, "평가 항목을 확인하세요.")
    if op == "extend":
        # 시간은 current가 이미 늘렸습니다. 글은 바꾸지 않습니다.
        return view(s)
    sid = req.cookies["bc_review"]
    pending.add(sid)
    try:
        code = await run_in_threadpool(
            s.run, k, op, c.text, c.source, goals=c.goals, lines=c.lines
        )
    except RoleChangeLocked as e:
        raise HTTPException(409, str(e)) from None
    except ValidationError:
        raise HTTPException(422, "응답 형식 오류") from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        pending.discard(sid)
    if code == "MASK":
        raise HTTPException(400, s.notice or "민감정보를 제거하고 다시 입력하세요.")
    if code == "REDIRECT":
        raise HTTPException(
            400, s.notice or "직접 수행한 업무만 입력하세요. 등급은 작성자가 선택합니다."
        )
    return view(s, s.notice)


dist = Path(__file__).resolve().parents[2] / "web/dist"
if dist.exists():
    app.mount("/", StaticFiles(directory=dist, html=True))
