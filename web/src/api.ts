import demoExamples from "../../data/demo_examples.json";
import { timed } from "./responseTime";

export type EvidenceSource = "memo" | "answer";
export type EvaluationStage = "셀프 평가" | "하향 1차" | "하향 2차";
const SELF_STAGE: EvaluationStage = "셀프 평가";
const downwardDemoExamples: Record<string, string[]> = Object.fromEntries(
  Object.entries(demoExamples).map(([key, turns]) => [
    key,
    turns.map((turn) => turn.replace(/제가/g, "피평가자가")),
  ]),
);

export function demoExamplesFor(
  stage?: EvaluationStage,
): Record<string, string[]> {
  return stage && stage !== SELF_STAGE ? downwardDemoExamples : demoExamples;
}
export type AchievementRate = {
  goal: number;
  actual: number;
  unit: string;
  rate: number;
  shortfall: boolean;
  // 목표에 적힌 방향입니다. 없으면 높을수록 좋은 목표입니다(#305).
  direction?: "이상" | "초과" | "이하" | "미만";
};
export type Experience = {
  situation: string;
  task?: string;
  team_action: string;
  action: string;
  result: string;
  goal?: string;
  actual?: string;
  unit?: string;
  direction?: string;
  cause?: string;
  response?: string;
  empty_response?: boolean;
  plan?: string;
  goal_name?: string;
  off_goal?: boolean;
  contribution?: string;
  asked: string[];
  conflict: boolean;
  evidence_sources: Record<string, EvidenceSource>;
};
export type Entry = {
  source: string;
  // EDITING, CONFIRMED, NEEDS_REVIEW, SKIPPED(적지 않음)
  status: string;
  quality: string;
  body: string;
  proposal: string;
  edited?: boolean;
  grade: string | null;
  feedback: { suggestion: string };
  turns: { message: string; reply: string; action: string }[];
  title?: string;
  achievement?: string;
  // 성과에 함께 묶은 업무 ID입니다. 대표 업무는 source에 있습니다.
  extras?: string[];
};
export type DraftSegmentLabel = "목표·실적" | "원인" | "대응" | "계획";
export type DraftSegment = {
  label: DraftSegmentLabel | null;
  text: string;
};
// 역량 일괄 추천(#39·#50): 성과를 모두 확정하기 전에는 null입니다.
// 운영 API가 이 응답을 아직 주지 않으면 필드가 없을 수 있습니다(undefined).
export type CompetencyStatus = "ready" | "ask" | "none";
export type CompetencyRecommendation = {
  competency: string;
  status: CompetencyStatus;
  label: string;
  source: string | null;
  experience_id: string | null;
  title: string;
  evidence: string;
  evidence_count: number;
  gap: string | null;
  partial: boolean;
  remaining_questions: number;
  linked: boolean;
  next_op: "link" | "new";
};
export type CompetencyRecommendations = {
  items: CompetencyRecommendation[];
  counts: Record<CompetencyStatus, number>;
};
export type ImportSlot = "성과 1" | "성과 2" | "사용 안 함";
// 목표 하나로 만든 성과의 원문 한 줄과 AI가 정리한 문장입니다. values는 그 원문에서 빠진 값입니다.
export type ImportLine = {
  quote: string;
  text: string;
  status: "pending" | "included" | "missing" | "unfinished";
  values: string[];
};
export type ImportItem = {
  id: string;
  title: string;
  slot: ImportSlot;
  confirmed_fields: Record<string, string>;
  missing_fields: string[];
  source_quote: string;
  expected_questions: number;
  is_shortfall: boolean;
  // 목표 단위 성과에만 있습니다. 운영 API가 아직 주지 않으면 필드가 없을 수 있습니다.
  items?: ImportLine[];
};
// 목표를 먼저 적는 화면(#307)이 서버와 함께 쓰는 형식입니다.
export type Direction = "이상" | "초과" | "이하" | "미만";
export type Goal = {
  id: string;
  text: string;
  name: string;
  baseline: string;
  target: string;
  unit: string;
  direction: Direction;
  // 확인 요청입니다. 방향을 짐작했거나 목표값을 확인하지 못했습니다. target이 비었으면 읽지 못했다는 뜻입니다.
  guessed: boolean;
  kind: "도달할 값" | "줄인 양" | "늘린 양";
  due: string;
};
export type WorkLine = {
  id: string;
  text: string;
  // 목표 id, "목표 외 업무", "사용 안 함", "확인" 가운데 하나입니다.
  place: string;
  periods: string;
};
export type Card = {
  // 목표 id 또는 "목표 외 업무"입니다.
  goal_id: string;
  goal_text: string;
  outcome: "이룸" | "미달" | "";
  gap_text: string;
  rate_text: string;
  actual: string;
  unit: string;
  // 실적의 확인 요청입니다. 운영 API가 아직 주지 않으면 필드가 없을 수 있습니다.
  actual_guessed?: boolean;
  needs_actual: boolean;
  actual_hint: string;
  choices: { value: string; label: string }[];
  notes: string[];
  // id는 review.lines의 줄입니다.
  lines: (ImportLine & { id: string })[];
};
// 종합평가 반영 범위(#40): 종합 생성 전에는 null입니다.
export type OverallScope = {
  items: string[];
  pending: string[];
  partial: boolean;
};
export type Data = {
  role_change_allowed?: boolean;
  stage?: EvaluationStage;
  review: {
    id?: string;
    user?: { role: string; evaluation_type?: EvaluationStage };
    entries: Record<string, Entry>;
    experiences: Record<string, Experience>;
    reference?: string;
    // 목표와 한 일 줄입니다. 운영 API가 아직 주지 않으면 필드가 없을 수 있습니다.
    goals?: Goal[];
    lines?: WorkLine[];
  };
  // 복사해 두었다가 그대로 다시 붙여넣을 목표 글과 성과별 카드입니다.
  goals_text?: string;
  cards?: Record<string, Card>;
  provider: string;
  provider_name?: string;
  model: string;
  level: string | null;
  usage: {
    attempts?: number;
    elapsed_ms?: number;
    input_tokens?: number;
    output_tokens?: number;
    thinking_tokens?: number;
  };
  count: number;
  criteria: { active: Record<string, string>; inactive: string[] };
  examples: Record<string, string[]>;
  recommendations: Record<string, string[]>;
  competency_recommendations?: CompetencyRecommendations | null;
  evidence_sources: Record<string, Record<string, EvidenceSource>>;
  remaining_questions: Record<string, number>;
  achievement_rates: Record<string, AchievementRate | null>;
  imports: ImportItem[];
  // 성과별로 초안에 넣지 못한 내용입니다. 운영 API가 아직 주지 않으면 필드가 없을 수 있습니다.
  missing_items?: Record<string, string[]>;
  // AI 분석이 남은 성과입니다. 운영 API가 아직 주지 않으면 필드가 없을 수 있습니다.
  pending_analysis?: string[];
  // 분석이 남은 업무 ID입니다. 묶은 업무는 하나씩 분석합니다.
  pending_works?: string[];
  draft_segments: Record<string, DraftSegment[] | null>;
  overall_scope: OverallScope | null;
  // 이번 요청에서 빼고 읽은 것을 알리는 안내입니다. 운영 API가 아직 주지 않으면 필드가 없을 수 있습니다.
  notice?: string;
};
// '결과를 앞에'를 보일지 정합니다. lines는 목표 하나로 만든 성과의 원문이며, 실적이 여럿이면 첫 문장을 하나로 정할 수 없습니다.
export function resultCanLead(
  works: Experience[],
  shortfall: boolean,
  lines: ImportLine[] = [],
): boolean {
  const finished = lines.filter((line) => line.status !== "unfinished").length;
  return (
    !shortfall &&
    works.length > 0 &&
    works.every((work) => Boolean(work.result.trim())) &&
    (!lines.length || finished === 1)
  );
}
export const joinNotice = (...parts: (string | undefined)[]) =>
  parts.filter(Boolean).join(" ");
