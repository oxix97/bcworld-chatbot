// 성과, 역량, 종합이 함께 쓰는 질문과 초안입니다.
import { useState } from "react";
import grades from "../../../data/grades.json";
import { resultCanLead, type Data, type Goal } from "../api";
import {
  PasteField,
  type Body,
  type Drafts,
  type Refuse,
  type Send,
} from "./GoalsStep";
import { Live } from "./Live";
import {
  answered,
  askedTopic,
  competencies,
  hasBlank,
  isConflicted,
  isUnconfirmed,
  keptTurn,
  keyOfGoal,
  MAX_TEXT,
  sourceOf,
  type CardState,
} from "./model";
import { MissingItems, reviseOptions, ReviseRequest } from "./ReviseBox";

// 항목마다 아직 보내지 않은 글입니다. 없는 칸은 고치고 있지 않다는 뜻입니다.
export type EntryDraft = {
  answer?: string;
  // 답을 적기 시작한 질문입니다.
  asked?: string;
  work?: string;
  actual?: string;
  // 카드에서 고치던 목표입니다. 있으면 고치는 칸을 엽니다.
  goal?: Partial<Goal>;
  body?: string;
  // AI에게 고쳐 달라고 적던 말입니다.
  revise?: string;
  // 실적을 모른다고 했습니다.
  unknown?: boolean;
};
export type ChangeDraft = (change: (now: EntryDraft) => EntryDraft) => void;
type ChipSet = Record<string, readonly { label: string; text: string }[]>;
export type Chips = { self: ChipSet; downward: ChipSet };

export const MARKS: Record<CardState, { mark: string; label: string }> = {
  empty: { mark: "○", label: "아직 적지 않음" },
  analyzing: { mark: "…", label: "정리하는 중" },
  failed: { mark: "!", label: "정리하지 못함" },
  writing: { mark: "○", label: "쓰는 중" },
  recheck: { mark: "!", label: "다시 확인" },
  done: { mark: "●", label: "확정" },
  skipped: { mark: "–", label: "적지 않음" },
};
// 분석 실패를 따지지 않는 화면에서 cardState에 넘깁니다.
export const NOT_FAILED: ReadonlySet<string> = new Set();

export function StateBadge({ state }: { state: CardState }) {
  return (
    <small
      className={
        state === "recheck" ? "goal-state goal-warning" : "goal-state"
      }
    >
      <span aria-hidden="true">{MARKS[state].mark}</span> {MARKS[state].label}
    </small>
  );
}

export function Achievement({
  text,
  as: Heading = "h3",
}: {
  text?: string;
  as?: "h2" | "h3";
}) {
  if (!text) return null;
  return (
    <>
      <Heading className="goal-legend">주요 실적</Heading>
      <p className="goal-written">{text}</p>
    </>
  );
}

export function UnsentHint({ show }: { show: boolean }) {
  return (
    <Live className="goal-hint">{show && "적던 내용을 보내거나 지워 주세요."}</Live>
  );
}

export function ProposalHint({ show }: { show: boolean }) {
  if (!show) return null;
  return (
    <span className="goal-hint">
      제안을 적용하거나 거절하면 확정할 수 있습니다.
    </span>
  );
}

// 한 항목에 적고 보내지 않은 글입니다.
const entryTexts = ({ answer, work, goal, body, revise }: EntryDraft) =>
  [answer, work, goal?.name, body, revise].filter((text) => text?.trim());
// 다른 리뷰로 바뀌어 갈 곳이 없어진, 보내지 않은 글입니다. 정리하기 전의 글은 제 칸에 남습니다.
export const unsentTexts = (
  { reference, fix }: Drafts,
  writing: Record<string, EntryDraft>,
) =>
  [
    reference,
    fix?.text,
    fix?.goal?.name,
    ...Object.values(writing).flatMap(entryTexts),
  ]
    .filter((text) => text?.trim())
    .join("\n\n");

// 목표를 지우면 그 카드에 적던 글도 갈 곳이 없어집니다.
export const hasUnsent = (writing: Record<string, EntryDraft>, goalId: string) =>
  entryTexts(writing[goalId] ?? {}).length > 0;

