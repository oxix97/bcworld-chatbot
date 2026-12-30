// 서버의 새 명령이 병합되기 전까지 쓰는 단계별 예시 응답입니다. 모두 지어낸 사례입니다.
import type { Card, Data, Entry, Goal, WorkLine } from "../api";

export const COMPETENCIES = [
  "문제해결능력",
  "전문성",
  "커뮤니케이션",
  "도전성",
  "책임감",
  "조직문화개선",
  "Integrity",
];

export const entry = (over: Partial<Entry> = {}): Entry => ({
  source: "",
  status: "EDITING",
  quality: "EMPTY",
  body: "",
  proposal: "",
  grade: null,
  feedback: { suggestion: "" },
  turns: [],
  ...over,
});

const confirmed = (body: string) =>
  entry({ source: "w", status: "CONFIRMED", body });

const goals: Goal[] = [
  {
    id: "g1",
    text: "월 마감 처리 시간 3시간에서 2시간 이하로 줄이기 (12월)",
    name: "월 마감 처리 시간 줄이기",
    baseline: "3",
    target: "2",
    unit: "시간",
    direction: "이하",
    guessed: false,
    kind: "도달할 값",
    due: "12월",
  },
  {
    id: "g2",
    text: "신입 교육 참여 40명",
    name: "신입 교육 참여 늘리기",
    baseline: "",
    target: "40",
    unit: "명",
    direction: "이상",
    guessed: true,
    kind: "도달할 값",
    due: "",
  },
];

const line = (id: string, text: string, place: string): WorkLine => ({
  id,
  text,
  place,
  periods: "",
});
const sorted = [
  line("l1", "점검표를 만들어 월 마감을 2.5시간에 끝냄", "g1"),
  line("l2", "교육 자료를 새로 써서 28명이 참여함", "g2"),
  line("l3", "창고 정리", "사용 안 함"),
];

export const card = (over: Partial<Card> = {}): Card => ({
  goal_id: "g1",
  goal_text: "2시간 이하 (기준 3시간)",
  outcome: "",
  gap_text: "",
  rate_text: "",
  actual: "",
  unit: "시간",
  needs_actual: true,
  actual_hint: "",
  choices: [],
  notes: [],
  lines: [],
  ...over,
});

const review = (
  entries: Record<string, Entry>,
  over: Partial<Data["review"]> = {},
): Data => ({
  role_change_allowed: !over.goals,
  stage: "셀프 평가",
  review: {
    user: { role: "팀원", evaluation_type: "셀프 평가" },
    entries: {
      "성과 1": entry(),
      "성과 2": entry(),
      ...Object.fromEntries(COMPETENCIES.map((name) => [name, entry()])),
      종합평가: entry(),
      ...entries,
    },
    experiences: {},
    reference: "",
    goals: [],
    lines: [],
    ...over,
  },
  goals_text: "",
  cards: over.goals ? { "성과 1": card(), "성과 2": card({ goal_id: "g2" }) } : {},
  provider: "mock",
  provider_name: "Mock",
  model: "Mock AI",
  level: null,
  usage: {},
  count: 0,
  criteria: {
    active: Object.fromEntries(COMPETENCIES.map((name) => [name, "예시 기준"])),
    inactive: [],
  },
  examples: {},
  recommendations: {},
  evidence_sources: {},
  remaining_questions: {},
  achievement_rates: {},
  imports: [],
  pending_analysis: [],
  draft_segments: {},
  overall_scope: null,
});

const performances = {
  "성과 1": confirmed("점검표를 만들어 월 마감을 2.5시간에 끝냈습니다."),
  "성과 2": entry({ status: "SKIPPED" }),
};

export const samples = {
  empty: review({}),
  goalsOnly: review({}, { goals }),
  toCheck: review(
    {},
    { goals, lines: [...sorted, line("l4", "회의 준비", "확인")] },
  ),
  writing: review(
    {
      "성과 1": performances["성과 1"],
      "성과 2": entry({
        source: "w2",
        turns: [
          {
            message: "업무 분석",
            reply: "목표보다 12명 적었던 이유는 무엇인가요?",
            action: "ASK",
          },
        ],
      }),
    },
    { goals, lines: sorted },
  ),
  performancesDone: review(performances, { goals, lines: sorted }),
  allDone: review(
    {
      ...performances,
      ...Object.fromEntries(
        COMPETENCIES.map((name, i) => [
          name,
          i ? confirmed("예시 문안입니다.") : entry({ status: "SKIPPED" }),
        ]),
      ),
    },
    { goals, lines: sorted },
  ),
  // 목표 없이 지금 화면에서 쓰던 리뷰
  oldReview: {
    ...review({ "성과 1": entry({ source: "w", body: "예시 문안입니다." }) }),
    role_change_allowed: false,
  },
};

export const withEntries = (data: Data, entries: Record<string, Entry>): Data => ({
  ...data,
  review: { ...data.review, entries: { ...data.review.entries, ...entries } },
});
// 확정한 성과에서 found의 근거를 찾은 응답입니다. linked는 이미 연결한 역량입니다.
export const recommend = (
  data: Data,
  found: string[],
  linked: string[] = [],
): Data => ({
  ...data,
  competency_recommendations: {
    counts: { ready: found.length, ask: 0, none: COMPETENCIES.length - found.length },
    items: COMPETENCIES.map((competency) => ({
      competency,
      status: found.includes(competency) ? "ready" : "none",
      label: "",
      source: found.includes(competency) ? "성과 1" : null,
      experience_id: null,
      title: "",
      evidence: "",
      evidence_count: 0,
      gap: null,
      partial: false,
      remaining_questions: 0,
      linked: linked.includes(competency),
      next_op: found.includes(competency) ? "link" : "new",
    })),
  },
});
// 화면 읽기 프로그램의 목록에 나오는 버튼, 고르기, 펼치기의 이름입니다.
export const controlNames = (html: string) =>
  [...html.matchAll(/<(button|select|summary)([^>]*)>(.*?)<\/\1>/gs)].map(
    ([, , attributes, inner]) =>
      attributes.match(/aria-label="([^"]*)"/)?.[1] ?? inner.replace(/<[^>]*>/g, "").trim(),
  );
