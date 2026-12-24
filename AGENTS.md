# 프로젝트
- 성과리뷰 작성 지원 챗봇의 시연용 프로토타입이다. 구조와 실행은 `README.md`, API는 `docs/api.md`를 본다.
- 공개 저장소다. push한 내용은 외부에 공개된다.
- 답변, 화면 문구, API 오류, 문서, 커밋 요약은 한국어로 쓴다.

# 명령
- 설치: `uv sync --locked`, `npm --prefix web ci`
- 테스트: `uv run pytest -q` (전체 약 20초)
- 린트: `uv run ruff check .`
- 타입 검사: `uv run mypy` (`src/review_chatbot`만)
- 웹 테스트: `npm --prefix web test` (`web/src/api.ts` 단위 테스트)
- 타입체크와 빌드: `npm --prefix web run build`
- 샌드박스에서 uv 캐시 권한 오류가 나면 `uv run --no-cache ...`로 실행한다.
- 코드를 바꾸면 테스트, 웹 테스트, 린트, 타입 검사, 빌드를 모두 통과시킨 뒤 완료라고 말한다.

# 경계 (바꿔야 하면 먼저 사용자에게 확인)
- 외부 전송은 등록된 AI 제공자의 생성·임베딩 API로만 한다(지금은 Gemini와 OpenAI). `AI_LIVE`, 제공자 설정, 키가 모두 있을 때만 켜지고 기본은 Mock이다. 자동 테스트는 외부로 요청하지 않는다. 제공자를 추가하거나 바꾸는 것, 운영 서버에서 켜는 것은 사용자가 따로 승인한다.
- 실제 직원, 거래처, 조직 정보와 평가 원문은 마스킹해도 넣지 않는다. 예시는 지어낸 가상 사례만 쓴다.
- 챗봇은 등급을 추천하거나 판정하지 않는다. 등급은 사용자만 고른다.
- 저장, 제출, 가입으로 오해할 화면 문구를 넣지 않고 시연 범위 안내를 유지한다.
- 입력, 응답 본문, 키를 로그에 남기지 않는다. uvicorn은 `--no-access-log`로 실행한다.
- `evals/datasets/`와 그 `pending_provenance` 상태는 건드리지 않는다. 새 평가는 `evals/kpi_cases.py`에 쓴다.
- `data/demo_examples.json`을 고치면 `evals/provenance.json`의 해시도 갱신한다.
- `data/`에 파일을 추가하면 `Dockerfile`, `.dockerignore`, 테스트를 함께 본다.
- `web/src/preview.json`의 `examples`는 비워 둔다.
- API 세션은 프로세스 메모리에 있다. 워커를 늘리지 않는다.

# 작업 절차
- 새 기능과 구조 변경: 승인된 spec과 plan이 있어야 구현한다.
- 오타, 설정값, 한 파일의 작은 수정: spec 없이 바로 진행한다.
- 절차는 Superpowers를 따른다. 역할이 겹치는 다른 스킬은 사용자가 이름을 불러 요청할 때만 쓴다.
- worktree는 Orca가 관리한다. 직접 만들거나 삭제하지 않는다.
- 한 worktree에서는 한 에이전트만 파일을 수정한다.
- 기본 브랜치는 `develop`이다. 이슈를 먼저 만들고 그 번호로 `feature/#<이슈>-<요약>` 또는 `fix/#<이슈>-<요약>` 브랜치를 만든다.
- 커밋은 `feat:`, `fix:`, `test:`, `docs:` 뒤에 요약을 쓰고, 코드, 테스트, 문서를 나눈다.
- 이슈와 PR은 `.github/`의 템플릿을 채우고(`gh`로 만들 때도), PR의 관련 이슈에 번호를 적는다. CI의 `PR Rules`가 브랜치, 커밋, PR 본문을 검사한다.
- push, 배포, 운영 설정 변경은 사용자가 요청했을 때만 한다.
- 웹 운영 배포는 `production-*` 태그 push로 실행된다. 되돌리는 방법은 `README.md`의 Vercel 배포 절을 따른다.
- `main` 병합만으로는 운영에 배포되지 않는다. Vercel Preview도 운영 API를 호출하므로 API 검증에 쓰지 않는다.

# 구현
- 기존 코드와 표준 라이브러리를 먼저 쓰고, 요청하지 않은 추상화와 의존성은 만들지 않는다.
- 기능 개발은 테스트를 먼저 쓴다. 코드 줄 수보다 가독성을 우선한다.
- 테스트가 `web/src`의 소스 문자열을 직접 대조한다. 일괄 포맷하지 않는다.
- 화면이나 API 응답이 달라지면 `README.md`와 `docs/`의 해당 문서를 같은 변경에서 고친다.
- 처음 쓰거나 버전이 바뀐 라이브러리는 Context7로, 없으면 공식 문서로 확인한다.

# 문서 (필요할 때만 읽기)
- `.gitignore`가 제외한 파일은 커밋하지 않고, 공개 문서에 내용을 옮기지 않는다.
- spec과 plan은 `docs/superpowers/`에 둔다. 로컬 전용이므로 스킬이 커밋하라고 해도 커밋하지 않는다.
- 구조 변경 전에는 `docs/decisions/`, 화면 작업 전에는 `docs/design/`을 본다(로컬 전용, 없으면 건너뜀).
- 테스트 보강과 리팩터링 전에는 `docs/testing-strategy.md`, `docs/tech-debt.md`를 본다.
