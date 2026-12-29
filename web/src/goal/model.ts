// 화면의 계산은 모두 여기 두고 컴포넌트는 그리기만 합니다.
import type { Data, Entry, EvaluationStage, Goal, WorkLine } from "../api";

export const OVERALL = "종합평가";
export const OFF_GOAL = "목표 외 업무";
export const UNUSED = "사용 안 함";
export const MAX_GOALS = 5;
// 서버가 한 번에 받는 글자 수입니다.
export const MAX_TEXT = 3000;
export const MAX_LINE = 1000;
export const SELF_STAGE: EvaluationStage = "셀프 평가";
export const LEAD_ROLE = "직책자";

export const STEPS = [
  { step: "start", label: "시작" },
  { step: "goals", label: "목표와 한 일" },
  { step: "cards", label: "성과" },
  { step: "competencies", label: "역량" },
  { step: "finish", label: "종합과 복사" },
] as const;
export type Step = (typeof STEPS)[number]["step"];

export function showsGoalScreens(search: string): boolean {
  return new URLSearchParams(search).get("ui") === "goal";
}

export const stageOf = (data: Data): EvaluationStage =>
  data.stage ?? data.review.user?.evaluation_type ?? SELF_STAGE;
const roleOf = (data: Data) => data.review.user?.role ?? "팀원";
export const gradeNote = (stage: EvaluationStage) =>
  stage === SELF_STAGE
    ? "등급은 본인이 선택합니다. AI는 추천하지 않습니다."
    : "등급은 평가자가 선택합니다. AI는 추천하지 않습니다.";

// 확정했거나 적지 않기로 한 항목입니다.
export const isSettled = (item: Entry) =>
  item.status === "SKIPPED" || (item.status === "CONFIRMED" && !item.proposal);
const isWritten = (item: Entry) =>
  Boolean(item.body || item.turns.length) || item.status !== "EDITING";

const hasGoals = ({ review }: Data) =>
  Boolean(review.goals?.length || review.lines?.length);
export const started = (data: Data) =>
  data.role_change_allowed === false || hasGoals(data);
// 목표 없이 지금 화면에서 쓰던 리뷰입니다. 새 화면에서는 이어 쓸 수 없습니다.
export const fromOldScreen = (data: Data) =>
  !hasGoals(data) &&
  (Object.keys(data.review.experiences).length > 0 ||
    Object.values(data.review.entries).some(isWritten));

const competencies = (data: Data) => Object.keys(data.criteria.active);
const performances = (data: Data) =>
  Object.keys(data.review.entries).filter(
    (key) => key !== OVERALL && !(key in data.criteria.active),
  );

// 새로고침했을 때 돌아갈 단계입니다.
export function stepOf(data: Data): Step {
  const { entries } = data.review;
  if (!started(data) || fromOldScreen(data)) return "start";
  const cards = performances(data).map((key) => entries[key]);
  if (linesByPlace(data).ask.length || !cards.some(isWritten)) return "goals";
  if (!cards.every(isSettled)) return "cards";
  return competencies(data).every((key) => isSettled(entries[key]))
    ? "finish"
    : "competencies";
}

// 단계 표시줄에서 누를 수 있는 단계입니다. 앞 단계가 막히면 뒤도 막힙니다.
export function reachable(data: Data): Step[] {
  const { entries } = data.review;
  const anySettled = (keys: string[]) =>
    keys.some((key) => isSettled(entries[key]));
  const open = [
    true,
    started(data) && !fromOldScreen(data),
    canWriteCards(data),
    anySettled(performances(data)),
    anySettled(competencies(data)),
  ];
  const blocked = open.indexOf(false);
  return STEPS.slice(0, blocked < 0 ? undefined : blocked).map(
    ({ step }) => step,
  );
}

export type CardState =
  | "empty"
  | "analyzing"
  | "failed"
  | "writing"
  | "recheck"
  | "done"
  | "skipped";
// 분석이 실패한 성과입니다.
export type Failed = { has(key: string): boolean };
export const isConflicted = (data: Data, key: string) =>
  Boolean(data.review.experiences[data.review.entries[key].source]?.conflict);
export function cardState(data: Data, key: string, failed: Failed): CardState {
  const item = data.review.entries[key];
  if (item.status === "SKIPPED") return "skipped";
  if (isSettled(item)) return "done";
  // 수치가 충돌한 카드는 답을 기다리고, 실패한 카드에 직접 적은 글은 그대로 씁니다.
  if (data.pending_analysis?.includes(key) && !isConflicted(data, key)) {
    if (!failed.has(key)) return "analyzing";
    if (!item.edited) return "failed";
  }
  // 확정한 글에 남은 수정 제안도 사용자가 다시 봐야 합니다.
  if (item.status !== "EDITING") return "recheck";
  return isWritten(item) || data.cards?.[key]?.lines.length
    ? "writing"
    : "empty";
}

