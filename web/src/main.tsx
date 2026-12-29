import {
  useState,
  useEffect,
  useRef,
  useContext,
  createContext,
  Fragment,
} from "react";
import { createRoot } from "react-dom/client";
import {
  Sparkles,
  PanelLeft,
  BrainCog,
  FileText,
  MessageSquare,
  ChevronDown,
  ArrowRight,
  ArrowLeft,
  Info,
  SendHorizontal,
  Bot,
  FilePenLine,
  Lightbulb,
  Copy,
  Menu,
  Check,
  Target,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import {
  joinNotice,
  request,
  RequestPending,
  resultCanLead,
  SessionExpired,
  type AchievementRate,
  type CompetencyRecommendations,
  type CompetencyStatus,
  type Data,
  type DraftSegment,
  type Entry,
  type EvaluationStage,
  type EvidenceSource,
  type Experience,
  type ImportItem,
  type ImportLine,
  type ImportSlot,
  type OverallScope,
} from "./api";
import grades from "../../data/grades.json";
import "./style.css";
const overall = "종합평가";
const GRADE_NOTE = "등급은 본인이 선택합니다. AI는 추천하지 않습니다.";
const writingRoles = ["팀원", "직책자"] as const;
const LEAD_ROLE = "직책자";
const SELF_STAGE: EvaluationStage = "셀프 평가";
const SECOND_STAGE: EvaluationStage = "하향 2차";
const evaluationStages: EvaluationStage[] = ["셀프 평가", "하향 1차", "하향 2차"];
const DOWNWARD_GRADE_NOTE = "등급은 평가자가 선택합니다. AI는 추천하지 않습니다.";
const stageTitle = (stage: EvaluationStage) =>
  stage === SELF_STAGE ? stage : `${stage} 평가`;
// 하향 단계 표시 라벨: '본인'을 '피평가자'로 바꿉니다(#64, #112).
// 원본 라벨(evidenceFields·classifyFactRows)은 셀프 기준 그대로 둡니다.
const evaluateeLabel = (label: string, downward: boolean) =>
  downward ? label.replace("본인", "피평가자") : label;
// 받침 유무에 따라 한국어 목적격 조사('을'/'를')를 고릅니다(#145).
// 한글 완성형 음절은 유니코드 종성으로 판별하고, 영문·외래어는 발음 기준 예외 표를 우선합니다.
const OBJECT_PARTICLE_OVERRIDES: Record<string, "을" | "를"> = {
  integrity: "를",
};
const objectParticle = (word: string): "을" | "를" => {
  const trimmed = word.trim();
  if (!trimmed) return "을";
  const override = OBJECT_PARTICLE_OVERRIDES[trimmed.toLowerCase()];
  if (override) return override;
  const code = trimmed.charCodeAt(trimmed.length - 1);
  if (code >= 0xac00 && code <= 0xd7a3) {
    return (code - 0xac00) % 28 !== 0 ? "을" : "를";
  }
  return /[aeiouy]$/i.test(trimmed) ? "를" : "을";
};
// 코멘트 개선 화면에서 고르는 방향입니다(#295). request를 그대로 AI에 보냅니다.
const reviseOptions: readonly {
  label: string;
  request: string;
  needsResult?: boolean;
}[] = [
  {
    label: "간결하게",
    request:
      "겹치는 말과 없어도 뜻이 통하는 말을 줄여 더 짧게 쓴다. 지금 문안에 없는 내용은 더하지 않고, 수치, 기간, 직접 한 일은 빼지 않는다. 원인과 계획은 한 문장으로 합치지 않는다.",
  },
  {
    label: "문장 다듬기",
    request:
      "어색한 표현과 문장 연결을 다듬고, 근거에 있는데 문안에 빠진 대상과 방법을 넣어 구체적으로 쓴다. 원인과 계획은 한 문장으로 합치지 않는다.",
  },
  {
    label: "결과를 앞에",
    request:
      "확인된 결과를 첫 문장에 쓰고, 이어서 직접 한 일을 쓴다. 첫 문장은 '다음 날'처럼 앞 문장이 있어야 뜻이 통하는 말로 시작하지 않고, 같은 결과를 뒤에서 되풀이하지 않는다.",
    needsResult: true,
  },
];
export type StartMethod = "paste" | "chat";
export type AppMode =
  | "home"
  | "paste"
  | "classify"
  | "match"
  | "chat"
  | "edit"
  | "final";
export const PASTE_MAX_LENGTH = 3000;
export const PASTE_DEMO_EXAMPLE = [
  "가상 종이공방 하반기 업무 기록",
  "- 재료 대여 신청서 점검: 가상 종이공방 실습에서 제가 재료 대여 신청서 반려 사유를 분류하고 누락 항목을 정리해 마감 전에 빠진 신청서 3건을 사전 발견함",
  "- 실습 안내 설명회 모집: 가상 종이공방 안내 설명회 모집 목표 40명 중 실제 28명만 참석해 미달했으나, 제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
  "- 공방 안내문 보관: 행사 종료 후 남는 안내문을 보관함에 정리함",
].join("\n");
// 하향 단계 예시(#107): 같은 가상 업무를 평가자가 관찰한 피평가자 문체로 적습니다.
export const PASTE_DOWNWARD_DEMO_EXAMPLE = [
  "가상 종이공방 하반기 관찰 메모",
  "- 재료 대여 신청서 점검: 피평가자가 가상 종이공방 실습에서 재료 대여 신청서 반려 사유를 분류하고 누락 항목을 정리해 마감 전에 빠진 신청서 3건을 사전 발견함",
  "- 실습 안내 설명회 모집: 가상 종이공방 안내 설명회 모집 목표 40명 중 실제 28명만 참석해 미달했으나, 피평가자가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
  "- 공방 안내문 보관: 피평가자가 행사 종료 후 남는 안내문을 보관함에 정리함",
].join("\n");

export type StartScreenProps = {
  role: string;
  roleChangeAllowed: boolean | undefined;
  disabled: boolean;
  roleDisabled: boolean;
  stage: EvaluationStage;
  stageDisabled: boolean;
  onStageChange: (nextStage: EvaluationStage) => void;
  onRoleChange: (nextRole: string) => void;
  onSelectStartMethod: (method: StartMethod) => void;
};

export type PasteScreenProps = {
  startMethod: StartMethod | null;
  role: string;
  downward: boolean;
  sentTo: string;
  text: string;
  maxLength: number;
  busy: boolean;
  disabled: boolean;
  onChangeText: (nextText: string) => void;
  onLoadExample: () => void;
  onClear: () => void;
  onSubmitImport: () => void;
  onBackToHome: () => void;
  onSwitchToChat: () => void;
};

export type ClassifyHandoffProps = {
  imports: ImportItem[];
  role: string;
  downward: boolean;
  busy: boolean;
  disabled: boolean;
  achievementRates?: Record<string, AchievementRate | null>;
  pendingAnalysis: string[];
  pendingWorks?: string[];
  conflictIds: string[];
  analyzing: string;
  onAnalyze: (slot: string) => void;
  onAssignImport: (importId: string, slot: ImportSlot) => void;
  leadIds: string[];
  canGroup: boolean;
  onGroupImport: (importId: string, slot: ImportSlot) => void;
  onMergeImports: (keepId: string, absorbId: string) => void;
  onProceedToChat: (targetKey?: string) => void;
  onBackToPaste: () => void;
};
const hasWork = (data: Data) =>
  data.role_change_allowed === false ||
  Object.keys(data.review.experiences).length > 0;
const status = (e: Entry) =>
  e.status === "CONFIRMED"
    ? "완료"
    : e.status === "NEEDS_REVIEW"
      ? "다시 확인"
      : e.body || e.turns.length
        ? "작성 중"
        : "작성 전";
// 평가 항목 진행(#43). 평가 항목은 리뷰 entries의 키 전부이고, 확정했고 남은 수정 제안이
// 없는 항목을 완료로 셉니다. 항목 수를 코드에 고정하지 않습니다. 최종 검토 진행 링(#52)도 이 값을 씁니다.
export const isSettled = (item: Entry) =>
  item.status === "CONFIRMED" && !item.proposal;
export type ReviewProgress = { done: number; total: number };
export function reviewProgress(
  entries: Record<string, Entry>,
): ReviewProgress {
  const items = Object.values(entries);
  return { done: items.filter(isSettled).length, total: items.length };
}
export const progressLabel = ({ done, total }: ReviewProgress) =>
  done === 0
    ? `작성할 평가 항목 ${total}개`
    : `평가 항목 ${total}개 중 ${done}개 완료`;
export type OverallScopeRow = {
  key: string;
  evidence: string;
  reflected: boolean;
};
// 종합평가 반영 항목 표(#51): 반영 여부는 서버 overall_scope.items 기준입니다.
function OverallScopeTable({ rows }: { rows: OverallScopeRow[] }) {
  return (
    <article className="overallScope" aria-label="종합 반영 항목">
      <h5>반영 항목</h5>
      <table className="factTable">
        <thead>
          <tr>
            <th scope="col">항목</th>
            <th scope="col">요약에 쓴 근거</th>
            <th scope="col">반영 여부</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <th scope="row">{row.key}</th>
              <td>{row.reflected ? row.evidence : "—"}</td>
              <td>{row.reflected ? "반영" : "미반영"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </article>
  );
}
function ReviewText({
  item,
  label = "셀프 코멘트",
}: {
  item: Entry;
  label?: string;
}) {
  return (
    <div className="reviewText">
      {item.title && <strong>{item.title}</strong>}
      {item.achievement && (
        <>
          <h5>주요 성과 및 실적</h5>
          <p>{item.achievement}</p>
        </>
      )}
      <h5>{label}</h5>
      <p>{item.body || "아직 작성하지 않았습니다."}</p>
    </div>
  );
}
// 미달 초안의 문장별 구간 라벨은 서버 draft_segments를 그대로 씁니다.
// 화면에서 문장을 다시 나누거나 라벨을 추측하지 않고, label이 null인 문장은 라벨 없이 보여 줍니다.
// 코멘트 제목은 평가 단계에 따라 App이 컨텍스트로 내려 줍니다(기본은 셀프 평가 제목).
const CommentLabelContext = createContext("셀프 코멘트");
function DraftText({
  item,
  segments,
}: {
  item: Entry;
  segments: DraftSegment[] | null;
}) {
  const label = useContext(CommentLabelContext);
  return (
    <div className="reviewText draftText">
      {item.title && <strong>{item.title}</strong>}
      {item.achievement && (
        <>
          <h5>주요 성과 및 실적</h5>
          <p>{item.achievement}</p>
        </>
      )}
      <h5>{label}</h5>
      {segments?.length ? (
        <ol className="draftSegments" aria-label={`${label} 문장별 구간`}>
          {segments.map((segment, index) => (
            <li key={index} data-label={segment.label ?? ""}>
              {segment.label && (
                <span className="segmentLabel" data-label={segment.label}>
                  {segment.label}
                </span>
              )}
              <span className="segmentText">{segment.text}</span>
            </li>
          ))}
        </ol>
      ) : (
        <p>{item.body || "아직 작성하지 않았습니다."}</p>
      )}
    </div>
  );
}
function MissingItems({ items }: { items?: string[] }) {
  if (!items?.length) return null;
  return (
    <p className="amber missingItems" role="status">
      초안에 넣지 못한 내용 {items.length}건: {items.join(", ")}
    </p>
  );
}
function ReviseRequest({
  entry,
  options,
  missing,
  unsaved,
  disabled,
  onRevise,
  onApply,
  onKeep,
}: {
  entry: Entry;
  options: typeof reviseOptions;
  missing?: string[];
  unsaved: boolean;
  disabled: boolean;
  // 응답의 제안입니다. 실패하면 undefined입니다.
  onRevise: (request: string) => Promise<string | undefined>;
  onApply: () => void;
  onKeep: () => void;
}) {
  const [text, setText] = useState("");
  const [waiting, setWaiting] = useState("");
  const [proposedBy, setProposedBy] = useState("");
  async function ask(label: string, request: string) {
    setWaiting(label);
    const proposal = await onRevise(request);
    setWaiting("");
    // 실패했거나 바뀐 것이 없으면 이전 제안의 이름과 적은 글을 그대로 둡니다.
    if (proposal === undefined || proposal === entry.proposal) return false;
    setProposedBy(label);
    return true;
  }
  return (
    <>
      <article>
        <h5>AI에게 수정 요청</h5>
        <div className="actions chipRow">
          {options.map(({ label, request }) => (
            <button
              key={label}
              type="button"
              className="chip"
              aria-pressed={waiting === label}
              disabled={disabled}
              onClick={() => ask(label, request)}
            >
              {label}
            </button>
          ))}
        </div>
        <form
          onSubmit={async (ev) => {
            ev.preventDefault();
            if (disabled || !text.trim()) return;
            if (await ask("직접 입력", text.trim())) setText("");
          }}
        >
          <input
            aria-label="수정 요청 직접 입력"
            placeholder="예) 두 문장으로 줄여 주세요"
            maxLength={200}
            disabled={disabled}
            value={text}
            onChange={(ev) => setText(ev.target.value)}
          />
          <button disabled={disabled || !text.trim()}>제안 받기</button>
        </form>
        <small>확인된 사실 안에서만 고칩니다. 새 내용은 더하지 않습니다.</small>
        {unsaved && (
          <p className="amber">적용하지 않은 편집은 제안에 들어가지 않습니다.</p>
        )}
        {waiting && (
          <p role="status">'{waiting}' 요청으로 고치고 있습니다…</p>
        )}
      </article>
      {entry.proposal && (
        <div className="compare">
          <article className="light">
            <h5>기존 코멘트</h5>
            {entry.body}
          </article>
          <article className="suggest">
            <h5>AI 개선 제안{proposedBy && ` · ${proposedBy}`}</h5>
            {entry.proposal}
            <div className="actions">
              <button className="primary" disabled={disabled} onClick={onApply}>
                제안 적용
              </button>
              <button disabled={disabled} onClick={onKeep}>
                제안 거절
              </button>
            </div>
          </article>
        </div>
      )}
      <MissingItems items={missing} />
      {entry.proposal && (
        <article className="note">
          <Lightbulb />
          <div>
            개선 제안 이유
            <p>
              {entry.feedback.suggestion ||
                "확인된 사실을 바탕으로 표현을 검토하세요."}
            </p>
          </div>
        </article>
      )}
    </>
  );
}
function formatted(item: Entry, label = "셀프 코멘트") {
  return [
    item.title,
    item.achievement && "주요 성과 및 실적\n" + item.achievement,
    label + "\n" + item.body,
  ]
    .filter(Boolean)
    .join("\n\n");
}
function StartScreen({
  role,
  roleChangeAllowed,
  disabled,
  roleDisabled,
  stage,
  stageDisabled,
  onStageChange,
  onRoleChange,
  onSelectStartMethod,
}: StartScreenProps) {
  const downward = stage !== SELF_STAGE;
  return (
    <section className="welcome">
      <i>
        <BrainCog />
      </i>
      <strong>어떤 방식으로 역량리뷰를 시작할까요?</strong>
      <p>
        기존 업무 자료를 한 번에 정리하거나, AI 질문에 답하며{" "}
        {downward ? "하향 평가" : "셀프 평가"} 코멘트 초안을 작성할 수
        있습니다.
      </p>
      {roleChangeAllowed !== undefined && (
        <>
          <label className="roleBar">
            <span>작성 역할</span>
            <select
              aria-label="작성 역할"
              value={role}
              disabled={roleDisabled}
              onChange={(event) => onRoleChange(event.target.value)}
            >
              {writingRoles.map((option) => (
                <option
                  key={option}
                  value={option}
                  disabled={downward && option !== LEAD_ROLE}
                >
                  {option}
                </option>
              ))}
            </select>
          </label>
          <small className="roleHint">
            질문 흐름만 바뀌며 시연의 평가 기준은 동일합니다.
          </small>
          <div className="stageBar" role="radiogroup" aria-label="평가 단계">
            <span>평가 단계</span>
            {evaluationStages.map((option) => {
              const leadOnly = option !== SELF_STAGE && role !== LEAD_ROLE;
              return (
                <button
                  key={option}
                  type="button"
                  role="radio"
                  aria-checked={option === stage}
                  className={
                    "stageOption" + (option === stage ? " selected" : "")
                  }
                  disabled={stageDisabled || leadOnly}
                  onClick={() => option !== stage && onStageChange(option)}
                >
                  {option}
                </button>
              );
            })}
          </div>
          <small className="roleHint stageHint">
            {role !== LEAD_ROLE
              ? "하향 평가는 직책자 역할에서만 고를 수 있습니다."
              : downward
                ? "하향 평가는 평가자가 관찰한 피평가자의 업무 사례로 작성합니다. 팀원 역할로 바꾸려면 먼저 셀프 평가를 고르세요."
                : "직책자는 하향 1차·하향 2차 평가도 고를 수 있습니다."}
          </small>
        </>
      )}
      <div className="methodGrid" role="group" aria-label="작성 방식 선택">
        <button
          type="button"
          className="methodCard recommended"
          disabled={disabled}
          aria-label="기존 실적 자료로 시작하기 (추천)"
          onClick={() => onSelectStartMethod("paste")}
        >
          <div className="methodTop">
            <i>
              <FileText />
            </i>
            <em className="recommendBadge">추천</em>
          </div>
          <strong>기존 실적 자료로 시작하기</strong>
          <p>
            업무일지·주간보고 같은 기존 메모를 붙여넣으면, AI가 업무별로
            나누고 부족한 내용만 질문합니다.
          </p>
          <span className="methodAction">
            자료로 시작하기 <ArrowRight />
          </span>
        </button>
        <button
          type="button"
          className="methodCard"
          disabled={disabled}
          aria-label="AI와 대화하며 시작하기"
          onClick={() => onSelectStartMethod("chat")}
        >
          <div className="methodTop">
            <i>
              <MessageSquare />
            </i>
            <em>대화형</em>
          </div>
          <strong>AI와 대화하며 시작하기</strong>
          <p>
            {downward
              ? "평가 기간에 관찰한 피평가자의 업무를 AI 질문에 답하며 하향 평가 코멘트 초안으로 정리합니다."
              : role === "직책자"
                ? "AI 질문에 차례대로 답하며 팀이 한 일과 본인의 판단·조치를 구분해 초안을 작성합니다."
                : "정리해 둔 자료가 없어도 AI 질문에 답하며 직접 수행한 업무와 성과를 초안으로 정리합니다."}
          </p>
          <span className="methodAction">
            대화로 시작하기 <ArrowRight />
          </span>
        </button>
      </div>
      <details className="note scopeNotice">
        <summary>
          <Info />
          <span>시연 범위 안내</span>
          <small>가상 사례 전용 · 현재 웹 세션 임시 보관</small>
          <ChevronDown className="chevron" />
        </summary>
        <div className="scopeBody">
          <p>
            작성 역할은 질문 흐름만 바꿉니다. 실제 조직, 사내 계정 인증,
            평가 권한을 확인하지 않습니다. 가상 사례만 입력하세요.
          </p>
          <p>
            평가 단계는 질문과 안내 문구만 바꿉니다. 하향 평가 배정·열람 권한은 시연 범위가 아닙니다. 피평가자 이름·사번은 입력하지 마세요.
          </p>
          <p>
            작성 내용은 현재 웹 세션에만 임시 보관합니다. 외부 DB를 사용하지
            않으며 Lemonbase·Works 연동이나 실제 평가 제출을 지원하지
            않습니다.
          </p>
          <p>
            세션이 유효하면 같은 브라우저에서 새로고침 후에도 내용이 남을 수
            있습니다. 세션 만료나 서버 재시작 후에는 복구할 수 없으니, 필요한
            문안은 미리 복사하세요.
          </p>
        </div>
      </details>
    </section>
  );
}
function PasteScreen({
  startMethod,
  role,
  downward,
  sentTo,
  text,
  maxLength,
  busy,
  disabled,
  onChangeText,
  onLoadExample,
  onClear,
  onSubmitImport,
  onBackToHome,
  onSwitchToChat,
}: PasteScreenProps) {
  const isEmpty = !text.trim();
  const overLimit = text.length > maxLength;
  const submitDisabled = disabled || busy || isEmpty || overLimit;
  return (
    <section className="pasteScreen" data-start-method={startMethod ?? ""}>
      <div className="pasteHeader">
        <div>
          <strong>기존 실적 자료 붙여넣기</strong>
          <p>
            업무일지·주간보고·메모를 한 번에 붙여넣으면 AI가 업무별로 나누어
            부족한 내용만 질문합니다. 가상 사례만 입력하세요. 작성 역할 ·{" "}
            {role}
          </p>
        </div>
        <div className="pasteNavActions">
          <button
            type="button"
            disabled={busy || disabled}
            onClick={onBackToHome}
          >
            <ArrowLeft /> 작성 방식 다시 선택
          </button>
          <button
            type="button"
            disabled={busy || disabled}
            onClick={onSwitchToChat}
          >
            AI와 대화하며 시작하기 <ArrowRight />
          </button>
        </div>
      </div>
      <div className="pasteWorkspace">
        <div className="pasteEditor">
          <div className="pasteToolbar">
            <label htmlFor="paste-memo-input">실적 메모 입력</label>
            <div className="pasteTools">
              <button
                type="button"
                disabled={busy || disabled}
                onClick={onLoadExample}
              >
                <FileText /> 예시 불러오기
              </button>
              <button
                type="button"
                disabled={busy || disabled || !text.length}
                onClick={onClear}
              >
                <Trash2 /> 지우기
              </button>
            </div>
          </div>
          <textarea
            id="paste-memo-input"
            className="pasteTextarea"
            aria-label="기존 실적 메모 입력"
            rows={14}
            value={text}
            disabled={busy}
            placeholder={
              downward
                ? "업무마다 줄을 나누거나 글머리표(-)로 구분해 붙여넣으세요.\n예) - 업무명: 피평가자가 직접 한 일과 결과"
                : "업무마다 줄을 나누거나 글머리표(-)로 구분해 붙여넣으세요.\n예) - 업무명: 내가 직접 한 일과 결과"
            }
            onChange={(ev) => onChangeText(ev.target.value)}
          />
          <div className="pasteFooter">
            <div
              className={"charCount" + (overLimit ? " over" : "")}
              data-over-limit={overLimit ? "true" : "false"}
              aria-live="polite"
            >
              {text.length.toLocaleString()} / {maxLength.toLocaleString()}자
              {overLimit &&
                ` · ${(text.length - maxLength).toLocaleString()}자 초과했습니다. ${maxLength.toLocaleString()}자 이하로 줄여 주세요.`}
            </div>
            <button
              type="button"
              className="primary pasteSubmit"
              disabled={submitDisabled}
              onClick={onSubmitImport}
            >
              <Sparkles />
              {busy ? "업무별로 정리하는 중…" : "AI로 업무별 정리하기"}
            </button>
          </div>
        </div>
        <div className="pasteGuides" aria-label="기존 실적 입력 안내">
          <section className="guideCard">
            <div className="guideCardHead">
              <Lightbulb />
              <strong>질문을 줄이는 작성법</strong>
            </div>
            <ul>
              <li>업무마다 줄바꿈이나 글머리표(-)로 나누어 적기</li>
              <li>
                {downward
                  ? "팀이 한 일과 피평가자가 직접 수행한 행동을 구분해 적기"
                  : "팀이 한 일과 본인이 직접 수행한 행동을 구분해 적기"}
              </li>
              <li>목표와 실제 수치(예: 목표 40명 중 28명)가 있으면 함께 적기</li>
            </ul>
          </section>
          <section className="guideCard">
            <div className="guideCardHead">
              <ShieldCheck />
              <strong>개인정보 입력 주의</strong>
            </div>
            <ul>
              <li>
                직급 앞에 적은 이름과 전화번호는 빼고 정리하고, 몇 개를 뺐는지
                알립니다.
              </li>
              <li>
                이메일·사번·주민번호·계좌, 연봉·과거 평가 결과, 대외비
                단가·금액·계약이 있으면 정리 전에 막고, 해당 부분을 지운 뒤 다시
                입력하도록 안내합니다.
              </li>
              <li>
                모두 찾아내지는 못합니다. 실제 직원·거래처 정보는 넣지 말고 가상
                사례만 입력하세요.{" "}
                {sentTo
                  ? `${sentTo}에 전송됩니다.`
                  : "외부 모델로 전송하지 않습니다."}
              </li>
            </ul>
          </section>
          <section className="guideCard">
            <div className="guideCardHead">
              <ArrowRight />
              <strong>다음 단계</strong>
            </div>
            <ol>
              <li>
                메모에 목표가 있으면 목표마다, 없으면 업무마다 나누어 성과 1·2에
                배정합니다.
              </li>
              <li>분류 결과를 확인한 뒤 부족한 내용만 짧게 답합니다.</li>
              <li>
                {downward
                  ? "생성된 초안을 직접 검토·수정하고 평가자가 등급을 선택해 확정합니다."
                  : "생성된 초안을 직접 검토·수정하고 본인이 등급을 선택해 확정합니다."}
              </li>
            </ol>
          </section>
        </div>
      </div>
    </section>
  );
}
function AnalysisStatus({
  conflict,
  running,
  disabled,
  onAnalyze,
}: {
  conflict: boolean;
  running: boolean;
  disabled: boolean;
  onAnalyze: () => void;
}) {
  return (
    <p className="amber" role="status">
      {running ? (
        "AI가 이 업무를 분석하고 있습니다."
      ) : (
        <>
          {conflict
            ? "수치가 서로 맞지 않습니다. 대화에서 맞는 값을 알려 주세요."
            : "아직 AI가 분석하지 않은 업무입니다."}{" "}
          <button type="button" disabled={disabled} onClick={onAnalyze}>
            AI 분석 다시 시도
          </button>
        </>
      )}
    </p>
  );
}
// 목표 하나로 만든 성과입니다(#289).
const isGoalCard = (item: ImportItem) => Boolean(item.items?.length);
// 분석 전에는 원문만, 분석이 끝나면 원문과 문장을 나란히 보여 줍니다.
function GoalLines({ items }: { items: ImportLine[] }) {
  return (
    <ol className="goalLines" aria-label="원문과 정리한 문장">
      {items.map((line, index) => (
        <li key={index} data-status={line.status}>
          <b>원문</b>
          <p>{line.quote}</p>
          {line.status !== "pending" && (
            <>
              <b>문장</b>
              <div>
                {line.text && <p>{line.text}</p>}
                {line.status === "unfinished" && (
                  <p className="lineNote">
                    아직 끝나지 않은 일이라 넣지 않았습니다.
                  </p>
                )}
                {line.status === "missing" && (
                  <p className="lineMissing">
                    {line.values.length
                      ? `⚠ 초안에 넣지 못한 값: ${line.values.join(", ")}`
                      : "⚠ 초안에 넣지 못했습니다."}
                  </p>
                )}
              </div>
            </>
          )}
        </li>
      ))}
    </ol>
  );
}
function ClassifyHandoff({
  imports,
  role,
  downward,
  busy,
  disabled,
  achievementRates,
  pendingAnalysis,
  pendingWorks,
  conflictIds,
  analyzing,
  onAnalyze,
  leadIds,
  canGroup,
  onAssignImport,
  onGroupImport,
  onMergeImports,
  onProceedToChat,
  onBackToPaste,
}: ClassifyHandoffProps) {
  const [mergeFrom, setMergeFrom] = useState(""),
    [mergeTarget, setMergeTarget] = useState("");
  const locked = busy || disabled;
  const worksIn = (slot: ImportSlot) =>
    imports.filter((item) => item.slot === slot);
  // 성과 1 → 성과 2 순서로 배정된 업무. 묶은 업무는 대표 업무 뒤에 둡니다.
  const isLead = (item: ImportItem) => leadIds.includes(item.id);
  // achievement_rates는 대표 업무의 값이라 묶은 업무에는 쓰지 않습니다.
  const ratesFor = (item: ImportItem) =>
    isLead(item) ? achievementRates : undefined;
  const assigned = PERFORMANCE_SLOTS.flatMap((slot) =>
    worksIn(slot).sort((a, b) => Number(isLead(b)) - Number(isLead(a))),
  );
  const unusedCount = imports.filter(
    (item) => item.slot === UNUSED_IMPORT_SLOT,
  ).length;
  const remainingTotal = assigned.reduce(
    (sum, item) => sum + item.expected_questions,
    0,
  );
  // 목표 단위 카드는 사실 표 대신 정리한 문장을 셉니다. 미달이면 표도 함께 보여 줍니다.
  const confirmedTotal = assigned.reduce(
    (sum, item) =>
      sum +
      (item.items ?? []).filter((line) => line.status === "included").length +
      (isGoalCard(item) && !item.is_shortfall
        ? 0
        : classifyFacts(item, ratesFor(item)).filter(
            (fact) => fact.status === "확인됨",
          ).length),
    0,
  );
  const goals = imports.filter(isGoalCard).length;
  const works = imports.length - goals;
  const nextTarget =
    assigned.find((item) => conflictIds.includes(item.id))?.slot ??
    assigned.find((item) => item.expected_questions > 0)?.slot ??
    assigned[0]?.slot ??
    "성과 1";
  if (!imports.length)
    return (
      <section className="welcome classifyScreen">
        <strong>분류된 업무가 없습니다</strong>
        <p>메모를 다시 입력해 업무별로 정리해 주세요.</p>
        <button type="button" disabled={busy} onClick={onBackToPaste}>
          <ArrowLeft /> 메모 다시 입력하기
        </button>
      </section>
    );
  return (
    <section className="classifyScreen" data-import-count={imports.length}>
      <div className="classifyHeader">
        <div>
          <h2>
            {!goals ? (
              <>AI가 메모를 업무 {imports.length}건으로 나눴습니다</>
            ) : works ? (
              `목표 ${goals}개와 업무 ${works}건으로 정리했습니다`
            ) : (
              `메모의 목표 ${goals}개를 성과로 정리했습니다`
            )}
          </h2>
          <p>
            작성 역할 · {role}.{" "}
            {works
              ? "카드마다 성과 배정과 확인된 사실을 살펴보고, 필요하면 배정을 바꾸거나 업무를 합치세요."
              : "성과마다 원문과 AI가 정리한 문장을 견주어 보고, 필요하면 배정을 바꾸세요."}
          </p>
        </div>
        <button type="button" disabled={busy} onClick={onBackToPaste}>
          <ArrowLeft /> 메모 다시 입력하기
        </button>
      </div>
      <div className="classifyWorkspace">
        <ol className="classifyCards" aria-label="업무별 분류 결과">
          {imports.map((item) => {
            const facts = classifyFacts(item, ratesFor(item));
            const inSlot = item.slot !== UNUSED_IMPORT_SLOT;
            const grouped = inSlot && !isLead(item);
            const goalCard = isGoalCard(item);
            const unread = item.items?.some((line) => line.status === "pending");
            const waiting =
              pendingWorks?.includes(item.id) ??
              pendingAnalysis.includes(item.slot);
            const groupSlots = canGroup && !goalCard
              ? PERFORMANCE_SLOTS.filter(
                  (slot) =>
                    slot !== item.slot &&
                    worksIn(slot).length > 0 &&
                    !worksIn(slot).some(isGoalCard) &&
                    worksIn(slot).length < MAX_GROUPED_WORKS,
                )
              : [];
            const others = imports.filter(
              (other) => other.id !== item.id && !isGoalCard(other),
            );
            const mergeChoice = others.some((o) => o.id === mergeTarget)
              ? mergeTarget
              : (others[0]?.id ?? "");
            return (
              <li
                key={item.id}
                className="classifyCard"
                data-slot={item.slot}
                data-shortfall={item.is_shortfall ? "true" : undefined}
              >
                <div className="classifyCardHead">
                  <strong>{item.title}</strong>
                  {item.is_shortfall && (
                    <span className="shortfallBadge">목표 미달</span>
                  )}
                  {grouped && (
                    <span className="remainingBadge done">함께 묶음</span>
                  )}
                  {!conflictIds.includes(item.id) && !unread && (
                    <span
                      className={
                        item.expected_questions > 0
                          ? "questionBadge"
                          : "remainingBadge done"
                      }
                    >
                      질문 {item.expected_questions}개
                    </span>
                  )}
                </div>
                {waiting && (
                  <AnalysisStatus
                    conflict={conflictIds.includes(item.id)}
                    running={analyzing === item.slot}
                    disabled={locked}
                    onAnalyze={() => onAnalyze(item.slot)}
                  />
                )}
                {grouped && conflictIds.includes(item.id) && (
                  <p className="groupNote" role="note">
                    대화는 대표 업무에만 적힙니다. 먼저 대표로 바꿔 주세요.
                  </p>
                )}
                <div
                  className="slotPicker"
                  role="group"
                  aria-label={`${item.title} 성과 배정`}
                >
                  <span className="slotPickerLabel">성과 배정</span>
                  {IMPORT_SLOT_OPTIONS.map((slot) => (
                    <button
                      key={slot}
                      type="button"
                      aria-pressed={item.slot === slot}
                      disabled={locked}
                      onClick={() => onAssignImport(item.id, slot)}
                    >
                      {slot}
                    </button>
                  ))}
                </div>
                {goalCard && <GoalLines items={item.items ?? []} />}
                {(!goalCard || item.is_shortfall) && (
                <table className="factTable">
                  <thead>
                    <tr>
                      <th scope="col">항목</th>
                      <th scope="col">내용</th>
                      <th scope="col">상태</th>
                    </tr>
                  </thead>
                  <tbody>
                    {facts.map((fact) => (
                      <tr key={fact.label}>
                        <th scope="row">
                          {evaluateeLabel(fact.label, downward)}
                        </th>
                        <td>{fact.value || "—"}</td>
                        <td>
                          <span
                            className="factStatus"
                            data-status={fact.status}
                          >
                            {fact.status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                )}
                {!goalCard && (
                <blockquote className="sourceQuote">
                  <b>원문</b>
                  {item.source_quote}
                </blockquote>
                )}
                <div className="classifyCardActions">
                  <button
                    type="button"
                    disabled={locked || !inSlot || grouped}
                    title={
                      grouped
                        ? "대화는 대표 업무에만 적힙니다. 대표로 바꾼 뒤 수정하세요."
                        : inSlot
                        ? "대화 화면에서 사실을 보완하거나 고칩니다."
                        : "성과 슬롯에 배정한 뒤 수정할 수 있습니다."
                    }
                    onClick={() => onProceedToChat(item.slot)}
                  >
                    <FilePenLine /> 내용 수정
                  </button>
                  {!goalCard && (
                  <button
                    type="button"
                    disabled={locked || !others.length}
                    aria-expanded={mergeFrom === item.id}
                    onClick={() => {
                      setMergeFrom(mergeFrom === item.id ? "" : item.id);
                      setMergeTarget(others[0]?.id ?? "");
                    }}
                  >
                    다른 업무와 합치기
                  </button>
                  )}
                  {groupSlots.map((slot) => (
                    <button
                      key={slot}
                      type="button"
                      disabled={locked}
                      onClick={() => onGroupImport(item.id, slot)}
                    >
                      {slot}에 함께 묶기
                    </button>
                  ))}
                  {grouped && (
                    <button
                      type="button"
                      disabled={locked}
                      onClick={() => onAssignImport(item.id, item.slot)}
                    >
                      대표로 바꾸기
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={locked || !inSlot}
                    onClick={() => onAssignImport(item.id, UNUSED_IMPORT_SLOT)}
                  >
                    {grouped ? "묶음에서 빼기" : "사용 안 함"}
                  </button>
                </div>
                {mergeFrom === item.id && others.length > 0 && (
                  <div className="mergePanel">
                    <label htmlFor={`merge-${item.id}`}>합칠 업무</label>
                    <select
                      id={`merge-${item.id}`}
                      value={mergeChoice}
                      disabled={locked}
                      onChange={(event) => setMergeTarget(event.target.value)}
                    >
                      {others.map((other) => (
                        <option key={other.id} value={other.id}>
                          {other.slot} · {other.title}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="primary"
                      disabled={locked || !mergeChoice}
                      onClick={() => {
                        setMergeFrom("");
                        onMergeImports(item.id, mergeChoice);
                      }}
                    >
                      이 카드로 합치기
                    </button>
                    <button type="button" onClick={() => setMergeFrom("")}>
                      취소
                    </button>
                    <p>
                      선택한 업무의 사실과 원문이 이 카드로 합쳐지고, 선택한
                      카드는 목록에서 빠집니다. 이 카드가 사용 안 함이면 합친
                      업무가 선택한 업무의 성과 슬롯을 이어받습니다. 연결 목표가 서로
                      다르면 비우니 합친 뒤 다시 적어 주세요. 다른 업무와 함께
                      묶은 업무는 목표가 같아야 합칠 수 있습니다.
                    </p>
                  </div>
                )}
              </li>
            );
          })}
        </ol>
        <div className="classifySummary" aria-label="분류 요약">
          <strong>배정 결과</strong>
          <dl className="slotSummary">
            {PERFORMANCE_SLOTS.map((slot) => (
              <div key={slot}>
                <dt>{slot}</dt>
                <dd>
                  {assigned
                    .filter((item) => item.slot === slot)
                    .map((item) => item.title)
                    .join(", ") || "비어 있음"}
                </dd>
              </div>
            ))}
            <div>
              <dt>사용 안 함</dt>
              <dd>{unusedCount}건</dd>
            </div>
          </dl>
          <p className="slotRule">
            성과 슬롯은 최대 2개입니다. 이미 배정된 슬롯을 고르면 기존 업무는
            '사용 안 함'으로 바뀝니다.
            {canGroup &&
              works > 0 &&
              ` 목표가 같은 업무는 한 성과에 ${MAX_GROUPED_WORKS}건까지 함께 묶을 수 있고, 질문은 대표 업무에 대해서만 합니다.`}
          </p>
          <dl className="summaryCounts">
            <div>
              <dt>이미 확인한 항목</dt>
              <dd>{confirmedTotal}개</dd>
            </div>
            <div>
              <dt>남은 질문</dt>
              <dd>{remainingTotal}개</dd>
            </div>
          </dl>
          <button
            type="button"
            className="primary classifyNext"
            disabled={locked || !assigned.length}
            onClick={() => onProceedToChat(nextTarget)}
          >
            {`부족한 내용만 답하기 · ${remainingTotal}개`} <ArrowRight />
          </button>
          {!assigned.length && (
            <small>성과 1 또는 성과 2에 업무를 하나 이상 배정하세요.</small>
          )}
          <small>
            AI는 평가 등급을 확정하지 않습니다. 배정과 내용은 작성자가
            확인합니다.
          </small>
        </div>
      </div>
    </section>
  );
}
const UNUSED_IMPORT_SLOT: ImportSlot = "사용 안 함";
const PERFORMANCE_SLOTS: readonly ImportSlot[] = ["성과 1", "성과 2"];
// 서버 WORKS_MAX와 같은 값입니다(#242).
const MAX_GROUPED_WORKS = 3;
const IMPORT_SLOT_OPTIONS: readonly ImportSlot[] = [
  ...PERFORMANCE_SLOTS,
  UNUSED_IMPORT_SLOT,
];
type ClassifyFactStatus = "확인됨" | "추가 확인 필요" | "선택 사항";
type ClassifyFact = {
  label: string;
  value: string;
  status: ClassifyFactStatus;
};
// 카드의 4칸 사실 표. 미달 업무는 목표·실적과 미달 원인·대응·계획을, 그 외는 상황·행동·결과를 보여 줍니다.
// gap은 서버 missing_fields 라벨이며, 비어 있고 missing_fields에 있으면 '추가 확인 필요'로 표시합니다.
const classifyFactRows: Record<
  "normal" | "shortfall",
  readonly { label: string; fields: readonly string[]; gap: string }[]
> = {
  normal: [
    { label: "업무 상황", fields: ["situation", "task"], gap: "업무" },
    { label: "본인 행동", fields: ["action"], gap: "행동" },
    { label: "팀 행동", fields: ["team_action"], gap: "" },
    { label: "결과", fields: ["result"], gap: "결과" },
  ],
  shortfall: [
    { label: "목표·실적", fields: ["goal", "actual"], gap: "" },
    { label: "미달 원인", fields: ["cause"], gap: "원인" },
    { label: "대응", fields: ["response"], gap: "대응" },
    { label: "개선 계획", fields: ["plan"], gap: "계획" },
  ],
};
const directionLabel = ({ direction }: AchievementRate) =>
  direction ? ` ${direction}` : "";
// 목표·실적 표시: 성과 슬롯에 배정돼 있고 서버 achievement_rates가 있으면 단위를 붙이고,
// 아니면 숫자만 보여 줍니다. 비율 계산은 이 화면에서 하지 않습니다.
function classifyGoalActual(
  item: ImportItem,
  rates: ClassifyHandoffProps["achievementRates"],
): string {
  const { goal, actual } = item.confirmed_fields;
  if (!goal || !actual) return "";
  const rateInfo =
    item.slot !== UNUSED_IMPORT_SLOT ? (rates?.[item.slot] ?? null) : null;
  return rateInfo
    ? `목표 ${goal}${rateInfo.unit}${directionLabel(rateInfo)} · 실적 ${actual}${rateInfo.unit}`
    : `목표 ${goal} · 실적 ${actual}`;
}
function classifyFacts(
  item: ImportItem,
  rates: ClassifyHandoffProps["achievementRates"],
): ClassifyFact[] {
  const confirmed = item.confirmed_fields;
  return classifyFactRows[item.is_shortfall ? "shortfall" : "normal"].map(
    ({ label, fields, gap }) => {
      const value =
        fields[0] === "goal"
          ? classifyGoalActual(item, rates)
          : (fields.map((field) => confirmed[field]).find(Boolean) ?? "");
      const status: ClassifyFactStatus = value
        ? "확인됨"
        : gap && item.missing_fields.includes(gap)
          ? "추가 확인 필요"
          : "선택 사항";
      return { label, value, status };
    },
  );
}
type EvidenceFieldKey =
  | "situation"
  | "action"
  | "team_action"
  | "result"
  | "cause"
  | "response"
  | "plan";
type ConfirmedEvidenceItem = {
  field: EvidenceFieldKey;
  label: string;
  value: string;
  source?: EvidenceSource;
};
const evidenceFields: readonly {
  field: EvidenceFieldKey;
  label: string;
  optional?: boolean;
}[] = [
  { field: "situation", label: "상황" },
  { field: "action", label: "본인 행동" },
  { field: "team_action", label: "팀 행동", optional: true },
  { field: "result", label: "결과" },
];
const sourceLabel = (source?: EvidenceSource) =>
  source === "memo" ? "메모" : "답변";
const answerChips: Record<string, readonly { label: string; text: string }[]> =
  {
    업무: [
      {
        label: "담당 배경·과제",
        text: "맡은 업무는 …이고, 해결해야 했던 과제는 …입니다.",
      },
      {
        label: "협업 상황·역할",
        text: "당시 상황은 …였고, 제가 맡은 역할은 …입니다.",
      },
    ],
    행동: [
      {
        label: "원인 파악·기준 정리",
        text: "제가 직접 원인을 파악해 확인 기준과 절차를 정리했습니다.",
      },
      {
        label: "항목 대조·공유",
        text: "제가 항목을 대조해 오류를 확인하고 담당자에게 공유했습니다.",
      },
      {
        label: "우선순위·일정 조율",
        text: "팀 업무와 구분해 제가 우선순위를 정하고 일정을 조율했습니다.",
      },
    ],
    결과: [
      {
        label: "오류·누락 사전 발견",
        text: "마감 전에 누락이나 오류를 미리 발견했습니다.",
      },
      {
        label: "일정·인계 정상 진행",
        text: "이후 업무 진행과 인계가 정해진 일정에 맞춰 이뤄졌습니다.",
      },
      {
        label: "확인된 결과 적기",
        text: "실제 확인된 결과는 …입니다.",
      },
    ],
    문제해결능력: [
      {
        label: "반복 원인 분석",
        text: "반복 발생한 사유를 항목별로 분석해 핵심 원인을 파악했습니다.",
      },
      {
        label: "확인 절차 개선",
        text: "원인에 맞춰 확인 절차를 보완해 적용했습니다.",
      },
      {
        label: "개선안 공유",
        text: "파악한 원인과 보완 방안을 팀에 공유했습니다.",
      },
    ],
    전문성: [
      {
        label: "업무 기준 대조",
        text: "업무 기준에 따라 항목과 자료를 대조해 확인했습니다.",
      },
      {
        label: "핵심 항목 검토",
        text: "거래처·금액·일자 등 핵심 항목을 대조해 이상 건을 찾았습니다.",
      },
      {
        label: "점검표 정리",
        text: "반복 확인이 필요한 기준을 점검표로 정리했습니다.",
      },
    ],
    원인: [
      {
        label: "사전 안내 지연",
        text: "사전 안내 시점이 늦어 참여가 부족했습니다.",
      },
      {
        label: "일정 겹침·시간 부족",
        text: "일정이 겹쳐 작업 시간을 확보하기 어려웠습니다.",
      },
      {
        label: "외부 일정·자재 지연",
        text: "외부 일정이나 자재 준비가 지연됐습니다.",
      },
    ],
    대응: [
      {
        label: "개별 안내 재발송",
        text: "대상자에게 개별 안내를 재발송했습니다.",
      },
      {
        label: "우선순위 조정",
        text: "작업 우선순위를 조정해 핵심 항목부터 처리했습니다.",
      },
      {
        label: "따로 시도한 일 없음",
        text: "따로 시도한 일은 없어요.",
      },
    ],
    계획: [
      {
        label: "사전 안내 앞당기기",
        text: "다음에는 사전 안내 시점을 앞당기겠습니다.",
      },
      {
        label: "중간 점검 배정",
        text: "중간 점검 일정을 미리 배정하겠습니다.",
      },
      {
        label: "사전 준비 확인표 적용",
        text: "사전 준비 확인표를 적용하겠습니다.",
      },
    ],
    // 기여 질문(#242)에는 행동·결과를 적는 기본 칩이 맞지 않아 칩을 두지 않습니다.
    기여: [],
    default: [
      {
        label: "직접 수행한 행동 적기",
        text: "제가 직접 수행한 구체적인 행동은 …입니다.",
      },
      {
        label: "확인된 결과 적기",
        text: "그 결과 확인된 변화는 …입니다.",
      },
    ],
  };
// 하향 단계 답변 칩: '제가 …' 문장은 서버가 평가자 지원(팀 행동)으로 분리하므로(#106)
// 피평가자 관찰 문체로 바꿉니다(#114). 라벨은 셀프 칩과 같고, 나머지 칩은 그대로 씁니다.
const downwardAnswerChips: Record<
  string,
  readonly { label: string; text: string }[]
> = {
  ...answerChips,
  업무: [
    {
      label: "담당 배경·과제",
      text: "맡은 업무는 …이고, 해결해야 했던 과제는 …입니다.",
    },
    {
      label: "협업 상황·역할",
      text: "당시 상황은 …였고, 피평가자가 맡은 역할은 …입니다.",
    },
  ],
  행동: [
    {
      label: "원인 파악·기준 정리",
      text: "피평가자가 직접 원인을 파악해 확인 기준과 절차를 정리했습니다.",
    },
    {
      label: "항목 대조·공유",
      text: "피평가자가 항목을 대조해 오류를 확인하고 담당자에게 공유했습니다.",
    },
    {
      label: "우선순위·일정 조율",
      text: "팀 업무와 구분해 피평가자가 우선순위를 정하고 일정을 조율했습니다.",
    },
  ],
  default: [
    {
      label: "직접 수행한 행동 적기",
      text: "피평가자가 직접 수행한 구체적인 행동은 …입니다.",
    },
    {
      label: "확인된 결과 적기",
      text: "그 결과 확인된 변화는 …입니다.",
    },
  ],
};

function ConfirmedEvidenceBox({ items }: { items: ConfirmedEvidenceItem[] }) {
  if (!items.length) return null;
  return (
    <div className="confirmedBox" aria-label="이미 확인한 내용">
      <div className="confirmedBoxTitle">이미 확인한 내용</div>
      <dl className="confirmedList">
        {items.map(({ field, label, value, source }) => (
          <div key={field} className="confirmedRow">
            <dt>
              <span>{label}</span>
              <span
                className={
                  "sourceBadge " + (source === "memo" ? "memo" : "answer")
                }
              >
                {sourceLabel(source)}
              </span>
            </dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
type ShortfallGap = "원인" | "대응" | "계획";
type ShortfallStepKey = "cause" | "response" | "plan";
type ShortfallStepState = "done" | "current" | "pending";
const shortfallSteps: readonly {
  key: ShortfallStepKey;
  gap: ShortfallGap;
  label: string;
  question: string;
  downwardQuestion: string;
}[] = [
  {
    key: "cause",
    gap: "원인",
    label: "미달 원인",
    question: "목표에 미치지 못한 원인은 무엇이었나요?",
    downwardQuestion: "목표에 미치지 못한 원인으로 확인하신 사실은 무엇인가요?",
  },
  {
    key: "response",
    gap: "대응",
    label: "대응 노력",
    question: "목표 미달 상황에서 직접 시도한 대응이나 보완 조치는 무엇이었나요?",
    downwardQuestion:
      "목표 미달 상황에서 피평가자가 직접 시도한 대응이나 보완 조치는 무엇이었나요?",
  },
  {
    key: "plan",
    gap: "계획",
    label: "개선 계획",
    question: "다음에 같은 목표를 보완하기 위해 계획한 개선 방안은 무엇인가요?",
    downwardQuestion:
      "피평가자가 다음에 같은 목표를 보완하려고 밝힌 개선 계획은 무엇인가요?",
  },
];
const shortfallWritingTips: readonly string[] = [
  "목표와 실제 수치는 확인된 사실 그대로 적습니다.",
  "미달 원인은 추측보다 시점·절차·외부 제약 등 확인된 사유 중심으로 정리합니다.",
  "시도한 대응이 없다면 지어내지 말고 '따로 시도한 일은 없어요.'를 선택하세요.",
  "개선 계획은 다음 주기에 실행할 구체적 조치를 '~하겠습니다' 형태로 적습니다.",
];
const shortfallAiPrinciples: readonly string[] = [
  "미달 사실을 숨기거나 '성공적', '달성'처럼 부풀리지 않습니다.",
  "달성률(%)은 화면 참고용으로만 보여 주고 생성 문안에는 넣지 않습니다.",
  "입력하지 않은 대응을 지어내지 않으며, 평가 등급을 추천하거나 판정하지 않습니다.",
];
const emptyResponseNote = "별도 대응 없음으로 확인";
const shortfallHints: Record<ShortfallGap, string> = {
  원인: "목표 미달 원인을 사실 중심으로 답해 주세요. 아래 답변 칩을 누르거나 '이 질문 건너뛰기'를 쓸 수 있습니다.",
  대응: "미달 상황에서 시도한 대응을 답해 주세요. 따로 시도한 일이 없다면 '따로 시도한 일 없음' 칩을 선택하세요.",
  계획: "다음에 보완할 개선 계획을 답해 주세요. 답하기 어려우면 '이 질문 건너뛰기'를 누르세요.",
};
const isShortfallGap = (v: string): v is ShortfallGap =>
  v === "원인" || v === "대응" || v === "계획";
// 표시 형식만 바꿉니다. 달성률은 서버가 계산한 값을 그대로 씁니다.
const formatNumber = (value: number) =>
  value.toLocaleString("ko-KR", { maximumFractionDigits: 1 });
const formatQuantity = (value: number, unit: string) =>
  `${formatNumber(value)}${unit}`;
function isShortfallStepDone(
  x: Experience | undefined,
  stepKey: ShortfallStepKey,
): boolean {
  if (!x) return false;
  if (stepKey === "response") return Boolean(x.response || x.empty_response);
  return Boolean(x[stepKey]);
}
function nextShortfallGap(x: Experience | undefined): ShortfallGap | "" {
  if (!x) return "";
  for (const step of shortfallSteps)
    if (!isShortfallStepDone(x, step.key)) return step.gap;
  return "";
}
const formatGoal = (rateInfo: AchievementRate) =>
  formatQuantity(rateInfo.goal, rateInfo.unit) + directionLabel(rateInfo);
function AchievementCard({ rateInfo }: { rateInfo: AchievementRate }) {
  // 낮을수록 좋은 목표의 달성률은 사람마다 계산이 달라 보여 주지 않습니다(#305).
  const limit = rateInfo.direction === "이하" || rateInfo.direction === "미만";
  const barWidth = Math.min(100, Math.max(0, rateInfo.rate));
  return (
    <div className="achievementCard" role="region" aria-label="목표 대비 실적">
      <div className="achievementHead">
        <span className="achievementTitle">
          <Target aria-hidden="true" />
          <b>목표 대비 실적</b>
        </span>
        {!limit && <span className="calcBadge">입력한 수치로 계산</span>}
      </div>
      <dl className="achievementMetrics">
        <div>
          <dt>목표</dt>
          <dd>{formatGoal(rateInfo)}</dd>
        </div>
        <div>
          <dt>실제</dt>
          <dd>{formatQuantity(rateInfo.actual, rateInfo.unit)}</dd>
        </div>
        {!limit && (
          <div className="metricRate">
            <dt>달성률</dt>
            <dd>{formatNumber(rateInfo.rate)}%</dd>
          </div>
        )}
      </dl>
      {!limit && (
        <>
          <div
            className="achievementBar"
            role="progressbar"
            aria-label="목표 대비 달성률"
            aria-valuenow={rateInfo.rate}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <span style={{ width: `${barWidth}%` }} />
          </div>
          <small className="achievementNote">
            달성률은 화면 참고용이며 생성 문안에는 포함하지 않습니다.
          </small>
        </>
      )}
    </div>
  );
}
function ShortfallStepper({
  experience,
  activeGap,
}: {
  experience: Experience | undefined;
  activeGap: ShortfallGap | "";
}) {
  return (
    <ol className="shortfallSteps" aria-label="목표 미달성 작성 단계">
      {shortfallSteps.map((step, index) => {
        const done = isShortfallStepDone(experience, step.key);
        const state: ShortfallStepState = done
          ? "done"
          : step.gap === activeGap
            ? "current"
            : "pending";
        return (
          <li
            key={step.key}
            className={`shortfallStep ${state}`}
            data-step={step.gap}
            data-state={state}
            aria-current={state === "current" ? "step" : undefined}
          >
            <span className="stepDot" aria-hidden="true">
              {done ? <Check /> : index + 1}
            </span>
            <span className="stepLabel">{step.label}</span>
          </li>
        );
      })}
    </ol>
  );
}
function ShortfallAside({
  rateInfo,
  experience,
  sources,
}: {
  rateInfo: AchievementRate;
  experience: Experience | undefined;
  sources: Record<string, EvidenceSource>;
}) {
  const emptyResponse = !experience?.response && experience?.empty_response;
  const items: {
    label: string;
    checked: boolean;
    value: string;
    source?: EvidenceSource;
  }[] = [
    {
      label: "목표·실적",
      checked: true,
      value: `${formatGoal(rateInfo)} → ${formatQuantity(rateInfo.actual, rateInfo.unit)}`,
      source: sources.goal ?? sources.actual ?? "answer",
    },
    {
      label: "미달 원인",
      checked: Boolean(experience?.cause),
      value: experience?.cause ?? "",
      source: sources.cause,
    },
    {
      label: "대응 노력",
      checked: Boolean(experience?.response || experience?.empty_response),
      value: experience?.response || (emptyResponse ? emptyResponseNote : ""),
      source: experience?.response ? sources.response : "answer",
    },
    {
      label: "개선 계획",
      checked: Boolean(experience?.plan),
      value: experience?.plan ?? "",
      source: sources.plan,
    },
  ];
  const checkedCount = items.filter((i) => i.checked).length;
  return (
    <>
      <article className="shortfallChecklist">
        <h5 className="checklistHead">
          <span className="blue">미달성 작성 체크리스트</span>
          <span
            className={
              "remainingBadge" + (checkedCount === items.length ? " done" : "")
            }
          >
            {checkedCount === items.length
              ? "작성 완료"
              : `${checkedCount}/${items.length}`}
          </span>
        </h5>
        <ul className="checkList">
          {items.map(({ label, checked, value, source }) => (
            <li
              key={label}
              className={"checkItem" + (checked ? " checked" : "")}
              data-checked={checked ? "true" : "false"}
            >
              <span className="checkIcon" aria-hidden="true">
                {checked ? <Check /> : null}
              </span>
              <div className="checkBody">
                <div className="checkTop">
                  <b>{label}</b>
                  {checked ? (
                    <span
                      className={
                        "sourceBadge " + (source === "memo" ? "memo" : "answer")
                      }
                    >
                      {sourceLabel(source)}
                    </span>
                  ) : (
                    <small className="checkStatus">추가 확인 필요</small>
                  )}
                </div>
                {checked && <p className="checkValue">{value}</p>}
              </div>
            </li>
          ))}
        </ul>
      </article>
      <article className="shortfallGuide">
        <h5 className="guideHead">
          <Lightbulb aria-hidden="true" /> 미달성 작성 요령
        </h5>
        <ul className="guideList">
          {shortfallWritingTips.map((t) => (
            <li key={t}>{t}</li>
          ))}
        </ul>
      </article>
      <article className="shortfallPrinciples">
        <h5 className="guideHead">
          <ShieldCheck aria-hidden="true" /> AI가 지키는 원칙
        </h5>
        <ul className="guideList">
          {shortfallAiPrinciples.map((t) => (
            <li key={t}>{t}</li>
          ))}
        </ul>
      </article>
    </>
  );
}
// goal 요청의 source(#242). 서버 OFF_GOAL과 같은 값입니다.
const OFF_GOAL = "목표 외 업무";
type WorkFieldProps = {
  label: string;
  value: string;
  maxLength: number;
  placeholder: string;
  disabled: boolean;
  onSubmit: (text: string) => Promise<unknown>;
};
// 비우고 반영하면 지웁니다. 서버 값이 바뀌면 key로 다시 마운트합니다.
function WorkField({
  label,
  value,
  maxLength,
  placeholder,
  disabled,
  onSubmit,
}: WorkFieldProps) {
  const [text, setText] = useState(value);
  return (
    <>
      <b>{label}</b>
      <textarea
        aria-label={label}
        maxLength={maxLength}
        rows={2}
        value={text}
        disabled={disabled}
        placeholder={placeholder}
        onChange={(ev) => setText(ev.target.value)}
      />
      <div className="actions">
        <button
          type="button"
          disabled={disabled || text.trim() === value}
          onClick={async () => {
            // 뺀 결과가 저장된 값과 같으면 칸이 새로 그려지지 않아 직접 되돌립니다.
            if (await onSubmit(text.trim())) setText(value);
          }}
        >
          {label} 반영
        </button>
      </div>
    </>
  );
}
type GoalContributionProps = {
  experience: Experience;
  // 메모의 목표로 만든 성과면 참입니다. 목표 이름이 성과 제목이 됩니다.
  titled: boolean;
  disabled: boolean;
  onGoal: (name: string, offGoal: boolean) => Promise<unknown>;
  onContribution: (text: string) => Promise<unknown>;
};
// 업무에 연결한 목표와 기여(#242). 둘 다 선택 항목이라 접어 둡니다.
function GoalContribution({
  experience,
  titled,
  disabled,
  onGoal,
  onContribution,
}: GoalContributionProps) {
  const goal = experience.goal_name ?? "";
  const offGoal = Boolean(experience.off_goal);
  const contribution = experience.contribution ?? "";
  let summary = "연결한 목표 없음";
  if (offGoal) summary = OFF_GOAL;
  else if (goal) summary = `연결 목표 · ${goal}`;
  return (
    <details className="firstOpinion">
      <summary>
        <FileText aria-hidden="true" />
        <span>연결 목표와 기여 · 선택</span>
        <small>{summary}</small>
        <ChevronDown className="chevron" />
      </summary>
      <div className="firstOpinionBody">
        <p>
          {titled
            ? "연결 목표는 제목으로만 쓰고 본문에는 옮기지 않습니다."
            : "연결 목표는 참고로만 쓰고 초안에 옮기지 않습니다."}{" "}
          기여는 초안 끝에 덧붙입니다. 가상 내용만 입력하세요.
        </p>
        <WorkField
          key={`goal:${goal}`}
          label="연결 목표"
          value={goal}
          maxLength={100}
          placeholder="이 업무와 연결된 연초 목표의 이름"
          disabled={disabled || offGoal}
          onSubmit={(text) => onGoal(text, false)}
        />
        <label>
          <input
            type="checkbox"
            checked={offGoal}
            disabled={disabled}
            onChange={(ev) => onGoal("", ev.target.checked)}
          />
          연초 목표에 없던 업무예요
        </label>
        <WorkField
          key={`contribution:${contribution}`}
          label="기여"
          value={contribution}
          maxLength={3000}
          placeholder="이 일이 팀이나 조직에 준 도움 가운데 확인한 내용"
          disabled={disabled}
          onSubmit={onContribution}
        />
      </div>
    </details>
  );
}
type FirstOpinionProps = {
  reference: string;
  disabled: boolean;
  onSubmit: (text: string) => Promise<unknown>;
};
// 하향 2차에서 1차 의견은 참고 자료(review.reference)로만 받고 초안 근거로 쓰지 않습니다.
// 기본은 접힌 상태이며, 서버 값이 바뀌면 key로 다시 마운트해 입력창을 맞춥니다.
function FirstOpinion({ reference, disabled, onSubmit }: FirstOpinionProps) {
  const [text, setText] = useState(reference);
  const trimmed = text.trim();
  return (
    <details className="firstOpinion">
      <summary>
        <FileText aria-hidden="true" />
        <span>1차 의견 · 참고 자료</span>
        <small>{reference ? "입력됨" : "입력 전"}</small>
        <ChevronDown className="chevron" />
      </summary>
      <div className="firstOpinionBody">
        <p>
          1차 의견은 참고 자료로만 보여 주며 초안의 근거로 쓰지 않습니다. 가상 의견만 입력하세요. 1차 의견을 넣으면 평가 단계와 작성 역할을 바꿀 수 없습니다.
        </p>
        {reference && <blockquote>{reference}</blockquote>}
        <textarea
          aria-label="1차 의견"
          maxLength={3000}
          rows={3}
          value={text}
          disabled={disabled}
          placeholder="하향 1차 평가 의견을 가상 문장으로 입력해 주세요."
          onChange={(ev) => setText(ev.target.value)}
        />
        <div className="actions">
          <button
            type="button"
            className="primary"
            disabled={disabled || !trimmed || trimmed === reference}
            onClick={async () => {
              if (await onSubmit(text.trim())) setText(reference);
            }}
          >
            1차 의견 반영
          </button>
          {reference && (
            <button
              type="button"
              disabled={disabled}
              onClick={() => onSubmit("")}
            >
              1차 의견 지우기
            </button>
          )}
        </div>
      </div>
    </details>
  );
}
// 역량 일괄 추천 상태 이름(#50). 서버 RECOMMENDATION_STATUS(#39)와 같은 값입니다.
const MATCH_STATUS_LABELS: Record<CompetencyStatus, string> = {
  ready: "바로 가능",
  ask: "질문 필요",
  none: "근거 없음",
};
// link_all 요청 key(#39 ALL_COMPETENCIES). 평가 항목이 아니라 일괄 연결 동작의 고정 key입니다.
const ALL_COMPETENCIES = "역량 전체";
// 추천 연결(바로 가능·질문 필요) 중 아직 어떤 경험과도 연결하지 않은 역량입니다.
// 이미 다른 경험으로 연결했거나 확정한 역량은 빼서 기존 문안이 초기화되지 않게 합니다(#39 8절 4).
const openRecommendations = (
  plan: CompetencyRecommendations,
  entries: Record<string, Entry>,
) =>
  plan.items
    .filter((item) => item.status !== "none" && !entries[item.competency].source)
    .map((item) => item.competency);
export type CompetencyMatchProps = {
  plan: CompetencyRecommendations;
  entries: Record<string, Entry>;
  downward: boolean;
  busy: boolean;
  disabled: boolean;
  linkedFrom: (competency: string) => string | undefined;
  onLinkAll: (competencies: string[]) => Promise<boolean>;
  onNewExperience: (competency: string) => void;
  onOpen: (competency: string) => void;
};
// 성과 확정 후 역량 × 경험 표(#50). 행 순서와 상태는 서버 competency_recommendations를 그대로 씁니다.
function CompetencyMatch({
  plan,
  entries,
  downward,
  busy,
  disabled,
  linkedFrom,
  onLinkAll,
  onNewExperience,
  onOpen,
}: CompetencyMatchProps) {
  const [picking, setPicking] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const locked = busy || disabled;
  const recommended = openRecommendations(plan, entries);
  const selectable = plan.items.filter((item) => item.status !== "none");
  const newTarget = plan.items.find(
    (item) => item.status === "none" && !entries[item.competency].source,
  )?.competency;
  const open = plan.items.filter(
    (item) =>
      entries[item.competency].source &&
      entries[item.competency].status !== "CONFIRMED",
  );
  const resume = (
    open.find(
      (item) => entries[item.competency].turns.at(-1)?.action === "ASK",
    ) ?? open[0]
  )?.competency;
  async function submit(chosen: string[]) {
    const replacing = chosen.filter(
      (k) =>
        entries[k].source &&
        !plan.items.find((item) => item.competency === k)?.linked,
    );
    if (
      replacing.length &&
      !confirm(
        `${replacing.join(", ")} 역량은 이미 다른 경험으로 작성 중입니다. 추천 경험으로 바꾸면 기존 문안을 지우고 다시 만듭니다. 계속할까요?`,
      )
    )
      return;
    if (await onLinkAll(chosen)) setPicking(false);
  }
  return (
    <section className="matchScreen" aria-label="역량별 경험 연결">
      <div className="matchHeader">
        <h2>활성 역량 {plan.items.length}개와 확정한 성과 경험</h2>
        <p>
          확정한 성과 경험에서 역량별 근거를 찾았습니다. 추천대로 연결하면
          역량마다 초안을 만들고, 부족한 근거는 역량 화면에서 질문합니다.
        </p>
      </div>
      <ul className="matchCounts" aria-label="상태별 역량 수">
        {(Object.keys(MATCH_STATUS_LABELS) as CompetencyStatus[]).map((s) => (
          <li key={s} data-status={s}>
            {MATCH_STATUS_LABELS[s]} <b>{plan.counts[s] ?? 0}</b>
          </li>
        ))}
      </ul>
      <table className="matchTable">
        <thead>
          <tr>
            <th scope="col">역량</th>
            <th scope="col">연결 경험과 근거</th>
            <th scope="col">상태</th>
          </tr>
        </thead>
        <tbody>
          {plan.items.map((item) => {
            const k = item.competency;
            const entry = entries[k];
            const from = entry.source ? (linkedFrom(k) ?? "새 경험") : "";
            const waiting = entry.turns.at(-1)?.action === "ASK";
            return (
              <tr key={k} data-status={item.status}>
                <th scope="row">
                  {picking && item.status !== "none" ? (
                    <label className="matchPick">
                      <input
                        type="checkbox"
                        checked={picked.includes(k)}
                        disabled={locked}
                        onChange={() =>
                          setPicked(
                            picked.includes(k)
                              ? picked.filter((n) => n !== k)
                              : [...picked, k],
                          )
                        }
                      />
                      {k}
                    </label>
                  ) : (
                    k
                  )}
                </th>
                <td data-label="연결 경험과 근거">
                  {item.source ? (
                    <>
                      <b>
                        {item.source} · {item.title || "제목 없는 경험"}
                      </b>
                      {item.evidence && (
                        <p className="matchEvidence">
                          <span>{evaluateeLabel("본인 행동", downward)}</span>{" "}
                          {item.evidence}
                        </p>
                      )}
                    </>
                  ) : (
                    <p className="matchEvidence">
                      확정한 성과에서 이 역량의 근거를 찾지 못했습니다.
                    </p>
                  )}
                  {from && !item.linked && (
                    <small className="matchCurrent">현재 연결 · {from}</small>
                  )}
                </td>
                <td data-label="상태">
                  <span className="matchStatus" data-status={item.status}>
                    {MATCH_STATUS_LABELS[item.status]}
                  </span>
                  {item.partial && (
                    <small>남은 질문이 없어 확인된 근거로 부분 초안을 만듭니다.</small>
                  )}
                  {entry.source ? (
                    <>
                      <small>연결됨 · {status(entry)}</small>
                      <button
                        type="button"
                        disabled={locked}
                        onClick={() => onOpen(k)}
                      >
                        {waiting
                          ? "질문 답하기"
                          : entry.body
                            ? "초안 확인"
                            : "작성 계속"}
                      </button>
                    </>
                  ) : item.status === "none" ? (
                    <button
                      type="button"
                      disabled={locked}
                      onClick={() => onNewExperience(k)}
                    >
                      새 경험 입력
                    </button>
                  ) : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <div className="matchActions">
        {picking ? (
          <>
            <button
              type="button"
              className="primary"
              disabled={locked || !picked.length}
              onClick={() => void submit(picked)}
            >
              고른 역량 초안 만들기 · {picked.length}개
            </button>
            <button
              type="button"
              disabled={locked}
              onClick={() => setPicking(false)}
            >
              직접 고르기 취소
            </button>
          </>
        ) : (
          <>
            {recommended.length || !resume ? (
              <button
                type="button"
                className="primary"
                disabled={locked || !recommended.length}
                onClick={() => void submit(recommended)}
              >
                추천대로 역량 초안 만들기
              </button>
            ) : (
              <button
                type="button"
                className="primary"
                disabled={locked}
                onClick={() => onOpen(resume)}
              >
                {resume} 작성 이어가기 <ArrowRight />
              </button>
            )}
            <button
              type="button"
              disabled={locked || !selectable.length}
              onClick={() => {
                setPicked(recommended);
                setPicking(true);
              }}
            >
              역량별로 직접 고르기
            </button>
          </>
        )}
        <button
          type="button"
          disabled={locked || !newTarget}
          onClick={() => newTarget && onNewExperience(newTarget)}
        >
          새 경험 입력
        </button>
      </div>
      {!recommended.length && !picking && (
        <p className="matchDone" role="status">
          추천 연결을 모두 마쳤습니다. 근거 없음 역량은 새 경험으로 작성하세요.
        </p>
      )}
    </section>
  );
}
function App() {
  const [data, set] = useState<Data>(),
    [mode, modeTo] = useState<AppMode>("home"),
    [startMethod, setStartMethod] = useState<StartMethod | null>(null),
    [key, choose] = useState("성과 1"),
    [input, type] = useState(""),
    [edit, write] = useState(""),
    [notice, msg] = useState(""),
    [expired, setExpired] = useState(false),
    [busy, lock] = useState(false),
    [analyzing, setAnalyzing] = useState(""),
    [pasteText, setPasteText] = useState(""),
    [closed, toggle] = useState(window.innerWidth < 900),
    [done, finish] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const sidebar = useRef<HTMLElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const submittingRef = useRef(false);
  useEffect(() => {
    sidebar.current?.scrollTo(0, 0);
  }, [key, mode]);
  useEffect(() => {
    let timer: number | undefined;
    function open() {
      request()
        .then((d) => {
          msg("");
          set(d);
          if (hasWork(d)) {
            const started = Object.values(d.review.entries).some(
              (item) =>
                // 분석 중 충돌 안내는 사용자가 쓴 대화가 아닙니다.
                item.turns.some((turn) => turn.message !== "업무 분석") ||
                item.status !== "EDITING" ||
                item.edited,
            );
            modeTo(d.imports?.length && !started ? "classify" : "chat");
          }
        })
        .catch((err) => {
          msg(err.message || "서버에 연결할 수 없습니다. 새로고침하세요.");
          // 처리 중에 새로고침했습니다. 요청이 끝날 때까지 다시 엽니다.
          if (err instanceof RequestPending) timer = window.setTimeout(open, 2000);
        });
    }
    open();
    return () => window.clearTimeout(timer);
  }, []);
  useEffect(() => {
    const article = end.current?.previousElementSibling;
    if (article?.querySelector(".reviewText"))
      article.scrollIntoView({ block: "nearest" });
    else end.current?.scrollIntoView({ block: "nearest" });
  }, [mode, key, data]);
  if (!data) return <p>{notice || "리뷰 준비 중…"}</p>;
  const {
    review: { entries, experiences },
    criteria,
    examples,
    recommendations,
  } = data;
  const keys = Object.keys(entries),
    e = entries[key],
    x = experiences[e.source],
    home = mode === "home",
    pasting = mode === "paste",
    classifying = mode === "classify",
    startScreen = home || pasting || classifying,
    editing = mode === "edit",
    final = mode === "final",
    skill = key in criteria.active;
  // 역량 일괄 추천(#50). 운영 API가 아직 주지 않으면(undefined) null로 봅니다.
  const plan: CompetencyRecommendations | null =
    data.competency_recommendations ?? null;
  const matching = mode === "match" && plan !== null;
  const role = data.review.user?.role ?? "팀원";
  const importItems = data.imports ?? [];
  const pendingAnalysis = data.pending_analysis ?? [];
  const knownImportIds = new Set(importItems.map((item) => item.id));
  const lead = role === "직책자";
  const evaluationStage: EvaluationStage =
    data.stage ?? data.review.user?.evaluation_type ?? SELF_STAGE;
  const downward = evaluationStage !== SELF_STAGE;
  const questionStage = stageTitle(evaluationStage);
  const commentLabel = downward ? "평가자 코멘트" : "셀프 코멘트";
  const reference = data.review.reference ?? "";
  // 근거 라벨은 표시만 피평가자 기준으로 바꾸고 evidenceFields 원본은 그대로 둡니다.
  const actor = (label: string) => evaluateeLabel(label, downward);
  const preview = import.meta.env.MODE === "preview";
  const writingPaused = busy || expired || preview;
  const active = Object.keys(criteria.active);
  const gradeLabel = (area: string, code: string | null) =>
    code === "D" && active.includes(area)
      ? "개선필요"
      : (grades[code as keyof typeof grades] ?? "미선택");
  const performances = keys.filter((k) => k !== overall && !active.includes(k));
  const progress = reviewProgress(entries);
  const sourceOf = (k: string) =>
    performances.find(
      (p) =>
        entries[k].source &&
        [entries[p].source, ...(entries[p].extras ?? [])].includes(
          entries[k].source,
        ),
    );
  const linked = (k: string) => active.filter((s) => sourceOf(s) === k);
  const complete = keys.every(
    (k) => entries[k].status === "CONFIRMED" && !entries[k].proposal,
  );
  const settled = (k: string) => isSettled(entries[k]);
  // 작성 단계 5개(#43). 경험 입력은 성과 슬롯에 경험이 연결됐는지(source), 나머지는 확정(settled)으로 봅니다.
  const entered = (k: string) => Boolean(entries[k].source);
  const stages = [
    { label: "경험 입력", list: performances, isDone: entered },
    { label: "성과 정리", list: performances, isDone: settled },
    { label: "역량 정리", list: active, isDone: settled },
    { label: overall, list: [overall], isDone: settled },
    { label: "최종 검토", list: [] as string[], isDone: settled },
  ];
  const reviewStage = stages.length - 1;
  const stage = final
    ? reviewStage
    : pasting || classifying || (performances.includes(key) && !entered(key))
      ? 0
      : stages.findIndex(({ list }, i) => i > 0 && list.includes(key));
  // 확정한 성과에서 역량 연결 화면으로 돌아갈 수 있는지(연결하지 않은 역량이 남았는지)
  const matchPending =
    performances.includes(key) &&
    plan !== null &&
    plan.items.some((item) => !entries[item.competency].source);
  // 역량 연결 화면(#50)은 첫 역량을 기준 항목으로 열어 단계 표시가 '역량 정리'가 되게 합니다.
  function openMatch() {
    go(active[0], "match");
  }
  const canSummarize =
    performances.some((k) => entries[k].status === "CONFIRMED") &&
    active.some((k) => entries[k].status === "CONFIRMED");
  // 종합평가 반영 범위(#51): 반영 여부는 서버 overall_scope만 따릅니다.
  const scope: OverallScope | null = data.overall_scope ?? null;
  const scopeKeys = [...performances, ...active];
  const unfinished = scopeKeys.filter((k) => entries[k].status !== "CONFIRMED");
  const scopeEvidence = (k: string) => {
    if (performances.includes(k)) return entries[k].title || "제목 없는 사례";
    const from = sourceOf(k);
    return from ? `${from} 경험` : "새 사례";
  };
  const scopeRows: OverallScopeRow[] = scope
    ? scopeKeys.map((k) => ({
        key: k,
        evidence: scopeEvidence(k),
        reflected: scope.items.includes(k),
      }))
    : [];
  // 임시 요약이거나 재검토가 필요한 종합: 미확정 항목이 있으면 첫 항목으로 보내고,
  // 모두 확정했으면 종합을 다시 만들게 합니다.
  const overallOpen =
    key === overall && Boolean(scope?.partial || e.status === "NEEDS_REVIEW");
  const finishTarget: string | undefined = overallOpen
    ? unfinished[0]
    : undefined;
  const rebuild = overallOpen && !finishTarget;
  function go(k: string, m: AppMode = "chat") {
    choose(k);
    modeTo(m);
    type("");
    msg("");
    write(entries[k].body);
    if (window.innerWidth < 900) toggle(true);
  }
  function selectStartMethod(method: StartMethod) {
    setStartMethod(method);
    go("성과 1", method === "paste" ? "paste" : "chat");
  }
  function backToStartMethod() {
    setStartMethod(null);
    go("성과 1", "home");
  }
  function loadPasteExample() {
    // 하향 단계에 셀프 문체('제가 ~') 예시를 채우면 서버가 400으로 거절합니다(#107).
    setPasteText(downward ? PASTE_DOWNWARD_DEMO_EXAMPLE : PASTE_DEMO_EXAMPLE);
    msg("");
  }
  function clearPasteText() {
    setPasteText("");
    msg("");
  }
  function backToPaste() {
    modeTo("paste");
    msg("");
  }
  function proceedToChat(targetKey = "성과 1") {
    go(targetKey in entries ? targetKey : "성과 1", "chat");
  }
  async function analyzeTasks(
    slots: string[],
    from: Data | null = data ?? null,
    removed?: string,
  ) {
    if (!slots.length || !from) return;
    const failures: string[] = [];
    // 묶은 업무는 하나씩 분석합니다. 운영 API가 아직 pending_works를 주지 않으면 대표 업무만 분석합니다.
    const tasks = slots.flatMap((slot) => {
      const { source, extras = [] } = from.review.entries[slot];
      const ids = [source, ...extras].filter((id) =>
        from.pending_works?.includes(id),
      );
      return (ids.length ? ids : [""]).map((id) => ({ slot, id }));
    });
    lock(true);
    for (const { slot, id } of tasks) {
      setAnalyzing(slot);
      try {
        set(
          await request("POST", {
            key: slot,
            op: "analyze",
            text: "",
            source: id,
          }),
        );
        finish(false);
      } catch (err) {
        failures.push(`${slot}: ${(err as Error).message}`);
        if (err instanceof SessionExpired) {
          setExpired(true);
          break;
        }
      }
    }
    setAnalyzing("");
    lock(false);
    if (failures.length) msg(joinNotice(removed, ...failures));
  }
  async function analyzeChanged(d: Data, id: string) {
    const slot = d.imports.find((item) => item.id === id)?.slot;
    if (slot && d.pending_analysis?.includes(slot)) await analyzeTasks([slot], d);
  }
  function retryAnalysis(slot: string) {
    msg("");
    void analyzeTasks([slot]);
  }
  async function assignImport(importId: string, slot: ImportSlot) {
    const item = importItems.find((i) => i.id === importId);
    if (!item) return;
    if (item.slot === slot) {
      // 묶은 업무를 같은 성과에 다시 배정하면 대표가 됩니다.
      if (slot === UNUSED_IMPORT_SLOT || entries[slot].source === importId)
        return;
      const d = await act("assign", "", importId, slot);
      if (d) msg(`'${item.title}' 업무를 ${slot}의 대표로 바꿨습니다.`);
      return;
    }
    const occupantTitles =
      slot === UNUSED_IMPORT_SLOT
        ? ""
        : importItems
            .filter((i) => i.slot === slot)
            .map((i) => i.title)
            .join("', '");
    const emptied = importItems.filter((i) => i.slot === item.slot).length < 2;
    // 같은 성과 슬롯 중복 경고: 서버는 기존 업무를 '사용 안 함'으로 밀어냅니다.
    if (
      occupantTitles &&
      !confirm(
        `${slot}에는 이미 '${occupantTitles}' 업무가 배정돼 있습니다. 성과 슬롯은 최대 2개라 계속하면 '${occupantTitles}' 업무는 '사용 안 함'으로 바뀝니다. 계속할까요?`,
      )
    )
      return;
    const d = await act("assign", "", importId, slot);
    if (!d) return;
    msg(
      [
        slot === UNUSED_IMPORT_SLOT
          ? `'${item.title}' 업무를 사용 안 함으로 바꿨습니다.`
          : `'${item.title}' 업무를 ${slot}에 배정하고 이 업무만 다시 정리했습니다.`,
        occupantTitles && `'${occupantTitles}' 업무는 사용 안 함으로 옮겼습니다.`,
        item.slot !== UNUSED_IMPORT_SLOT &&
          emptied &&
          `${item.slot} 슬롯은 비었습니다.`,
      ]
        .filter(Boolean)
        .join(" "),
    );
    await analyzeChanged(d, importId);
  }
  async function groupImport(importId: string, slot: ImportSlot) {
    const item = importItems.find((i) => i.id === importId);
    if (!item) return;
    const emptied =
      item.slot !== UNUSED_IMPORT_SLOT &&
      importItems.filter((i) => i.slot === item.slot).length < 2;
    const left = emptied ? entries[item.slot] : undefined;
    if (
      left &&
      (left.edited || left.grade || left.status !== "EDITING") &&
      !confirm(
        `'${item.title}' 업무를 옮기면 ${item.slot}의 문안과 등급이 지워집니다. 계속할까요?`,
      )
    )
      return;
    const d = await act("group", "", importId, slot);
    if (!d) return;
    msg(
      `'${item.title}' 업무를 ${slot}에 함께 묶었습니다.` +
        (emptied ? ` ${item.slot} 슬롯은 비었습니다.` : ""),
    );
    await analyzeChanged(d, importId);
  }
  async function mergeImports(keepId: string, absorbId: string) {
    const keep = importItems.find((i) => i.id === keepId);
    const absorb = importItems.find((i) => i.id === absorbId);
    if (!keep || !absorb || keepId === absorbId) return;
    if (
      !confirm(
        `'${absorb.title}' 업무를 '${keep.title}' 업무에 합칠까요? 합친 뒤에는 되돌릴 수 없고 '${absorb.title}' 카드는 목록에서 빠집니다.`,
      )
    )
      return;
    const d = await act("merge", absorbId, keepId, "성과 1");
    if (!d) return;
    msg(
      `'${keep.title}' 업무에 '${absorb.title}' 내용을 합치고 합친 업무만 다시 정리했습니다.`,
    );
    await analyzeChanged(d, keepId);
  }
  async function importMemo() {
    if (busy || submittingRef.current || writingPaused) return;
    if (!pasteText.trim() || pasteText.length > PASTE_MAX_LENGTH) return;
    submittingRef.current = true;
    lock(true);
    msg("");
    let unanalyzed: string[] = [];
    let imported: Data | null = null;
    try {
      const d = await request("POST", {
        key: "성과 1",
        op: "import",
        text: pasteText,
        source: "",
      });
      set(d);
      finish(false);
      // 수행 업무가 없는 메모는 서버가 imports를 바꾸지 않고 ASK 턴만 남깁니다.
      if (d.imports.some((item) => !knownImportIds.has(item.id))) {
        choose("성과 1");
        write(d.review.entries["성과 1"].body);
        modeTo("classify");
        msg(joinNotice(d.notice));
        unanalyzed = d.pending_analysis ?? [];
        imported = d;
      } else {
        const reply = d.review.entries["성과 1"].turns.at(-1)?.reply;
        msg(
          joinNotice(
            d.notice,
            reply ||
              (downward
                ? "메모에서 피평가자가 직접 수행한 업무를 찾지 못했습니다. 내용을 보완해 다시 시도해 주세요."
                : "메모에서 직접 수행한 업무를 찾지 못했습니다. 내용을 보완해 다시 시도해 주세요."),
          ),
        );
      }
    } catch (err) {
      if (err instanceof SessionExpired) setExpired(true);
      msg((err as Error).message);
    } finally {
      submittingRef.current = false;
      lock(false);
    }
    await analyzeTasks(unanalyzed, imported, imported?.notice);
  }
  async function act(
    op: string,
    text = "",
    source = "",
    k = key,
  ): Promise<Data | undefined> {
    if (busy || submittingRef.current) return;
    lock(true);
    msg("");
    try {
      const d = await request(op === "reset" ? "DELETE" : "POST", {
        op,
        text,
        source,
        key: k,
      });
      set(d);
      finish(false);
      if (op === "role" || op === "stage" || op === "reference") return d;
      if (op === "chat") type("");
      if (op === "reset") {
        setExpired(false);
        setPasteText("");
        setStartMethod(null);
        go("성과 1", "home");
        toggle(window.innerWidth < 900);
      } else if (op === "apply" || op === "edit") go(k);
      else if (op === "confirm" || op === "accept") {
        const after = d.review.entries;
        const order = Object.keys(after);
        const at = order.indexOf(k);
        const following = [...order.slice(at + 1), ...order.slice(0, at)].find(
          (n) => after[n].status !== "CONFIRMED" || after[n].proposal,
        );
        // 성과를 모두 확정했고 추천 연결이 남았으면 역량 연결 화면으로 이동합니다(#50).
        const nextPlan = d.competency_recommendations ?? null;
        if (
          performances.includes(k) &&
          nextPlan !== null &&
          openRecommendations(nextPlan, after).length > 0
        )
          openMatch();
        else if (following) go(following);
        else go(k, "final");
        msg(k + " 확정을 완료했습니다.");
      } else if (home || (op === "link" && k !== key)) go(k);
      if (d.notice) msg(d.notice);
      return d;
    } catch (err) {
      if (err instanceof SessionExpired) setExpired(true);
      if (op === "chat") {
        // 기다리는 동안 다른 항목으로 옮겼어도 보낸 항목에서 다시 보낼 수 있게 합니다.
        // 예시 버튼은 입력창을 거치지 않으므로 보낸 글이 아니라 쓰던 글을 되돌립니다.
        go(k);
        type(input);
      }
      msg((err as Error).message);
    } finally {
      lock(false);
    }
  }
  async function linkAll(competencies: string[]) {
    const d = await act("link_all", competencies.join("\n"), "", ALL_COMPETENCIES);
    if (!d) return false;
    const asks = competencies.filter(
      (k) => d.review.entries[k].turns.at(-1)?.action === "ASK",
    );
    msg(
      `역량 ${competencies.length}개를 추천 경험과 연결했습니다.` +
        (asks.length
          ? ` 질문이 남은 역량: ${asks.join(", ")}. '질문 답하기'를 눌러 답하세요.`
          : ""),
    );
    return true;
  }
  async function startNewExperience(k: string) {
    const d = await act("new", "", "", k);
    if (d) go(k);
  }
  async function submitReference(text: string) {
    const d = await act("reference", text);
    if (d)
      msg(
        joinNotice(
          d.notice,
          text ? "1차 의견을 참고 자료로 넣었습니다." : "1차 의견을 지웠습니다.",
        ),
      );
    return d;
  }
  async function copy(t: string) {
    try {
      await navigator.clipboard.writeText(t);
      msg("복사했습니다.");
    } catch {
      msg("본문을 직접 선택해 복사하세요.");
    }
  }
  const hasReview = hasWork(data);
  const historyStatus = (option: EvaluationStage) =>
    option === evaluationStage
      ? hasReview
        ? `현재 세션에서 작성 중 · ${progressLabel(progress)}`
        : "선택한 단계 · 아직 작성 이력이 없습니다."
      : option !== SELF_STAGE && !lead
        ? "직책자 역할에서 고를 수 있습니다."
        : "현재 세션에 작성 이력이 없습니다.";
  // 초안이 생기면 3단(draft) 레이아웃으로 바꾸고 초안을 우측 패널에 둡니다.
  const drafting = mode === "chat" && Boolean(e.body);
  const segments = data.draft_segments?.[key] ?? null;
  const layout = home
    ? "home"
    : pasting
      ? "paste"
      : classifying
        ? "classify"
        : editing
        ? "edit"
        : matching
        ? "match"
        : final
          ? "final"
          : drafting
            ? "chat draft"
            : "chat";
  const mockBadgeLabel =
    data.provider === "mock"
      ? preview
        ? "Mock · 화면 미리보기"
        : `${data.model} · 시연`
      : `${data.model}${data.level ? ` ${data.level}` : ""}`;
  const index = keys.indexOf(key);
  const next = [...keys.slice(index + 1), ...keys.slice(0, index)].find(
    (k) => entries[k].status !== "CONFIRMED" || entries[k].proposal,
  );
  const ready = e.status === "CONFIRMED" && !e.proposal;
  const draftHeading = ready
    ? "확정 문안"
    : e.status === "NEEDS_REVIEW"
      ? "재검토 문안"
      : "초안";
  const asking = e.turns[e.turns.length - 1]?.action === "ASK";
  const remaining = data.remaining_questions?.[key] ?? 0;
  const entrySources: Record<string, EvidenceSource> =
    data.evidence_sources?.[key] ?? x?.evidence_sources ?? {};
  // 달성률은 서버가 계산한 값만 씁니다. 화면에서 다시 계산하지 않습니다.
  const rateInfo =
    key !== overall ? (data.achievement_rates?.[key] ?? null) : null;
  const isShortfall = Boolean(rateInfo?.shortfall);
  // 코멘트 개선 화면(#295). 함께 묶은 업무까지 보고 '결과를 앞에'를 보일지 정합니다.
  const workIds = [e.source, ...(e.extras ?? [])];
  const workItems = importItems.filter((item) => workIds.includes(item.id));
  const leadsWithResult = resultCanLead(
    workIds.flatMap((id) => experiences[id] ?? []),
    isShortfall || workItems.some((item) => item.is_shortfall),
    workItems.find((item) => item.id === e.source)?.items,
  );
  const unsaved = edit !== e.body;
  const pendingShortfallGap = isShortfall ? nextShortfallGap(x) : "";
  const latestAsked = x?.asked[x.asked.length - 1] ?? "";
  const activeShortfallGap: ShortfallGap | "" =
    isShortfall && !ready
      ? asking && isShortfallGap(latestAsked)
        ? latestAsked
        : !e.body
          ? pendingShortfallGap
          : ""
      : "";
  const confirmedEvidence: ConfirmedEvidenceItem[] = x
    ? evidenceFields
        .filter(({ field }) => Boolean(x[field]))
        .map(({ field, label }) => ({
          field,
          label: actor(label),
          value: x[field] ?? "",
          source: entrySources[field],
        }))
    : [];
  if (isShortfall && x) {
    if (x.cause)
      confirmedEvidence.push({
        field: "cause",
        label: "미달 원인",
        value: x.cause,
        source: entrySources.cause,
      });
    if (x.response)
      confirmedEvidence.push({
        field: "response",
        label: "대응 노력",
        value: x.response,
        source: entrySources.response,
      });
    else if (x.empty_response)
      confirmedEvidence.push({
        field: "response",
        label: "대응 노력",
        value: emptyResponseNote,
        source: "answer",
      });
    if (x.plan)
      confirmedEvidence.push({
        field: "plan",
        label: "개선 계획",
        value: x.plan,
        source: entrySources.plan,
      });
  }
  // 메모 일괄 입력 직후처럼 대화 턴이 없어도 미달 단계 질문과 칩을 바로 보여 줍니다.
  const startShortfallStep =
    isShortfall && e.turns.length === 0 && remaining > 0 && pendingShortfallGap
      ? shortfallSteps.find((s) => s.gap === pendingShortfallGap)
      : undefined;
  // 메모에 결과만 없던 업무는 서버와 같은 결과 질문으로 시작합니다(#262). 답한 뒤에도 물은 질문을 그대로 둡니다.
  const resultFirst =
    performances.includes(key) &&
    !isShortfall &&
    entrySources.action === "memo" &&
    entrySources.result !== "memo";
  const startResultStep = resultFirst && e.turns.length === 0 && remaining > 0;
  const resultQuestions = {
    member: "그 뒤 어떤 변화가 있었나요?",
    lead: "본인의 조치 뒤 팀 업무에서 실제로 확인한 변화는 무엇인가요?",
    downward:
      "그 결과를 어떻게 확인하셨나요? 확인한 변화나 산출물을 적어 주세요.",
  };
  const currentGap = startResultStep
    ? "결과"
    : latestAsked || pendingShortfallGap;
  // 하향 단계는 피평가자 관찰 문체 칩을 씁니다(#114). 셀프 칩은 그대로입니다.
  const chipSet = downward ? downwardAnswerChips : answerChips;
  const chips = chipSet[currentGap] ?? chipSet.default;
  function pickChip(text: string) {
    type(text);
    composer.current?.focus();
  }
  const hint = final
    ? complete
      ? "모든 항목을 확정했습니다. 문안을 복사해 사용하세요."
      : "확정하지 않은 항목이 있습니다. 맨 위 남은 항목의 '마무리하기'를 눌러 작성 화면으로 이동하세요."
    : editing
      ? e.proposal
        ? "AI 제안을 적용하거나 문안을 직접 고친 뒤 '편집 적용'을 누르세요."
        : "고칠 방향을 골라 AI 제안을 받거나, 문안을 직접 고친 뒤 '편집 적용'을 누르세요."
      : matching
        ? "추천대로 연결하거나 역량별로 직접 고르세요. 근거 없음 역량은 새 경험을 입력합니다."
      : x?.conflict
        ? "수치가 서로 맞지 않습니다. 아래 입력창에 맞는 값을 적어 먼저 정정하세요."
      : e.extras?.some((id) => experiences[id]?.conflict)
        ? "함께 묶은 업무에 서로 맞지 않는 수치가 있습니다. 그 업무를 대표로 바꿔 먼저 정정하세요."
      : ready
        ? matchPending
          ? "성과를 모두 확정했습니다. '역량 연결 추천 보기'에서 역량별 경험을 연결하세요."
          : next
            ? `확정한 문안입니다. 다음은 ${next} 차례입니다.`
            : "모든 항목을 확정했습니다. 최종 검토로 이동하세요."
        : e.proposal
          ? "AI 수정 제안이 있습니다. 초안 패널의 '수정 제안 검토'에서 적용 여부를 정하세요."
          : asking
            ? isShortfall && isShortfallGap(latestAsked)
              ? shortfallHints[latestAsked]
              : "AI 질문에 답해 주세요. 답하기 어려우면 '이 질문 건너뛰기'를 누르세요."
            : e.status === "NEEDS_REVIEW" && e.body
              ? key === overall
                ? finishTarget
                  ? "근거가 바뀌었습니다. 확정하지 않은 항목을 마무리한 뒤 '종합 다시 만들기'를 눌러 주세요."
                  : "근거가 바뀌었습니다. '종합 다시 만들기'를 눌러 주세요."
                : "근거가 바뀌었습니다. 문안을 다시 확인하고 확정하세요."
              : e.body
                ? key === overall
                  ? e.quality === "PARTIAL"
                    ? "확정한 항목 범위로 만든 임시 요약입니다. 남은 항목을 마무리한 뒤 종합을 다시 만들거나 '현재 내용으로 완료'를 누르세요."
                    : "초안 패널의 종합 코멘트를 확인하고 '확정하고 다음으로'를 누르세요. 고칠 점은 '직접 수정'을 쓰세요."
                  : e.quality === "PARTIAL"
                    ? "일부 근거로 만든 초안입니다. 아래 입력창에 내용을 보완하거나 '현재 내용으로 완료'를 누르세요."
                    : "초안 패널의 문안을 확인하고 '확정하고 다음으로'를 누르세요. 고칠 점은 아래 입력창에 적어도 됩니다."
                : key === overall
                  ? canSummarize
                    ? "'종합 생성'을 누르면 확정한 성과와 역량으로 종합 코멘트를 만듭니다."
                    : "종합평가는 성과와 역량을 하나 이상씩 확정한 뒤 만들 수 있습니다."
                  : skill && !e.source
                    ? "확정한 성과 경험을 골라 이 역량의 근거로 쓰거나, 새 사례를 입력하세요."
                    : downward
                      ? "관찰한 피평가자의 업무 사례를 입력하세요. 부족한 내용은 AI가 질문합니다."
                      : "업무 경험을 자유롭게 입력하세요. 부족한 내용은 AI가 질문합니다.";
  // 최종 검토(#52). 미완료는 진행 링 M을 세는 기준(isSettled)을 넘지 못한 항목이고, 리뷰 항목 키 순서
  // (성과 → 역량 → 종합평가)로 늘어놓아 첫 항목이 #51 종합평가의 finishTarget과 같은 항목을 먼저 가리킵니다.
  const pending = keys.filter((k) => !settled(k));
  const finalTarget = pending[0];
  const finalGroups = [
    { label: "성과 정리", list: performances },
    { label: "역량 정리", list: active },
    { label: overall, list: [overall] },
  ];
  // 체크리스트 3개(#52). 서버는 근거 대조(safety.validate)를 통과해야 확정하므로, 작성했지만
  // 확정하지 않았거나 수정 제안이 남은 문안만 근거 확인이 필요합니다. 등급은 개수만 세고 판단하지 않습니다.
  const written = keys.filter((k) => entries[k].body);
  const unchecked = written.filter((k) => !settled(k));
  const graded = keys.filter((k) => entries[k].grade).length;
  const checklist = [
    {
      label: "모든 항목 확정",
      value: complete
        ? "확인됨"
        : `${progress.total - progress.done}개 남음`,
    },
    {
      label: "근거 없는 내용 없음",
      value: !written.length
        ? "작성 전"
        : unchecked.length
          ? `${unchecked.length}개 확인 필요`
          : "확인됨",
    },
    {
      label: "등급 직접 선택",
      value: `${downward ? "평가자" : "본인"} 선택 ${graded}/${progress.total}`,
    },
  ];
  const reviewCard = (k: string, left: boolean) => {
    const item = entries[k];
    return (
      <article key={k} className={left ? "pendingCard" : undefined}>
        <b>
          {keys.indexOf(k) + 1}. {k}
        </b>
        　<em>{item.proposal ? "수정 제안 검토 전" : status(item)}</em>
        <small className="right">등급 · {gradeLabel(k, item.grade)}</small>
        <hr />
        <ReviewText item={item} label={commentLabel} />
        <div className="actions">
          {left && (
            <button className="primary" onClick={() => go(k)}>
              마무리하기 <ArrowRight />
            </button>
          )}
          {item.body && (
            <>
              {item.achievement && (
                <button onClick={() => copy(formatted(item, commentLabel))}>
                  성과 전체 복사
                </button>
              )}
              <button onClick={() => copy(item.body)}>코멘트 복사</button>
              <button onClick={() => go(k, "edit")}>직접 수정</button>
              <button onClick={() => go(k, "edit")}>AI 개선 요청</button>
            </>
          )}
          {!left && <button onClick={() => go(k)}>대화로 돌아가기</button>}
        </div>
      </article>
    );
  };
  const gradePicker = (
    <article className="gradePicker">
      <h5>작성자 선택 등급</h5>
      <div className="gradeRow">
        <select
          value={e.grade || ""}
          aria-label="등급"
          aria-describedby="grade-note"
          onChange={(ev) => act("grade", ev.target.value)}
        >
          <option value="">미선택</option>
          {Object.keys(grades).map((code) => (
            <option key={code} value={code}>
              {gradeLabel(key, code)}
            </option>
          ))}
        </select>
        {downward ? (
          <small id="grade-note" className="gradeNote">
            {DOWNWARD_GRADE_NOTE}
          </small>
        ) : (
          <small id="grade-note" className="gradeNote">
            {GRADE_NOTE}
          </small>
        )}
      </div>
    </article>
  );
  return (
    <div
      className={layout + (closed ? " closed" : "")}
      id="layout"
      aria-busy={busy}
    >
      <nav>
        <div className="brand">
          <i>
            <Sparkles />
          </i>
          <b>
            Review<small>역량리뷰 AI</small>
          </b>
          <button
            className="icon"
            aria-label="메뉴 접기"
            onClick={() => toggle(true)}
          >
            <PanelLeft />
          </button>
        </div>
        <button
          className="primary wide"
          disabled={busy}
          onClick={() =>
            hasReview || expired
              ? confirm(
                  "현재 세션의 작성 내용을 모두 지우고 새로 시작할까요?",
                ) && act("reset")
              : backToStartMethod()
          }
        >
          ＋ 새 리뷰 작성
        </button>
        {startScreen ? (
          <>
            {evaluationStages.map((option) => (
              <Fragment key={option}>
                <h5>{stageTitle(option)} 작성 이력</h5>
                <div
                  className="blank"
                  data-current={option === evaluationStage ? "true" : "false"}
                >
                  {historyStatus(option)}
                </div>
              </Fragment>
            ))}
          </>
        ) : (
          <>
            <div className="tracker" aria-live="polite">
              <b>{progressLabel(progress)}</b>
              <progress
                max={progress.total}
                value={progress.done}
                aria-label={progressLabel(progress)}
              />
              <small>
                {done ? "검토 완료" : "문안을 확정하면 완료로 바뀝니다."}
              </small>
            </div>
            {[
              { label: "성과 정리", list: performances },
              { label: "역량 정리", list: active },
              { label: "종합평가", list: [overall] },
            ].map(({ label, list }) => {
              const skills = list === active;
              const heading = (
                <h5>
                  {skills && <ChevronDown className="groupToggle" />}
                  {label}
                  <span className="right">
                    {list.filter(settled).length}/{list.length}
                  </span>
                </h5>
              );
              const rows = list.map((k) => {
                  const item = entries[k],
                    source = sourceOf(k);
                  const note = performances.includes(k)
                    ? item.title
                    : source
                      ? source + " 연결"
                      : performances
                          .filter((p) => recommendations[p]?.includes(k))
                          .map((p) => p + " 추천")
                          .join(" · ");
                  return (
                    <button
                      className={
                        "row entry " +
                        (k === key && !final && !matching ? "active" : "")
                      }
                      key={k}
                      onClick={() => go(k)}
                    >
                      <span>{k}</span>
                      <small data-state={item.status}>{status(item)}</small>
                      {note && (
                        <small
                          className={
                            "itemNote" +
                            (performances.includes(k) ? " workTitle" : "")
                          }
                          title={note}
                        >
                          {note}
                        </small>
                      )}
                    </button>
                  );
                });
              // 역량 정리는 역량 수가 늘어도 메뉴가 길어지지 않게 접을 수 있습니다(#43).
              return skills ? (
                <details key={label} className="group skillGroup" open>
                  <summary>{heading}</summary>
                  {rows}
                </details>
              ) : (
                <div key={label} className="group">
                  {heading}
                  {rows}
                </div>
              );
            })}
            <button
              className={"row " + (final ? "active" : "")}
              onClick={() => go(key, "final")}
            >
              최종 검토 <ArrowRight />
            </button>
          </>
        )}
        <footer>
          <span className="modeBadge" data-provider={data.provider}>
            <span className="dot" aria-hidden="true" />
            {mockBadgeLabel}
          </span>
          <small className="footerMeta">{questionStage} · 작성 역할 {role}</small>
          {data.provider !== "mock" && (
            <details>
              <summary>세션 API 사용량</summary>시도 {data.usage.attempts}회 ·
              누적 {data.usage.elapsed_ms}ms
              <br />
              입력 {data.usage.input_tokens} · 출력 {data.usage.output_tokens} ·
              추론 {data.usage.thinking_tokens} 토큰
            </details>
          )}
        </footer>
      </nav>
      <main>
        <header>
          <button
            className="icon menu"
            aria-label="메뉴 열기"
            onClick={() => toggle(!closed)}
          >
            <Menu />
          </button>
          <strong>
            {home
              ? "역량리뷰 작성 시작"
              : pasting
                ? "기존 실적 붙여넣기"
                : classifying
                  ? "업무별 분류 결과 확인"
                  : editing
                  ? key + " 코멘트 개선"
                  : matching
                  ? "역량별 경험 연결"
                  : final
                    ? "전체 코멘트 검토"
                    : key + (ready ? " · 완료" : " 작성")}
          </strong>
          {final ? (
            <button disabled={!complete} onClick={() => finish(true)}>
              {done ? "검토 완료" : "리뷰 작성 완료"}
            </button>
          ) : (
            <small className="pill" data-stage={evaluationStage}>
              {editing
                ? "등급 미변경"
                : downward
                  ? `${stageTitle(evaluationStage)} · 피평가자`
                  : "작성 역할 · " + role}
            </small>
          )}
        </header>
        {!home && (
          <div className="guide">
            <ol className="steps" aria-label="작성 단계">
              {stages.map(({ label, list, isDone }, i) => {
                const finished =
                  i === reviewStage ? done : list.every((k) => isDone(k));
                // 단계의 첫 미완료 항목. 모두 끝났으면 첫 항목으로 이동합니다.
                const target = list.find((k) => !isDone(k)) ?? list[0];
                return (
                  <li
                    key={label}
                    className={
                      (i === stage ? "current " : "") +
                      (finished ? "finished" : "")
                    }
                    aria-current={i === stage ? "step" : undefined}
                  >
                    <button
                      disabled={busy}
                      onClick={() =>
                        i === reviewStage
                          ? go(key, "final")
                          : i === 0 && (pasting || classifying)
                            ? undefined
                            : go(target)
                      }
                    >
                      <b>{finished ? <Check /> : i + 1}</b>
                      <span className="stepLabel">{label}</span>
                    </button>
                  </li>
                );
              })}
            </ol>
            {!pasting && !classifying && (
              <p className="hint" aria-live="polite">
                <Info /> {hint}
              </p>
            )}
          </div>
        )}
        {import.meta.env.MODE === "preview" && (
          <div className="provider">
            화면 미리보기 · 가상 데이터만 사용하세요. AI 대화와 저장은 지원하지
            않습니다.
          </div>
        )}
        {data.provider !== "mock" && (
          <div className="provider">
            {data.model} · {data.level} · {data.provider_name || data.provider}에
            전송됩니다. 가상 사례만 입력하세요.
          </div>
        )}
        {busy && (
          <div role="status" className="provider">
            요청을 처리하고 있습니다…
          </div>
        )}
        {notice && (
          <button role="alert" className="alert" onClick={() => msg("")}>
            {notice}　×
          </button>
        )}
        {expired && (
          <div className="actions">
            <button
              onClick={() =>
                copy(
                  [
                    ...keys.map((k) => {
                      const item = entries[k];
                      return [
                        k,
                        ...item.turns.map((t) => t.message),
                        formatted(item, commentLabel),
                        item.proposal,
                      ]
                        .filter(Boolean)
                        .join("\n");
                    }),
                    input,
                    pasteText,
                    editing && edit,
                  ]
                    .filter(Boolean)
                    .join("\n\n"),
                )
              }
            >
              작성 내용 복사
            </button>
            <button
              onClick={() =>
                confirm(
                  "작성 내용을 복사했나요? 새로 시작하면 이전 내용은 사라집니다.",
                ) && act("reset")
              }
            >
              새 리뷰 시작
            </button>
          </div>
        )}
        {home ? (
          <StartScreen
            role={role}
            roleChangeAllowed={data.role_change_allowed}
            disabled={busy || expired}
            roleDisabled={writingPaused || !data.role_change_allowed}
            stage={evaluationStage}
            stageDisabled={writingPaused || !data.role_change_allowed}
            onStageChange={(nextStage) => void act("stage", nextStage)}
            onRoleChange={(nextRole) => void act("role", nextRole)}
            onSelectStartMethod={selectStartMethod}
          />
        ) : pasting ? (
          <PasteScreen
            startMethod={startMethod}
            role={role}
            downward={downward}
            sentTo={
              data.provider === "mock"
                ? ""
                : data.provider_name || data.provider
            }
            text={pasteText}
            maxLength={PASTE_MAX_LENGTH}
            busy={busy}
            disabled={expired || preview}
            onChangeText={setPasteText}
            onLoadExample={loadPasteExample}
            onClear={clearPasteText}
            onSubmitImport={() => void importMemo()}
            onBackToHome={backToStartMethod}
            onSwitchToChat={() => selectStartMethod("chat")}
          />
        ) : classifying ? (
          <ClassifyHandoff
            imports={importItems}
            role={role}
            downward={downward}
            busy={busy}
            disabled={writingPaused}
            achievementRates={data.achievement_rates}
            pendingAnalysis={pendingAnalysis}
            pendingWorks={data.pending_works}
            conflictIds={importItems
              .filter((item) => experiences[item.id]?.conflict)
              .map((item) => item.id)}
            analyzing={analyzing}
            onAnalyze={retryAnalysis}
            leadIds={performances.map((k) => entries[k].source)}
            canGroup={performances.every((k) => entries[k].extras !== undefined)}
            onAssignImport={assignImport}
            onGroupImport={groupImport}
            onMergeImports={mergeImports}
            onProceedToChat={proceedToChat}
            onBackToPaste={backToPaste}
          />
        ) : matching && plan ? (
          <CompetencyMatch
            plan={plan}
            entries={entries}
            downward={downward}
            busy={busy}
            disabled={writingPaused}
            linkedFrom={sourceOf}
            onLinkAll={linkAll}
            onNewExperience={(k) => void startNewExperience(k)}
            onOpen={(k) => go(k)}
          />
        ) : final ? (
          <section className="finalReview">
            <div className="finalTop">
              <div
                className="ring"
                role="img"
                aria-label={progressLabel(progress)}
              >
                <svg viewBox="0 0 36 36" aria-hidden="true">
                  <circle className="ringTrack" cx="18" cy="18" r="16" />
                  <circle
                    className="ringValue"
                    cx="18"
                    cy="18"
                    r="16"
                    pathLength={progress.total}
                    strokeDasharray={`${progress.done} ${progress.total}`}
                  />
                </svg>
                <b>
                  {progress.done}/{progress.total}
                </b>
              </div>
              <div className="finalSummary">
                <b>{progressLabel(progress)}</b>
                <small>
                  {pending.length
                    ? `남은 항목 ${pending.length}개`
                    : "남은 항목이 없습니다."}
                </small>
              </div>
              {finalTarget && (
                <button className="primary" onClick={() => go(finalTarget)}>
                  {finalTarget} 바로 마무리하기 <ArrowRight />
                </button>
              )}
            </div>
            <button
              disabled={!complete}
              onClick={() =>
                copy(keys.map((k) => k + "\n" + entries[k].body).join("\n\n"))
              }
            >
              전체 코멘트 복사
            </button>
            {pending.length > 0 && (
              <div className="group pendingGroup">
                <h5>마무리할 항목</h5>
                {pending.map((k) => reviewCard(k, true))}
              </div>
            )}
            {finalGroups.map(({ label, list }) => {
              const rows = list.filter(settled);
              if (!rows.length) return null;
              const skills = list === active;
              const heading = (
                <h5>
                  {skills && <ChevronDown className="groupToggle" />}
                  {label}
                  <span className="right">
                    {rows.length}/{list.length}
                  </span>
                </h5>
              );
              // 확정한 역량은 7개까지 늘어나므로 #43 메뉴와 같이 접을 수 있습니다.
              return skills ? (
                <details key={label} className="group skillGroup" open>
                  <summary>{heading}</summary>
                  {rows.map((k) => reviewCard(k, false))}
                </details>
              ) : (
                <div key={label} className="group">
                  {heading}
                  {rows.map((k) => reviewCard(k, false))}
                </div>
              );
            })}
          </section>
        ) : editing ? (
          <section>
            <ReviseRequest
              key={key}
              entry={e}
              options={reviseOptions.filter(
                (option) => !option.needsResult || leadsWithResult,
              )}
              missing={data.missing_items?.[key]}
              unsaved={unsaved}
              disabled={writingPaused}
              onRevise={async (text) =>
                (await act("revise", text))?.review.entries[key].proposal
              }
              onApply={() => {
                if (
                  !unsaved ||
                  confirm(
                    "적용하지 않은 편집은 사라집니다. 제안을 적용할까요?",
                  )
                )
                  act("apply");
              }}
              onKeep={() => act("keep")}
            />
            <article>
              최종 코멘트 편집
              <div className="actions">
                <button disabled={busy} onClick={() => write(e.body)}>
                  수정 실행 취소
                </button>
              </div>
              <textarea
                aria-label="최종 코멘트 편집"
                disabled={busy}
                value={edit}
                onChange={(ev) => write(ev.target.value)}
              />
              <button
                className="primary"
                disabled={busy || !edit.trim()}
                onClick={() => act("edit", edit)}
              >
                편집 적용
              </button>{" "}
              <button disabled={busy} onClick={() => go(key)}>
                대화로 돌아가기
              </button>
            </article>
          </section>
        ) : (
          <section className="history" key={key}>
            {evaluationStage === SECOND_STAGE && (
              <FirstOpinion
                key={reference}
                reference={reference}
                disabled={writingPaused}
                onSubmit={submitReference}
              />
            )}
            {Boolean(e.extras?.length) && (
              <p className="groupNote" role="note">
                이 성과에 업무 {(e.extras?.length ?? 0) + 1}건을 함께 묶었습니다.
                질문은 대표 업무에 대해서만 합니다. 연결 목표는 묶은 업무에 모두
                적용하고, 기여는 대표 업무에 덧붙입니다.{" "}
                <button
                  type="button"
                  disabled={writingPaused}
                  onClick={() => modeTo("classify")}
                >
                  묶은 업무 바꾸기
                </button>
              </p>
            )}
            {/* 운영 API가 아직 goal_name을 주지 않으면 보여 주지 않습니다. */}
            {performances.includes(key) && x?.goal_name !== undefined && (
              <GoalContribution
                experience={x}
                titled={importItems.some(
                  (item) => item.id === e.source && isGoalCard(item),
                )}
                disabled={writingPaused}
                onGoal={(name, offGoal) =>
                  act("goal", name, offGoal ? OFF_GOAL : "")
                }
                onContribution={(text) => act("contribution", text)}
              />
            )}
            {isShortfall && rateInfo && (
              <div className="shortfallGuidePanel">
                <AchievementCard rateInfo={rateInfo} />
                <ShortfallStepper experience={x} activeGap={activeShortfallGap} />
              </div>
            )}
            <div className="bot">
              <i>
                <Bot />
              </i>
              <div>
                <h5 className="botHead">
                  <span>역량리뷰 AI · {questionStage} 질문</span>
                  {e.turns.length === 0 &&
                    confirmedEvidence.length > 0 &&
                    remaining > 0 && (
                      <span className="questionBadge">
                        남은 질문 1/{remaining}
                      </span>
                    )}
                </h5>
                {e.turns.length === 0 && remaining > 0 && (
                  <ConfirmedEvidenceBox items={confirmedEvidence} />
                )}
                <p className="questionText">
                  {startShortfallStep
                    ? downward
                      ? startShortfallStep.downwardQuestion
                      : startShortfallStep.question
                    : resultFirst
                      ? resultQuestions[
                          downward ? "downward" : lead ? "lead" : "member"
                        ]
                      : key === overall
                        ? "확인한 성과와 역량을 업무별로 한 번씩 요약합니다."
                        : skill
                          ? (downward ? "피평가자가 " : "") +
                            key +
                            objectParticle(key) +
                            " 보여 준 사례를 선택하거나 직접 입력해 주세요."
                          : downward
                            ? "평가 기간에 관찰한 피평가자의 업무 사례를 들려주세요. 피평가자가 어떤 상황에서 무엇을 했나요?"
                            : lead
                              ? "팀 운영에서 직접 내린 판단이나 취한 조치는 무엇이었나요? 팀이 한 일과 나누어 적어 주세요."
                              : "직접 맡은 업무와 경험을 들려주세요. 어떤 상황에서 무엇을 하셨나요?"}
                </p>
                {(startShortfallStep || startResultStep) && (
                  <div
                    className="actions chipRow"
                    aria-label="답변 보기 및 건너뛰기"
                  >
                    {chips.map((chip) => (
                      <button
                        key={chip.label}
                        type="button"
                        className="chip"
                        disabled={writingPaused}
                        onClick={() => pickChip(chip.text)}
                      >
                        {chip.label}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
            {examples[key] && (
              <details>
                <summary>가상 예시 · 순서대로 클릭</summary>
                {examples[key].map((t) => (
                  <button
                    className="row"
                    key={t}
                    onClick={() => act("chat", t)}
                  >
                    {t}
                  </button>
                ))}
              </details>
            )}
            {skill && (
              <div className="actions">
                {Object.entries(recommendations).map(([p, list]) => (
                  <button key={p} onClick={() => act("link", "", p)}>
                    {p} 경험으로 작성 {list.includes(key) ? "· 추천" : ""}
                  </button>
                ))}
                <button
                  onClick={() => {
                    if (
                      !e.body ||
                      confirm("현재 역량 문안을 새 사례로 교체할까요?")
                    )
                      act("new");
                  }}
                >
                  새 사례 입력
                </button>
                {plan && (
                  <button onClick={openMatch}>
                    역량 연결 추천 보기
                  </button>
                )}
              </div>
            )}
            {key === overall && (
              <button
                className={e.body ? undefined : "primary"}
                disabled={!canSummarize}
                onClick={() => act("overall")}
              >
                {e.body ? "종합 다시 만들기" : "종합 생성"}
              </button>
            )}
            {e.turns.map((t, i) => {
              const isLatestAsk =
                asking && Boolean(x) && i === e.turns.length - 1;
              return (
                <Fragment key={i}>
                  <div className="bubble">{t.message}</div>
                  <div className="bot">
                    <i>
                      <Bot />
                    </i>
                    <div>
                      <h5 className="botHead">
                        <span>역량리뷰 AI · 작성 지원</span>
                        {isLatestAsk && remaining > 0 && (
                          <span className="questionBadge">
                            남은 질문 1/{remaining}
                          </span>
                        )}
                      </h5>
                      {isLatestAsk && (
                        <ConfirmedEvidenceBox items={confirmedEvidence} />
                      )}
                      <p className="questionText">{t.reply}</p>
                      {isLatestAsk && (
                        <div
                          className="actions chipRow"
                          aria-label="답변 보기 및 건너뛰기"
                        >
                          {chips.map((chip) => (
                            <button
                              key={chip.label}
                              type="button"
                              className="chip"
                              disabled={writingPaused}
                              onClick={() => pickChip(chip.text)}
                            >
                              {chip.label}
                            </button>
                          ))}
                          <button
                            type="button"
                            disabled={writingPaused}
                            onClick={() => act("skip")}
                          >
                            이 질문 건너뛰기
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                </Fragment>
              );
            })}
            {e.body && (
              <p className="draftPointer" role="note">
                <FilePenLine aria-hidden="true" /> {key} {draftHeading}은 초안
                패널에서 확인하세요.
              </p>
            )}
            <div ref={end} />
          </section>
        )}
        {mode === "chat" && key !== overall && (
          <div className="composer">
            <form
              onSubmit={(ev) => {
                ev.preventDefault();
                if (!writingPaused && input.trim()) act("chat", input);
              }}
            >
              <textarea
                ref={composer}
                disabled={writingPaused}
                maxLength={3000}
                rows={1}
                placeholder={
                  e.turns.length
                    ? "추가 행동 사례나 정정 내용을 입력해 주세요…"
                    : downward
                      ? "관찰한 피평가자의 업무 사례를 입력해 주세요."
                      : lead
                        ? "본인이 직접 내린 판단이나 취한 조치를 입력해 주세요."
                        : "수행한 업무 경험을 입력해 주세요."
                }
                value={input}
                onChange={(ev) => type(ev.target.value)}
                onKeyDown={(ev) => {
                  if (
                    ev.key === "Enter" &&
                    !ev.shiftKey &&
                    !ev.nativeEvent.isComposing
                  ) {
                    ev.preventDefault();
                    ev.currentTarget.form?.requestSubmit();
                  }
                }}
              />
              <button className="primary" disabled={writingPaused}>
                전송 <SendHorizontal />
              </button>
            </form>
            <small>
              Enter로 전송 · Shift + Enter로 줄바꿈　 AI는 평가 등급을 확정하지
              않습니다.
            </small>
          </div>
        )}
      </main>
      {!startScreen && (
        <aside ref={sidebar}>
          {final ? (
          <>
            <strong>완료 조건 체크리스트</strong>
            <small className="checkScope">
              {downward ? `피평가자 · ${questionStage}` : "본인 · 셀프 평가"}
            </small>
            {checklist.map(({ label, value }) => (
              <div key={label} className="row">
                {label}
                <small className="right">{value}</small>
              </div>
            ))}
            <article>
              총점 미산출 안내
              <p>시연에서는 최종 인사평가 점수를 계산하지 않습니다.</p>
            </article>
          </>
        ) : matching ? (
          <>
            <strong>역량 연결 안내</strong>
            <article className="matchGuide">
              <h5>상태 기준</h5>
              <ul>
                <li>
                  <b>{MATCH_STATUS_LABELS.ready}</b> 연결하면 질문 없이 초안을
                  만듭니다.
                </li>
                <li>
                  <b>{MATCH_STATUS_LABELS.ask}</b> 연결한 뒤 역량 화면에서 부족한
                  근거를 묻습니다.
                </li>
                <li>
                  <b>{MATCH_STATUS_LABELS.none}</b> 확정한 성과에서 근거를 찾지
                  못했습니다. 새 경험을 입력하세요.
                </li>
              </ul>
            </article>
            <article>
              AI가 지키는 원칙
              <p>
                확정한 경험에서 확인된 근거로만 역량을 추천하고, 연결은
                작성자가 고릅니다.
              </p>
            </article>
          </>
        ) : editing ? (
          <>
            <strong>작성 품질 검토</strong>
            {[
              downward ? "피평가자 역할 명확성" : "본인 역할 명확성",
              "실제 수행 행동 포함",
              "추상·과장 표현 배제",
              "행동 기준 관련성",
              "업무 결과·기여도 근거",
            ].map((t, i) => (
              <div key={t} className="row">
                {t}
                <small className="right">
                  {(i === 1 && x?.action) || (i === 4 && x?.result)
                    ? "근거 있음"
                    : "직접 확인"}
                </small>
              </div>
            ))}
            <article>
              공통 검토 원칙
              <p>
                근거 명확성, 표현 객관성, 미확인 내용 포함 여부를 점검합니다.
              </p>
            </article>
          </>
        ) : (
          <>
            <strong>
              {key} ·{" "}
              {drafting ? draftHeading : ready ? "확정 근거" : "수집 정보"}
              <em className="right">{drafting ? status(e) : questionStage}</em>
            </strong>
            {pendingAnalysis.includes(key) && (
              <AnalysisStatus
                conflict={Boolean(x?.conflict)}
                running={analyzing === key}
                disabled={writingPaused}
                onAnalyze={() => retryAnalysis(key)}
              />
            )}
            {drafting && key === overall && scope?.partial && (
              <p className="amber" role="status">
                임시 요약입니다. 미반영 항목을 확정한 뒤 종합을 다시 만들면 모든
                항목이 반영됩니다.
              </p>
            )}
            {drafting && (
              <article
                className={"draftPanel" + (ready ? " confirmedCard" : "")}
                aria-label={`${key} ${draftHeading}`}
              >
                <CommentLabelContext.Provider value={commentLabel}>
                  <DraftText item={e} segments={segments} />
                </CommentLabelContext.Provider>
                <MissingItems items={data.missing_items?.[key]} />
                <div className="cardActions draftActions">
                  {e.proposal ? (
                    <button
                      className="primary"
                      onClick={() => go(key, "edit")}
                    >
                      수정 제안 검토
                    </button>
                  ) : ready ? (
                    matchPending ? (
                      <button
                        className="primary"
                        onClick={openMatch}
                      >
                        역량 연결 추천 보기 <ArrowRight />
                      </button>
                    ) : (
                      <button
                        className="primary"
                        onClick={() => (next ? go(next) : go(key, "final"))}
                      >
                        {next ? next + " 작성하기" : "최종 검토로 이동"}{" "}
                        <ArrowRight />
                      </button>
                    )
                  ) : finishTarget ? (
                    <>
                      <button
                        className="primary"
                        onClick={() => go(finishTarget)}
                      >
                        {finishTarget} 마무리하기 <ArrowRight />
                      </button>
                      {e.status !== "NEEDS_REVIEW" && (
                        <button onClick={() => act("accept")}>
                          현재 내용으로 완료
                        </button>
                      )}
                    </>
                  ) : rebuild ? (
                    <button
                      className="primary"
                      disabled={!canSummarize}
                      onClick={() => act("overall")}
                    >
                      종합 다시 만들기 <ArrowRight />
                    </button>
                  ) : (
                    <button
                      disabled={
                        x?.conflict ||
                        (key === overall && e.status === "NEEDS_REVIEW")
                      }
                      className="primary"
                      onClick={() =>
                        act(e.quality === "PARTIAL" ? "accept" : "confirm")
                      }
                    >
                      {e.quality === "PARTIAL"
                        ? "현재 내용으로 완료"
                        : "확정하고 다음으로"}{" "}
                      <ArrowRight />
                    </button>
                  )}
                  <button onClick={() => go(key, "edit")}>
                    <FilePenLine /> 직접 수정
                  </button>
                  <button onClick={() => go(key, "edit")}>
                    <Sparkles /> AI에게 수정 요청
                  </button>
                  <details className="more">
                    <summary>더보기</summary>
                    <div className="actions">
                      <button onClick={() => copy(e.body)}>
                        <Copy /> 코멘트 복사
                      </button>
                      {e.achievement && (
                        <button onClick={() => copy(formatted(e, commentLabel))}>
                          성과 전체 복사
                        </button>
                      )}
                      {x && (
                        <button onClick={() => act("feedback")}>
                          AI 피드백 받기
                        </button>
                      )}
                    </div>
                  </details>
                </div>
              </article>
            )}
            {drafting && key === overall && scope && (
              <OverallScopeTable rows={scopeRows} />
            )}
            {drafting && gradePicker}
            {skill && (
              <article>
                <h5>행동평가기준 · 예시</h5>
                {criteria.active[key]}
              </article>
            )}
            {isShortfall && rateInfo && (
              <ShortfallAside
                rateInfo={rateInfo}
                experience={x}
                sources={entrySources}
              />
            )}
            {key !== overall && (
              <article className="evidenceChecklist">
                <h5 className="checklistHead">
                  <span className="blue">확인된 근거 체크리스트</span>
                  <span
                    className={
                      "remainingBadge" + (x && remaining === 0 ? " done" : "")
                    }
                  >
                    {x
                      ? remaining > 0
                        ? `남은 질문 ${remaining}개`
                        : "추가 질문 없음"
                      : "입력 대기"}
                  </span>
                </h5>
                <ul className="checkList">
                  {evidenceFields.map(({ field, label, optional }) => {
                    const value = x?.[field] ?? "";
                    const checked = Boolean(value);
                    const src = checked ? entrySources[field] : undefined;
                    return (
                      <li
                        key={field}
                        className={"checkItem" + (checked ? " checked" : "")}
                        data-checked={checked ? "true" : "false"}
                        data-source={src ?? ""}
                      >
                        <span className="checkIcon" aria-hidden="true">
                          {checked ? <Check /> : null}
                        </span>
                        <div className="checkBody">
                          <div className="checkTop">
                            <b>{actor(label)}</b>
                            {checked ? (
                              <span
                                className={
                                  "sourceBadge " +
                                  (src === "memo" ? "memo" : "answer")
                                }
                              >
                                {sourceLabel(src)}
                              </span>
                            ) : (
                              <small className="checkStatus">
                                {optional ||
                                (isShortfall &&
                                  !skill &&
                                  (field === "action" || field === "result"))
                                  ? "해당 시 입력"
                                  : x
                                    ? "추가 확인 필요"
                                    : "답변 대기 중"}
                              </small>
                            )}
                          </div>
                          {checked && <p className="checkValue">{value}</p>}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </article>
            )}
            {!drafting && gradePicker}
            {performances.includes(key) && linked(key).length > 0 && (
              <article>
                <h5>이 경험으로 작성한 역량</h5>
                {linked(key).map((s) => (
                  <button key={s} className="row" onClick={() => go(s)}>
                    {s}
                    <small className="right">{status(entries[s])}</small>
                  </button>
                ))}
              </article>
            )}
            {e.quality === "PARTIAL" && key !== overall && (
              <p className="amber">
                일부 근거로 만든 초안입니다. 확인되지 않은 내용은 넣지 않았습니다.
              </p>
            )}
            {e.feedback.suggestion && (
              <article>
                <h5>AI 의견</h5>
                {e.feedback.suggestion}
              </article>
            )}
          </>
        )}
          <article className="bottom">
            {editing
              ? "작성자 선택 등급 · " + gradeLabel(key, e.grade)
              : final
                ? "작성 완료는 이 화면의 검토 상태이며 실제 평가 제출이 아닙니다."
                : downward
                  ? "하향 평가에서는 평가자가 관찰한 피평가자의 행동과 기여도를 중심으로 정리합니다."
                  : "셀프 평가에서는 본인이 직접 수행한 행동과 기여도를 중심으로 정리합니다."}
          </article>
        </aside>
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
