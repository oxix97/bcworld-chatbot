# 성과리뷰 작성 지원 챗봇

업무 경험을 대화로 정리하고 성과·역량·종합 평가 코멘트의 초안을 작성하도록 돕는 프로토타입입니다. 사용자가 질문에 답하며 근거를 보완하고, 생성된 문안을 직접 검토·수정한 뒤 확정할 수 있습니다.

> **프로토타입 안내**  
> 가상 사례를 이용한 시연 및 검증용 프로젝트입니다. 실제 직원·거래처·조직 식별정보, 평가 원문과 이를 마스킹한 문장은 입력하지 마세요. 완전히 가상으로 만든 사례만 사용하세요. 생성된 문안의 사실 여부와 최종 평가는 사용자가 확인해야 합니다.

## 써 보기

설치 없이 [bcworldchatbot.com](https://bcworldchatbot.com)에서 바로 써 볼 수 있습니다. 완전히 가상으로 만든 사례만 입력하세요. 화면별 사용법은 [중간발표 사용 가이드](docs/user-guide.md)에 있습니다.

코드를 고치거나 테스트하려면 [개발·테스트](#개발테스트)를 따라 로컬에서 실행합니다.

## 주요 기능

- **대화형 성과 정리:** 질문에 답하면 본인의 행동과 결과를 나누어 정리합니다.
- **실적 메모 일괄 입력:** 메모를 한 번 붙여넣으면 업무별로 나누어 성과에 배정합니다. 배정을 바꾸거나 업무를 합칠 수 있습니다. AI를 켠 서버에서는 메모에 `목표: …`처럼 목표를 적으면 목표 하나를 성과 하나로 정리하고, 원문과 AI가 정리한 문장을 나란히 보여 주며 초안에 넣지 못한 내용을 알립니다(이 성과에는 다른 업무를 합칠 수 없습니다).
- **목표 미달 작성 안내:** 실적이 목표에 못 미치면 원인, 대응, 개선 계획을 차례로 묻고 그 순서로 초안을 만듭니다.
- **역량·종합평가 초안:** 확정한 성과를 역량에 연결해 역량 코멘트를 만들고, 이를 모아 종합 코멘트를 만듭니다.
- **하향 평가:** 직책자는 관찰한 피평가자의 업무로 하향 1차·2차 평가 코멘트를 작성할 수 있습니다.
- **직접 편집과 정정:** 초안을 직접 고치고, 역할이나 수치 같은 근거를 정정할 수 있습니다.

## 작성 흐름

한 번의 작성은 성과 2건, 역량 7개, 종합평가 1건으로 모두 10개 항목입니다.

| 단계 | 하는 일 |
|---|---|
| 1. 경험 입력 | 기존 실적 메모를 붙여넣거나 AI와 대화하며 업무 경험을 입력합니다. |
| 2. 성과 정리 | 부족한 내용에만 답하고 성과 초안을 고쳐 확정합니다. 연결 목표와 기여를 더 적거나, 목표가 같은 업무를 한 성과에 3건까지 묶을 수 있습니다. |
| 3. 역량 정리 | 확정한 성과를 역량에 연결하고, 근거가 부족하면 추가 질문에 답합니다. |
| 4. 종합평가 | 확정한 항목으로 종합 코멘트를 만듭니다. 빠진 항목이 있으면 임시 요약으로 표시합니다. |
| 5. 최종 검토 | 남은 항목을 확인하고 완성한 문안을 복사합니다. |

역량은 문제해결능력, 전문성, 커뮤니케이션, 도전성, 책임감, 조직문화개선, Integrity입니다. 역량별 행동 기준은 [가상 예시](data/competencies.json)이며 공식 확인 전입니다.

하향 평가도 단계와 항목은 같습니다. 질문과 초안의 주어가 피평가자로 바뀌고, 하향 2차에서는 1차 의견을 참고 자료로 볼 수 있습니다. 화면별 사용법과 시연 순서는 [중간발표 사용 가이드](docs/user-guide.md)에 있습니다.

## 지키는 원칙

- **기본 설정은 외부 모델로 보내지 않습니다.** 로컬 Mock으로 동작하며, [전송 조건](docs/external-ai.md)을 모두 설정한 서버만 OpenAI로 보냅니다. 공개 사이트는 2026-12-27부터 전송을 켜서, 입력한 내용이 OpenAI로 전송됩니다.
- **등급은 사람이 고릅니다.** AI는 등급을 추천하거나 판정하지 않습니다.
- **입력한 근거로만 씁니다.** 초안의 숫자, 단위, 기간을 입력한 근거와 대조하고, 근거를 찾지 못하면 거절합니다. 모든 의미 오류를 자동으로 가려내지는 못합니다.
- **먼저 걸러냅니다.** 이름과 전화번호는 빼고 읽은 뒤 몇 개를 뺐는지 알립니다. 그 밖의 민감정보, 등급 요청, 허위 작성 요청이 감지되면 초안을 만들기 전에 막습니다. 성과리뷰와 관련 없는 질문이나 규칙을 무시하라는 요청에는 답하지 않고 이유를 알립니다.
- **질문을 줄입니다.** 한 번에 한 가지씩, 사례당 최대 세 번까지만 묻습니다.
- **근거가 바뀌면 다시 확인합니다.** 연결된 문안과 종합평가를 재검토 상태로 되돌립니다.

## 현재 한계

- **권한과 조직:** 사내 계정, 실제 조직, 평가 배정, 열람 권한을 확인하지 않습니다. 역할과 평가 단계는 시연용 선택값이며, 조직 명칭은 공식 자료가 확보될 때까지 다루지 않습니다. 피평가자는 "피평가자"로만 부르고 이름과 사번을 받지 않습니다.
- **보관:** 외부 DB나 영구 저장이 없고 작성 내용은 서버 메모리에만 있습니다. 웹은 같은 브라우저에서 새로고침하면 이어서 볼 수 있지만, 마지막 접근 후 1시간이 지나거나 새 리뷰를 시작하거나 서버를 재시작하면 복구할 수 없습니다. 만료 안내가 나오면 새로고침하기 전에 화면의 문안을 복사하세요.
- **민감정보 탐지:** 제한적인 패턴 검사라 모든 개인정보를 찾아내지 못합니다. 직급 앞에 적지 않은 이름, 주소, 생년월일, 표시하지 않은 회사 기밀은 찾지 못합니다([찾는 기준](docs/api.md#금지-정보)).
- **무관한 요청:** 정해 둔 주제와 표현으로 찾으므로 모두 가려내지는 못합니다. 놓친 질문에는 업무를 되묻습니다([찾는 기준](docs/api.md#무관한-요청)).
- **문안의 정확성:** 생성된 문안은 사실과 다를 수 있어 사용자가 검토해야 합니다.
- **외부 연동:** Lemonbase·Works 연동과 실제 평가 제출은 제공하지 않습니다. 화면의 작성 완료는 내부 검토 상태입니다.

## 기술 구성

| 영역 | 기술 |
|---|---|
| 프론트엔드 | React, TypeScript, Vite |
| 백엔드 | Python 3.12, FastAPI |
| 모델 연동 | 로컬 Mock, OpenAI 연결부 |
| 테스트 | pytest, Ruff, mypy, Vitest |

## 프로젝트 구조

```text
.
├── src/review_chatbot/
│   ├── api.py                  # FastAPI 앱 (/api/review, /health, web/dist 정적 제공)
│   ├── services/review.py      # 작성 흐름을 조율하는 ReviewService
│   ├── domain/                 # Pydantic 모델과 상태 코드
│   ├── policies/               # 질문 선택, 민감정보·등급 요청 차단, 수치 근거 대조, 문체 정리
│   └── ai/                     # 모델 인터페이스, Mock, 공통 클라이언트, providers/(제공자별 요청·응답 변환), 프롬프트
├── web/                        # React + Vite 프론트엔드 (빌드 결과는 web/dist)
├── data/                       # 역량 기준, 등급 표기, 가상 사용자, 시연 예시
├── evals/                      # 평가 실행기, 출처 기록, KPI 검증 도구
├── tests/                      # pytest 단위·통합 테스트
├── docs/                       # 사용 가이드, API, 기능 명세, 평가·테스트 문서
├── .github/                    # CI, PR 규칙 검사, 웹 운영 배포, 이슈·PR 템플릿
├── Dockerfile                  # API 서버 이미지
└── vercel.json                 # 정적 웹 배포와 /api/review 전달 설정
```

## 개발·테스트

개발과 기능 테스트는 로컬에서 합니다. 로컬 서버는 운영 서버와 분리되어 있어 운영에 영향을 주지 않습니다. 로컬에서도 가상 사례만 입력하세요.

**필요 환경:** [uv](https://docs.astral.sh/uv/), Node.js 22. Python 3.12가 없으면 `uv`가 내려받습니다.

### 처음 한 번

프로젝트 디렉터리에서 실행합니다. 의존성이 바뀌었을 때도 다시 실행합니다.

```bash
uv sync --locked
npm --prefix web ci
npm --prefix web run build
```

### 실행

```bash
uv run uvicorn review_chatbot.api:app --host 127.0.0.1 --port 8520 --no-access-log
```

브라우저에서 `http://127.0.0.1:8520/`에 접속합니다. API 문서는 `http://127.0.0.1:8520/docs`에서 확인할 수 있습니다.

- 키 없이 로컬 Mock으로 동작합니다. 외부 모델은 [환경 변수](#환경-변수) 세 가지를 모두 설정했을 때만 켜집니다.
- 화면이 나오지 않고 404가 뜨면 웹을 빌드한 뒤 서버를 다시 시작합니다. 서버는 시작할 때 `web/dist`가 있어야 화면을 제공합니다.
- Python 코드를 고치면 서버를 다시 시작합니다.
- `Ctrl+C`로 종료합니다. 종료하면 작성 내용이 사라집니다.

### 화면 개발

API 서버를 실행한 상태에서 별도 터미널을 열고 다음 명령을 실행한 뒤 `http://localhost:5173/`에 접속합니다. 화면 코드를 고치면 바로 반영됩니다.

```bash
npm --prefix web run dev
```

목표를 먼저 적는 새 화면(#307)은 아직 만드는 중이라 주소에 `?ui=goal`을 붙였을 때만 열립니다. 시작, 목표와 한 일, 성과, 역량, 종합과 복사 화면을 모두 만들었고, 목표와 한 일 화면부터는 서버의 새 명령이 합쳐진 뒤에 동작합니다. 붙이지 않으면 지금 화면이 그대로 열립니다.

### 개발 주소

[bcworldchatbot.vercel.app](https://bcworldchatbot.vercel.app)은 `main`에 병합한 화면과 기능을 운영에 배포하기 전에 써 보는 주소이며 로그인 없이 열립니다. 이 주소의 API 요청만 운영과 따로 띄운 시험용 서버로 갑니다. 시험용 서버도 키가 있으면 입력한 내용을 OpenAI로 보내므로 가상 사례만 넣습니다. 서버를 올리는 방법은 [Vercel 배포](#vercel-배포)의 시험용 API 항목을 봅니다.

실제 AI를 쓰는 서버에 연결하면 화면 위쪽 모델 이름 옆에 이번 응답 시간과 총 시간이 보입니다. 응답 시간은 요청을 보낸 뒤 응답을 모두 받을 때까지 걸린 시간이고, 총 시간은 화면을 연 뒤의 응답 시간을 모두 더한 값입니다. 누르면 작업별로 걸린 시간, AI를 기다린 시간, AI 호출 횟수가 최근 10건까지 보입니다. 새로고침하면 사라집니다. 개발 중에만 쓰는 임시 표시입니다(#309).

### 환경 변수

설정이 없으면 Mock이므로 `.env` 없이 실행할 수 있습니다. 아래 세 가지가 모두 있을 때만 OpenAI로 전송합니다. 값은 [.env.example](.env.example)을 참고해 프로젝트 최상위의 `.env`나 환경변수에 넣고, 서버를 다시 시작합니다.

- `AI_LIVE=true`
- `AI_PROVIDER=openai`
- `OPENAI_API_KEY`: 결제가 연결된 키. `.env`에만 넣고 저장소, 이슈, 채팅에 적지 않습니다.

| 변수 | 기본값 | 내용 |
|---|---|---|
| `AI_MODEL` | `gpt-6.1-terra` | 사용할 모델 |
| `AI_FALLBACK_MODEL` | 없음 | 요청이 많다는 응답(429)을 받으면 한 번 바꿔 시도할 모델 |
| `AI_THINKING_LEVEL` | `medium` | 추론 수준(`minimal`, `low`, `medium`, `high`) |
| `AI_TIMEOUT_SECONDS` | `20` | 재시도와 대기를 포함한 전체 제한 시간 |
| `AI_MAX_RETRIES` | `2` | 다시 시도하는 횟수(0~3) |
| `AI_SESSION_LIMIT` | `40` | 리뷰 하나에서 보낼 수 있는 요청 수 |
| `AI_DAILY_LIMIT` | `500` | 서버 전체에서 하루(한국 시간)에 보낼 수 있는 요청 수 |
| `EMBEDDING_PROVIDER` | 비움 | 비슷한 사례를 찾을 때 쓸 제공자(`openai`). 아직 작성 기능에 연결되지 않았습니다 |
| `EMBEDDING_MODEL` | `text-embedding-3-large` | 임베딩 모델 |

OpenAI에서 여섯 가지 작업의 답변을 모두 받았지만 일부는 앱의 검사가 거절했습니다(2026-12-24, 검사를 바꾼 #231 이전 결과). 확인한 결과와 켜는 방법, OpenAI에 남는 기록, 한도의 범위는 [외부 AI 연결과 검증](docs/external-ai.md)을 먼저 읽으세요.

### 검색용 DB (개발)

비슷한 가상 사례를 찾는 데 쓸 PostgreSQL(pgvector)입니다. 아직 작성 기능에 연결되지 않아 앱을 실행하는 데는 필요 없습니다.

```bash
docker compose -f compose.dev.yaml up -d --wait
export RAG_TEST_DATABASE_URL=postgresql://rag:rag-dev-only@127.0.0.1:5433/rag
uv run pytest -q tests/integration/test_rag_store.py tests/integration/test_rag_ingest.py tests/integration/test_rag_search.py
```

- `docker compose -f compose.dev.yaml down`으로 끕니다. 뒤에 `-v`를 붙이면 저장한 색인도 지웁니다.
- 앱의 설정은 `RAG_ENABLED`(기본 `false`)와 `RAG_DATABASE_URL`입니다. 둘 다 있을 때만 연결하며, 주소에는 비밀번호가 들어 있으므로 `.env`에만 넣습니다.
- 표에는 검수한 가상 사례만 넣고 사용자가 쓴 글은 넣지 않습니다.

승인된 사례는 다음 명령으로 색인합니다. `--apply`가 없으면 건수와 빠진 설정만 보여 주고, 아무것도 보내거나 저장하지 않습니다.

```bash
uv run python -m review_chatbot.rag.ingest          # 미리 보기
uv run python -m review_chatbot.rag.ingest --apply  # 임베딩을 보내고 저장
```

- `--apply`에는 `RAG_DATABASE_URL`, `AI_LIVE=true`, `EMBEDDING_PROVIDER`, `OPENAI_API_KEY`가 필요합니다. 앱의 검색을 켜기 전에 준비할 수 있도록 `RAG_ENABLED` 없이도 실행됩니다.
- `--apply`는 승인된 사례의 본문을 OpenAI로 보내고, 색인 전체를 한 번에 바꿉니다. 실패하면 이전 색인을 그대로 씁니다.
- 사례의 승인 상태나 임베딩 모델을 바꾸면 다시 색인해야 반영됩니다. 승인된 사례가 0건이면 `--apply`는 임베딩을 보내지 않고 색인을 비웁니다. 이때는 `RAG_DATABASE_URL`만 있으면 됩니다.

### Docker

```bash
docker build -t review-chatbot .
docker run --rm -p 127.0.0.1:8520:8520 review-chatbot
```

이미지에는 API 서버와 `data/`의 JSON 네 개만 들어갑니다. 웹 정적 파일은 포함하지 않으며 `http://127.0.0.1:8520/health`로 상태를 확인합니다.

## API

| 메서드 | 경로 | 설명 |
|---|---|---|
| `GET` | `/health` | 상태 확인 |
| `GET` | `/api/review` | 현재 세션의 리뷰 조회. 세션이 없으면 새로 만듭니다. |
| `POST` | `/api/review` | 작성 명령 실행 |
| `DELETE` | `/api/review` | 세션을 초기화하고 새 리뷰를 시작합니다. |

명령별 요청 값, 응답 필드, 오류 코드, 화면이 응답을 표시하는 규칙은 [API와 화면 연결 규칙](docs/api.md)에 있습니다.

## Vercel 배포

프로젝트 루트는 저장소 최상위로 설정합니다. 웹이 공용 파일 `data/grades.json`을 참조하므로 `web`만 지정하면 빌드에 실패합니다. [vercel.json](vercel.json)은 `web`을 빌드해 `web/dist`만 제공하고, `/api/review`만 운영 리뷰 API로 전달합니다. 주소가 `bcworldchatbot.vercel.app`이면 시험용 API로 전달합니다. 같은 경로의 Dashboard Routing Rule은 추가하지 않습니다.

- **브랜치(#149):** 개발 PR은 `develop`에 병합하고 [CI](.github/workflows/ci.yml)(`pytest`, `ruff`, `mypy`, 웹 테스트와 빌드)로 검증합니다. 운영에 낼 변경은 `develop`을 `main`에 반영하는 PR로 모읍니다. `main`에 병합하면 Vercel 배포가 하나 만들어지지만 운영 주소는 바뀌지 않습니다.
- **웹 운영 배포(#170):** `main`의 커밋에 `production-`으로 시작하는 태그를 붙여 push하면 [GitHub Actions](.github/workflows/production-tag.yml)가 운영에 배포합니다. 태그 이름은 `production-YYYY-MM-DD`로 쓰고, 같은 날 다시 배포하면 뒤에 `-2`, `-3`을 붙입니다.

  ```bash
  git fetch origin
  git tag production-YYYY-MM-DD origin/main
  git push origin refs/tags/production-YYYY-MM-DD
  ```

- **웹 되돌리기:** 급하면 정상이던 `main` 커밋에 새 태그(`git tag production-YYYY-MM-DD-2 <커밋>`)를 붙여 push하고, 코드는 `develop`에서 고쳐 다시 반영합니다. `main`에서 반영 PR을 Revert하면 다음에 `develop`을 반영해도 그 변경이 돌아오지 않으므로, Revert했다면 그 Revert를 먼저 되돌립니다.
- **백엔드 API:** 태그로 배포되지 않습니다. Google Cloud 서울 리전의 VM 한 대에 운영용(`api-prod`)과 시험용(`api-test`) 컨테이너를 따로 띄우고, `/health`와 `/api/review`만 엽니다. VM의 시작 스크립트(메타데이터 `startup-script`)가 `PROD_SHA`와 `TEST_SHA`에 적은 커밋으로 이미지를 만들어 Docker Compose로 실행합니다. 백엔드가 바뀌면 해당 값을 새 커밋으로 고치고 서버에서 `sudo google_metadata_script_runner startup`을 실행합니다. 바뀐 컨테이너만 다시 뜨며, 그 컨테이너에서 작성 중이던 내용은 사라집니다. 웹과 함께 배포할 때는 백엔드를 먼저 올립니다.
- **OpenAI 키:** VM의 `/opt/bcworldchatbot/openai.env`에만 두고 두 컨테이너가 함께 씁니다. 이 파일이 있으면 OpenAI로 보내고, 없으면 Mock으로 동작합니다. 키를 바꾸면 위 명령을 다시 실행합니다.
- **시험용 API:** `main`에 병합해도 자동으로 바뀌지 않으므로 운영에 내기 전에 먼저 새 커밋으로 올려 확인합니다. 세션과 하루 호출 한도는 운영과 따로 셉니다.
- **배포 전 확인:** `npm --prefix web ci`와 `npm --prefix web run build`를 실행하고 `web/dist/index.html`과 참조된 `/assets/` 파일이 있는지 봅니다.
- **Preview:** `git.deploymentEnabled`는 `main`만 켜 두었지만 작업 브랜치에도 Preview가 만들어질 수 있습니다(2026-12-22 확인). `bcworldchatbot.vercel.app`이 아닌 Preview 주소는 운영 API를 향하고 `GET /api/review`만으로 세션이 생기므로, 정적 HTML과 번들만 확인하고 앱의 자동 초기 요청을 포함해 운영 API를 호출하지 않습니다. 세션 유지·작성·초기화는 모의 API나 격리된 스테이징에서 가상 데이터로 검증합니다.

## 테스트와 평가

```bash
uv run pytest -q
uv run ruff check .
uv run mypy
npm --prefix web test
npm --prefix web run build
```

특정 파일이나 테스트만 실행할 수도 있습니다. 핵심 기능 통합테스트는 이름의 `F1`·`F2`·`F3`로 기능별 결과를 봅니다. 다른 파일의 테스트가 함께 걸리지 않도록 파일 경로를 같이 지정합니다.

```bash
uv run pytest tests/unit/test_service.py -q
uv run pytest -k "role" -q
uv run pytest tests/integration/test_core_flows.py -k F1 -q
```

테스트는 외부 모델에 연결하지 않습니다. 합성 사례로 응답 시간·완료율·적절성을 측정하는 방법, 하향 평가 시나리오 테스트, 누적 결과표 명령은 [KPI 검증 설계](docs/kpi-validation.md)에 있습니다.

시연은 새로 작성한 [합성 예시](data/demo_examples.json)만 표시합니다. 기존 평가 세트는 [출처 기록](evals/provenance.json)에 검증 대기로 표시되어 있으며, 출처가 확인될 때까지 Mock과 외부 모델 평가 모두 실행하지 않습니다. 구분 기준은 [평가 범위](docs/evaluation.md)를 참고하세요.

## 문서

- [중간발표 사용 가이드](docs/user-guide.md): 셀프·하향 평가 시연 순서와 화면 사용법, 역량별 가상 행동 기준
- [핵심 기능 F1~F3 정의와 기능 명세 15개 대조표](docs/core-features-spec.md): 기능별 구현 위치와 테스트
- [API와 화면 연결 규칙](docs/api.md): 요청, 응답, 오류, 입력 처리와 화면 표시 규칙
- [평가 범위](docs/evaluation.md): 등급 표기, 역할별 작성 경로, 시연·평가 검증 경계
- [KPI 검증 설계](docs/kpi-validation.md): 합성 평가 세트, 판정 기준, 블라인드 검토 절차
- [테스트 전략](docs/testing-strategy.md): 계층별 테스트 현황과 커버리지 점검 기준
- [외부 AI 연결과 검증](docs/external-ai.md): 외부 모델 전송을 켜는 조건, 한도, 검증 방법
- [기술 부채 점검](docs/tech-debt.md): 개발 속도·위험 기준 점검 결과
- [현업 실무자 인터뷰 질문지](docs/interview-questionnaire.md): 작성 흐름 개선을 위한 사전 인터뷰 질문
