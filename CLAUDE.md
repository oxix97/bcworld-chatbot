@AGENTS.md

# Claude Code
- 코드 리뷰와 정리 작업은 `AGENTS.md`의 규칙도 기준으로 삼는다. 리뷰 서브에이전트에게 `AGENTS.md`를 직접 읽게 한다.
- 구현이 끝나고 테스트가 통과하면 code-simplifier를 한 번 실행하고 다시 테스트한다.
- PR 리뷰는 `code-review:code-review`만 사용한다.
- engineering 스킬은 저장소 점검을 요청받았을 때만 사용한다.
- 서브에이전트: 명확한 작업은 sonnet, 통합과 최종 리뷰는 opus. 스킬이 "가장 강력한 모델"을 요구해도 opus까지만 쓴다.
- fable은 사용자가 요청할 때만 사용한다.
