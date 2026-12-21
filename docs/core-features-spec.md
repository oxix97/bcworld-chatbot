# 핵심 기능 F1~F3 정의와 기능 명세 15개 대조표

- **관련 이슈:** `#55` (DOC-01)
- **기준 커밋:** `origin/develop` (`b3975e3`)
- **목적:** 3주차 KPI("핵심 기능 3개 정의 확정", "기능 명세 대조 15개 완료")를 충족하고, 4주차 KPI("핵심 기능 3개 중 2개 이상 통합테스트 통과", `#59`)의 검증 범위를 고정합니다.

> [!IMPORTANT]
> **기능 명세 15개 출처 및 확인 필요 안내**
> 저장소(`README.md`, `docs/*.md`, `src/`, `tests/`, 이슈 `#1~#70`)에는 공식 "기능 명세 15개" 원문 목록이 존재하지 않습니다.
> 따라서 본 문서는 현재 구현(`b3975e3`)과 열린 이슈(`#31~#70`)를 근거로 15개 항목(`SP-01`~`SP-15`)을 구성해 대조했습니다. PM이 보유한 기능 명세 원문이 있다면 해당 원문의 항목 명칭·구성에 맞춰 대조표를 확정해야 합니다.

---

## 1. 핵심 기능 F1~F3 정의

### F1. 경험 입력·자동 분류 (Experience Input & Auto-Classification)

- **정의:** 사용자가 기존 실적 메모(업무일지·주간보고 등, 최대 3,000자)를 붙여넣거나 대화로 입력하면, AI가 업무 단위로 사례를 나누어 STAR 사실을 추출하고 `성과 1` / `성과 2` / `사용 안 함` 슬롯에 배정·수정·합치기까지 마치는 기능입니다.
- **입력 → 처리 → 출력:**
  - **입력:** 기존 실적 메모 일괄 붙여넣기, 대화형 단일 경험 발화, 슬롯 배정/병합 명령(`import` / `assign` / `merge`)
  - **처리:** 업무 단위 사례 분리, 개인/팀 역할 구분, STAR 사실 추출, 활동 목록 입력 시 본인 수행 행동 1건 재질문
  - **출력:** 업무별 `Experience` 목록, 배정 슬롯, 확인된/빠진 필드, 원문 인용, 예상 질문 수, 목표 미달 여부(`imports`)
- **경계 원칙:** 원문에 없는 사실·수치를 생성하지 않으며, 민감정보(`MASK`)와 허위·등급 요청(`REDIRECT`)을 차단합니다. 시연과 테스트는 가상(합성) 사례만 사용합니다.
- **연결 이슈:** `#31`(AI-01 분할 추출), `#34`(AI-04 시연 데이터 정합성), `#36`(BE-01 `import`/`assign`/`merge`), `#44`(FE-02 시작 방식 선택), `#45`(FE-03 붙여넣기 화면), `#46`(FE-04 분류 확인 화면)
- **4주차 통합테스트(`#59`) 기준:** 업무 3개 가상 메모 `import` → 3건 분할, 성과 1·2 배정 + 1건 제외 → `assign` 재배정 시 해당 업무만 재정리, 동시 요청 `409` 및 실패 시 기존 상태 보존을 검증합니다.

### F2. 질문·초안 생성 (Targeted Questioning & Draft Generation)

- **정의:** 이미 확인된 항목은 다시 묻지 않고 빠진 정보만 사례당 최대 3회까지 질문(직책자 맥락 질문·목표 미달성 원인→대응→계획 가이드 포함)하여, 정중한 서술형 성과·역량 초안(부분 초안 및 미달성 4구간 초안 포함)을 생성·수정·정정하는 기능입니다.
- **입력 → 처리 → 출력:**
  - **입력:** 누락 항목 답변, 역할/수치 정정, 건너뛰기(`skip`), 직접 편집(`edit`), 표현 수정 요청(`revise`/`apply`/`keep`), 피드백 요청(`feedback`)
  - **처리:** 확인된 근거 기반 누락 항목 판별, 직책자 5개 주제 맥락 질문, 목표·실적 대비 미달성 분기 질문, 정중한 서술형 종결 변환, 수정 시 연결 항목 `NEEDS_REVIEW` 전파
  - **출력:** 근거 출처(`memo`/`answer`), 남은 질문 수, 달성률(API·화면 표시 전용), 성과·역량 초안(부분 초안 포함) 및 피드백
- **경계 원칙:** 생성 문안에 계산된 `%`·근거 없는 수치·과장·완료형 미래 계획·등급 추천/판정을 넣지 않습니다(`safety.validate`, `grounding.require_grounded_numbers`). 같은 사례를 성과에서 역량으로 재사용할 때 중복 질문 0건과 사례당 질문 3회 상한을 지킵니다.
- **연결 이슈:** `#32`(AI-02 목표·실적 추출과 미달 질문), `#33`(AI-03 미달 초안 템플릿), `#37`(BE-02 미달 필드·질문 분기), `#38`(BE-03 중복 질문 방지·출처 표시), `#41`(BE-06 달성률 응답 분리), `#47`(FE-05 확인 근거·남은 질문 UI), `#48`(FE-06 미달 가이드 UI), `#49`(FE-07 초안 우측 패널 정리). *(5주차 확장: `#61` 역량 7개 초안, `#63` 하향 문체)*
- **4주차 통합테스트(`#59`) 기준:** 목표 미달 사례에서 원인→대응→계획 순서로 질문한 뒤 미달 초안(실적 문장·원인·대응·계획 포함, 계산된 `%`·등급 표현 없음)이 생성되는지, 메모로 이미 채운 항목 재질문이 0건인지 검증합니다.