export type StartChoice = {
  goalsOnly: boolean;
  role: string;
  stage: EvaluationStage;
};
// kept는 새로고침하기 전에 '올해 목표 적기'를 골랐는지입니다. 서버는 이 선택을 모릅니다.
export const defaultChoice = (data: Data, kept = false): StartChoice => ({
  goalsOnly: stageOf(data) === SELF_STAGE && (kept || !started(data)),
  role: roleOf(data),
  stage: stageOf(data),
});
// 한 일을 한 줄이라도 적었으면 언제나 평가 쓰기입니다.
export const isGoalsOnly = (data: Data, choice: StartChoice) =>
  choice.goalsOnly && !data.review.lines?.length;
// 시작할 때 보낼 명령입니다. 서버는 직책자만 하향을, 셀프 평가에서만 팀원을 받습니다.
export function startCommands(
  data: Data,
  choice: StartChoice,
): { op: "role" | "stage"; text: string }[] {
  const now = roleOf(data);
  const stage = choice.goalsOnly ? SELF_STAGE : choice.stage;
  const downward = stage !== SELF_STAGE;
  let role = choice.role;
  if (downward) role = LEAD_ROLE;
  else if (choice.goalsOnly) role = now;
  const toRole = role === now ? [] : [{ op: "role" as const, text: role }];
  const toStage =
    stage === stageOf(data) ? [] : [{ op: "stage" as const, text: stage }];
  return downward ? [...toRole, ...toStage] : [...toStage, ...toRole];
}

// 줄은 네 묶음 가운데 하나에 꼭 들어갑니다. 모르는 자리의 줄은 사용자에게 묻습니다.
export function linesByPlace(data: Data): {
  ask: WorkLine[];
  goals: { goal: Goal; lines: WorkLine[] }[];
  off: WorkLine[];
  unused: WorkLine[];
} {
  const { goals = [], lines = [] } = data.review;
  const at = (place: string) => lines.filter((line) => line.place === place);
  const known = new Set([OFF_GOAL, UNUSED, ...goals.map(({ id }) => id)]);
  return {
    ask: lines.filter(({ place }) => !known.has(place)),
    goals: goals.map((goal) => ({ goal, lines: at(goal.id) })),
    off: at(OFF_GOAL),
    unused: at(UNUSED),
  };
}
export const canWriteCards = (data: Data): boolean =>
  Boolean(data.review.goals?.length) && !linesByPlace(data).ask.length;

const CHANGE = { "도달할 값": "", "줄인 양": " 줄이기", "늘린 양": " 늘리기" };
const targetText = ({ target, unit, direction, kind }: Goal) =>
  target && `${target}${unit} ${direction}${CHANGE[kind]}`;
export function goalSummary(goal: Goal): string {
  const target = targetText(goal);
  return [
    goal.baseline && `기준 ${goal.baseline}${goal.unit}`,
    target && (goal.kind === "도달할 값" ? `목표 ${target}` : target),
  ]
    .filter(Boolean)
    .join(" → ");
}
export function guessText(goal: Goal): string {
  const target = targetText(goal);
  if (!goal.guessed || !target) return "";
  return `${target}${/[상만]$/.test(target) ? "으로" : "로"} 읽었습니다. 맞나요?`;
}

type OrganizeCommand = { op: "goals_read" | "sort"; text: string };
export const organizeCommands = (
  goals: string,
  work: string,
): OrganizeCommand[] =>
  [
    { op: "goals_read" as const, text: goals },
    { op: "sort" as const, text: work },
  ].filter(({ text }) => text.trim());

// 화면의 주 버튼은 늘 하나입니다. 정리하지 않은 글이 있으면 그것부터 정리합니다.
export function primaryAction(
  data: Data,
  goalsOnly: boolean,
  goals: string,
  work: string,
): { label: string; act: "organize" | "write" | "copy"; disabled: boolean } {
  const texts = organizeCommands(goals, goalsOnly ? "" : work);
  if (!texts.length && data.review.goals?.length)
    return goalsOnly
      ? { label: "목표 복사", act: "copy", disabled: !data.goals_text }
      : { label: "성과 쓰기", act: "write", disabled: !canWriteCards(data) };
  return {
    label: goalsOnly ? "목표 정리하기" : "목표별로 정리하기",
    act: "organize",
    disabled: !texts.length || texts.some(({ text }) => text.length > MAX_TEXT),
  };
}

// 목록을 보내는 명령은 보내는 순간의 마지막 응답에서 고친 것만 바꿔 만듭니다.
const goalsBody = (goals: Goal[]) => ({ op: "goals" as const, goals });
export const editGoal = (id: string, changed: Partial<Goal>) => (data: Data) =>
  goalsBody(
    (data.review.goals ?? []).map((goal) =>
      goal.id === id ? { ...goal, ...changed } : goal,
    ),
  );
