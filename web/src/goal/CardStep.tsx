import { useState } from "react";
import grades from "../../../data/grades.json";
import { resultCanLead, type Data } from "../api";
import { PasteField, type Send } from "./GoalsStep";
import {
  addLine,
  answered,
  cardKeys,
  cardState,
  confirmButton,
  currentQuestion,
  gradeNote,
  isConflicted,
  MAX_LINE,
  MAX_TEXT,
  nextCard,
  OFF_GOAL,
  SELF_STAGE,
  stageOf,
  type CardState,
} from "./model";
import { MissingItems, reviseOptions, ReviseRequest } from "./ReviseBox";

// 카드마다 아직 보내지 않은 글입니다. 없는 칸은 고치고 있지 않다는 뜻입니다.
export type CardDraft = {
  answer?: string;
  work?: string;
  actual?: string;
  body?: string;
  // 실적을 모른다고 했습니다.
  unknown?: boolean;
};
type ChipSet = Record<string, readonly { label: string; text: string }[]>;
export type Chips = { self: ChipSet; downward: ChipSet };

const MARKS: Record<CardState, { mark: string; label: string }> = {
  empty: { mark: "○", label: "아직 적지 않음" },
  analyzing: { mark: "…", label: "정리하는 중" },
  failed: { mark: "!", label: "정리하지 못함" },
  writing: { mark: "○", label: "쓰는 중" },
  recheck: { mark: "!", label: "다시 확인" },
  done: { mark: "●", label: "확정" },
  skipped: { mark: "–", label: "적지 않음" },
};

