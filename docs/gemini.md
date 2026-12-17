# Gemini 연결과 검증

FastAPI와 React에서 사용한다. Streamlit 기존 챗봇은 Mock 전용이다. 키가 없어도 기본 모드에서 실행한다. 실제 직원 자료, 마스킹본, 계약 정보는 입력하지 않는다. 민감정보 필터는 제한된 패턴만 검사한다.

## 키 준비 후

프로젝트 루트에서 .env.example을 .env로 복사한다. 기존 .env가 있으면 해당 파일에 필요한 항목만 추가한다. AI_PROVIDER를 gemini로 바꾸고 GEMINI_API_KEY에 발급받은 키를 입력한다. web 폴더와 VITE_ 변수에 키를 넣지 않는다. 셸 환경변수가 .env보다 우선한다.

```bash
cp -n .env.example .env
# .env 편집 후 실행
uv sync --locked
npm --prefix web ci
npm --prefix web run build
uv run uvicorn review_chatbot.api:app --host 127.0.0.1 --port 8520 --no-access-log
```

이미 포트를 사용 중이면 작업 중인 문안을 복사하고 기존 서버를 종료한 뒤 실행한다. 서버 재시작 시 메모리 세션이 초기화된다. [앱](http://127.0.0.1:8520/)을 새로고침하고 상단의 Gemini 전송 안내와 모델명을 확인한다. 설정 변경 후에는 서버를 재시작한다. AI_PROVIDER=mock으로 전환하면 외부 요청을 보내지 않는다.

## 동작

- 기본 후보는 gemini-3.6-flash, medium. 추론 설정은 minimal, low, medium, high 중 선택한다. 다른 모델을 쓰면 해당 모델의 지원 범위를 먼저 확인한다.
- [Google generateContent REST](https://ai.google.dev/api/generate-content)로 JSON 스키마를 전송하고 Pydantic으로 파싱한다. 호출당 HTTP 타임아웃 기본값은 30초이고 일시적 오류에 최대 두 번 재시도한다. 한 턴에 여러 호출이 가능해 전체 대기 시간은 더 길어질 수 있다.
- 경험 입력 시 같은 사례의 STAR, 이전 질문 대상, 최신 입력을 보낸다. 개인 행동과 결과, 역량 근거, 영역별 문안 후보를 한 번에 받는다. Python이 부족한 근거에 맞춰 후속 질문을 고르고 질문 상한을 적용한다. 질문 문구에는 모델을 추가로 호출하지 않는다. 명시적 피드백, 수정, 종합은 필요한 때 별도로 호출한다. 사용자 선택 등급은 전달하지 않는다.
- 호출 실패 시 이전 문안 및 질문 횟수를 유지한다. 서비스 오류를 Mock 성공으로 바꾸지 않는다. 동일 세션 동시 요청은 409로 제한한다. 만료된 세션의 POST에는 409와 `X-Review-Expired: 1`을 반환한다. 새로고침하기 전에 화면의 작성 내용 복사 버튼으로 실적, 문안, 입력을 보관한다. 단일 프로세스에서 사용한다.
- 모델 자체의 사실 왜곡 가능성은 남는다. 생성한 초안과 수치, 역할을 확인하고 확정한다. 토큰 사용량은 응답에 포함된 집계이며 청구서와 다를 수 있다.

## 호출 시간 확인

`review_chatbot.ai.gemini` 로거를 INFO로 설정하면 호출 목적, 모델, 시도 순번, 응답 상태와 소요 시간(ms)을 기록한다. 입력과 응답 본문은 기록하지 않는다. 시도별 시간에는 재시도 전 대기가 포함되지 않는다. 세션 누적 시간은 대기를 포함한다. 분석은 analysis, 종합은 overall, 피드백은 feedback, 수정은 revision으로 표시한다.

## 검증

```bash
uv run pytest -q
uv run python -m evals.runner --split paraphrase
uv run streamlit run evals/dashboard.py --server.port 8519
```

위 명령은 외부 모델을 호출하지 않는다. 아래 명령은 설정된 Gemini 키로 가상 사례를 실제 전송한다. 비용이 발생할 수 있다. 소규모 비교를 먼저 하고 필요한 경우 development 30건과 validation 10건을 실행한다.

```bash
uv run python -m evals.runner --split paraphrase --live --level low
uv run python -m evals.runner --split paraphrase --live --level medium
uv run python -m evals.runner --split development --live --level medium
uv run python -m evals.runner --split validation --live --level medium
```

동일한 분할·모델·추론 수준의 결과는 최신 실행으로 교체한다. Mock과 실제 모델 결과는 분리한다. 원문을 결과 파일에 남기지 않는다. 채점은 행동 코드, 질문 상한, 역량 후보 중심이다. 별도 신규 사례에 대한 한국어 문안 품질, 사실성, 실제 응답 속도와 비용은 외부 호출 후 직접 검토한다.

## 역할 정정 후 재확인

성과에 연결한 역량의 근거가 정정으로 부족해지면 해당 역량으로 돌아가 추가 질문을 확인한다. 이미 답했던 역량이라도 기존 질문 한 자리를 다시 사용한다. 직접 수행한 행동만 구체적으로 답한다. 예를 들어 확인표는 팀이 만들고 본인은 반려 사유를 분류해 팀에 전달했다면, 분류 결과와 전달 대상을 함께 적는다. 분류만 했다면 ‘건너뛰기’ 후 남은 근거로 작성한 부분 문안을 검토한다. 연결된 성과와 역량을 다시 확인하고 종합평가를 다시 생성한다.
