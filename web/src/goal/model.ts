// 화면의 계산은 모두 여기 두고 컴포넌트는 그리기만 합니다.
import {
  joinNotice,
  type Card,
  type Data,
  type Entry,
  type EvaluationStage,
  type Goal,
  type WorkLine,
} from "../api";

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
  return new URLSearchParams(search).get("ui") !== "old";
}
// 화면이 서버보다 먼저 올라가 새 명령이 없는 서버입니다. 옛 화면으로 보냅니다.
export const isOldServer = (data: Data) => !data.cards;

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

export const competencies = (data: Data) => Object.keys(data.criteria.active);
export const performances = (data: Data) =>
  Object.keys(data.review.entries).filter(
    (key) => key !== OVERALL && !(key in data.criteria.active),
  );

// 쓰던 목표가 하나도 없으면 다른 탭에서 새로 시작한 리뷰입니다. 서버는 리뷰의 번호를 주지 않습니다.
export function isReplaced(before: Data | undefined, after: Data): boolean {
  const had = before?.review.goals ?? [];
  const ids = new Set(after.review.goals?.map(({ id }) => id));
  return had.length > 0 && !had.some(({ id }) => ids.has(id));
}
export const GONE_NOTICE =
  "쓰던 리뷰가 남아 있지 않습니다. 1시간 동안 쓰지 않았거나, 서버가 다시 시작됐거나, 다른 탭에서 새로 시작했습니다. 복사해 둔 글이 있으면 다시 붙여넣어 주세요.";
// had는 이 탭에서 리뷰를 쓰고 있었는지입니다. 만료된 뒤 새로고침하면 서버는 말없이 빈 리뷰를 줍니다.
export const goneNotice = (data: Data, had: boolean) =>
  had && !started(data) ? GONE_NOTICE : "";
// 같은 안내가 거듭 오면 한 번만 보여 줍니다.
export const addNotice = (now: string, text?: string) =>
  text && now.includes(text) ? now : joinNotice(now, text);
// 실적을 고친 뒤 내 글에 옛 수가 남으면 서버가 이 까닭으로 거절합니다.
export const refusedText = (op: string | undefined, reason: string): string =>
  ["confirm", "accept", "confirm_all", "edit"].includes(op ?? "") &&
  reason.includes("수치의 항목과 기간을 입력한 근거 그대로")
    ? `${reason}\n글에 고치기 전 수치가 남아 있는지 확인해 주세요.`
    : reason;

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
  goalsOnly: stageOf(data) === SELF_STAGE && kept,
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
  if (!goal.guessed) return "";
  return target ? askRead(target) : "목표값을 읽지 못했습니다. 고쳐 적어 주세요.";
}
export const actualGuessText = ({ actual, unit, actual_guessed }: Card): string =>
  actual_guessed && actual ? askRead(actual + unit) : "";
