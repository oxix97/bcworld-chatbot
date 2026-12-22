# CLAUDE.md

이 저장소에서 작업할 때 따를 안내입니다. 사용자용 설명은 [README.md](README.md)에 있습니다.

## 프로젝트 개요

성과리뷰 작성 지원 챗봇 프로토타입입니다. 업무 경험을 대화로 받아 성과·역량·종합평가 코멘트 초안을 만들고, 사용자가 검토·정정·확정합니다. 가상 사례만 다루는 시연용이며 외부 모델로는 아무것도 전송하지 않습니다.

- 백엔드: Python 3.12, FastAPI, Pydantic v2 (`src/review_chatbot/`)
- 프론트엔드: React 19, TypeScript, Vite (`web/`)
- 기존 시연 화면: Streamlit (`app.py`, `src/review_chatbot/ui/`)
- 패키지 관리: uv (Python), npm (web)

## 명령어

```bash
# 설치
uv sync --locked
npm --prefix web ci

# 실행 (웹 + API, http://127.0.0.1:8520)
npm --prefix web run build
uv run uvicorn review_chatbot.api:app --host 127.0.0.1 --port 8520 --no-access-log

# 프론트엔드 개발 서버 (/api는 8520으로 프록시)
npm --prefix web run dev

# Streamlit 시연 화면
uv run streamlit run app.py

# 검증: 변경 후 항상 실행
uv run pytest -q
uv run ruff check .
npm --prefix web run build      # tsc --noEmit 타입 검사 포함

# 일부 테스트만
uv run pytest tests/unit/test_service.py -q
uv run pytest -k "role" -q

# KPI 검증 (출력 경로는 새 디렉터리여야 함)
uv run --offline --locked --no-sync python -m evals.kpi_eval --output /tmp/bcworld-kpi-v1
```

전체 pytest는 20초 안팎이면 끝납니다. 웹에는 별도 테스트나 lint 스크립트가 없고 `build`의 타입 검사가 유일한 자동 검증입니다.

## 아키텍처

두 화면(FastAPI + React, Streamlit)이 같은 `ReviewService`를 호출합니다. 규칙은 서비스와 `policies/`에 있고 화면은 상태를 그리기만 합니다.

```text
web/src/main.tsx ──> api.py ──┐
app.py + ui/ ─────────────────┴─> services/review.py ──> policies/  (질문·안전·근거·문체)
                                          │
                                          └─> ai/client.py (AIClient 프로토콜) ──> ai/mock.py
```

| 경로 | 역할 |
|---|---|
| `src/review_chatbot/api.py` | `GET/POST/DELETE /api/review`, `/health`. `web/dist`가 있으면 정적 파일로 제공 |
| `services/review.py` | `ReviewService.run(key, op, text, source)`이 모든 작성 명령의 진입점 |
| `domain/models.py` | `Review`, `Experience`, `Entry`(`Performance`·`Competency`·`Overall`) 모델과 항목 키 |
| `policies/safety.py` | `guard`(민감정보 → `MASK`, 등급·허위 요청 → `REDIRECT`), `validate`(생성 문안 검증) |
| `policies/grounding.py` | 생성 문안의 숫자·단위·기간을 입력 근거의 같은 항목과 대조 |
| `policies/questions.py`, `role_questions.py` | 다음에 물을 누락 항목 결정, 직책자용 맥락 질문 |
| `policies/shortfall.py`, `evidence.py` | 목표 미달 초안 구성(목표·실적 → 원인 → 대응 → 계획), 근거 출처와 남은 질문 수 |
| `policies/writing.py`, `completion.py` | 정중한 종결 어미 통일·중복 문장 제거, 확정 가능 조건 |
| `ai/mock.py` | 실행 시 실제로 쓰이는 규칙 기반 클라이언트 |
| `ai/splitter.py`, `ai/titles.py` | 붙여넣은 실적 메모를 업무별로 나누는 규칙, 성과 제목 정리 규칙 |
| `ai/gemini.py`, `ai/corrections.py` | 응답 규격 검증용 어댑터. `httpx.MockTransport`로만 동작 |
| `ai/prompts.py` | 시스템·추출·종합·수정 프롬프트와 `VERSION`(평가 리포트에 기록) |
| `storage/session.py` | Streamlit `session_state` 저장소 |
| `data/*.json` | 역량 기준, 등급 표기, 가상 사용자, 시연 예시 |
| `evals/` | 옛 평가 실행기(`runner`, `compare`, `dashboard`), 출처 검증(`provenance`), KPI 검증(`kpi_eval`, `kpi_cases`), 누적 결과표(`kpi_history`, `history/`), 블라인드 검토 화면(`review_sheet`) |

### 도메인 용어와 코드의 짧은 이름

코드가 짧은 식별자를 많이 씁니다. `domain/models.py` 기준입니다.

