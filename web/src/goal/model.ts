// 화면의 계산은 모두 여기 두고 컴포넌트는 그리기만 합니다.
import type { Data, Entry, EvaluationStage } from "../api";

export const OVERALL = "종합평가";
export const TO_CHECK = "확인";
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
  const { entries, lines = [] } = data.review;
  if (!started(data) || fromOldScreen(data)) return "start";
  const cards = performances(data).map((key) => entries[key]);
  if (lines.some(({ place }) => place === TO_CHECK) || !cards.some(isWritten))
    return "goals";
  if (!cards.every(isSettled)) return "cards";
  return competencies(data).every((key) => isSettled(entries[key]))
    ? "finish"
    : "competencies";
}

// 단계 표시줄에서 누를 수 있는 단계입니다. 앞 단계가 막히면 뒤도 막힙니다.
export function reachable(data: Data): Step[] {
  const { entries, goals = [], lines = [] } = data.review;
  const anySettled = (keys: string[]) =>
    keys.some((key) => isSettled(entries[key]));
  const open = [
    true,
    started(data) && !fromOldScreen(data),
    goals.length > 0 && !lines.some(({ place }) => place === TO_CHECK),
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
export function cardState(
  data: Data,
  key: string,
  failed: ReadonlySet<string>,
): CardState {
  const item = data.review.entries[key];
  if (item.status === "SKIPPED") return "skipped";
  if (isSettled(item)) return "done";
  if (data.pending_analysis?.includes(key))
    return failed.has(key) ? "failed" : "analyzing";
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
export const defaultChoice = (data: Data): StartChoice => ({
  goalsOnly: stageOf(data) === SELF_STAGE && !started(data),
  role: roleOf(data),
  stage: stageOf(data),
});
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