### F3. 확정·검토 (Confirmation, Overall Summary & Final Review)

- **정의:** 작성자가 초안을 검토·확정(`confirm`/`accept`)하고 직접 등급을 선택한 뒤, 확정된 성과를 활성 역량 전체에 일괄 추천·연결(`link_all`)하고, 종합평가(임시/완성 구분) 생성 및 최종 검토(미완료 바로가기·복사·비제출 확인)로 리뷰를 마무리하는 기능입니다.
- **입력 → 처리 → 출력:**
  - **입력:** 항목별 확정/부분 수락(`confirm`/`accept`), 작성자 직접 등급 선택(`grade`), 역량 연결(`link`/`link_all`/`new`), 종합 생성(`overall`)
  - **처리:** 확정 조건 및 안전성 검사, 역량 일괄 추천·연결, 중복 제거 종합 문안 생성, 미확정 항목 포함 여부(`partial`) 판별, 근거 변경 시 연결 항목 및 종합 `NEEDS_REVIEW` 전환
  - **출력:** `CONFIRMED`/`NEEDS_REVIEW` 상태 전이, 역량 일괄 추천 결과, `partial`·반영 항목 목록을 포함한 종합 문안, 전체/항목별 복사 가능한 최종 검토 뷰
- **경계 원칙:** 등급은 반드시 작성자(하향 평가 시 평가자)가 직접 선택하며, 역량 `D`는 `개선필요`·성과/종합 `D`는 `미흡`으로 표기합니다. 최종 검토의 완료 표시는 화면 검토 상태이며 실제 인사평가 제출이 아닙니다.
- **연결 이슈:** `#39`(BE-04 역량 일괄 추천·`link_all`), `#40`(BE-05 종합 `partial` 상태), `#50`(FE-08 역량 일괄 추천 화면), `#51`(FE-09 종합 임시·완성 표시), `#52`(FE-10 최종 검토 미완료 바로가기). *(5주차 확장: `#61` 역량 7개, `#62`·`#64` 하향 평가)*
- **4주차 통합테스트(`#59`) 기준:** 성과·역량 확정 → 종합평가 생성 → 최종 검토 조회 흐름과, 사례 변경 시 연결 항목 및 종합평가가 `NEEDS_REVIEW`로 전환되는지 검증합니다.

### 공통 기반 (Common Flow, Safety & Extensions)

- **역할:** 웹 5단계 공통 진행 표시(`#42`, `#43`), 안전·근거·프라이버시·세션 복원 경계, 4주차 통합테스트(`#59`), 5주차 역량 7개 활성화(`#61`) 및 하향 평가 확장(`#62~#65`), 사용 가이드 문서화(`#70`)를 담당합니다.

---

## 2. 기능별 이슈 연결표

| 구분 | 핵심 범위 | 명시 연결 이슈 (`#55`) | 연계 확장·검증 이슈 |
|---|---|---|---|
| **F1** | 경험 입력·자동 분류 | `#31`, `#34`, `#36`, `#44`, `#45`, `#46` | `#59` |
| **F2** | 질문·초안 생성 | `#32`, `#33`, `#37`, `#38`, `#41`, `#47`, `#48`, `#49` | `#59`, `#61`, `#63` |
| **F3** | 확정·검토 | `#39`, `#40`, `#50`, `#51`, `#52` | `#59`, `#61`, `#62`, `#64` |
| **공통** | 흐름 단순화·진행 표시·안전·확장 | `#42`, `#43` | `#59`, `#61`, `#62`, `#63`, `#64`, `#65`, `#70` |

---

## 3. 기능 명세 15개 대조표 (`b3975e3` 기준)

### 판정 기준
- **구현됨:** 핵심 백엔드·정책·UI 흐름이 현재 `develop`(`b3975e3`)에 구현되어 있고 자동 테스트로 검증됨(세부 정합성·UI 정리 이슈가 남아 있더라도 핵심 기능 자체는 동작).
- **일부:** 일부 하위 기능은 구현·테스트되었으나 목표 명세의 핵심 확장(예: 일괄 추천, 임시/완성 구분, 역량 7개, 새 UI)이 미구현 상태.
- **없음:** 해당 기능의 데이터 모델·API·AI 처리·UI가 현재 코드에 구현되어 있지 않음(모든 `없음` 항목에 담당 이슈 연결).

