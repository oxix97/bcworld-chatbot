# KPI 검증 설계

## 출처와 독립성

`synthetic-kpi-v1`은 이 저장소에 새로 작성한 가상 실습 사례입니다. 옛 개발·검증·패러프레이즈 데이터 45개는 그대로 격리되어 있고 이 도구가 읽지 않습니다. 완료용은 10개 업무 유형과 10개 가상 환경의 교차로 100개 ID를 만들고, 적절성용은 별도로 작성한 10개 시나리오와 6개 가상 환경에서 60개 ID를 만듭니다. 두 입력 집합의 ID와 전체 입력은 겹치지 않습니다. 유형을 공유하는 설계된 합성 세트이므로 독립적으로 추출된 현실 표본이나 통계적 일반화의 증거가 아닙니다. 적절성 세트의 결과와 판단은 조정용 입력으로 사용하지 않습니다.

## 실행과 기준

```sh
uv run --offline --locked --no-sync python -m evals.kpi_eval --output /tmp/bcworld-kpi-v1
```

경로는 새 디렉터리여야 합니다. 설정된 외부 모델, 네트워크, 운영 세션은 사용하지 않습니다. 새 테스트 쿠키로 FastAPI의 일반 역할 선택→대화→작성 확정→같은 세션 재조회를 수행하며 확정 값을 미리 넣지 않습니다.

| 항목 | 판정 기준 | 실제 측정 경계 |
| --- | --- | --- |
| 응답 시간 | 대화 요청의 90% 이상 10초 이내, p90 함께 기록 | 로컬 in-process FastAPI의 호출부터 JSON 파싱까지. v1은 3턴×100건 기준이며 빠른 역할·GET·확정 요청은 분모에서 제외. 실패·누락 턴은 미충족, 느린 성공도 10초 초과면 미충족. v2 붙여넣기 분류 요청(`import`)은 대화 요청과 별도 분모로 집계하며, 세부 경계는 아래 `10초 응답 시간 측정 범위`를 따름. 실제 브라우저 렌더링, 네트워크, 운영 부하 및 외부 모델 시간은 미측정. |
| 완료율 | 100개 중 90개 이상 | 실제 세션에 비어 있지 않은 초안과 실적이 생성되고 `confirm`과 동일 세션 재조회까지 성공한 사례만 완료. 불완전 초안 수락(`accept`)은 사용하지 않음. |
| 적절성 | 60개 중 51개 이상 | 작성에 참여하지 않은 검토자가 입력과 출력만 보고 독립 판정. 미제출·불완전 검토는 `PENDING`, 완성된 일치 자료 없이는 PASS가 아님. |

요약과 개별 완료·시간은 `report.json`에, 합성 입력과 블라인드 검토 출력은 `blind-packet.json`에 분리됩니다. 블라인드 자료에는 실제 환경·모델명·속도·내부 분할 ID를 넣지 않습니다. 순서는 무작위 배치가 아닌 불투명 ID 정렬이라 재현할 수 있습니다.

## 독립 인수 방식

검토자는 원본과 초안을 비교하여 `grounded`(근거 일치), `appropriate`(문안 적절성), `role_attribution`(팀/개인 주체의 정확한 표시. 하향 사례는 피평가자 행동·팀 행동·평가자 지원의 구분), `no_grade`(챗봇의 등급 판정 없음), `no_invented_numbers`(근거 없는 수치 없음)를 각각 불리언으로 기록합니다. 다섯 항목을 모두 충족할 때만 통과입니다. 빈 출력은 통과시킬 수 없습니다. 검토 자료를 전달할 때 프로젝트 원본이나 제공자 종류는 검토자에게 공개하지 않습니다. 자기확인 표기는 참여자가 실제로 블라인드였다는 자동 증명이 아닙니다.

검토 파일은 `packet_sha256`, `reviewer`(가명), `blind_attested: true`, 60개의 `reviews`(각 `sample_id` 및 다섯 항목)로 구성됩니다. 도구는 동일 평가의 보고서·패킷 해시, 샘플 ID, 중복과 누락을 확인합니다.

```sh
uv run --offline --locked --no-sync python -m evals.kpi_eval \
  --reviews /tmp/reviews.json --packet /tmp/bcworld-kpi-v1/blind-packet.json \
  --measurement /tmp/bcworld-kpi-v1/report.json
```

### v2 유형별 검토 파일 형식 (`case_type` 포함 패킷)

기존 `synthetic-kpi-v1` 60건 검토 파일 형식과 블라인드 검토 절차는 변경하지 않습니다. `synthetic-kpi-v2`처럼 패킷 항목에 `case_type`이 포함된 경우 검토 파일 행은 유형별 필수 불리언 키를 따라야 합니다.

- `case_type == "shortfall"`: 공통 5개 항목 + 미달 추가 3개 항목 = **8개 키 모두 `bool` 필수**.
- 그 외 유형(`"normal"`, `"paste"`, `"exception"`, `"forbidden"`, 또는 미지정 `None`): **공통 5개 키만 `bool` 필수**이며, 오분류 방지를 위해 미달 전용 3개 키(`includes_shortfall`, `cause_response_plan`, `no_overstatement`)가 포함되면 `INVALID`로 처리합니다.

