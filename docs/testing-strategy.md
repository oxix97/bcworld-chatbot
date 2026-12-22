# 테스트 전략

2026-12-22 기준 `develop`(3028d74)의 테스트를 점검하고, 계층별로 무엇을 더할지 정리했습니다. 실제 테스트 추가와 도구 도입은 항목별 이슈로 진행합니다. 부채 순위는 [기술 부채 점검](tech-debt.md)을 참고하세요.

## 현황

- 테스트 1,386개가 약 20초에 통과합니다. PR마다 CI에서 실행하고, 통과해야 `develop`과 `main`에 병합할 수 있습니다.
- 분기 포함 커버리지는 `src`와 `evals` 합계 89%, `src/review_chatbot`만 보면 94%입니다.
- `src/review_chatbot`에서 90%보다 낮은 모듈은 `ai/titles.py` 68%, `ui/draft.py` 81%, `ai/mock.py` 88%, `ui/home.py` 89%입니다.
- `evals`에서는 실행이 차단된 옛 평가 실행기(`runner.py` 22%, `compare.py` 30%, `scorer.py` 7%, `dashboard.py` 0%)가 수치를 끌어내립니다.
- 웹(`web/src`)은 실행해 보는 자동 테스트가 없습니다. `npm run build`의 타입 검사와, `main.tsx` 소스 문자열을 대조하는 Python 테스트 파일 14개가 전부입니다.

| 계층 | 위치 | 파일 | 개수 | 비고 |
|---|---|---|---|---|
| 단위 | `tests/unit/` | 16 | 655 | 서비스 규칙, 정책, 메모 나누기, 초안 문체, 배포 설정, PR 규칙 |
| 통합 | `tests/integration/` | 30 | 633 | API, 핵심 흐름, Streamlit `AppTest`, Gemini 어댑터(`MockTransport`), 경계 정책, 웹 소스 대조 |
| 경계·평가 | `tests/test_*.py` | 6 | 98 | 시연 예시 해시, KPI 검증과 집계, 기능 명세·결함 기록 문서 |
| E2E | 없음 | 0 | 0 | 웹 화면 흐름은 수동 확인 |

개수는 매개변수로 나뉜 사례까지 센 값입니다. 12-18에는 단위 테스트가 13개뿐이라 규칙이 깨져도 원인을 찾기 어려웠습니다. 지금은 정책을 직접 부르는 단위 테스트가 갖춰졌고, 가장 큰 빈틈은 웹의 실제 동작입니다.

커버리지는 저장소에 의존성을 더하지 않고 다음 명령으로 잽니다.

```bash
uv run --with coverage coverage run --branch --source=src/review_chatbot,evals -m pytest -q
uv run --with coverage coverage report
```

## 원칙

- **경계 정책이 먼저입니다.** 외부 전송 금지, 등급 판정 금지, 민감정보 `MASK`, 근거 없는 수치 거절은 사례 표로 허용·차단을 모두 고정합니다.
- **정책은 단위로, 흐름은 통합으로 봅니다.** 정규식 하나를 고칠 때는 단위 테스트가 바로 실패해야 합니다. API·화면 테스트는 상태 전이와 오류 처리만 봅니다.
- **해석 규칙을 고치면 문장을 남깁니다.** 메모 나누기나 답변 해석의 결함을 고칠 때는 실패한 문장과 단위·어미가 다른 비슷한 문장을 사례 표에 함께 넣습니다.
- **웹 동작은 소스 문자열로 확인하지 않습니다.** 문자열 대조는 화면 문구와 문서의 일치를 볼 때만 쓰고, 새 동작은 웹 테스트 도구를 들인 뒤 그쪽에 둡니다.
- **E2E는 시연 대본 하나로 충분합니다.** 성과 → 역량 → 종합 → 확정 경로가 웹에서 끝까지 되는지만 확인합니다.
- **차단된 옛 평가 코드는 차단 경로만** 확인하고 커버리지 목표에서 제외합니다.
- 테스트 데이터는 모두 지어낸 가상 사례로 씁니다.