| ID | 기능 영역 | 기능 명세 항목 | 판정 | 현재 구현 근거 (`파일:줄` · 테스트 이름) | 담당 이슈 |
|---|---|---|---|---|---|
| SP-01 | F1 · 공통 | 시작 화면 작성 방식 선택(붙여넣기/대화), 팀원·직책자 역할 선택(시작 후 잠금) 및 5단계 진행 표시 | **일부** | **구현:** `src/review_chatbot/domain/models.py:17,106-115` (`WRITING_ROLES`, `role_change_allowed`), `src/review_chatbot/services/review.py:57-66` (`op=="role"`, `RoleChangeLocked`), `src/review_chatbot/api.py:120-140` (`422`/`409`), `web/src/main.tsx:443-481`, `src/review_chatbot/ui/home.py:16-31`, `web/src/main.tsx` (`isSettled`·`reviewProgress`·`progressLabel`: 리뷰 항목 키 수에서 계산한 `평가 항목 N개 중 M개 완료`·`작성할 평가 항목 N개` 진행 문구, `stages`: `경험 입력`→`성과 정리`→`역량 정리`→`종합평가`→`최종 검토` 5단계와 단계별 첫 미완료 항목 이동, 접을 수 있는 `역량 정리` 묶음, 성과 업무 제목 한 줄 표시, `#43`), `web/src/style.css` (640px 이하 단계 이름 줄바꿈, `.workTitle`, `.skillGroup`, `#43`)<br>**미구현:** 작성 방식 2카드 선택<br>**테스트:** `tests/integration/test_review_roles.py::test_leadership_question_uses_context_without_claiming_team_work`, `test_grade_is_work_and_cannot_be_erased_by_role_change`, `test_streamlit_changes_prompt_on_selected_role`, `tests/integration/test_demo_scope.py::test_streamlit_home_discloses_demo_boundaries`, `tests/integration/test_progress_ui.py`(5단계·진행 문구·단계 이동·375px CSS 규칙, `#43`), `tests/integration/test_user_guide.py::test_user_guide_shows_five_stages_and_progress_count` | `#42`, `#43`, `#44` |
| SP-02 | F1 | 대화형 단일 업무 경험 입력, STAR 사실 추출 및 활동 목록 입력 시 본인 수행 행동 1건 재질문 | **구현됨** | **구현:** `src/review_chatbot/domain/models.py:36-51` (`Experience`), `src/review_chatbot/services/review.py:19-26,194-236` (`activity_only`, `extract_evidence`), `src/review_chatbot/ai/mock.py:8-77`, `src/review_chatbot/ai/mock.py:422-427` (`extract_evidence` 본인 행동 판정 동사에 `정하`·`정했`·`정해`(`일정하`·`정해진`·`정해져` 제외)와 `조율` 추가: 셀프 `우선순위·일정 조율` 답변 칩과 같은 뜻의 직접 입력을 본인 행동(`action`)으로 기록, `#118`), `src/review_chatbot/ai/mock.py:65-77` (`_HADA_ACTION`: 저장소가 행동·대응 어휘로 쓰는 업무 하다 동사 어근(`점검`·`관리`·`전달`·`공유`·`배치`·`배분` 등)을 활용 어미(`했`·`하였`·`해`·`하고`·`하여`·`함`)와 붙어 있을 때만 본인 행동으로 판정, `전달받`·`관리하는`·`점검할`·`공유하지`·`해야`·`하고 싶`과 계획 문장은 제외: 셀프 팀원·직책자와 하향 1차·2차 행동 답변이 동사 종류와 관계없이 기록, `#120`), `src/review_chatbot/ai/gemini.py:143-215`, `web/src/main.tsx:594-696`<br>**참고:** Mock 제목 고정(`mock.py:88-96`)·예시 정합성 보완 필요<br>**테스트:** `tests/unit/test_service.py::test_progressive`, `tests/integration/test_review_output_boundary.py::test_initial_activity_list_asks_for_ownership_before_provider`, `tests/integration/test_gemini.py::test_vague_improvement_requires_action`, `tests/integration/test_review_roles.py::test_leadership_draft_uses_only_explicit_personal_action`, `tests/unit/test_service.py::test_mock_action_verbs_cover_priority_and_coordination`, `tests/integration/test_downward_stage_ui.py::test_self_priority_chip_records_action_and_asks_result`, `test_every_answer_chip_records_intended_field`(답변 칩 기록, `#118`), `tests/unit/test_service.py::test_mock_action_verbs_cover_hada_work_verbs`, `test_mock_hada_action_splits_found_result`, `tests/integration/test_action_verbs.py` 전체(행동 답변 동사, `#120`) | `#34`, `#118`, `#120` |
| SP-03 | F1 | 기존 실적 메모 일괄 붙여넣기(최대 3,000자) 및 줄바꿈·글머리표 기반 업무 단위 자동 분할(`import`) | **없음** | **부재 근거:** `src/review_chatbot/ai/mock.py:9` (`split(". ")[0]` 첫 문장만 사용), `src/review_chatbot/ai/gemini.py:160-163` (`a.multiple` 거절), `src/review_chatbot/api.py:30-49` (`Command.op`에 `import` 없음), `src/review_chatbot/services/review.py:57-85` (`import` 경로 없음), `web/src/main.tsx:432-496` (붙여넣기 화면 없음)<br>**관련 기존 테스트:** `tests/integration/test_gemini.py::test_separate_work_only_after_choice` (현재 다중 업무 거절 동작 검증) | `#31`, `#36`, `#45`, `#59` |
| SP-04 | F1 | AI 업무별 분류 결과 카드 확인, 성과 슬롯 배정(`성과 1`/`성과 2`/`사용 안 함`) 변경(`assign`) 및 업무 합치기(`merge`) | **없음** | **부재 근거:** `src/review_chatbot/api.py:30-49` (`assign`/`merge` 미정의), `src/review_chatbot/api.py:82-104` (`view()`에 `imports` 응답 필드 없음), `src/review_chatbot/services/review.py:85-193` (슬롯 재배정·병합 미구현), `web/src/main.tsx:432-542` (분류 결과 확인 화면 없음) | `#36`, `#46`, `#59` |
| SP-05 | F2 | 누락 정보 기반 후속 질문, 직책자 맥락별 질문, 사례당 질문 상한(3회)·건너뛰기(`skip`) 및 확인 근거 출처(`memo`/`answer`)·중복 질문 방지 | **일부** | **구현:** `src/review_chatbot/domain/models.py:43` (`asked`, `max_length=3`), `src/review_chatbot/policies/questions.py:4-26` (`missing`), `src/review_chatbot/policies/role_questions.py:7-60` (`_TOPICS`, `role_question`), `src/review_chatbot/services/review.py:291-334` (`ASK`, `skip`, `ask_skill`), `web/src/main.tsx:910-916`<br>**미구현:** 근거 출처(`memo`/`answer`)·남은 질문 수 응답 및 확인 근거 점선 박스·답변 칩 UI, 성과→역량 중복 질문 0건 전용 테스트<br>**테스트:** `tests/unit/test_service.py::test_partial`, `tests/integration/test_screen_api.py::test_chat_partial`, `tests/integration/test_review_roles.py::test_leadership_question_uses_context_without_claiming_team_work`, `tests/integration/test_gemini.py::test_questions_and_retry` | `#38`, `#47`, `#59` |
| SP-06 | F2 | 목표·실적·단위 추출, 달성률 서버 계산(응답·화면 표시 전용) 및 목표 미달성 3단계 가이드 질문(원인→대응→계획) | **없음** | **부재 근거:** `src/review_chatbot/domain/models.py:36-46` (`goal`/`actual`/`cause`/`response`/`plan` 필드 없음), `src/review_chatbot/policies/questions.py:4-26` (미달 질문 분기 없음), `src/review_chatbot/ai/mock.py:44-45` ("목표" 문장이 `task`로 들어감), `src/review_chatbot/policies/grounding.py:68-79` (계산된 `%` 문안 차단은 존재하나 달성률 응답 필드 미분리), `web/src/main.tsx:831-916` (목표 대비 실적 카드·3단계 진행 UI 없음) | `#32`, `#37`, `#41`, `#48`, `#59` |
| SP-07 | F2 | 정중한 서술형 성과·역량 초안(부분 초안 포함) 생성, 목표 미달성 4구간(실적·원인·대응·계획) 템플릿 및 3단 우측 초안 패널 정리 | **일부** | **구현:** `src/review_chatbot/services/review.py:336-365` (`render`, `offer`), `src/review_chatbot/ai/mock.py:88-107`, `src/review_chatbot/ai/mock.py:29-33,146-155` (`_ROLE_MODIFIER`·`_clean_title_target`: 대화 성과 제목(일반 `_derive_title`·목표 미달 `_shortfall_title`) 대상 앞의 행위자와 꾸밈말(`맡은`·`맡았던`·`맡고 있는`·`담당한`·`담당하는`·`진행한`·`수행한` 등)을 뗀 뒤 `가상`까지 떼어 업무 이름만 남김. 띄어 쓰지 않은 `맡은바`·`담당자`·`수행평가`와 `진행 상황`은 그대로, `#123`), `src/review_chatbot/ai/gemini.py:226-239`, `src/review_chatbot/policies/writing.py:6-52` (`formal`, `unique_sentences`), `web/src/main.tsx:664-696,917-958`<br>**미구현:** 목표 미달성 4구간 라벨 템플릿·미달 실적 누락 검증(`safety.validate`), 3단 우측 패널·주 버튼 1개 + 더보기 정리<br>**테스트:** `tests/unit/test_service.py::test_progressive`, `test_partial`, `tests/integration/test_gemini.py::test_same_two_sentences_split_without_losing_result`, `test_linked_skill_asks_before_drafting`, `tests/unit/test_shortfall_draft.py::test_shortfall_title_drops_role_modifier_after_actor`, `tests/unit/test_service.py::test_mock_title_drops_role_modifier`, `tests/integration/test_screen_api.py::test_shortfall_title_drops_role_modifier_through_api`(성과 제목 꾸밈말, `#123`) | `#33`, `#49`, `#59`, `#123` |
| SP-08 | F2 · F3 | 팀/개인 역할 정정·수치 충돌 감지 및 정정, 직접 편집(`edit`)·AI 표현 수정 제안(`revise`/`apply`/`keep`)·피드백(`feedback`) 및 `NEEDS_REVIEW` 재검토 전파 | **구현됨** | **구현:** `src/review_chatbot/services/review.py:77-94,147-168,237-290` (`invalidate`, `keep`, `edit`, `apply`, `revise`, `feedback`, `x.asked.remove`), `src/review_chatbot/ai/corrections.py:8-58` (`correct`), `src/review_chatbot/ai/mock.py:11-36,116-140`, `src/review_chatbot/ai/mock.py:202-241,379` (`AMBIGUOUS_COUNT_MESSAGE`, `_correct_count`: 같은 단위 수치가 여럿이면 정정 문장이 가리킨 값 하나만 바꾸고 대상을 정할 수 없으면 거절 — `#96`), `src/review_chatbot/policies/grounding.py:23-25,81-89` (`_REPLACEMENT`: 'A이 아니라 B' 정정의 B를 A와 같은 항목·기간으로 허용 — `#96`), `web/src/main.tsx:543-593,925-933`<br>**테스트:** `tests/unit/test_service.py::test_role`, `test_revision`, `test_duplicate_conflict`, `test_mock_role_correction_after_skill_answer`, `tests/integration/test_screen_api.py::test_edit`, `tests/integration/test_gemini.py::test_correct_count_keeps_link`, `test_correct_role`, `test_role_change_reopens_answered_skill_after_question_limit`, `tests/unit/test_count_correction.py`, `tests/integration/test_count_correction_api.py` | `#49`, `#59`, `#96` |
| SP-09 | F2 · F3 | 공통 역량 7개 전체 활성화(가상 행동 기준) 및 역량별 근거 추천·초안 생성(성과 2 + 역량 7 + 종합 1 = 10개 항목) | **구현됨** | **구현:** `data/competencies.json:1` (역량 7개 `active`, `inactive` 빈 목록), `src/review_chatbot/domain/models.py:15` (`C = list(criteria["active"])`), `src/review_chatbot/ai/mock.py:12,360-365` (`COMPETENCY_EVIDENCE` 역량별 근거 키워드, `recommend_competencies`), `src/review_chatbot/ai/prompts.py` (`CRITERIA`·`EXTRACT`·`QUESTIONS`가 데이터의 역량 기준을 읽음), `src/review_chatbot/services/review.py:479` (종합 `quality`를 `overall_scope()["partial"]`로 판정, `len(keys)==4` 제거 — `#40`)<br>**남은 정리:** `src/review_chatbot/ai/gemini.py:282`·`src/review_chatbot/api.py:97`의 `zip(C, [problem, expertise])` 2개 고정 필드 해소(`src/review_chatbot/ai/schemas.py` `Analysis.problem`·`expertise`), 역량 7개 화면 정리(`#43`, `#50`, `#52`)<br>**테스트:** `tests/unit/test_service.py::test_review_has_ten_entries_and_competency_d_label`, `test_prompts_read_competency_criteria_from_data`, `test_each_competency_drafts_validates_and_confirms`, `test_new_competency_question_answer_drafts`, `test_competency_questions_share_three_question_limit`, `test_overall_partial_until_all_items_confirmed_and_regenerated` | `#61`, `#40`, `#43`, `#50`, `#52`, `#70` |
| SP-10 | F3 | 확정 성과 기반 역량 추천·연결(`link`), 새 사례 분리(`new`) 및 성과 2건 확정 후 활성 역량 전체 일괄 추천·일괄 연결(`link_all`) | **구현됨** | **구현:** `src/review_chatbot/services/review.py:171-193` (`link`, `new`), `src/review_chatbot/api.py:98-101` (`recommendations`), `web/src/main.tsx` (역량 화면의 `{p} 경험으로 작성`·`새 사례 입력`), `src/review_chatbot/services/review.py` (`competency_recommendations`, `_link_all`), `src/review_chatbot/api.py` (`competency_recommendations` 응답, `link_all`·`key` `역량 전체` 검증), `src/review_chatbot/domain/models.py` (`ALL_COMPETENCIES`), `web/src/api.ts` (`CompetencyStatus`·`CompetencyRecommendation`·`CompetencyRecommendations`, `Data.competency_recommendations`), `web/src/main.tsx` (`MATCH_STATUS_LABELS`, `openRecommendations`, `CompetencyMatch` 역량 × 경험 표·상태별 개수·`추천대로 역량 초안 만들기`·`역량별로 직접 고르기`·`새 경험 입력`·`질문 답하기`, 성과 확정 후 `match` 화면 이동, 성과별 역량 연결 카드 제거 — `#50`), `web/src/style.css` (`#layout.match`, `.matchTable` 640px 이하 카드 전환 — `#50`)<br>**테스트:** `tests/unit/test_service.py::test_isolation`, `tests/integration/test_screen_api.py::test_competency`, `tests/integration/test_api.py::test_web`, `tests/unit/test_competency_recommendations.py`, `tests/integration/test_competency_link_all_api.py`, `tests/integration/test_competency_match_ui.py`, `tests/integration/test_user_guide.py::test_user_guide_demo_script_reaches_final_review` | `#39`, `#50`, `#59` |
| SP-11 | F3 | 문안 확정(`confirm`)·부분 초안 수락(`accept`) 및 작성자 직접 등급 선택(역량 D `개선필요` / 성과·종합 D `미흡` 라벨 분리) | **구현됨** | **구현:** `src/review_chatbot/policies/completion.py:1-5` (`check`), `src/review_chatbot/services/review.py:95-96,140-147` (`grade`, `confirm`, `accept`), `src/review_chatbot/domain/models.py:20-23` (`grade_label`), `data/grades.json:1`, `web/src/main.tsx:113-116,857-872,934-957`, `src/review_chatbot/ui/draft.py:67-81`<br>**테스트:** `tests/unit/test_service.py::test_partial`, `tests/integration/test_screen_api.py::test_empty_confirmation`, `tests/integration/test_grade_labels.py::test_grade_label_selection_and_summary`, `tests/integration/test_review_output_boundary.py::test_allowed_source_count_and_manually_selected_grade` | `#49`, `#52`, `#59` |
| SP-12 | F3 | 종합평가 중복 제거 생성(`overall`), 항목 변경 시 `NEEDS_REVIEW` 전환 및 미확정 항목 포함 여부(`partial`)·반영 항목 표 구분 표시 | **구현됨** | **구현:** `src/review_chatbot/services/review.py:77-83,97-131` (`invalidate`, `overall`, `e.sources`, `e.quality`), `src/review_chatbot/ai/mock.py:109-114`, `src/review_chatbot/ai/gemini.py:259-260`, `web/src/main.tsx:648-652,917-933`, `src/review_chatbot/services/review.py` (`overall_scope`), `src/review_chatbot/api.py` (`overall_scope` 응답), `web/src/api.ts` (`OverallScope`), `web/src/main.tsx` (`OverallScopeTable` 반영 항목 표, `scope?.partial` 임시 요약 배너, `finishTarget`·`rebuild` 주 버튼 — `#51`)<br>**테스트:** `tests/unit/test_service.py::test_role`, `test_revision`, `tests/integration/test_api.py::test_web`, `tests/integration/test_gemini.py::test_overall_restores_only_missing_team_evidence`, `test_overall_keeps_distinct_counts`, `tests/unit/test_service.py::test_overall_partial_until_all_items_confirmed_and_regenerated`, `tests/integration/test_core_flows.py::test_F3_overall_scope_marks_partial_until_pending_items_are_reflected`, `tests/integration/test_overall_scope_ui.py` | `#40`, `#51`, `#59` |
| SP-13 | F3 | 최종 검토 화면(전체·항목별 복사, 완료 체크리스트, 비제출 안내) 및 진행 링(M/N)·미완료 항목 최상단 바로가기 | **구현됨** | **구현:** `web/src/main.tsx` (최종 검토 `finalReview`: `reviewProgress` 기반 진행 링 M/N, 첫 미완료 항목으로 가는 `{finalTarget} 바로 마무리하기`, `마무리할 항목` 상단 강조 카드와 `마무리하기`, `성과 정리`·`역량 정리`(접기)·`종합평가` 묶음, 체크리스트 3개 `모든 항목 확정`·`근거 없는 내용 없음`·`등급 직접 선택`, 비제출 안내, `#52`), `web/src/style.css` (`.finalTop`·`.ring`·`.pendingCard`, 640px 이하 바로가기 버튼 줄바꿈, `#52`), `src/review_chatbot/ui/summary.py:6-27`<br>**테스트:** `tests/integration/test_final_review_ui.py`(진행 링·바로가기 대상·상단 고정·체크리스트 3개·등급 라벨·375px CSS 규칙, `#52`), `tests/integration/test_user_guide.py::test_user_guide_demo_script_reaches_final_review`, `tests/integration/test_ui.py::test_demo`, `tests/integration/test_demo_scope.py::test_streamlit_final_does_not_claim_submission`, `tests/integration/test_grade_labels.py::test_grade_label_selection_and_summary` | `#52`, `#59` |
| SP-14 | 공통 | 안전·근거·프라이버시 경계(민감정보 `MASK`, 등급·허위 `REDIRECT`, 부정 사실 서술 허용, 근거 없는 수치 차단, 외부 모델 차단, 가상 데이터 경계) 및 세션 장애 복원력(깊은 복사, `409`, 만료 시 복사 안내) | **구현됨** | **구현:** `src/review_chatbot/policies/safety.py:5-44` (`_GRADE`, `guard`, `validate`), `src/review_chatbot/policies/grounding.py:68-79`, `src/review_chatbot/ai/config.py:46-51` (`EXTERNAL_MODEL_BLOCKED`, `create_client`), `src/review_chatbot/ai/gemini.py:25-44`, `src/review_chatbot/services/review.py:72-75`, `src/review_chatbot/api.py:52-79,135-153` (`X-Review-Expired`, `pending` `409`, 세션 100개 제한 `503`), `web/src/api.ts:41-72`, `web/src/main.tsx:393-430`<br>**테스트:** `tests/unit/test_service.py::test_protection`, `test_block`, `test_guard`, `test_invalid`, `tests/integration/test_review_output_boundary.py` 전체, `tests/integration/test_privacy_boundary.py` 전체, `tests/integration/test_resilience.py` 전체, `tests/integration/test_screen_api.py::test_expired_review_requires_copy_before_restart`, `tests/test_demo_data_boundary.py::DemoDataBoundaryTests` | `#33`, `#41`, `#63` |
| SP-15 | 공통 · 확장 | 직책자 하향 평가(`하향 1차`/`하향 2차`) 작성 단계 선택, 관찰 사실 기반 질문·피평가자 주체 문체 분리 및 성격 단정 표현 거절 | **일부** | **구현:** `src/review_chatbot/domain/models.py:19-23,42,140,143` (`Stage`, `STAGES`, `UserContext.evaluation_type`, `Review.reference`, `role_change_allowed`), `src/review_chatbot/services/review.py:99,157,396,411` (`StageChangeLocked`, 하향 단계 팀원 전환 거절, `_select_stage`, `_set_reference`), `src/review_chatbot/api.py:35-36,91,138` (`stage`·`reference` 동작, 응답 `stage`, `422`/`400`/`409`), `web/src/main.tsx` (`evaluationStages`·`stageTitle`·`DOWNWARD_GRADE_NOTE`, `StartScreen` 평가 단계 선택·팀원 하향 비활성, `FirstOpinion` 1차 의견 접어서 보기, 이력 상태·상단 `· 피평가자` 표시, `evaluateeLabel`: 질문 화면 근거 라벨과 업무별 분류 카드 사실 표 행 이름을 피평가자 기준으로 표시, `#112`; `downwardAnswerChips`: 하향 단계 답변 칩을 피평가자 관찰 문체로 바꿔 칩 문장이 평가자 지원(팀 행동)으로 옮겨지지 않게 함, `#114`, `PasteScreen` `downward`: 붙여넣기 입력 예시·`질문을 줄이는 작성법`·`다음 단계` 안내와 정리 실패 대체 안내를 하향 단계에서 피평가자·평가자 기준으로 표시, `#115`), `web/src/api.ts` (`EvaluationStage`, `stage`·`reference` 타입), `src/review_chatbot/ai/prompts.py:23` (`DOWNWARD_QUESTIONS` 관찰 사실 질문, `#63`), `src/review_chatbot/policies/safety.py:98-116` (`validate(downward=, reference=)`: 셀프 문체·성격 단정·1차 의견 복사 거절, `#63`), `src/review_chatbot/ai/mock.py` (`_downward_facts`: 붙여넣기 메모의 행동·결과·팀 행동을 부분마다 정중한 서술형 문장으로 끝맺어 수치 근거 대조 통과, `#101`), `src/review_chatbot/policies/writing.py` (`polite_sentence`, `#101`; 끝 마침표와 관계없이 문장마다 정중한 서술형으로 끝맺음(`찾음.`→`찾았습니다.`), `#122`), `src/review_chatbot/ai/splitter.py` (`evaluator_support`, `split_memo_text(downward=)`: 하향 붙여넣기의 '제가 ~' 평가자 지원 절을 '평가자는 ~' 팀 행동으로 분리, `#106`; '평가자는 ~'·'평가자가 ~' 절도 팀 행동으로 분리하고 주제형 제목으로 떼지 않음(`EVALUATOR_NAMED_HEAD_RE`), `#109`)<br>**미구현:** 사용 가이드(`#70`)<br>**테스트:** `tests/unit/test_service.py::test_member_cannot_select_downward_stage`, `test_stage_change_rejected_after_writing_starts`, `test_downward_stage_writes_all_ten_entries`, `test_second_stage_reference_is_material_not_evidence`, `tests/integration/test_review_roles.py::test_stage_api_limits_downward_to_leader_and_locks_after_writing`, `tests/integration/test_downward_stage_ui.py`, `tests/integration/test_demo_scope.py::test_web_scope_notice_adds_downward_boundary_and_keeps_existing_copy`, `tests/integration/test_downward_flows.py`(하향 시나리오 S1~S5, `#65`), `tests/integration/test_downward_flows.py::test_downward_import_numeric_memo_returns_200_like_self`, `tests/unit/test_downward_writing.py::test_polite_sentence_closes_memo_fragments`, `test_downward_facts_closes_memo_parts_and_keeps_conversation_text`, `test_downward_import_numeric_memo_drafts_polite_sentences`(하향 붙여넣기, `#101`), `tests/unit/test_downward_writing.py::test_polite_sentence_ignores_trailing_period`, `test_polite_sentence_closes_period_ended_fragments`, `test_downward_import_period_memo_drafts_polite_sentences`, `tests/integration/test_downward_flows.py::test_downward_import_period_ended_result_drafts_polite_sentences`(하향 붙여넣기 마침표 결과 절, `#122`), `tests/integration/test_downward_flows.py::test_downward_import_moves_evaluator_support_to_team_action`, `test_self_import_keeps_self_voice_and_mid_clause_self_voice_still_rejected`, `tests/unit/test_split_memo.py::test_split_memo_downward_moves_evaluator_support_clause`, `test_evaluator_support_matches_chat_rule`, `tests/unit/test_split_memo_shortfall.py::test_downward_split_keeps_evaluator_support_out_of_shortfall_fields`(하향 붙여넣기 평가자 문장, `#106`), `tests/unit/test_split_memo.py::test_evaluator_support_moves_named_evaluator_clause`, `test_split_memo_downward_moves_named_evaluator_colon_and_topic`, `tests/unit/test_split_memo_shortfall.py::test_downward_split_keeps_named_evaluator_out_of_shortfall_fields`, `tests/integration/test_downward_flows.py::test_downward_import_moves_named_evaluator_sentence_to_team_action`, `test_self_import_keeps_named_evaluator_sentence_unchanged`(하향 붙여넣기 '평가자는 ~' 문장, `#109`), `tests/integration/test_downward_stage_ui.py::test_classify_card_fact_labels_follow_stage`, `test_downward_classify_cards_fill_evaluatee_action_row`, `tests/integration/test_user_guide.py::test_user_guide_notes_downward_classify_label`(하향 분류 카드 라벨, `#112`), `tests/integration/test_downward_stage_ui.py::test_downward_answer_chips_use_evaluatee_voice`, `test_downward_answer_chips_record_evaluatee_action`, `test_self_chip_in_downward_still_moves_to_evaluator_support`, `test_self_answer_chips_still_record_action`, `test_unchanged_answer_chips_record_same_evidence_as_self`, `tests/integration/test_user_guide.py::test_user_guide_notes_downward_answer_chips`(하향 답변 칩, `#114`), `tests/integration/test_downward_stage_ui.py::test_paste_screen_guide_copy_follows_stage`, `test_paste_import_fallback_message_follows_stage`, `tests/integration/test_user_guide.py::test_user_guide_notes_downward_paste_guide_copy`(하향 붙여넣기 안내 문구, `#115`) | `#62`, `#63`, `#64`, `#65`, `#70`, `#101`, `#106`, `#109`, `#112`, `#114`, `#115`, `#122` |

