# 평가 범위

가상 사례로 구성된 development, validation, paraphrase 데이터셋을 사용합니다. 실행기는 행동 코드, 정답이 있는 사례의 역량 후보와 질문 상한 등 일부 구조적 조건을 검사합니다. 모델 응답의 사실성, STAR 의미 일치와 문안 품질은 자동 점수만으로 판단할 수 없으며 별도의 사람 검토가 필요합니다.

기존 검토 사례를 재사용했으므로 이 데이터의 결과는 새로운 사례에 대한 독립적인 성능 추정치가 아닙니다. 실행 오류는 실패로 기록합니다. 실제 인사평가 자료와 개인정보는 데이터셋이나 모델 입력에 사용하지 마세요.

```bash
uv run python -m evals.runner --split development
uv run python -m evals.runner --split validation
uv run python -m evals.runner --split paraphrase
uv run streamlit run evals/dashboard.py --server.port 8519
```

위 명령은 Mock을 사용합니다. 각 분할의 최신 결과 JSON을 덮어씁니다. Gemini를 이용한 평가는 [설정 안내](gemini.md)를 참고하세요.