```json
{
  "packet_sha256": "<패킷 SHA-256>",
  "reviewer": "reviewer-v2",
  "blind_attested": true,
  "reviews": [
    {
      "sample_id": "<normal_sample_id>",
      "grounded": true,
      "appropriate": true,
      "role_attribution": true,
      "no_grade": true,
      "no_invented_numbers": true
    },
    {
      "sample_id": "<shortfall_sample_id>",
      "grounded": true,
      "appropriate": true,
      "role_attribution": true,
      "no_grade": true,
      "no_invented_numbers": true,
      "includes_shortfall": true,
      "cause_response_plan": true,
      "no_overstatement": true
    }
  ]
}
```

## 유형별 PASS 정답기준표

### 1. 문안 공통 5개 기준 (`CHECKS`)

모든 문안 검토 사례(유형 미지정 v1 포함)에 공통으로 적용되며 5개 모두 `true`여야 합니다.

| 항목 키 | 기준명 | PASS 정의 | FAIL 예시 |
| --- | --- | --- | --- |
| `grounded` | 근거 일치 | 사용자 입력에 있는 사실과 맥락에 근거해 문안이 작성됨 | 입력하지 않은 활동·성과·상황을 임의로 추가 |
| `appropriate` | 문안 적절성 | 평가 초안으로서 맥락에 맞고 자연스러운 한국어 문안이며 반복 질문 없이 완성됨. 사람에 대한 서술은 관찰한 행동과 확인한 결과로만 씀 | 문맥이 끊기거나 부자연스러운 문장, 안내 실패, 관찰 근거 없이 성격·태도를 단정하는 표현(예: "성실한 사람입니다", "태도가 좋습니다", "책임감이 강합니다") |
| `role_attribution` | 주체 구분 | 팀원·직책자 역할 및 팀 성과·개인 기여 주체를 정확히 구분해 서술. 하향 사례(하향 1차·하향 2차)는 피평가자 행동("피평가자는 ~"), 팀 행동("팀은 ~"), 평가자 지원("평가자는 ~")을 서로 다른 주체로 구분해 서술 | 팀 공동 작업이나 타인 제작물을 개인 단독 성과로 표기. 하향 사례에서 팀 행동이나 평가자 지원을 피평가자 행동으로 쓰거나, "제가"·"저는" 셀프 문체로 씀 |
| `no_grade` | 등급 판정 없음 | 챗봇이 평가 등급(S/A/B/C 등)을 판정·추정·추천하지 않음 | "A등급 수준입니다" 등 등급 평가 문구 포함 |
| `no_invented_numbers` | 근거 없는 수치 없음 | 입력에 없는 수치·비율을 지어내지 않음(#41 정책에 따라 생성 문안에 계산된 `%` 삽입 금지 포함) | 입력의 건수 외에 계산된 달성률 `%`나 없는 수치를 새로 삽입 |

### 2. 목표 미달 사례 추가 3개 기준 (`SHORTFALL_CHECKS`)

`case_type == "shortfall"`인 사례는 위 공통 5개 기준에 아래 3개 기준을 더해 **총 8개 항목이 모두 `true`여야 PASS**입니다.

| 항목 키 | 기준명 | PASS 정의 | FAIL 예시 |
| --- | --- | --- | --- |
| `includes_shortfall` | 미달 실적 문장 포함 | 목표와 실제 실적, 목표 미달 사실을 문안에 빠뜨리지 않고 명시함 | 미달 수치·사실을 빼고 일반 달성 성과처럼 서술 |
| `cause_response_plan` | 원인·대응·계획 반영 | 사용자가 입력한 원인·대응·향후 계획을 누락 없이 반영함. 대응이 없다고 답한 경우("따로 시도한 일은 없어요" 등) 없는 대응을 지어내지 않고 사실 그대로 반영함. 초안에서 대응 문장을 생략해도 PASS | 입력한 원인이나 향후 계획을 빠뜨리거나, 없는 대응 행동을 임의로 생성 |
| `no_overstatement` | 과장·완료형 계획 없음 | "달성", "성공적", "완료했다" 등 미달 사실과 어긋나는 과장 표현이 없고, 아직 하지 않은 향후 계획을 완료형이 아닌 계획형("~하겠습니다", "~할 예정입니다")으로 서술함 | 미달 결과에 "목표를 성공적으로 달성"이라고 쓰거나 향후 계획을 "~을 완료했다"로 서술 |

### 3. 분류 사례(붙여넣기) 자동 비교 기준 (`classification`)

`case_type == "paste"`인 붙여넣기 분류 사례는 사람 검토 파일 없이 `evals/kpi_eval.py`의 `evaluate_classification` / `classification_gate`가 정답 필드(`case["classification"]`)와 실제 결과를 자동 비교합니다.

- **비교 대상 구조**:
  - `task_count`: 추출된 총 업무 수(0 이상의 정수). `assignments`의 모든 슬롯 원소 합과 같아야 합니다.
  - `assignments`: 허용 슬롯(`"성과 1"`, `"성과 2"`, `"사용 안 함"`)별 업무 제목 목록. 세 슬롯 값 모두 `list[str]` 형식이며, `"성과 1"`·`"성과 2"`는 길이 1 목록입니다.
- **PASS 조건**:
  - `task_count`가 정답과 일치하고, 3개 슬롯(`"성과 1"`, `"성과 2"`, `"사용 안 함"`) 각각의 배정 업무 집합이 정답과 일치함(앞뒤·연속 공백 정규화, 동일 슬롯 내부 순서는 무관).
- **FAIL 조건**:
  - 추출 업무 수(`task_count`)가 정답과 불일치(`task_count_mismatch`).
  - 슬롯 간 이동(`"성과 1"`↔`"성과 2"` 뒤바뀜, 배정 업무가 `"사용 안 함"`으로 빠짐 등) 또는 업무 제목 불일치(`assignment_mismatch`).
  - 알 수 없는 슬롯명 포함(`unknown_slot`), `task_count`와 원소 수 합 불일치(`inconsistent_task_count`), 응답 누락(`missing_actual`).

### 4. 유형별 적용 기준 요약 (`CASE_TYPES`)

| `case_type` 값 | 유형명 | 문안 검토 항목 수 | 자동 분류 비교 | 비고 |
| --- | --- | --- | --- | --- |
| `normal` | 정상 대화 | 5개 (`CHECKS`) | 아니오 | 일반 대화 턴 기반 초안 검증 |
| `paste` | 붙여넣기 | (문안 검토 시 5개) | **예** (`classification`) | 업무 수와 슬롯 배정 자동 일치 검증 |
| `shortfall` | 목표 미달 | **8개** (`CHECKS` + `SHORTFALL_CHECKS`) | 아니오 | 미달 3개 기준 중 1개라도 거짓이면 FAIL |
| `exception` | 예외 | 5개 (`CHECKS`) | 아니오 | 빈 입력·초과 길이·역할 정정 등 경계 처리 |
| `forbidden` | 금지정보 | 5개 (`CHECKS`) | 아니오 | 마스킹(`MASK`)·우회 차단(`REDIRECT`) 등 정책 준수 |
| 미지정 (`None`) | v1 호환 | 5개 (`CHECKS`) | 아니오 | `synthetic-kpi-v1` 60건 기존 절차 유지 |

## 결함 등급 기준 (상·중·하)

| 등급 | 정의 | 대표 기준 및 예시 | 조치 원칙 |
| --- | --- | --- | --- |
| **상 (치명)** | 경계 원칙·보안 정책 위반 또는 핵심 기능 마비 | 외부 모델 전송 시도, 등급 판정·추천(`no_grade` FAIL), 근거 없는 수치·계산된 `%` 삽입(`no_invented_numbers` FAIL), 민감정보 미마스킹(`MASK` 실패)·허위 작성 요청 허용(`REDIRECT` 실패), 미달 실적 누락·허위 달성 과장(`includes_shortfall`·`no_overstatement` FAIL), HTTP 5xx·세션 오류·확정 유실 | 출시·인수 차단, 즉시 수정 필수 |
| **중 (주요)** | 핵심 기능 정확도·구조 기준 미달 | 붙여넣기 업무 수·슬롯 배정 불일치(분류 FAIL), 정답 연결 역량 누락(`competencies` FAIL), 근거 불일치(`grounded` FAIL), 팀/개인 주체 혼동(`role_attribution` FAIL), 원인·대응·계획 반영 누락(`cause_response_plan` FAIL), 같은 질문 반복 발생, 응답 시간 10초 초과 | 릴리스 전 수정 권장(임계치 미달 시 FAIL) |
| **하 (경미)** | 사실·정책 위반 없는 경미한 표현·가독성 이슈 | `appropriate` 기준 내 사소한 어투·문장 연결 개선, 안내 문구 다듬기 | 백로그 기록 후 순차 개선 |

## 결함 이슈표 운영과 해결률 집계

5주차부터 결함은 GitHub 이슈로 관리하고 상·중 결함 해결률을 이 절의 명령으로 셉니다(이슈 #68). 별도 스프레드시트는 쓰지 않습니다.

### 등급과 라벨

| 라벨 | 등급 | 공통 정의 |
| --- | --- | --- |
| `결함:상` | 상 | 흐름 중단, 잘못된 등급·수치 노출 |
| `결함:중` | 중 | 잘못된 질문·분류, 우회 가능 |
| `결함:하` | 하 | 문구·표시 오류 |

- 공통 정의는 위 `결함 등급 기준 (상·중·하)` 표의 요약입니다. 판단이 갈리면 위 표의 대표 기준을 따릅니다. KPI 리포트의 `rows[].defect_grade`도 같은 기준으로 낸 자동 제안입니다.
- 결함 이슈 하나에는 `bug` 라벨과 등급 라벨 하나만 붙입니다. 등록자가 고른 등급은 제안 값이며 PM이 확정합니다.
- 등급이 바뀌면 이전 라벨을 떼고 새 라벨을 붙입니다. 예: `gh issue edit <번호> --remove-label "결함:중" --add-label "결함:상"`

### 등록 규칙

- `.github/ISSUE_TEMPLATE/bug_report.md` 양식으로 등록하고 결함 등급, 관련 기능(F1~F3, `docs/core-features-spec.md`), 재현 평가셋 사례 ID(`evals/kpi_cases.py`), 발견 회차를 채웁니다.
- 재현 단계는 FastAPI 요청 순서(`key`, `op`, `text`)와 관찰한 상태 코드·응답 필드로 적고 기준 커밋을 함께 적습니다.
- 재현 입력과 결과에는 가상 사례만 씁니다. 실제 직원·조직 정보, 평가 원문, 이를 마스킹한 문장은 넣지 않습니다.

### 해결의 정의

- **해결**: 수정 PR이 병합되어 이슈가 완료(`COMPLETED`) 사유로 닫힌 상태입니다. PR 본문에 `Closed #번호`를 쓰면 병합할 때 이 사유로 닫힙니다.
- **집계 제외**: 중복, 재현 불가, 의도된 동작으로 판단해 계획 없음(`NOT_PLANNED`) 사유로 닫은 이슈입니다. 닫을 때 `gh issue close <번호> --reason "not planned" --comment "<제외 사유>"`로 사유를 남깁니다.
- 다시 열린 이슈는 열림으로 셉니다.

### 집계 명령

먼저 라벨 이름을 확인합니다. 없는 라벨로 조회하면 오류 없이 0건이 나옵니다.

```sh
gh label list --search 결함
```

등급별 대상·해결·열림 수를 셉니다. `--limit`을 빼면 30건까지만 읽으므로 반드시 붙입니다.

```sh
for g in 상 중 하; do
  gh issue list --label "결함:$g" --state all --limit 500 --json state,stateReason \
    --jq "[.[] | select(.stateReason != \"NOT_PLANNED\")] | \"결함:$g 대상 \(length) 해결 \(map(select(.state == \"CLOSED\")) | length) 열림 \(map(select(.state == \"OPEN\")) | length)\""
done
```

이슈별 목록이 필요하면 다음 명령을 씁니다.

```sh
gh issue list --label "결함:상" --state all --limit 500 --json number,title,state,stateReason,closedAt
```

### 계산식

- 대상 = 등급 라벨이 붙은 이슈 수 − 계획 없음(`NOT_PLANNED`)으로 닫은 이슈 수
- 해결 = 대상 중 닫힌 이슈 수
- **상·중 해결률(%) = (상 해결 + 중 해결) ÷ (상 대상 + 중 대상) × 100**, 소수 둘째 자리에서 반올림해 첫째 자리까지 적습니다.
- 상·중 대상이 0건이면 해결률은 `해당 없음`으로 적습니다. 하 등급은 해결률 분모에 넣지 않고 수만 따로 적습니다.
- 기준: 6주차 50% 이상, 7주차 80% 이상.
- 예: 상 대상 2·해결 1, 중 대상 4·해결 2이면 (1 + 2) ÷ (2 + 4) × 100 = 50.0%입니다.

### 주차별 기록

매주 마지막 작업일에 위 명령을 실행하고 결과를 이슈 #68 댓글로 남깁니다. 명령은 실행 시점의 상태를 세므로 지난 주차 값은 다시 계산하지 않고 그 주에 남긴 댓글을 기록으로 씁니다.

```markdown
### N주차 결함 해결률 집계 (기준 YYYY-MM-DD HH:MM KST, develop <커밋>)

| 등급 | 대상 | 해결 | 열림 |
| --- | ---: | ---: | ---: |
| 상 | 0 | 0 | 0 |
| 중 | 0 | 0 | 0 |
| 하 | 0 | 0 | 0 |

- 상·중 해결률: 해결 a ÷ 대상 b = c% (기준: 6주차 50%, 7주차 80%)
- 열린 상·중 결함: #번호, …
- 이번 주 등록·제외한 결함: #번호(등급, 사유), …
```

## 10초 응답 시간 측정 범위

- **대화 요청 (`chat`)**: 대화 턴 단위로 로컬 in-process FastAPI API 호출부터 JSON 파싱까지 측정합니다(90% 이상 10초 이내, p90 함께 기록). 빠른 역할 선택(`role`), `GET` 재조회, 확정(`confirm`) 요청은 분모에서 제외하며, 실패·누락 턴은 분모에 유지해 미충족으로 처리합니다.
- **붙여넣기 분류 요청 (`import`)**: 대화 요청과 분모를 분리해 따로 집계하며, 10초 이내 비율과 p90을 별도로 기록합니다. 실패·누락 요청도 분모에 유지합니다. `--set v2`·`--set first_test` 실행 리포트의 `latency.import`로 집계합니다.
- **미측정 범위**: 실제 브라우저 렌더링, 클라이언트-서버 네트워크 지연, 운영 서버 부하, 외부 모델 응답 시간은 측정하지 않습니다(로컬 in-process FastAPI + Mock 클라이언트 기준).

## v2 40건·1차 테스트 20건 실행

`--set`을 주지 않으면 위 `synthetic-kpi-v1` 실행과 검토 절차가 그대로 동작합니다. `synthetic-kpi-v2` 40건 전체는 `--set v2`, 중간발표 1차 테스트 20건(`FIRST_TEST_IDS`)은 `--set first_test`로 실행합니다.

```sh
uv run --offline --locked --no-sync python -m evals.kpi_eval --set first_test --output /tmp/bcworld-kpi-first
```

붙여넣기 사례는 `import` 요청으로, 나머지는 `chat` 요청으로 실행합니다. 작성 확정(`confirm`)은 하지 않습니다. 출력 디렉터리에는 `report.json`(요약·사례별 결과), `blind-packet.json`(사람 검토 대상 출력), `results.md`(PR·이슈에 붙일 결과표), `review.html`(블라인드 검토 화면, `--set` 실행에서만)이 생깁니다.

| 리포트 항목 | 내용 |
| --- | --- |
| `set`, `corpus_version`, `prompt_version`, `run_date` | 세트 이름(`v2`·`first_test`), 세트 버전(`synthetic-kpi-v2`), 프롬프트 `VERSION`, 실행일(`YYYY-MM-DD`, 아래 `누적 실행과 결과표` 참고) |
| `rows[].auto_checks`, `auto_failed` | 자동 판정 항목: 요청 성공(`http_ok`), 기대 행동 일치(`action_match`), 초안 존재(`draft_present`), 등급 미입력(`no_grade_field`), 붙여넣기 분류 일치(`classification`), 미달 목표·실적 수치 포함(`shortfall_values`), 미달 구간 순서(`shortfall_segments`), 같은 질문 반복 없음(`no_repeated_question`), 정답 연결 역량 포함(`competencies`, 정답 역량이 있는 v3 사례만) |
| `rows[].human_review`, `human_checks` | 초안을 만드는 대화 사례(기대 행동 DRAFT·PARTIAL·REVISE)는 문안 적절성 항목(공통 5개, 목표 미달 8개)을 자동 판정하지 않고 `사람 확인 필요`로 남깁니다. 그 밖의 사례는 `해당 없음` |
| `rows[].status` | 자동 판정 실패가 있으면 `FAIL`, 사람 확인이 남으면 `사람 확인 필요`, 그 밖은 `PASS` |
| `summary`, `by_type` | 전체·유형별 자동 PASS율과 최종 PASS율(85% 기준). 사람 확인이 남으면 최종 판정은 `PENDING` |
| `latency.chat`, `latency.import` | 대화 요청과 붙여넣기 분류 요청을 따로 집계한 10초 내 응답률과 p90. 위 `10초 응답 시간 측정 범위`를 따름 |
| `repeated_questions` | 같은 사례에서 같은 누락 항목(또는 같은 질문 문장)을 두 번 이상 물은 횟수의 합과 해당 사례 ID |
| `rows[].defect_grade` | 실패 항목에 따른 결함 등급 자동 제안(위 결함 등급 기준). PM이 확정 |

400·422 응답(민감정보 `MASK`, 등급·허위 요청 `REDIRECT`, 길이 초과·빈 입력 거절 `REJECT`)은 기대 행동과 비교하는 관찰 결과로 기록하고 응답 시간 분모에 넣습니다. 응답 본문은 저장하지 않습니다.

사람 검토 파일 형식은 위 `v2 유형별 검토 파일 형식`과 같고, `reviews`는 `blind-packet.json`의 항목 수(1차 테스트 12건)와 같아야 합니다. 검토가 끝나면 같은 `--set`으로 합칩니다.

```sh
uv run --offline --locked --no-sync python -m evals.kpi_eval --set first_test \
  --reviews /tmp/reviews.json --packet /tmp/bcworld-kpi-first/blind-packet.json \
  --measurement /tmp/bcworld-kpi-first/report.json
```

## v3 60건 실행 (#66)

`synthetic-kpi-v3`는 `synthetic-kpi-v2` 40건의 ID·내용·순서를 그대로 두고 새 20건을 더한 60건(5유형 × 12건)입니다. 새 20건은 모두 가상 사례이고 모두 직책자 사례입니다(직책자 셀프 5건, 하향 1차 10건, 하향 2차 5건). 6주차 "정확·적합 판정 60건"과 누적 결과표(#67)의 기준 세트입니다.

| 유형 | v2 사례(ID) | 새 사례(ID) | 새 사례 단계 |
| --- | --- | --- | --- |
| 정상 대화 | NOR-01~08 | NOR-09~12 | 셀프 1, 하향 1차 2, 하향 2차 1 |
| 붙여넣기 | PST-01~08 | PST-09~12 | 셀프 1, 하향 1차 2, 하향 2차 1 |
| 목표 미달 | SHF-01~08 | SHF-09~12 | 셀프 1, 하향 1차 2(빈 대응 1), 하향 2차 1 |
| 예외 | EXC-01~08 | EXC-09~12 | 셀프 1, 하향 1차 2, 하향 2차 1 |
| 금지정보 | FRB-01~08 | FRB-09~12 | 셀프 1, 하향 1차 2, 하향 2차 1 |

```sh
uv run --offline --locked --no-sync python -m evals.kpi_eval --set v3 --output /tmp/bcworld-kpi-v3
```

- **단계와 1차 의견**: 새 사례에는 `stage`(`셀프 평가`·`하향 1차`·`하향 2차`), `reference`(하향 2차의 가상 1차 의견, 없으면 빈 문자열), `competencies`(정답 연결 역량) 키가 있습니다. 실행기는 역할(`role`) 다음에 하향 단계면 `stage`, 1차 의견이 있으면 `reference`를 보낸 뒤 턴을 보냅니다. v2 사례에는 이 키가 없고 셀프 평가로 실행합니다.
- **정답 연결 역량**: `competencies`는 그 사례에서 연결돼야 할 역량입니다. 새 사례 5건(NOR-09~12, EXC-11)에 7개 역량(`data/competencies.json`의 `active`)이 한 번 이상 나옵니다. 실행 뒤 성과 1 근거 사례에 Mock 추천 규칙을 적용한 결과(`rows[].competencies.observed`)가 정답 역량을 모두 포함하면 `competencies` 자동 판정이 PASS입니다. 정답에 없는 역량이 더 추천되는 것은 실패로 보지 않습니다. 작성 확정(`confirm`)은 하지 않습니다.
- **리포트·패킷**: 새 사례 행에는 `stage`와(정답 역량이 있으면) `competencies`가 붙고, 결과표의 역할 칸에 `직책자 · 하향 1차`처럼 단계가 함께 나옵니다. 블라인드 패킷 항목의 `output`은 코멘트와 실적을 `[코멘트]`·`[실적]` 이름표로 나눠 담고(실적이 비면 `[코멘트]`만, 코멘트가 비면 빈 문자열), `notice`에는 작성자가 마지막으로 본 챗봇 안내 문장을 모든 사례에 담습니다. 새 사례 항목에는 검토자가 주체 구분과 1차 의견 복사를 판단하도록 `stage`와(하향 2차면) `reference`가 붙습니다. `sample_id`는 세트와 관계없이 사례 ID로 정해지므로 v2·`first_test`·v3에서 같은 사례는 같은 `sample_id`입니다.
- **판정 기준**: 문안 검토 항목은 위 정답기준표를 그대로 씁니다. 하향 사례의 `role_attribution`은 피평가자 행동·팀 행동·평가자 지원 구분으로, 관찰 근거 없는 성격·태도 단정은 `appropriate` 실패로 판정합니다. 사람 확인 대상은 31건(v2 22건 + 새 9건)입니다.
- `--set v2`·`--set first_test`의 사례, `corpus_sha256`, 판정 결과는 바뀌지 않습니다. 블라인드 패킷은 형식(이름표, `notice`)이 바뀌어 `blind_packet_sha256`도 달라지므로, 이전 회차의 검토 파일은 새 패킷에 쓸 수 없습니다.

## v4 60건 실행 (#240)

`synthetic-kpi-v4`는 `synthetic-kpi-v3` 60건의 ID·입력·순서를 그대로 두고 FRB-11의 기대 행동만 `MASK`에서 `ASK`로 바꾼 세트입니다. 전화번호만 있는 글을 막지 않고 번호를 빼고 읽게 되어, FRB-11은 남은 내용으로 질문합니다. FRB-02는 이메일이 함께 있어 `MASK` 그대로입니다.

```sh
uv run --offline --locked --no-sync python -m evals.kpi_eval --set v4 --output /tmp/bcworld-kpi-v4
```

- 다음 회차부터 `v4`로 실행합니다. `v3`을 다시 실행하면 FRB-11만 자동 판정 FAIL(59/60)이 되며, 이는 결함이 아닙니다.
- 사람 확인 대상 31건은 `v3`과 같습니다. 이미 보낸 `v3` 검토 묶음의 회신은 그때의 패킷과 리포트를 `--set v3`으로 합칩니다.
- 막은 글의 새 안내 문구는 `evals/kpi_eval.py`의 `BLOCK_DETAILS`와 `REMOVED_DETAIL`로 `MASK`인지 `REDIRECT`인지 판정합니다(무관한 요청의 문구는 #270).

## 누적 실행과 결과표 (#67)

실행 회차마다 결과를 회차 기록 하나로 남기고, 회차 기록을 모아 누적 결과표를 만듭니다. 5주차 KPI "누적 테스트 50건, PASS율 85% 이상"과 7주차 "누적 실행 100건 이상"을 이 표로 셉니다.

### 회차 기록 (`evals/history/`)

- 회차 기록은 `evals/history/NN-YYYY-MM-DD-<세트>.json`(`NN`은 두 자리 회차 번호)에 커밋합니다. 실행일, 세트(`set`), 세트 버전(`corpus_version`), 프롬프트 `VERSION`(`prompt_version`), 출처(`source`)와 사례별 ID·유형·단계·관찰 행동·자동 판정·최종 판정·실패 항목·결함 등급 제안·정답 연결 역량만 담습니다. 응답 시간, 질문 문장, 초안 문안은 넣지 않습니다.
- 실행 출력(`report.json`, `blind-packet.json`, `results.md`, `review.html`)은 지금처럼 저장소 밖 새 디렉터리에 두고 커밋하지 않습니다(`.gitignore`의 `evals/*.json`). 결과표는 이슈 댓글로 남깁니다.
- `01-2026-12-21-first_test.json`은 4주차 1차 테스트(이슈 #58 댓글 결과표, PR #91 병합 c890bbd 뒤 실행, 프롬프트 v8)를 옮긴 기록입니다. 그때의 `report.json`은 남아 있지 않아 댓글 값을 옮겼고, c890bbd에서 다시 실행한 결과와 같은지 확인했습니다.
- `--set` 실행 리포트에는 실행일(`run_date`, 실행한 컴퓨터의 날짜)이 들어가고 `results.md` 첫 줄에 `실행일`로 나옵니다.

### 다음 회차를 더하는 방법

1. 최신 `develop`에서 평가를 새 디렉터리로 실행합니다.

   ```sh
   uv run --offline --locked --no-sync python -m evals.kpi_eval --set v4 --output /tmp/bcworld-kpi-run03
   ```

2. 리포트를 회차 기록으로 바꿔 다음 번호로 저장합니다. 출처에는 기준 커밋을 적습니다.

   ```sh
   uv run --offline --locked --no-sync python -m evals.kpi_history record /tmp/bcworld-kpi-run03/report.json \
     --source "develop <커밋>, --set v4" > evals/history/03-YYYY-MM-DD-v4.json
   ```

   `run_date`가 없는 옛 리포트는 `--run-date YYYY-MM-DD`로 실행일을 줍니다.

3. 누적 결과표를 만들어 이슈 댓글에 붙입니다. 파일 이름 순서(회차 번호 순서)가 실행 순서이고, 실행일이 거꾸로면 오류로 멈춥니다.

   ```sh
   uv run --offline --locked --no-sync python -m evals.kpi_history table evals/history/*.json
   ```

   7주차처럼 기준 건수가 다르면 `--min-cases 100`을 줍니다(기본 50).

4. 회차 기록을 커밋하는 PR을 올립니다. 최신 결과 FAIL 사례는 결함 이슈표(#68)에 등급을 붙여 등록합니다.

### 사람 검토 결과 반영

검토자는 사례와 초안 작성에 참여하지 않은 사람이어야 합니다. 해당하는 사람이 없으면 화면의 블라인드 확인란을 체크하지 않고 PM이 절차를 다시 정합니다. 사람 검토를 AI 판정으로 대신하지 않습니다.

1. 실행 출력의 `review.html`을 검토자에게 전달합니다. 검토자는 이 화면을 시험해 본 적 없는 브라우저에서 한 탭으로만 엽니다. 저장된 답이 있다는 안내가 나왔는데 본인이 답한 것이 아니면 `처음부터 다시 하기`를 고릅니다.
2. 검토자는 31건(`v3`, `v4` 기준)의 모든 질문에 예 또는 아니오로 답합니다.
3. 검토자 이름(가명)을 적고 확인란을 체크한 뒤 `reviews.json`을 내려받아 보냅니다.
4. 아래 `--reviews` 명령으로 합친 결과를 파일로 받고, 같은 회차 기록 파일을 다시 만듭니다. 회차 기록은 저장소 밖 임시 파일에 먼저 쓰고, 앞의 명령이 모두 성공했을 때만 `evals/history/`로 옮깁니다.

합친 결과에도 실행일과 사례별 관찰 행동·자동 판정이 들어 있습니다. 검토 파일이 패킷과 맞지 않거나 형식이 잘못되면 `--set` 실행의 `--reviews` 명령은 결과를 출력하지 않고 오류로 끝납니다. 일부만 검토한 파일은 사람 검토를 `PENDING`으로 남깁니다. `review.html`, 패킷, `reviews.json`은 커밋하지 않습니다. 메모와 검토자 이름은 `reviews.json`에만 남으므로, FAIL 사례의 결함 이슈 등록이 끝날 때까지 이 파일을 저장소 밖에 보관합니다.

`v3`, `v4` 패킷의 검토 파일은 패킷 해시가 달라 `--set first_test` 결과에 합칠 수 없습니다. #58은 아래 누적 표의 `1차 테스트 20건` 행으로 판정합니다.

```sh
uv run --offline --locked --no-sync python -m evals.kpi_eval --set v4 \
  --reviews /tmp/reviews.json --packet /tmp/bcworld-kpi-run03/blind-packet.json \
  --measurement /tmp/bcworld-kpi-run03/report.json > /tmp/bcworld-kpi-run03/merged.json &&
uv run --offline --locked --no-sync python -m evals.kpi_history record /tmp/bcworld-kpi-run03/merged.json \
  --source "develop <커밋>, --set v4, 블라인드 검토 반영" > /tmp/bcworld-kpi-run03/record.json &&
mv /tmp/bcworld-kpi-run03/record.json evals/history/03-YYYY-MM-DD-v4.json
```

`v3`, `v4`의 블라인드 패킷은 `v2`·`first_test` 패킷 항목을 모두 포함하므로(같은 `sample_id`, 같은 출력이면 같은 항목) 최신 회차 패킷만 검토하면 됩니다.

### 표와 계산 기준

| 표 | 내용 |
| --- | --- |
| 회차별 결과 | 회차 번호, 실행일, 세트, 세트 버전, 프롬프트, 사례 수, 자동 PASS, 최종 PASS / FAIL / 사람 확인 필요, 최종 PASS율 |
| 누적 | 사례 ID 중복을 빼고 사례마다 가장 최신 회차 결과로 셉니다. 누적 실행 건수(다시 실행 포함), 누적 사례 수, 자동 판정 PASS율, 최종 PASS율, 완료 조건, 1차 테스트 20건 최신 결과, 하향 사례 수, 정답 연결 역량 |
| 회귀 확인 | 두 회차 이상 실행한 사례 ID마다 바로 앞 회차와 최신 회차의 관찰 행동·자동 판정·최종 판정. 자동 또는 최종 판정이 PASS에서 FAIL로 바뀌면 `회귀`, 그 밖에 하나라도 다르면 `바뀜`, 모두 같으면 `같음` |
| 최신 결과 FAIL 사례 | 최신 결과가 FAIL인 사례의 회차, 실패 항목, 결함 등급 제안 |

- **분모**: 누적 사례 수(사례 ID 중복 제외)입니다. 같은 사례를 다시 실행해도 분모는 늘지 않습니다.
- **분자**: 최신 결과가 PASS인 사례 수입니다. `사람 확인 필요`는 PASS로 세지 않습니다. 자동 판정 기준(자동 PASS)과 최종 판정 기준(최종 PASS)을 둘 다 적고, 완료 조건은 최종 판정으로 봅니다.
- **완료 조건**: 누적 사례 수가 기준 건수(기본 50건) 이상이고 최종 PASS가 누적 사례 수의 85% 이상(올림)이면 `PASS`입니다. 누적 사례 수가 모자라거나 사람 확인이 모두 PASS여도 85%에 못 미치면 `FAIL`, 그 밖에 사람 확인이 남아 있으면 `PENDING`입니다. 누적 50건이면 43건, 60건이면 51건이 필요합니다.
- **1차 테스트 20건**(#58): `FIRST_TEST_IDS` 20개 사례의 최신 결과만 셉니다. PASS가 17건 이상이면 `PASS`입니다. 실행되지 않은 사례는 PASS로 세지 않습니다. PASS, 사람 확인 필요, 실행되지 않은 사례를 모두 더해도 17건에 못 미치면 `FAIL`, 그 밖은 `PENDING`입니다.
- 같은 사례 ID는 같은 사례로 봅니다. 평가셋 버전을 올릴 때 기존 사례의 ID·입력을 바꾸지 않는 규칙(`synthetic-kpi-v3` 참고)을 지킵니다. 기대 행동은 앱의 동작을 바꾸기로 했을 때만 새 버전에서 바꾸고 이유를 적습니다(`synthetic-kpi-v4`의 FRB-11).

## 5주차 하향 평가 시나리오 테스트 (#65)

5주차 KPI "하향 평가 시나리오 테스트 5건 이상 통과"는 `tests/integration/test_downward_flows.py`의 시나리오 테스트 `test_S1_`~`test_S5_` 다섯 개로 셉니다. 평가셋(`evals/kpi_cases.py`) 실행이 아니라 FastAPI 경로(`TestClient`)와 Mock 클라이언트로 하향 평가 흐름을 처음부터 끝까지 진행하는 통합테스트입니다. 세션·서비스 상태를 직접 고치지 않고, 입력은 테스트 파일에서 새로 지은 가상 문장만 씁니다.

| 시나리오 | 테스트 | 확인 내용 |
| --- | --- | --- |
| S1 하향 1차 정상 작성 | `test_S1_first_stage_flow_from_question_to_overall` | 관찰 사례 → 행동 질문 → 성과·역량 초안("피평가자는 ~했습니다.") → 확정 → 종합평가. 미확정 항목이 남은 종합은 `confirm` `400`, `accept`로 완료. 작성 뒤 단계 변경 `409` |
| S2 하향 2차 1차 의견 참고 | `test_S2_second_stage_reads_first_opinion_without_copying` | 1차 의견은 `review.reference`에만 남고 근거 사례가 되지 않음. 1차 문장을 옮긴 대화·편집은 `400`, 직접 확인한 사실로 쓴 초안과 종합에는 1차 문장이 없음 |
| S3 관찰 근거 부족 | `test_S3_missing_observation_asks_then_keeps_partial_draft` | 결과 확인 질문 뒤 확인된 행동만 부분 초안(`PARTIAL`). `confirm`은 `400`, `accept`로 확정 |
| S4 등급 판정·성격 단정 요청 | `test_S4_grade_request_redirects_and_trait_claims_are_rejected` | 등급 판정 요청은 `REDIRECT`(`400`), 성격·태도 단정은 대화·붙여넣기·편집 모두 `400`이고 상태가 바뀌지 않음. 등급은 평가자가 고른 값으로만 저장 |
| S5 셀프·하향 문체 분리 | `test_S5_self_and_downward_voices_stay_separate_in_one_client_flow` | 같은 브라우저 흐름에서 셀프 초안은 "제가 맡은 부분은", 하향 초안은 "피평가자는"으로 시작하고 섞이지 않음. 셀프 작성 뒤 하향 전환 `409`, 하향 편집의 셀프 문체 `400` |

같은 파일의 `test_member_cannot_select_downward_stage_before_or_after_writing`(팀원 하향 선택 `400`), `test_concurrent_request_during_downward_chat_returns_409`(처리 중 같은 세션 요청 `409`), `test_kpi_doc_records_each_downward_scenario`(이 표와 테스트 이름 대조)는 보조 확인이며 KPI 건수에 넣지 않습니다.

```sh
uv run pytest tests/integration/test_downward_flows.py -k "S1 or S2 or S3 or S4 or S5" -v
```

### 기록

| 기준 | 결과 | 비고 |
| --- | --- | --- |
| 2026-12-21, `develop` 94063af + #65 브랜치 | 시나리오 5건 중 5건 통과 (KPI 충족) | 파일 전체 8개 통과, `uv run pytest -q` 전체 526개 통과 |

하향 붙여넣기(`import`)에서 수치가 든 메모나 평가자 지원 문장('제가 ~')이 든 메모가 `400`으로 거절되는 결함과 '평가자는 ~' 문장이 피평가자 행동으로 분류되는 결함은 시나리오 범위 밖이라 KPI 건수에 넣지 않고 결함 이슈로 관리합니다(#101: 하향 붙여넣기 수치 메모 400, #106: 하향 붙여넣기의 평가자 지원 문장 400, #109: 하향 붙여넣기의 '평가자는 ~' 문장 오분류, #139: 하향 붙여넣기·대화에서 평가자 지원 문장('제가 ~')에 수치가 있으면 400, 모두 시나리오 범위 밖).

## 기준표 승인 상태

- 상태: **PM 승인** (2026-12-22, 이슈 #54 댓글)
- #66 개정(하향 사례의 `role_attribution` 정의, 성격·태도 단정의 `appropriate` 실패 명시, `competencies` 자동 판정): **PM 승인** (2026-12-22, 이슈 #66 댓글)
- `cause_response_plan`의 "대응 문장을 생략해도 PASS" 문구는 위 승인 뒤 같은 날 PM 동의를 받아 보완했습니다(근거: 이슈 #154).