export class SessionExpired extends Error {}
export class RequestPending extends Error {}
const EXPIRED =
  "웹 세션이 만료됐습니다. 새로고침하거나 새 리뷰를 시작하기 전에 화면에 남은 작성 내용을 복사하세요.";

let sentAt = Date.now();
let triedAt = 0;
let reviewId: string | undefined;
// 마지막으로 성공한 요청을 보낸 때입니다. 서버는 이때부터 1시간을 셉니다.
export const lastSent = () => sentAt;
// 성공했는지와 상관없이 마지막으로 요청을 보낸 때입니다.
export const lastTried = () => triedAt;
// 시간만 늘립니다. 늦게 온 응답이 화면을 되돌리지 않게 내용은 돌려주지 않습니다.
export async function extend(key: string): Promise<void> {
  const before = sentAt;
  const at = (triedAt = Date.now());
  const res = await fetch("/api/review", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ key, op: "extend" }),
  });
  const data = await res.json().catch(() => null);
  // 그사이 다른 요청이 성공했으면 이 답은 옛것입니다. 새로 시작한 리뷰를 만료로 잠그지 않습니다.
  if (sentAt !== before) return;
  const id = res.ok && data?.review?.id;
  // 다른 탭이 새 리뷰를 열었으면 여기서 쓰던 리뷰는 이미 없습니다.
  if ((id && id !== reviewId) || res.headers.get("X-Review-Expired") === "1")
    throw new SessionExpired(EXPIRED);
  // 409는 처리 중인 다른 요청이 이미 시간을 늘렸다는 뜻입니다. 본문이 깨진 답은 믿지 않습니다.
  if (!id && res.status !== 409) throw Error("시간을 늘리지 못했습니다.");
  sentAt = at;
}