export const removeGoal = (id: string) => (data: Data) =>
  goalsBody((data.review.goals ?? []).filter((goal) => goal.id !== id));
export const moveGoalUp = (id: string) => (data: Data) => {
  const goals = [...(data.review.goals ?? [])];
  const at = goals.findIndex((goal) => goal.id === id);
  if (at > 0) goals.splice(at - 1, 0, ...goals.splice(at, 1));
  return goalsBody(goals);
};
const linesBody = (lines: WorkLine[]) => ({ op: "lines" as const, lines });
const changeLine = (id: string, changed: Partial<WorkLine>) => (data: Data) =>
  linesBody(
    (data.review.lines ?? []).map((line) =>
      line.id === id ? { ...line, ...changed } : line,
    ),
  );
export const moveLine = (id: string, place: string) => changeLine(id, { place });
export const editLine = (id: string, text: string) => changeLine(id, { text });
export const removeLine = (id: string) => (data: Data) =>
  linesBody((data.review.lines ?? []).filter((line) => line.id !== id));
export const addLine = (place: string, text: string) => (data: Data) =>
  linesBody([
    ...(data.review.lines ?? []),
    { id: "", text, place, periods: "" },
  ]);

// 다시 정리하면 바뀔 글, 곧 확정했거나 직접 고친 성과가 있는지입니다.
export const sortReplacesText = (data: Data) =>
  performances(data).some((key) => {
    const { status, edited } = data.review.entries[key];
    return status === "CONFIRMED" || status === "NEEDS_REVIEW" || edited;
  });
// 이 목표로 쓴 글이 있는지입니다. 지우기 전에 묻습니다.
export const hasText = (data: Data, goalId: string) =>
  Object.entries(data.cards ?? {}).some(
    ([key, card]) =>
      card.goal_id === goalId &&
      data.review.entries[key] &&
      isWritten(data.review.entries[key]),
  );

// 성과 카드입니다. 순서는 목표 순서와 같습니다.
export const cardKeys = (data: Data) =>
  performances(data).filter((key) => data.cards?.[key]);
// 이 카드 다음에 쓸, 아직 끝나지 않은 카드입니다. 없으면 역량으로 갑니다.
export function nextCard(data: Data, key: string): string | undefined {
  const keys = cardKeys(data);
  const at = keys.indexOf(key);
  return [...keys.slice(at + 1), ...keys.slice(0, Math.max(at, 0))].find(
    (other) => !isSettled(data.review.entries[other]),
  );
}
// 저절로 분석할 성과입니다. 실패한 것은 사용자가 '다시 시도'를 눌러야 다시 보냅니다.
export const toAnalyze = (data: Data, failed: Failed) =>
  (data.pending_analysis ?? []).filter(
    (key) => cardState(data, key, failed) === "analyzing",
  );

export const currentQuestion = ({ turns }: Entry): string => {
  const last = turns.at(-1);
  return last?.action === "ASK" ? last.reply : "";
};
// 사용자가 적은 말이 아니라 앱이 대화에 남기는 이름입니다.
const NOT_ANSWERS = ["건너뛰기", "업무 분석"];
export const answered = ({ turns }: Entry) =>
  turns.flatMap(({ message }, index) => {
    const before = turns[index - 1];
    return before &&
      ["ASK", "PARTIAL"].includes(before.action) &&
      !NOT_ANSWERS.includes(message)
      ? [{ question: before.reply, answer: message }]
      : [];
  });

export function confirmButton(
  data: Data,
  key: string,
  failed: Failed,
): { label: string; op: "confirm" | "accept"; disabled: boolean } {
  const item = data.review.entries[key];
  const left = Boolean(data.remaining_questions[key]);
  let label = "확정하고 역량으로";
  if (left) label = "질문을 남기고 확정";
  else if (nextCard(data, key)) label = "확정하고 다음 목표";
  return {
    label,
    // 서버는 근거가 모두 찬 글만 confirm으로 받습니다.
    op: item.quality === "SUFFICIENT" && !left ? "confirm" : "accept",
    disabled:
      !item.body ||
      Boolean(item.proposal) ||
      isConflicted(data, key) ||
      ["analyzing", "failed"].includes(cardState(data, key, failed)),
  };
}

// 목표 없이 정리해 둔 한 일입니다. 목표를 적으면 이 글로 한 번 더 나눕니다.
export function resortText(data: Data): string {
  const { goals, lines = [] } = data.review;
  if (goals?.length || linesByPlace(data).ask.length < lines.length) return "";
  const text = lines.map((line) => line.text).join("\n");
  return text.length > MAX_TEXT ? "" : text;
}