// 새로고침하면 사라질 글이 있는지입니다. 고치는 칸을 열기만 했으면 없습니다.
export function losesText(
  data: Data,
  { goals, work, reference = "", fix }: Drafts,
  writing: Record<string, EntryDraft>,
): boolean {
  const { entries, reference: saved = "" } = data.review;
  const changed = (goal: object = {}) => Object.keys(goal).length > 0;
  return (
    [goals, work, fix?.text].some((text) => text?.trim()) ||
    changed(fix?.goal) ||
    (Boolean(reference.trim()) && reference.trim() !== saved.trim()) ||
    Object.entries(writing).some(([id, draft]) => {
      // 성과는 목표 id로 적어 둡니다. 지운 목표의 글은 지울 때 이미 물었습니다.
      const key = keyOfGoal(data, id) ?? id;
      if (!entries[key]) return false;
      const body = isUnsaved(data, key, draft) ? draft.body : "";
      return (
        entryTexts({ ...draft, goal: undefined, body }).length > 0 ||
        Boolean(draft.actual?.trim()) ||
        changed(draft.goal)
      );
    })
  );
}

// 서버가 거절하면 까닭은 화면 위에 두고, 바로 고치도록 지금 글로 고치는 칸을 엽니다.
export const fixOnRefusal =
  (body: string, onDraft: ChangeDraft): Refuse =>
  () => {
    onDraft((now) => ({ ...now, body: now.body ?? body }));
    return false;
  };

// 고치던 글이 지금 글과 다릅니다.
export const isUnsaved = (data: Data, key: string, draft: EntryDraft = {}) =>
  draft.body !== undefined && draft.body !== data.review.entries[key].body;

export function entryTools(
  key: string,
  draft: EntryDraft,
  onDraft: ChangeDraft,
  send: Send,
) {
  return {
    write: (changed: EntryDraft) => onDraft((now) => ({ ...now, ...changed })),
    command: (body: object, refuse?: Refuse) =>
      send([body], undefined, key, refuse),
    fixOnRefusal: (body: string) => fixOnRefusal(body, onDraft),
    // 보낸 글만 비웁니다. 기다리는 동안 더 적었거나 실패했으면 그대로 둡니다.
    async submit(
      field: "answer" | "work" | "actual" | "body",
      body: Body,
      to = key,
      refuse?: Refuse,
    ) {
      const sent = draft[field];
      if (!(await send([body], undefined, to, refuse))) return;
      onDraft((now) =>
        now[field] === sent ? { ...now, [field]: undefined } : now,
      );
    },
  };
}
export type EntryTools = ReturnType<typeof entryTools>;

