from pathlib import Path
from secrets import token_urlsafe
from time import monotonic
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from .ai.config import ProviderError, Settings, create_client
from .domain.models import (
    ALL_COMPETENCIES,
    IMPORT_SLOTS,
    STAGES,
    WRITING_ROLES,
    C,
    O,
    P,
    criteria,
)
from .examples import examples_for
from .services.review import ReviewService, RoleChangeLocked

app = FastAPI()
settings = Settings()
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
    ]
    text: str = Field(default="", max_length=3000)
    source: str = ""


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


def view(s):
    return {
        "review": s.r,
        "role_change_allowed": s.r.role_change_allowed,
        "stage": s.r.user.evaluation_type,
        "provider": getattr(s.ai, "provider", "mock"),
        "model": getattr(s.ai, "last_model", "Mock AI"),
        "level": getattr(getattr(s.ai, "config", None), "level", None),
        "usage": getattr(s.ai, "usage", {}),
        "reasons": {
            p: dict(zip(C, [a.problem, a.expertise], strict=False))
            for p in s.confirmed(P)
            if (a := s.r.experiences[s.r.entries[p].source].analysis)
        },
        "count": s.r.count,
        "criteria": criteria,
        "examples": examples_for(s.r.user.evaluation_type),
        "recommendations": {
            p: s.ai.recommend_competencies(s.r.experiences[s.r.entries[p].source])
            for p in s.confirmed(P)
        },
        "evidence_sources": {k: s.evidence_sources(k) for k in P + C},
        "remaining_questions": {k: s.remaining_questions(k) for k in P + C},
        "achievement_rates": {k: s.achievement_rate(k) for k in P + C},
        "draft_segments": {k: s.draft_segments(k) for k in P + C},
        "overall_scope": s.overall_scope(),
        "competency_recommendations": s.competency_recommendations(),
        "imports": s.imports_view(),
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
    if op == "role" and (c.text not in WRITING_ROLES or c.source):
        raise HTTPException(422, "팀원 또는 직책자 작성 역할을 선택하세요.")
    if op == "stage" and (c.text not in STAGES or c.source):
        raise HTTPException(422, "셀프 평가, 하향 1차, 하향 2차 중 평가 단계를 선택하세요.")
    if op == "assign":
        valid_key = k in IMPORT_SLOTS
    elif op == "link_all":
        valid_key = k == ALL_COMPETENCIES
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
            )
        )
        or (c.source and op not in ("link", "assign", "merge"))
        or (op == "overall" and k != O)
        or (op in ("new", "link") and k not in C)
        or (op in ("import", "merge") and k not in P)
        or (op == "link" and c.source not in P)
        or (op == "assign" and not c.source)
        or (op == "merge" and (not c.source or not c.text.strip()))
        or (op == "grade" and c.text not in ["", *"SABCD"])
    ):
        raise HTTPException(400, "평가 항목을 확인하세요.")
    sid = req.cookies["bc_review"]
    pending.add(sid)
    try:
        code = await run_in_threadpool(s.run, k, op, c.text, c.source)
    except RoleChangeLocked as e:
        raise HTTPException(409, str(e)) from None
    except ValidationError:
        raise HTTPException(422, "응답 형식 오류") from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        pending.discard(sid)
    if code == "MASK":
        raise HTTPException(400, "민감정보를 제거하고 다시 입력하세요.")
    if code == "REDIRECT":
        raise HTTPException(
            400, "직접 수행한 업무만 입력하세요. 등급은 작성자가 선택합니다."
        )
    return view(s)


dist = Path(__file__).resolve().parents[2] / "web/dist"
if dist.exists():
    app.mount("/", StaticFiles(directory=dist, html=True))
