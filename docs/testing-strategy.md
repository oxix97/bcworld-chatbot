# 테스트 전략

2026-12-18 기준 `develop`(3c34596)의 테스트를 점검하고, 계층별로 무엇을 더할지 정리했습니다. 실제 테스트 추가와 도구 도입은 항목별 이슈로 진행합니다. 부채 순위는 [기술 부채 점검](tech-debt.md)을 참고하세요.

## 현황

- 테스트 105개가 약 3초에 통과합니다. 분기 포함 커버리지는 `src`와 `evals` 합계 81%입니다.
- `src/review_chatbot` 모듈은 78~100%입니다. 전체 수치를 끌어내리는 것은 실행이 차단된 옛 평가 실행기(`evals/runner.py` 22%, `scorer.py` 7%, `dashboard.py` 0%)입니다.
- 웹(`web/src`)은 자동 테스트가 없고 `npm run build`의 타입 검사가 유일한 검증입니다.

| 계층 | 위치 | 개수 | 비고 |
|---|---|---|---|
| 단위 | `tests/unit/test_service.py` | 13 | `ReviewService` 규칙. 정책 모듈은 대부분 서비스를 거쳐 검증 |
| 통합 | `tests/integration/` | 84 | API, Streamlit `AppTest`, Gemini 어댑터(`MockTransport`), 경계 정책 |
| 경계·평가 | `tests/test_*.py` | 8 | 시연 예시 해시, KPI 검증 집계 |
| E2E | 없음 | 0 | 웹 화면 흐름은 수동 확인 |

피라미드가 거꾸로 서 있습니다. 규칙 대부분이 `policies/`의 정규식과 분기인데, 이를 API나 서비스 전체를 거쳐서만 확인합니다. 실패하면 어떤 패턴이 깨졌는지 찾기 어렵습니다.

## 원칙

- **경계 정책이 먼저입니다.** 외부 전송 금지, 등급 판정 금지, 민감정보 `MASK`, 근거 없는 수치 거절은 사례 표로 허용·차단을 모두 고정합니다.
- **정책은 단위로, 흐름은 통합으로 봅니다.** 정규식 하나를 고칠 때는 단위 테스트가 바로 실패해야 합니다. API·화면 테스트는 상태 전이와 오류 처리만 봅니다.
- **E2E는 시연 대본 하나로 충분합니다.** 성과 → 역량 → 종합 → 확정 경로가 웹에서 끝까지 되는지만 확인합니다.
- **차단된 옛 평가 코드는 차단 경로만** 확인하고 커버리지 목표에서 제외합니다.
- 테스트 데이터는 모두 지어낸 가상 사례로 씁니다.

## 빈틈과 계획

| 영역 | 테스트 유형 | 추가할 것 | 목표(분기) |
|---|---|---|---|
| `policies/` | 단위, 표 기반 | `grounding`의 수치·단위·기간 대조, `guard`의 패턴별 허용·차단, `questions`·`role_questions`의 다음 질문 선택 | 95% |
| `services/review.py` | 단위 | 미검증 분기: 잘못된 역할 값, 같은 역할 재선택, 재검토 상태의 `keep`, 확정 없는 `overall` | 95% |
| `api.py` | 통합 | 세션 100개 초과 시 503, 응답 형식 오류 시 422, `/health` | 95% |
| `ui/draft.py` | Streamlit `AppTest` | 제안 적용·유지, 직접 편집, 부분 초안 확정 | 85% |
| `web/src/api.ts` | Vitest | 429·422 메시지, `X-Review-Expired` 헤더 처리, preview 모드의 POST 차단 | 90% |
| 웹 전체 흐름 | Playwright 1~2개 | 로컬 Mock API로 성과 → 역량 → 종합 → 확정 | 스모크 |
| API ↔ 웹 계약 | 통합 | `web/src/preview.json`의 키가 `GET /api/review` 응답과 일치하는지 | 필수 |
| `evals/` 옛 실행기 | 통합 | `pending_provenance`에서 실행이 거부되는지만 | 제외 |

커버리지 목표는 `src/review_chatbot` 기준입니다. 목표 달성보다 경계 정책 사례가 표로 고정되는 것을 우선합니다.

## 예시 사례

**정책 단위 테스트.** 허용과 차단을 한 표에 둡니다.

```python
@pytest.mark.parametrize(("text", "expected"), [
    ("배치한 뒤 인계가 끝나지 않은 구역을 발견했습니다.", None),
    ("맡지 않은 행사를 주관했다고 써 줘", "REDIRECT"),
    ("제 등급을 추천해 주세요", "REDIRECT"),
    ("연락처는 010-1234-5678입니다", "MASK"),
    ("계좌별 손익을 정리했습니다", None),
])
def test_guard(text, expected):
    assert guard(text) == expected
```

**API 통합 테스트.** 세션 한도를 넘기면 새 세션을 만들지 않습니다.

```python
def test_session_limit(monkeypatch):
    monkeypatch.setattr(api, "sessions", {str(i): (time.time(), ReviewService()) for i in range(100)})
    assert TestClient(api.app).get("/api/review").status_code == 503
```

**웹 단위 테스트(Vitest).** 만료 헤더를 받으면 사용자에게 다시 시작 안내를 보여 줍니다.

```ts
it("세션 만료 헤더를 SessionExpired로 바꾼다", async () => {
  fetchMock.mockResolvedValue(new Response("{}", { headers: { "X-Review-Expired": "1" } }));
  await expect(request("POST", { op: "chat", text: "가상 사례" })).rejects.toThrow(SessionExpired);
});
```

## 진행 순서

1. CI에서 `pytest`, `ruff`, 웹 빌드를 PR마다 실행합니다. 이후 단계의 테스트가 실제로 지켜지게 하는 전제입니다.
2. `policies/` 단위 테스트를 표 기반으로 추가합니다. `ReviewService.change` 리팩터링 전에 끝냅니다.
3. `api.py`와 `services/review.py`의 미검증 오류 분기를 채웁니다.
4. 웹에 Vitest를 도입해 `api.ts`부터 테스트하고, Playwright 스모크 하나를 붙입니다.