export function QuestionBox({
  data,
  entryKey,
  label,
  hint,
  chips,
  draft,
  tools,
  paused,
  main = false,
  autoFocus,
  onSkip,
}: {
  data: Data;
  entryKey: string;
  label: string;
  hint?: string;
  // 이 화면에서 지금 할 일이 답하기 하나뿐이면 주 버튼으로 둡니다.
  main?: boolean;
  autoFocus?: boolean;
  chips: ChipSet;
  draft: EntryDraft;
  tools: EntryTools;
  paused: boolean;
  // 건너뛸 수 없는 물음이면 주지 않습니다.
  onSkip?: () => void;
}) {
  const item = data.review.entries[entryKey];
  const answers = answered(item);
  const kept = keptTurn(item);
  const examples = isConflicted(data, entryKey)
    ? []
    : (chips[askedTopic(data, entryKey)] ?? chips.default);
  const answer = draft.answer ?? "";
  const blank = hasBlank(answer);
  const write = (text: string) =>
    tools.write({ answer: text, asked: answer.trim() ? draft.asked : label });
  return (
    // 보내지 않은 한 일의 칸과 모양이 같아, 초점을 옮길 질문을 가리려고 표시를 둡니다(keepFocus.ts).
    <div
      className="goal-question"
      data-question=""
      role="group"
      aria-label={`${entryKey} 질문`}
    >
      {answers.length > 0 && (
        // 초안이 없으면 적은 글을 볼 곳이 여기뿐이라 펼쳐 둡니다.
        <details open={!item.body}>
          <summary className="goal-summary">
            지금까지의 답 {answers.length}개
          </summary>
          <dl className="goal-answers">
            {answers.map((pair, index) => (
              <div key={index}>
                <dt className="goal-hint">{pair.question}</dt>
                <dd className="goal-answer">{pair.answer}</dd>
              </div>
            ))}
          </dl>
        </details>
      )}
      {kept && (
        <div className="goal-alert">
          <p className="goal-text">{kept.reply}</p>
          <p className="goal-text goal-answer">보낸 답: {kept.message}</p>
        </div>
      )}
      <PasteField
        label={label}
        hint={hint}
        value={answer}
        rows={2}
        limit={MAX_TEXT}
        // 응답이 오면 칸이 사라질 수 있어 기다리는 동안에는 더 적지 못하게 합니다.
        busy={paused}
        autoFocus={autoFocus}
        onChange={write}
      />
      {answer.trim() && draft.asked && draft.asked !== label && (
        <p className="goal-warning goal-text">
          앞 질문에 적던 글입니다. 보내기 전에 고치거나 지워 주세요.
        </p>
      )}
      {examples.length > 0 && (
        <div className="goal-options" role="group" aria-label="답 예시">
          <small className="goal-hint">답 예시</small>
          {examples.map(({ label: name, text }) => (
            <button
              key={name}
              type="button"
              className="goal-option"
              disabled={paused}
              onClick={() =>
                write(answer.trim() ? `${answer}\n${text}` : text)
              }
            >
              {name}
            </button>
          ))}
        </div>
      )}
      <div className="goal-form-actions">
        <Live className="goal-hint">
          {blank && "'…'을 실제 내용으로 바꾸면 보낼 수 있습니다."}
        </Live>
        {onSkip && (
          <button
            className="goal-plain"
            disabled={paused || Boolean(answer.trim())}
            onClick={onSkip}
          >
            건너뛰기
          </button>
        )}
        <button
          className={main ? "goal-primary" : "goal-second"}
          disabled={
            paused || blank || !answer.trim() || answer.length > MAX_TEXT
          }
          onClick={() =>
            void tools.submit("answer", { op: "chat", text: answer.trim() })
          }
        >
          보내기
        </button>
      </div>
    </div>
  );
}

export function DraftText({
  data,
  entryKey,
  label,
  heading = true,
  as: Heading = "h3",
  draft,
  tools,
  paused,
  expired,
  locked = false,
  fixing,
}: {
  data: Data;
  entryKey: string;
  label: string;
  heading?: boolean;
  as?: "h2" | "h3";
  draft: EntryDraft;
  tools: EntryTools;
  paused: boolean;
  expired: boolean;
  // 분석 중이거나 다시 만들어야 해서 고칠 수 없습니다.
  locked?: boolean;
  fixing: Fixing;
}) {
  const { entries, experiences } = data.review;
  const item = entries[entryKey];
  const work = experiences[item.source];
  const card = data.cards?.[sourceOf(data, entryKey) ?? entryKey];
  const editing = draft.body !== undefined;
  const unsaved = isUnsaved(data, entryKey, draft);
  const body = draft.body ?? "";
  return (
    <>
      <Achievement text={item.achievement} as={Heading} />
      {editing ? (
        <div role="group" aria-label={`${entryKey} 직접 고치기`}>
          <PasteField
            label={label}
            value={body}
            rows={6}
            busy={expired}
            autoFocus
            onChange={(text) => tools.write({ body: text })}
          />
          <div className="goal-form-actions">
            <button
              className="goal-plain"
              onClick={() => tools.write({ body: undefined })}
            >
              취소
            </button>
            <button
              className="goal-second"
              disabled={
                paused ||
                locked ||
                !unsaved ||
                !body.trim() ||
                body.length > MAX_TEXT
              }
              onClick={() =>
                void tools.submit("body", { op: "edit", text: body.trim() })
              }
            >
              반영
            </button>
          </div>
        </div>
      ) : (
        <>
          {heading && <Heading className="goal-legend">{label}</Heading>}
          <p className="goal-written">{item.body}</p>
        </>
      )}
      <MissingItems items={data.missing_items?.[entryKey]} className="goal-alert" />
      {(fixing === "revise" || item.proposal) && (
        <div role="group" aria-label={`${entryKey} AI 수정`}>
          <ReviseRequest
            entry={item}
            options={reviseOptions.filter(
              ({ needsResult }) =>
                !needsResult ||
                (work &&
                  resultCanLead(
                    [work],
                    card?.outcome === "미달" || isUnconfirmed(data, entryKey),
                    card?.lines,
                  )),
            )}
            unsaved={unsaved}
            typed={draft.revise ?? ""}
            onType={(text) => tools.write({ revise: text })}
            disabled={paused || locked}
            onRevise={async (text) =>
              (await tools.command({ op: "revise", text }))?.review.entries[entryKey]
                .proposal
            }
            as={Heading}
            onApply={async () => {
              if (
                unsaved &&
                !confirm("적용하지 않은 편집은 사라집니다. 제안을 적용할까요?")
              )
                return;
              if (await tools.command({ op: "apply" }))
                tools.write({ body: undefined });
            }}
            onKeep={async () => {
              if (item.status !== "NEEDS_REVIEW") {
                await tools.command({ op: "keep" });
                return;
              }
              // 확정한 뒤 바뀐 글이면 서버가 keep을 받지 않습니다. 지금 글을 그대로 다시 씁니다.
              await tools.command(
                { op: "edit", text: item.body },
                tools.fixOnRefusal(item.body),
              );
            }}
          />
        </div>
      )}
      {item.proposal && item.edited && (
        <p className="goal-warning goal-text">
          적용하면 직접 고친 글이 이 글로 바뀝니다.
        </p>
      )}
    </>
  );
}