---

## 4. 대조 결과 요약 및 갭 분석

### 판정 분포 요약

| 판정 | 건수 | 비율 | 해당 항목 |
|---|---|---|---|
| **구현됨** | 8건 | 53.3% | `SP-02`, `SP-08`, `SP-09`, `SP-10`, `SP-11`, `SP-12`, `SP-13`, `SP-14` |
| **일부** | 4건 | 26.7% | `SP-01`, `SP-05`, `SP-07`, `SP-15` |
| **없음** | 3건 | 20.0% | `SP-03`, `SP-04`, `SP-06` |
| **합계** | **15건** | **100%** | `SP-01` ~ `SP-15` |

### `없음` 항목 담당 이슈 연결 확인 (3/3 완료)

- `SP-03` (실적 메모 붙여넣기·업무 단위 분할 `import`): `#31`, `#36`, `#45`, `#59`
- `SP-04` (분류 결과 카드·슬롯 재배정 `assign`·병합 `merge`): `#36`, `#46`, `#59`
- `SP-06` (목표·실적·달성률 계산 분리·미달 3단계 질문): `#32`, `#37`, `#41`, `#48`, `#59`

### 4주차 통합테스트(`#59`) 연결 범위

- **F3 기반 우선 확보:** 현재 구현 기준으로 문안 확정(`SP-11`), 정정·편집·재검토 전파(`SP-08`), 안전·복원 경계(`SP-14`)가 가장 완비되어 있어 일괄 추천(`#39`)과 종합 `partial`(`#40`) 연결 시 F3 종단 테스트 구성이 가장 빠릅니다.
- **F1·F2 선행 의존성:** F1은 분할 추출(`#31`)과 `import`/`assign`/`merge`(`#36`), F2는 목표·미달 질문(`#32`, `#37`), 미달 초안(`#33`), 중복 질문 방지(`#38`), 달성률 응답 분리(`#41`) 구현이 선행되어야 `#59` 통합테스트를 통과할 수 있습니다.
- **검증 위치:** `tests/integration/test_core_flows.py`. FastAPI 경로로만 흐름을 진행하고 확정 값을 미리 넣지 않습니다. 기능별 실행은 `uv run pytest tests/integration/test_core_flows.py -k F1 -q`(F2·F3 동일)이며, 2026-12-21 `develop` 기준 F1 3개, F2 5개(미달 사례 3건 매개변수 포함), F3 3개가 모두 통과합니다.