export async function request(method = "GET", body?: object): Promise<Data> {
  return timed(body, () => send(method, body));
}

async function send(method: string, body?: object): Promise<Data> {
  if (import.meta.env.MODE === "preview") {
    if (method === "POST")
      throw Error("미리보기에서는 AI 작성과 저장을 사용할 수 없습니다.");
    const { default: preview } = await import("./preview.json");
    const previewStage = preview.stage as EvaluationStage | undefined;
    return {
      ...preview,
      examples: demoExamplesFor(previewStage),
    } as unknown as Data;
  }
  const at = (triedAt = Date.now());
  const res = await fetch("/api/review", {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).catch(() => {
    throw Error(
      method === "GET"
        ? "서버에 연결할 수 없습니다. 인터넷 연결을 확인한 뒤 새로고침하세요."
        : "서버 응답을 받지 못했습니다. 입력 내용을 복사하고 연결과 처리 여부를 확인한 뒤 다시 시도하세요.",
    );
  });
  const data = await res.json().catch(() => null);
  if (res.headers.get("X-Review-Expired") === "1")
    throw new SessionExpired(EXPIRED);
  if (res.status === 429)
    throw Error("현재 요청이 많습니다. 잠시 후 다시 시도하세요.");
  if (
    !res.ok &&
    typeof data?.detail === "string" &&
    /[가-힣]/.test(data.detail)
  ) {
    if (method === "GET" && res.status === 409)
      throw new RequestPending(data.detail);
    throw Error(data.detail);
  }
  if (res.status === 422) throw Error("입력 형식과 길이를 확인하세요.");
  if (!res.ok || !data?.review?.entries)
    throw Error(
      method === "GET"
        ? "리뷰를 불러오지 못했습니다. 잠시 후 새로고침하세요."
        : "서버 응답을 확인하지 못했습니다. 작성 내용을 복사하고 처리 여부를 확인한 뒤 다시 시도하세요.",
    );
  sentAt = at;
  reviewId = data.review.id;
  const stage: EvaluationStage | undefined =
    data.stage ?? data.review.user?.evaluation_type;
  return { ...data, examples: demoExamplesFor(stage) };
}