## 빈틈과 계획

| 영역 | 테스트 유형 | 추가할 것 | 현재 → 목표(분기) |
|---|---|---|---|
| `web/src/api.ts` | Vitest | 429·422 메시지, `X-Review-Expired` 헤더 처리, preview 모드의 POST 차단 | 없음 → 90% |
| 웹 전체 흐름 | Playwright 1~2개 | 로컬 Mock API로 성과 → 역량 → 종합 → 확정 | 없음 → 스모크 |
| `ai/titles.py` | 단위 | `fit_title`이 30자를 넘는 제목을 단어 단위로 줄이는 경로 | 68% → 95% |
| `ai/mock.py` | 단위 | 목표 미달 답변을 원인·대응·계획에 차례로 채우는 경로 | 88% → 95% |
| `ui/draft.py` | Streamlit `AppTest` | 제안 적용·유지, 표현 수정 제안, 직접 편집 | 81% → 85% |
| `services/review.py` | 단위 | 역량에 연결된 업무를 합칠 때 연결 이동, 직접 편집한 본문의 근거가 부족해졌을 때 처리 | 94% → 95% |
| `api.py` | 통합 | 세션 100개 초과 시 503, 응답 형식 오류 시 422, `/health` | 96% → 세 경로 확인 |
| `policies/` | 단위, 표 기반 | 유지. 규칙을 고칠 때 사례 추가 | 98% → 95% 이상 유지 |
| `evals/` 옛 실행기 | 통합 | 없음. 차단 경로는 확인 중 | 제외 |

커버리지 목표는 `src/review_chatbot` 기준입니다. 목표 달성보다 경계 정책 사례가 표로 고정되는 것을 우선합니다.

12-18 계획 가운데 CI 실행, `policies/` 단위 테스트, API와 웹 미리보기 데이터(`preview.json`)의 계약 테스트는 끝났습니다.

## 예시 사례

**제목 단위 테스트.** 30자를 넘으면 앞 단어부터 버립니다.

```python
@pytest.mark.parametrize(("target", "expected"), [
    ("가상 창고 재고", "가상 창고 재고 개선"),
    ("가상 물류센터 야간 입고 검수 대기 시간 기록 양식", "물류센터 야간 입고 검수 대기 시간 기록 양식 개선"),
])
def test_fit_title(target, expected):
    title = fit_title(target, "개선")
    assert title == expected and len(title) <= 30
```

**API 통합 테스트.** 세션 한도를 넘기면 새 세션을 만들지 않습니다.

```python
def test_session_limit(monkeypatch):
    full = {str(i): (api.monotonic(), ReviewService()) for i in range(100)}
    monkeypatch.setattr(api, "sessions", full)
    assert TestClient(api.app).get("/api/review").status_code == 503
```

**웹 단위 테스트(Vitest).** 만료 헤더를 받으면 사용자에게 다시 시작 안내를 보여 줍니다. Vitest를 아직 들이지 않아 실행해 보지 않은 예시입니다.

```ts
it("세션 만료 헤더를 SessionExpired로 바꾼다", async () => {
  fetchMock.mockResolvedValue(new Response("{}", { headers: { "X-Review-Expired": "1" } }));
  await expect(request("POST", { op: "chat", text: "가상 사례" })).rejects.toThrow(SessionExpired);
});
```

## 진행 순서

1. 웹에 Vitest를 도입해 `api.ts`부터 테스트하고, CI의 `Frontend Build`에서 함께 실행합니다.
2. Playwright 스모크 하나로 시연 경로를 확인합니다.
3. `fit_title`, 목표 미달 답변 해석, `api.py`의 세 경로처럼 작은 빈틈을 채웁니다.
4. `ReviewService.change`와 문장 해석 규칙을 나눌 때는 기존 테스트를 바꾸지 않고 통과시키는 것을 기준으로 삼습니다.