---

## 5. 공통 정책 및 PM 확인 사항

### 공통 정책 (불변 원칙)
1. **가상(합성) 데이터 전용:** 문서·예시·테스트에는 가상 사례만 사용하며 실제 직원, 조직, 거래처, 인터뷰 응답 원문을 넣지 않습니다.
2. **외부 모델 전송 금지:** 런타임 기본 클라이언트와 테스트 경로는 외부 모델 실전송을 차단합니다(`src/review_chatbot/ai/config.py:46-51`, `src/review_chatbot/ai/gemini.py:25-44`).
3. **등급 비판정 및 비제출 원칙:** 챗봇은 평가 등급이나 점수를 추천·판정하지 않으며 작성자(하향 시 평가자)가 직접 선택합니다. 최종 검토의 완료 상태는 화면 검토 상태이며 실제 인사평가 제출이 아닙니다.

### PM 확인 필요 사항 (사람 할 일)
- [ ] **기능 명세 15개 원문 대조 확인:** PM이 보유한 기능 명세 원문이 있다면 본 문서의 `SP-01`~`SP-15` 항목 명칭과 구성을 원문에 맞게 확정합니다.
- [ ] **5주차 확장 항목 포함 여부 결정:** `SP-09`(역량 7개 활성화, `#61`)와 `SP-15`(하향 평가, `#62~#65`)를 15개 목록에 유지할지, 3~4주차 셀프 평가 범위만으로 15개를 세분화할지 확정합니다.
- [ ] **4주차 통합테스트(`#59`) 우선 대상 2개 기능 합의:** 4주차 KPI("핵심 기능 3개 중 2개 이상 통합테스트 통과") 기준으로 F1~F3 중 최우선 통과 목표 2개 기능을 확정합니다.
