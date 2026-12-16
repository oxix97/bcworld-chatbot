# 성과리뷰 작성 지원 챗봇

업무 경험을 대화로 정리하고 성과·역량·종합 평가 코멘트의 초안을 작성하도록 돕는 프로토타입입니다. 사용자가 질문에 답하며 근거를 보완하고, 생성된 문안을 직접 검토·수정한 뒤 확정할 수 있습니다.

> **프로토타입 안내**  
> 가상 사례를 이용한 시연 및 검증용 프로젝트입니다. 실제 인사평가 데이터나 개인정보는 입력하지 마세요. 생성된 문안의 사실 여부와 최종 평가는 사용자가 확인해야 합니다.

## 주요 기능

- **대화형 성과 정리:** 업무 경험에 관한 질문과 답변을 바탕으로 개인의 행동과 결과를 정리합니다.
- **역량 및 종합평가 초안:** 성과 사례를 활용해 역량 코멘트와 종합 코멘트를 작성합니다.
- **직접 편집과 정정:** 사용자가 초안을 수정하고, 역할이나 수치 등 근거를 정정할 수 있습니다.
- **Mock 및 Gemini 모드:** 기본 Mock 모드는 외부 모델 호출 없이 동작하며, 환경 설정을 통해 Gemini를 사용할 수 있습니다.
- **가상 사례 기반 평가:** 정해진 사례로 행동 유형, 질문 상한 등 일부 구조적 조건을 점검합니다.

## 기술 구성

| 영역 | 기술 |
|---|---|
| 프론트엔드 | React, TypeScript, Vite |
| 백엔드 | Python 3.12, FastAPI |
| 기존 시연 화면 | Streamlit |
| 모델 연동 | Mock, Gemini API |
| 테스트 | pytest, Ruff |

## 실행 방법

**필요 환경:** Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 22

프로젝트 디렉터리에서 실행합니다.

```bash
uv sync --locked
npm --prefix web ci
npm --prefix web run build
uv run uvicorn review_chatbot.api:app --host 127.0.0.1 --port 8520 --no-access-log
```

브라우저에서 `http://127.0.0.1:8520/`에 접속합니다. API 문서는 `http://127.0.0.1:8520/docs`에서 확인할 수 있습니다.

별도 설정이 없으면 Mock 모드입니다. 기존 `.env` 또는 셸 환경변수에서 Gemini를 선택했다면 외부 호출이 발생할 수 있습니다. Gemini 설정과 외부 호출 시 주의사항은 [Gemini 연결과 검증](docs/gemini.md)을 참고하세요.

프론트엔드를 개발할 때는 API 서버를 실행한 상태에서 별도 터미널을 열고 다음 명령을 사용합니다.

```bash
npm --prefix web run dev
```

## Vercel 배포

Git 연동 프로젝트의 루트는 저장소 최상위로 설정합니다. 웹에서 공용 파일 `data/grades.json`을 참조하므로 `web`만 배포 입력으로 지정하면 빌드에 실패합니다. [vercel.json](vercel.json)에 따라 `web`에서 의존성을 설치하고 빌드한 뒤 `web/dist`만 제공합니다.

[vercel.json](vercel.json)은 `/api/review`만 운영 리뷰 API로 전달합니다. 같은 경로의 Dashboard Routing Rule을 별도로 추가하지 않습니다.

1. 저장소 루트에서 `npm --prefix web ci`와 `npm --prefix web run build`를 실행합니다. `web/dist/index.html`과 참조된 `/assets/` 파일이 생성됐는지 확인합니다.
2. Preview에서는 정적 HTML과 번들만 확인합니다. Preview도 운영 리뷰 API를 향하며, `GET /api/review`는 세션을 생성할 수 있습니다. 앱 자동 초기 요청을 포함한 운영 API 호출은 하지 않습니다.
3. 세션 유지·작성·초기화는 모의 API 또는 격리된 스테이징에서 가상 데이터로 검증합니다.

## 테스트와 평가

```bash
uv run pytest -v
uv run ruff check .
uv run python -m evals.runner --split development
uv run python -m evals.runner --split validation
```

평가 실행 시 각 분할의 최신 결과 JSON을 덮어씁니다. 평가는 가상 사례를 이용하며, 자동 판정은 행동 유형과 질문 상한 등 일부 조건에 한정됩니다. 기존 사례를 재사용한 결과만으로 새로운 사례에 대한 성능이나 문안의 사실성을 추정할 수는 없습니다. 평가 설계와 한계는 [평가 기준](docs/evaluation.md)을 참고하세요.

## 현재 한계

- 작성 상태는 단일 프로세스 메모리에 저장되며 서버를 재시작하면 초기화됩니다.
- 민감정보 탐지는 제한적인 패턴 검사이므로 모든 개인정보를 식별하지 못합니다.
- 생성된 문안은 사실과 다를 수 있어 사용자의 검토가 필요합니다.
- 영구 저장, 실제 평가 제출 및 Works 연동은 제공하지 않습니다.