- `P` = `["성과 1", "성과 2"]`, `C` = `data/competencies.json`의 활성 역량 7개(`문제해결능력`, `전문성`, `커뮤니케이션`, `도전성`, `책임감`, `조직문화개선`, `Integrity`), `O` = `"종합평가"`. 이 열 개가 `Review.entries`의 키이자 API의 기본 `key`입니다. 예외로 `assign`은 `사용 안 함`도 받고, `link_all`은 `역량 전체`만 받습니다.
- `s` = `ReviewService`, `s.r` = `Review`, `e` = `Entry`, `x` = `Experience`, `k` = 항목 키.
- 평가 단계(`Stage`): `셀프 평가`, `하향 1차`, `하향 2차`. 하향 단계는 `직책자` 역할에서만 고를 수 있고, 질문과 초안은 피평가자 관찰 기준으로 씁니다.
- `Experience`는 STAR(`situation`, `task`, `action`, `result`)와 `team_action`, 목표 미달 정보(`goal`, `actual`, `unit`, `cause`, `response`, `plan`)를 담는 업무 사례입니다. 여러 `Entry`가 `source`로 같은 사례 ID를 참조할 수 있습니다.
- 행동 코드(`Action`): `ASK`, `DRAFT`, `PARTIAL`, `REVISE`, `FEEDBACK`, `MASK`, `REDIRECT`.
- 확인 상태(`Status`): `EDITING`, `CONFIRMED`, `NEEDS_REVIEW`. 본문 상태(`Quality`): `EMPTY`, `PARTIAL`, `SUFFICIENT`. 둘은 서로 독립입니다.

### 꼭 알아야 할 동작

- `ReviewService.run`은 리뷰의 깊은 복사본에서 `change`를 실행하고 성공했을 때만 교체합니다. 예외가 나면 기존 상태가 그대로 남으므로, 이 구조를 우회해 `self.r`을 직접 고치지 않습니다.
- 추가 질문은 사례당 최대 3번입니다(`Experience.asked`, `max_length=3`). 같은 사례를 다른 항목에서 재사용해도 횟수를 공유합니다.
- 사례가 바뀌면 `invalidate`가 그 사례를 참조하는 확정 항목과 종합평가를 `NEEDS_REVIEW`로 돌립니다.
- 사용자가 직접 편집한 본문(`edited=True`)은 덮어쓰지 않고 새 문안을 `proposal`에 둡니다. `apply`·`keep`으로만 정리됩니다.
- 생성된 제목·본문·실적·피드백·질문은 모두 `safety.validate`를 거칩니다. 근거에 없는 수치, 관찰되지 않은 감소, 등급 표현이 있으면 `ValueError`로 거절합니다.
- API 세션은 프로세스 메모리의 `sessions` 딕셔너리입니다. `bc_review` 쿠키로 구분하고, 1시간 미사용 시 만료, 최대 100개, 같은 세션의 동시 요청은 `409`입니다. 워커를 여러 개 띄우면 세션이 깨집니다.
- `api.py`는 `Settings()`(기본값)를 쓰므로 `.env`를 읽지 않습니다. `Settings.load()`는 테스트에서만 호출됩니다.
- 웹은 `data/grades.json`과 `data/demo_examples.json`을 직접 import합니다. `web/`만 따로 떼어 빌드할 수 없습니다.
- Vite `preview` 모드에서는 `web/src/preview.json`을 읽고 POST를 막습니다.

## 지켜야 할 경계

아래는 테스트가 강제하는 정책입니다. 요청받지 않았다면 완화하지 말고, 바꿔야 한다면 먼저 사용자에게 확인합니다.

1. **외부 모델 전송 금지.** `ai/config.py`의 `create_client`는 설정과 무관하게 `MockAIClient`를 반환합니다. `GeminiAIClient`는 `httpx.MockTransport`가 아니면 초기화와 요청 모두에서 `ProviderError`를 냅니다. `evals.runner --live`와 `evals.compare --live`는 즉시 종료합니다. 환경변수나 플래그로 이 경계를 여는 코드를 추가하지 않습니다. (`tests/integration/test_privacy_boundary.py`, `test_gemini.py`, [docs/gemini.md](docs/gemini.md))
2. **가상 데이터만 사용.** 실제 직원·거래처·조직 식별정보, 평가 원문, 이를 마스킹한 문장을 코드·테스트·문서·예시에 넣지 않습니다. 새 예시는 완전히 지어낸 가상 사례로 씁니다.
3. **시연 예시는 해시로 고정.** `data/demo_examples.json`을 고치면 `evals/provenance.json`의 `demo_examples.sha256`도 함께 갱신해야 합니다. 예시 개수(성과 1: 4개, 성과 2: 2개)와 첫 문장의 "가상" 표기도 테스트 대상입니다. (`tests/test_demo_data_boundary.py`)
4. **옛 평가 세트는 격리.** `evals/datasets/*.jsonl`은 `pending_provenance` 상태라 Mock으로도 실행되지 않습니다. 파일을 수정하거나 상태를 `verified_synthetic`으로 바꾸지 않습니다. 새 평가는 `evals/kpi_cases.py`의 합성 사례를 씁니다.
5. **컨테이너에 들어가는 데이터는 네 개.** `Dockerfile`의 `COPY data/...`와 `.dockerignore`의 `!data/...` 목록은 `competencies.json`, `demo_examples.json`, `grades.json`, `user.json`과 정확히 일치해야 합니다. `data/`에 파일을 추가하면 두 곳과 테스트를 함께 봅니다.
6. **챗봇은 등급을 판정하지 않습니다.** 등급(`S`~`D`)은 사용자만 선택합니다. 생성 문안·피드백에 등급 추천이나 판정 표현을 넣는 변경을 하지 않습니다. 역량 항목의 `D`는 화면에서 `개선필요`로, 그 외에는 `미흡`으로 표시하되 저장 코드는 `D` 그대로입니다. ([docs/evaluation.md](docs/evaluation.md))
7. **시연 범위 문구 유지.** Streamlit 첫 화면의 "시연 범위 안내"(사내 계정 인증, 현재 화면 세션, 외부 DB, Lemonbase, Works, 실제 평가 제출)와 최종 검토의 "실제 평가 제출이 아닙니다"는 테스트가 확인합니다. 저장·제출·가입으로 오해할 문구를 추가하지 않습니다. (`tests/integration/test_demo_scope.py`)
8. **`web/src/preview.json`에 예시를 넣지 않습니다.** `examples`는 비워 둡니다.
9. **로그에 입력·응답 본문·키를 남기지 않습니다.** uvicorn은 `--no-access-log`로 실행합니다.