export type Fixing = "" | "menu" | "revise";
// 적던 AI 수정 요청이 있으면 다시 들어왔을 때 열어 둡니다.
export const useFixing = ({ revise }: EntryDraft) =>
  useState<Fixing>(revise ? "revise" : "");
export function FixButtons({
  name,
  item,
  draft,
  tools,
  paused,
  locked = false,
  fixing,
  onFix,
}: {
  name: string;
  item: { body: string };
  draft: EntryDraft;
  tools: EntryTools;
  paused: boolean;
  locked?: boolean;
  fixing: Fixing;
  onFix: (fixing: Fixing) => void;
}) {
  return (
    <>
      <button
        className="goal-plain"
        aria-label={`고치기: ${name}`}
        aria-expanded={Boolean(fixing)}
        disabled={locked}
        onClick={() => onFix(fixing ? "" : "menu")}
      >
        고치기
      </button>
      {fixing && (
        <>
          <button
            className="goal-option"
            aria-label={`직접 고치기: ${name}`}
            disabled={paused || locked || draft.body !== undefined}
            onClick={() => tools.write({ body: item.body })}
          >
            직접 고치기
          </button>
          <button
            className="goal-option"
            aria-label={`AI 수정: ${name}`}
            aria-pressed={fixing === "revise"}
            disabled={locked}
            onClick={() => onFix(fixing === "revise" ? "menu" : "revise")}
          >
            AI 수정
          </button>
        </>
      )}
    </>
  );
}

// 역량의 D는 지금 화면처럼 '개선필요'로 보여 줍니다.
const gradeName = (data: Data, key: string, code: string) =>
  code === "D" && competencies(data).includes(key)
    ? "개선필요"
    : grades[code as keyof typeof grades];
export function GradeText({ data, entryKey }: { data: Data; entryKey: string }) {
  const { grade } = data.review.entries[entryKey];
  return (
    <small className="goal-hint">
      {`등급 ${grade ? gradeName(data, entryKey, grade) : "미선택"}`}
    </small>
  );
}

export const GRADE_NOTE_ID = "goal-grade-note";
export function GradeSelect({
  data,
  entryKey,
  tools,
  paused,
}: {
  data: Data;
  entryKey: string;
  tools: EntryTools;
  paused: boolean;
}) {
  return (
    <label className="goal-grade">
      등급
      <select
        className="goal-input goal-move"
        aria-label={`${entryKey} 등급`}
        value={data.review.entries[entryKey].grade ?? ""}
        aria-describedby={GRADE_NOTE_ID}
        disabled={paused}
        onChange={(event) =>
          void tools.command({ op: "grade", text: event.target.value })
        }
      >
        <option value="">미선택</option>
        {Object.keys(grades).map((code) => (
          <option key={code} value={code}>
            {gradeName(data, entryKey, code)}
          </option>
        ))}
      </select>
    </label>
  );
}