// 목표나 실적을 확인하기 전에는 견주지 않습니다. 미달일 수도 있습니다.
export function isUnconfirmed(data: Data, key: string): boolean {
  const card = data.cards?.[key];
  const goal = data.review.goals?.find(({ id }) => id === card?.goal_id);
  return Boolean(
    goal?.target && card?.actual && (goal.guessed || card.actual_guessed),
  );
}
// 받침이 있으면 '으로'이고, 받침이 ㄹ이면 '로'입니다. 숫자는 0, 3, 6(영, 삼, 육)이 '으로'입니다.
function askRead(value: string): string {
  const last = value.at(-1)!;
  const code = last.charCodeAt(0) - 0xac00;
  const closed =
    code >= 0 && code < 11172 ? ![0, 8].includes(code % 28) : "036".includes(last);
  return `${value}${closed ? "으로" : "로"} 읽었습니다. 맞나요?`;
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

// 사용자가 확정하거나 고치거나 답하거나 등급을 고른 항목입니다.
export const isTouched = ({ status, edited, grade, turns }: Entry) =>
  status === "CONFIRMED" ||
  status === "NEEDS_REVIEW" ||
  Boolean(edited || grade) ||
  turns.some(({ message }) => message && !NOT_ANSWERS.includes(message));
// 다시 정리하면 서버가 지울 글이 있는지입니다.
export const sortReplacesText = (data: Data) =>
  performances(data).some((key) => isTouched(data.review.entries[key]));
export const askBeforeSort = (work: string) =>
  `성과에 쓴 글이나 답이 있습니다. 다시 정리하면 ${work}이 새 글로 바뀌고, 성과에 쓴 글과 답과 등급은 지워집니다. 정리할까요?`;
export const askBeforeRemove = (name: string, work: string) =>
  `'${name}' 목표로 쓴 글이 있습니다. 목표를 지우면 그 글도 지워지고, ${work}은 '어느 목표인지 확인해 주세요'로 돌아갑니다. 지울까요?`;
export const ASK_BEFORE_DROP = `'${OFF_GOAL}'에 쓴 글이 있습니다. 마지막 줄을 옮기거나 지우면 그 글도 지워집니다. 계속할까요?`;
// 목표 외 업무의 성과는 줄이 하나도 없으면 서버가 지웁니다.
export const emptiesOffGoal = (
  data: Data,
  body: object | ((data: Data) => object),
) => {
  const next = typeof body === "function" ? body(data) : body;
  const hasOffGoal = (lines: WorkLine[] = []) =>
    lines.some(({ place }) => place === OFF_GOAL);
  return (
    "lines" in next &&
    hasOffGoal(data.review.lines) &&
    !hasOffGoal(next.lines as WorkLine[])
  );
};
// 이 목표로 쓴 글이 있는지입니다. 지우기 전에 묻습니다.
export const hasText = (data: Data, goalId: string, counts = isWritten) =>
  Object.entries(data.cards ?? {}).some(
    ([key, card]) =>
      card.goal_id === goalId &&
      data.review.entries[key] &&
      counts(data.review.entries[key]),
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

// 서버가 답을 받았지만 초안에 반영하지 못했을 때 남기는 말의 앞부분입니다(services/review.py).
export const KEPT_REPLY =
  "답변은 받았지만 초안에 반영하지 못했습니다. 기존 초안은 그대로입니다. ";
type Turn = Entry["turns"][number];
const isKept = (turn?: Turn) => Boolean(turn?.reply.startsWith(KEPT_REPLY));
// 반영하지 못한 답입니다. 다시 적을 때까지 보여 줍니다.
export const keptTurn = ({ turns }: Entry) =>
  isKept(turns.at(-1)) ? turns.at(-1) : undefined;
// 반영하지 못한 답을 건너뛴 마지막 대화입니다. 물었던 질문은 그대로 남아 있습니다.
const lastTurn = (turns: Turn[]) => turns.filter((turn) => !isKept(turn)).at(-1);
export const currentQuestion = ({ turns }: Entry): string => {
  const last = lastTurn(turns);
  return last?.action === "ASK" ? last.reply : "";
};
// 지금 답할 질문입니다. 수치가 충돌했으면 그 안내가 먼저입니다.
export function questionText(data: Data, key: string): string {
  const item = data.review.entries[key];
  if (!isConflicted(data, key))
    return (
      currentQuestion(item) || (keptTurn(item) ? "내용을 다시 적어 주세요." : "")
    );
  const last = lastTurn(item.turns);
  return last?.action === "PARTIAL"
    ? last.reply
    : "수치가 서로 맞지 않습니다. 맞는 값을 적어 주세요.";
}
// 지금 질문이 무엇을 묻는지입니다. 이것으로 답 예시를 고릅니다.
// asked는 한 경험을 쓰는 성과와 역량이 함께 쌓아서 마지막 것이 이 항목의 질문이 아닐 수 있습니다.
export function askedTopic(data: Data, key: string): string {
  const { source, turns } = data.review.entries[key];
  const asked = data.review.experiences[source]?.asked ?? [];
  const asks = turns.filter(({ action }) => action === "ASK").length;
  // 이 역량에서 한 번만 물었고 역량을 물은 기록이 있으면 그 질문입니다.
  if (asks === 1 && key in data.criteria.active && asked.includes(key)) return key;
  return (
    asked
      .filter((topic) => topic === key || !(topic in data.criteria.active))
      .at(-1) ?? key
  );
}
// 사용자가 적은 말이 아니라 앱이 대화에 남기는 이름입니다.
const NOT_ANSWERS = ["건너뛰기", "업무 분석"];
export const answered = ({ turns }: Entry) =>
  turns.flatMap(({ message }, index) => {
    const before = lastTurn(turns.slice(0, index));
    return before &&
      ["ASK", "PARTIAL"].includes(before.action) &&
      !NOT_ANSWERS.includes(message)
      ? [{ question: before.reply, answer: message }]
      : [];
  });

// 서버는 근거가 모두 찬 글만 confirm으로 받습니다.
export const confirmOp = (data: Data, key: string) =>
  data.review.entries[key].quality === "SUFFICIENT" &&
  !data.remaining_questions[key]
    ? "confirm"
    : "accept";

export function confirmButton(
  data: Data,
  key: string,
  failed: Failed,
): { label: string; op: "confirm" | "accept"; disabled: boolean } {
  const item = data.review.entries[key];
  let label = "확정하고 역량으로";
  if (data.remaining_questions[key]) label = "질문을 남기고 확정";
  else if (nextCard(data, key)) label = "확정하고 다음 목표";
  return {
    label,
    op: confirmOp(data, key),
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

// 목표와 줄 목록을 바꾸는 명령의 key입니다.
export const LIST_KEY = "성과 1";
// 역량을 한꺼번에 연결하거나 확정하는 명령의 key입니다.
export const ALL_COMPETENCIES = "역량 전체";
export const settledAll = (data: Data, keys: string[]) =>
  keys.every((key) => isSettled(data.review.entries[key]));
// 이 역량이 근거로 쓰는 성과입니다. 따로 적은 경험이면 없습니다.
export const sourceOf = (data: Data, key: string) => {
  const { entries } = data.review;
  return performances(data).find(
    (name) => entries[name].source && entries[name].source === entries[key].source,
  );
};
// 성과에서 근거를 찾은 역량입니다. 성과를 모두 정하기 전에는 서버가 찾지 않습니다.
export const evidenced = (data: Data) =>
  (data.competency_recommendations?.items ?? []).filter(
    ({ status }) => status !== "none",
  );
// 연결할 역량입니다. 이미 연결했거나 쓴 글이 있거나 적지 않기로 한 역량은 덮지 않습니다.
export const linkable = (data: Data): string[] =>
  evidenced(data)
    .filter(({ competency, linked }) => {
      const item = data.review.entries[competency];
      return !linked && !item.source && !isWritten(item);
    })
    .map(({ competency }) => competency);
// 한꺼번에 확정할 역량입니다. 하나라도 막히면 모두 막히므로 확정할 수 있는 것만 고릅니다.
export const confirmable = (data: Data): string[] =>
  competencies(data).filter((key) => {
    const item = data.review.entries[key];
    return (
      item.body && !item.proposal && !isSettled(item) && !isConflicted(data, key)
    );
  });
export const linkCommand = (data: Data) => ({
  op: "link_all",
  text: linkable(data).join("\n"),
});

const isConfirmed = (item: Entry) =>
  item.status === "CONFIRMED" && isSettled(item);
// 서버는 성과와 역량을 하나 이상씩 확정해야 종합을 만듭니다.
export const NEEDS_BOTH = "성과와 역량을 하나 이상씩 확정하면 종합을 만들 수 있습니다.";
export const anyConfirmed = (data: Data, keys: string[]) =>
  keys.some((key) => data.review.entries[key].status === "CONFIRMED");
export const canSummarize = (data: Data) =>
  anyConfirmed(data, performances(data)) && anyConfirmed(data, competencies(data));
const readyForOverall = (data: Data) =>
  settledAll(data, [...performances(data), ...competencies(data)]);

// 단계에 들어올 때 저절로 보낼 명령입니다. 화면은 이름마다 한 번만 보냅니다.
export function autoCommand(
  data: Data,
  step: Step,
): { name: "linked" | "summarized"; key: string; body: object } | undefined {
  if (step === "competencies" && linkable(data).length)
    return { name: "linked", key: ALL_COMPETENCIES, body: linkCommand(data) };
  if (
    step === "finish" &&
    readyForOverall(data) &&
    canSummarize(data) &&
    !isWritten(data.review.entries[OVERALL])
  )
    return { name: "summarized", key: OVERALL, body: { op: "overall" } };
  return undefined;
}

export function finishButton(data: Data): {
  label: string;
  act: "make" | "confirm" | "copy";
  disabled: boolean;
} {
  const item = data.review.entries[OVERALL];
  const ready = readyForOverall(data);
  if (canSummarize(data)) {
    const make = (label: string) => ({
      label,
      act: "make" as const,
      disabled: false,
    });
    if (!item.body)
      return make(ready ? "종합 만들기" : "지금까지 확정한 내용으로 만들기");
    if (item.status === "NEEDS_REVIEW" || (ready && data.overall_scope?.partial))
      return make("종합 다시 만들기");
    if (!isSettled(item))
      return {
        label: "종합 확정하기",
        act: "confirm",
        disabled: Boolean(item.proposal),
      };
  }
  return { label: "전체 복사", act: "copy", disabled: !copyAll(data).text };
}

export const commentLabel = (data: Data) =>
  stageOf(data) === SELF_STAGE ? "셀프 코멘트" : "평가자 코멘트";
// 항목 하나를 복사할 글입니다. 성과에는 제목과 주요 실적을 함께 넣습니다.
export function entryText(data: Data, key: string): string {
  const { title, achievement, body } = data.review.entries[key];
  if (!performances(data).includes(key)) return `${key}\n${body}`;
  return [
    title ? `${key}. ${title}` : key,
    achievement && `주요 실적\n${achievement}`,
    `${commentLabel(data)}\n${body}`,
  ]
    .filter(Boolean)
    .join("\n\n");
}
// 화면과 복사에서 읽는 순서입니다.
export const readingOrder = (data: Data) => [
  ...performances(data),
  ...competencies(data),
  OVERALL,
];
export function copyAll(data: Data): { text: string; left: string[] } {
  const { entries } = data.review;
  const keys = readingOrder(data);
  return {
    text: keys
      .filter((key) => isConfirmed(entries[key]))
      .map((key) => entryText(data, key))
      .join("\n\n\n"),
    left: keys.filter((key) => !isConfirmed(entries[key])),
  };
}
// 받침이 있으면 '은'입니다. 성과 이름은 숫자로 끝납니다.
export function withTopic(word: string): string {
  const last = word.at(-1) ?? "";
  const code = last.charCodeAt(0) - 0xac00;
  const closed =
    code >= 0 && code < 11172 ? code % 28 > 0 : "013678".includes(last);
  return word + (closed ? "은" : "는");
}
export function copyNotice(data: Data): string {
  const { left } = copyAll(data);
  const count = readingOrder(data).length - left.length;
  const done = `확정한 ${count}개를 복사했습니다.`;
  return left.length ? `${done} ${withTopic(left.join(", "))} 빠졌습니다.` : done;
}