export function CardStep({
  data,
  cardKey,
  failed,
  draft,
  busy,
  expired,
  chips,
  onDraft,
  onOpen,
  onRetry,
  onSettle,
  onNext,
  onLines,
  send,
}: {
  data: Data;
  cardKey: string;
  // 분석이 실패한 성과와 그 이유입니다.
  failed: ReadonlyMap<string, string>;
  draft: CardDraft;
  busy: boolean;
  expired: boolean;
  chips: Chips;
  onDraft: (change: (now: CardDraft) => CardDraft) => void;
  onOpen: (key: string) => void;
  onRetry: () => void;
  // 이 카드를 끝내는 명령입니다. 성공하면 다음 카드로 갑니다.
  onSettle: (body: object) => void;
  onNext: () => void;
  onLines: () => void;
  send: Send;
}) {
  const [fixing, fix] = useState<"" | "menu" | "revise">("");
  const [typing, type] = useState(false);

  const { entries, experiences, goals = [] } = data.review;
  const item = entries[cardKey];
  const card = data.cards![cardKey];
  const work = experiences[item.source];
  const goal = goals.find(({ id }) => id === card.goal_id);
  const keys = cardKeys(data);
  const state = cardState(data, cardKey, failed);
  const downward = stageOf(data) !== SELF_STAGE;
  const commentLabel = downward ? "평가자 코멘트" : "셀프 코멘트";
  const workLabel = downward ? "확인한 일" : "한 일";
  const paused = busy || expired;
  const analyzing = state === "analyzing";
  const answering = state === "writing" || state === "recheck";
  const settled = state === "done" || state === "skipped";
  const hasContent = state !== "empty" && state !== "skipped";

  const conflict = isConflicted(data, cardKey);
  const stuck =
    state === "failed" ||
    (answering &&
      failed.has(cardKey) &&
      Boolean(data.pending_analysis?.includes(cardKey)));
  const askActual =
    card.needs_actual && !draft.unknown && !conflict && !stuck && answering;
  const question = conflict
    ? (item.turns.at(-1)?.reply ?? "")
    : currentQuestion(item);
  const asking = Boolean(question) && !askActual && answering;
  const answers = answered(item);
  const chipSet = downward ? chips.downward : chips.self;
  const examples = conflict
    ? []
    : (chipSet[work?.asked.at(-1) ?? ""] ?? chipSet.default);

  const editing = draft.body !== undefined;
  const unsaved = editing && draft.body !== item.body;
  const dirty =
    unsaved ||
    draft.actual !== undefined ||
    (asking && Boolean(draft.answer?.trim()));
  const button = confirmButton(data, cardKey, failed);
  const onward = nextCard(data, cardKey) ? "다음 목표" : "역량으로";

  const write = (changed: CardDraft) =>
    onDraft((now) => ({ ...now, ...changed }));
  const sendForCard = (command: object) => send([command], undefined, cardKey);
  // 보낸 글만 비웁니다. 기다리는 동안 더 적었거나 실패했으면 그대로 둡니다.
  async function submit(
    field: "answer" | "work" | "actual" | "body",
    body: Parameters<Send>[0][number],
    key?: string,
  ) {
    const sent = draft[field];
    if (!(await send([body], undefined, key))) return;
    onDraft((now) =>
      now[field] === sent ? { ...now, [field]: undefined } : now,
    );
  }
  const answer = draft.answer ?? "";
  const newWork = draft.work ?? "";
  const body = draft.body ?? "";
  const actual = draft.actual ?? card.actual;

  function primaryButton() {
    if (state === "empty")
      return {
        label: "한 일 정리하기",
        disabled: !newWork.trim() || newWork.length > MAX_LINE,
        act: () => void submit("work", addLine(card.goal_id, newWork.trim())),
      };
    if (settled) return { label: onward, disabled: unsaved, act: onNext };
    if (state === "failed" && !editing)
      return { label: "다시 시도", disabled: false, act: onRetry };
    return {
      label: button.label,
      disabled: button.disabled || dirty,
      act: () => onSettle({ op: button.op }),
    };
  }
  const primary = primaryButton();

  const showActualInput =
    typing ||
    draft.actual !== undefined ||
    !card.choices.length ||
    (Boolean(card.actual) &&
      !card.choices.some(({ value }) => value === card.actual));

  return (
    <section className="goal-card">
      <div className="goal-card-head">
        <span className="goal-hint">
          성과 {keys.indexOf(cardKey) + 1}/{keys.length}
        </span>
        <div className="goal-tabs" role="group" aria-label="목표 고르기">
          {keys.map((key, index) => {
            const { mark, label } = MARKS[cardState(data, key, failed)];
            const name =
              data.cards![key].goal_id === OFF_GOAL
                ? "목표 외"
                : `목표 ${index + 1}`;
            return (
              <button
                key={key}
                className="goal-tab"
                aria-current={key === cardKey ? "true" : undefined}
                aria-label={`${name}, ${label}`}
                title={label}
                onClick={() => onOpen(key)}
              >
                {name} <span aria-hidden="true">{mark}</span>
              </button>
            );
          })}
        </div>
      </div>
      <h1 className="goal-title">{goal?.name ?? OFF_GOAL}</h1>

      {card.goal_text && (
        <p className="goal-target">
          <b className="goal-target-name">목표</b> {card.goal_text}
        </p>
      )}
      {hasContent && !analyzing && goal?.target && (
        <form
          className={askActual ? "goal-actual goal-actual-ask" : "goal-actual"}
          onSubmit={(event) => {
            event.preventDefault();
            if (!paused && draft.actual !== undefined)
              void submit("actual", { op: "actual", text: actual.trim() }, cardKey);
          }}
        >
          <b className="goal-target-name">실적</b>
          {card.choices.map(({ value, label }) => (
            <button
              key={value}
              type="button"
              className="goal-option"
              aria-pressed={value === card.actual}
              disabled={paused}
              onClick={async () => {
                if (!(await sendForCard({ op: "actual", text: value }))) return;
                type(false);
                write({ actual: undefined });
              }}
            >
              {label}
            </button>
          ))}
          {showActualInput ? (
            <>
              <input
                className="goal-input goal-number"
                aria-label="실적 고치기"
                inputMode="decimal"
                maxLength={20}
                value={actual}
                onChange={(event) =>
                  write({
                    actual:
                      event.target.value === card.actual
                        ? undefined
                        : event.target.value,
                  })
                }
              />
              {card.unit}
            </>
          ) : (
            <button
              type="button"
              className="goal-option"
              onClick={() => type(true)}
            >
              직접 적기
            </button>
          )}
          {draft.actual !== undefined && (
            <>
              <button className="goal-second" disabled={paused}>
                반영
              </button>
              <button
                type="button"
                className="goal-plain"
                onClick={() => write({ actual: undefined })}
              >
                취소
              </button>
            </>
          )}
          {askActual && (
            <button
              type="button"
              className="goal-plain"
              onClick={() => write({ unknown: true, actual: undefined })}
            >
              모르겠어요
            </button>
          )}
          {card.gap_text && (
            <span
              className={
                card.outcome === "미달" ? "goal-warning" : "goal-copied"
              }
            >
              {card.outcome === "미달" && "⚠ "}
              {[card.gap_text, card.rate_text].filter(Boolean).join(", ")}
            </span>
          )}
          {(askActual || card.actual_hint) && (
            <small className="goal-hint goal-line-break">
              {card.actual_hint || "목표와 견줄 실적을 먼저 알려 주세요."}
            </small>
          )}
        </form>
      )}
      {card.notes.map((note) => (
        <p className="goal-alert" key={note}>
          {note}
        </p>
      ))}

      {analyzing && (
        <p className="goal-status" role="status">
          한 일을 읽고 초안을 만들고 있습니다. 먼저 끝난 목표부터 쓸 수 있습니다.
        </p>
      )}
      {stuck && (
        <div className="goal-alert" role="alert">
          <p className="goal-text">
            {failed.get(cardKey)} 적은 내용은 그대로 있습니다.
          </p>
          {!editing &&
            (state === "failed" ? (
              <button
                className="goal-second"
                disabled={paused}
                onClick={() => write({ body: item.body })}
              >
                직접 적기
              </button>
            ) : (
              <button
                className="goal-plain goal-again"
                disabled={paused}
                onClick={onRetry}
              >
                다시 시도
              </button>
            ))}
        </div>
      )}
      {state === "empty" && (
        <>
          <PasteField
            label={
              downward
                ? "이 목표로 피평가자가 한 일을 적어 주세요"
                : "이 목표로 하신 일을 적어 주세요"
            }
            value={newWork}
            rows={4}
            limit={MAX_LINE}
            busy={expired}
            onChange={(text) => write({ work: text })}
          />
          <button
            className="goal-plain goal-again"
            disabled={paused || Boolean(newWork.trim())}
            onClick={() => onSettle({ op: "leave" })}
          >
            이번에는 적지 않기
          </button>
        </>
      )}
      {state === "skipped" && (
        <>
          <p className="goal-text">이 목표는 이번에 적지 않기로 했습니다.</p>
          <button
            className="goal-plain goal-again"
            disabled={paused}
            onClick={() => void sendForCard({ op: "reopen" })}
          >
            다시 적기
          </button>
        </>
      )}

      {asking && (
        <div className="goal-question">
          {answers.length > 0 && (
            <details>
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
          <PasteField
            label={question}
            value={answer}
            rows={2}
            limit={MAX_TEXT}
            busy={expired}
            onChange={(text) => write({ answer: text })}
          />
          <div className="goal-options">
            {examples.map(({ label, text }) => (
              <button
                key={label}
                type="button"
                className="goal-option"
                disabled={expired}
                onClick={() =>
                  write({ answer: answer.trim() ? `${answer}\n${text}` : text })
                }
              >
                {label}
              </button>
            ))}
          </div>
          <div className="goal-form-actions">
            {!conflict && (
              <button
                className="goal-plain"
                disabled={paused || Boolean(answer.trim())}
                onClick={() => void sendForCard({ op: "skip" })}
              >
                건너뛰기
              </button>
            )}
            <button
              className="goal-second"
              disabled={paused || !answer.trim() || answer.length > MAX_TEXT}
              onClick={() =>
                void submit("answer", { op: "chat", text: answer.trim() }, cardKey)
              }
            >
              보내기
            </button>
          </div>
        </div>
      )}

      {hasContent && (item.body || editing) && (
        <div className="goal-draft">
          {item.achievement && (
            <>
              <h2 className="goal-legend">주요 실적</h2>
              <p className="goal-written">{item.achievement}</p>
            </>
          )}
          {editing ? (
            <>
              <PasteField
                label={commentLabel}
                value={body}
                rows={6}
                busy={expired}
                autoFocus
                onChange={(text) => write({ body: text })}
              />
              <div className="goal-form-actions">
                <button
                  className="goal-plain"
                  onClick={() => write({ body: undefined })}
                >
                  취소
                </button>
                <button
                  className="goal-second"
                  disabled={
                    paused ||
                    analyzing ||
                    !unsaved ||
                    !body.trim() ||
                    body.length > MAX_TEXT
                  }
                  onClick={() =>
                    void submit("body", { op: "edit", text: body.trim() }, cardKey)
                  }
                >
                  반영
                </button>
              </div>
            </>
          ) : (
            <>
              <h2 className="goal-legend">{commentLabel}</h2>
              <p className="goal-written">{item.body}</p>
            </>
          )}
          <MissingItems items={data.missing_items?.[cardKey]} />
          {(fixing === "revise" || item.proposal) && (
            <ReviseRequest
              entry={item}
              options={reviseOptions.filter(
                ({ needsResult }) =>
                  !needsResult ||
                  (work &&
                    resultCanLead([work], card.outcome === "미달", card.lines)),
              )}
              unsaved={unsaved}
              disabled={paused || analyzing}
              onRevise={async (text) =>
                (await sendForCard({ op: "revise", text }))?.review.entries[cardKey]
                  .proposal
              }
              onApply={async () => {
                if (
                  unsaved &&
                  !confirm("적용하지 않은 편집은 사라집니다. 제안을 적용할까요?")
                )
                  return;
                if (await sendForCard({ op: "apply" })) write({ body: undefined });
              }}
              onKeep={() => void sendForCard({ op: "keep" })}
            />
          )}
          <div className="goal-row">
            {state !== "failed" && (
              <button
                className="goal-plain"
                aria-expanded={Boolean(fixing)}
                disabled={analyzing}
                onClick={() => fix(fixing ? "" : "menu")}
              >
                고치기
              </button>
            )}
            {fixing && (
              <>
                <button
                  className="goal-option"
                  disabled={paused || analyzing || editing}
                  onClick={() => write({ body: item.body })}
                >
                  직접 고치기
                </button>
                <button
                  className="goal-option"
                  aria-pressed={fixing === "revise"}
                  disabled={analyzing}
                  onClick={() => fix(fixing === "revise" ? "menu" : "revise")}
                >
                  AI 수정
                </button>
              </>
            )}
            <label className="goal-grade">
              등급
              <select
                className="goal-input goal-move"
                value={item.grade ?? ""}
                aria-describedby="goal-grade-note"
                disabled={paused}
                onChange={(event) =>
                  void sendForCard({ op: "grade", text: event.target.value })
                }
              >
                <option value="">미선택</option>
                {Object.entries(grades).map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <small id="goal-grade-note" className="goal-hint">
              {gradeNote(stageOf(data))}
            </small>
          </div>
        </div>
      )}

      {card.lines.length > 0 && (
        <details className="goal-scope">
          <summary className="goal-summary">
            {workLabel} {card.lines.length}개
          </summary>
          <ul className="goal-list">
            {card.lines.map(({ id, quote, text }) => (
              <li key={id}>
                {quote}
                {text && text !== quote && (
                  <small className="goal-hint goal-line-break">{text}</small>
                )}
              </li>
            ))}
          </ul>
          <button
            className="goal-plain goal-again"
            disabled={busy}
            onClick={onLines}
          >
            {workLabel} 고치기
          </button>
        </details>
      )}

      <div className="goal-actions">
        {dirty && (
          <span className="goal-hint" role="status">
            적던 내용을 보내거나 지워 주세요.
          </span>
        )}
        <button
          className="goal-primary"
          disabled={primary.disabled || (paused && primary.act !== onNext)}
          onClick={primary.act}
        >
          {primary.label}
        </button>
      </div>
    </section>
  );
}