## 작업 방식

- 기본 브랜치는 `develop`입니다. 브랜치 이름은 `feature/#<이슈번호>-<요약>`, `fix/#<이슈번호>-<요약>` 형식이고 PR로 병합합니다(#25 이전 브랜치는 `#` 없이 `feature/23-...` 형식). 이슈는 `.github/ISSUE_TEMPLATE/`의 버그·기능 템플릿, PR은 PR 템플릿을 채워 작성합니다.
- 커밋 메시지는 `feat:`, `fix:`, `test:`, `docs:` 접두사 뒤에 한국어 요약을 씁니다. 기존 이력은 한 변경을 코드·테스트·문서 커밋으로 나눕니다.
- PR은 [.github/PULL_REQUEST_TEMPLATE.md](.github/PULL_REQUEST_TEMPLATE.md)의 체크리스트(테스트 기록, 문서 갱신, 실제 직원 정보·시크릿 미포함)를 따릅니다.
- 동작을 바꾸면 테스트를 함께 추가합니다. 서비스 규칙은 `tests/unit/test_service.py`, API·화면 흐름은 `tests/integration/`에 둡니다. 테스트는 `tests/conftest.py`가 설정을 기본값으로 되돌리고 세션을 비운 상태에서 시작합니다.
- 사용자에게 보이는 문구, API 오류 메시지, 문서는 한국어로 씁니다. 생성 문안은 "했습니다." 같은 정중한 서술형으로 끝냅니다.
- 기존 코드는 짧고 밀도가 높습니다. 새 추상화나 의존성을 늘리기보다 기존 모듈과 이름 규칙에 맞춥니다.
- 사용자 화면이나 API 응답이 달라지면 README와 `docs/`의 해당 문서를 같은 변경에서 고칩니다.

## 추적되지 않는 로컬 파일

`.gitignore`가 다음을 저장소에서 제외합니다. 로컬에는 있어도 커밋 대상이 아니며, 공개 문서(README, 이 파일, 추적되는 `docs/` 문서)에서 링크하거나 내용을 옮겨 적지 않습니다.

- `.env`, `private/`, `deploy/`, `scripts/`, `.streamlit/`, `compose.yaml`, `web/vercel.json`
- `requirements.md`, `today.md`, `output/`, `outputs/`, `evals/baseline/`, `evals/*.json`(`provenance.json` 제외)
- `docs/` 중 `core-features-spec.md`, `evaluation.md`, `gemini.md`, `interview-questionnaire.md`, `kpi-validation.md`, `tech-debt.md`, `testing-strategy.md`, `user-guide.md`를 뺀 나머지(설계 기록, 리허설 결과)

로컬 `docs/`의 `ai.md`, `features.md`, `data.md`, `prompts.md`, `scenarios.md`는 질문 전략, 인수 조건, 상태 전이, 시연 대본의 설계 배경을 담고 있어 동작 의도를 확인할 때 참고할 수 있습니다. 다만 초기 설계 기록이라 현재 코드와 다를 수 있으니 코드와 테스트를 우선합니다.

## 배포

- 웹: Vercel이 저장소 루트에서 [vercel.json](vercel.json)대로 `web`을 빌드해 `web/dist`를 제공하고, `/api/review`만 운영 API로 전달합니다. Git 연동 자동 배포는 `main`에서만 실행되고 `develop`과 작업 브랜치는 배포하지 않습니다. 수동으로 만든 Preview도 운영 API를 향하므로 Preview에서 API를 호출하는 검증은 하지 않습니다.
- API: [Dockerfile](Dockerfile) 이미지가 uvicorn 단일 프로세스를 8520 포트로 실행합니다. 이미지에는 웹 정적 파일이 없습니다.
- 배포, 원격 push, 운영 설정 변경은 사용자가 명시적으로 요청했을 때만 합니다.
