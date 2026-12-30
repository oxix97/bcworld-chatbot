import { useState } from "react";
import type { Data } from "../api";
import {
  DraftText,
  entryTools,
  FixButtons,
  GRADE_NOTE_ID,
  GradeSelect,
  isUnsaved,
  MARKS,
  ProposalHint,
  QuestionBox,
  StateBadge,
  UnsentHint,
  useFixing,
  type ChangeDraft,
  type Chips,
  type EntryDraft,
} from "./EntryParts";
import { focusIn } from "./keepFocus";
import { GoalForm, GoalGuess, PasteField, type Refuse, type Send } from "./GoalsStep";
import {
  actualGuessText,
  addLine,
  cardKeys,
  cardState,
  confirmButton,
  commentLabel,
  currentQuestion,
  editGoal,
  gradeNote,
  isConflicted,
  isUnconfirmed,
  keptTurn,
  LIST_KEY,
  MAX_LINE,
  nextCard,
  OFF_GOAL,
  questionText,
  refusedField,
  SELF_STAGE,
  stageOf,
} from "./model";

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
  draft: EntryDraft;
  busy: boolean;
  expired: boolean;
  chips: Chips;
  onDraft: ChangeDraft;
  onOpen: (key: string) => void;
  onRetry: () => void;
  // 이 카드를 끝내는 명령입니다. 성공하면 다음 카드로 갑니다.
  onSettle: (body: object, refuse?: Refuse) => void;
  onNext: () => void;
  onLines: () => void;
  send: Send;
}) {
  const [fixing, fix] = useFixing(draft);
  const [typing, type] = useState(false);
  // 서버가 거절한 실적입니다. 까닭은 화면 위에 나옵니다.
  const [badActual, refuseActual] = useState(false);

  const { entries, goals = [] } = data.review;
  const item = entries[cardKey];
  const card = data.cards![cardKey];
  const goal = goals.find(({ id }) => id === card.goal_id);
  const keys = cardKeys(data);
  const state = cardState(data, cardKey, failed);
  const downward = stageOf(data) !== SELF_STAGE;
  const workLabel = downward ? "확인한 일" : "한 일";
  const paused = busy || expired;
  const analyzing = state === "analyzing";
  const answering = state === "writing" || state === "recheck";
  const settled = state === "done" || state === "skipped";
  const hasContent = state !== "empty" && state !== "skipped";
  // 줄을 모두 옮기거나 지워도 직접 고친 글은 남습니다. 서버는 한 일이 없으면 실적을 받지 않습니다.
  const noWork = hasContent && !card.lines.length && !card.actual;
  const unfinished = card.lines.filter(({ status }) => status === "unfinished");

  const conflict = isConflicted(data, cardKey);
  const stuck =
    state === "failed" ||
    (answering &&
      failed.has(cardKey) &&
      Boolean(data.pending_analysis?.includes(cardKey)));
  const askActual =
    card.needs_actual &&
    !noWork &&
    !draft.unknown &&
    !keptTurn(item) &&
    !conflict &&
    !stuck &&
    answering;
  const question = questionText(data, cardKey);
  // 질문이 사라지거나 실적을 먼저 물어도 적던 답은 보여야 합니다.
  const typed = Boolean(draft.answer?.trim());
  const asking = answering && (typed || (Boolean(question) && !askActual));

  const editing = draft.body !== undefined;
  // 물을 것도 초안도 없으면 직접 적거나 이번에는 적지 않아야 카드가 끝납니다.
  const blank =
    answering && !item.body && !editing && !asking && !askActual && !stuck;
  // 적지 않기로 한 카드처럼 칸이 보이지 않으면, 풀 수 없으므로 남은 글로 막지 않습니다.
  const unsaved = hasContent && isUnsaved(data, cardKey, draft);
  const showsRead = hasContent && !analyzing;
  const showsActual = showsRead && Boolean(goal?.target) && !noWork;
  // 빈 카드에 적던 한 일입니다. 그사이 다른 줄이 생기면 적던 칸이 없어집니다.
  const leftWork = state !== "empty" && Boolean(draft.work?.trim());
  const dirty =
    unsaved ||
    (showsActual && draft.actual !== undefined) ||
    Object.keys(draft.goal ?? {}).length > 0 ||
    leftWork ||
    (asking && typed);
  const button = confirmButton(data, cardKey, failed);
  const onward = nextCard(data, cardKey) ? "다음 목표" : "역량으로";

  const tools = entryTools(cardKey, draft, onDraft, send);
  const newWork = draft.work ?? "";
  const actual = draft.actual ?? card.actual;

  const badWork = !newWork.trim() || newWork.length > MAX_LINE;
  const addWork = () =>
    void tools.submit("work", addLine(card.goal_id, newWork.trim()), LIST_KEY);
  function primaryButton() {
    if (state === "empty")
      return { label: "한 일 정리하기", disabled: badWork, act: addWork };
    if (settled)
      return { label: onward, disabled: state === "done" && dirty, act: onNext };
    if (state === "failed" && !editing)
      return { label: "다시 시도", disabled: false, act: onRetry };
    return {
      label: button.label,
      disabled: button.disabled || dirty || noWork,
      act: () => onSettle({ op: button.op }, tools.fixOnRefusal(item.body)),
    };
  }
  const primary = primaryButton();

  const actualGuess = actualGuessText(card);
  const unconfirmed = isUnconfirmed(data, cardKey);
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
        <StateBadge state={state} />
        <div className="goal-tabs" role="group" aria-label="목표 고르기">
          {keys.map((key, index) => {
            const { mark, label } = MARKS[cardState(data, key, failed)];
            const { goal_id } = data.cards![key];
            const name = goal_id === OFF_GOAL ? "목표 외" : `목표 ${index + 1}`;
            const about = goals.find(({ id }) => id === goal_id)?.name ?? "업무";
            return (
              <button
                key={key}
                className="goal-tab"
                aria-current={key === cardKey ? "true" : undefined}
                aria-label={`${name} ${about}, ${label}`}
                title={`${about}, ${label}`}
                onClick={() => onOpen(key)}
              >
                {name} <span aria-hidden="true">{mark}</span>
              </button>
            );
          })}
        </div>
      </div>
      <h1 className="goal-title" tabIndex={-1}>
        {goal?.name ?? OFF_GOAL}
      </h1>

      {card.goal_text && (
        <p className="goal-target">
          <b className="goal-target-name">목표</b> {card.goal_text}
        </p>
      )}
      {goal && (draft.goal || (showsRead && goal.guessed)) && (
        <div className="goal-read">
          {draft.goal ? (
            <GoalForm
              goal={goal}
              changed={draft.goal}
              paused={paused}
              onChange={(changed) => tools.write({ goal: changed })}
              onSubmit={async (changed, refuse) => {
                const body = editGoal(goal.id, changed);
                if (await send([body], undefined, undefined, refuse))
                  tools.write({ goal: undefined });
              }}
              onClose={() => tools.write({ goal: undefined })}
            />
          ) : (
            <GoalGuess
              goal={goal}
              paused={paused}
              onConfirm={(body) => void send([body])}
              onFix={() => tools.write({ goal: {} })}
            />
          )}
        </div>
      )}
      {showsActual && (
        <form
          className={askActual ? "goal-actual goal-actual-ask" : "goal-actual"}
          role="group"
          aria-label="실적"
          onSubmit={(event) => {
            event.preventDefault();
            if (paused || draft.actual === undefined) return;
            const form = event.currentTarget;
            void tools.submit(
              "actual",
              { op: "actual", text: actual.trim() },
              undefined,
              (reason) => {
                if (refusedField(reason) === "actual") {
                  refuseActual(true);
                  focusIn(form, "input");
                }
                return false;
              },
            );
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
                if (!(await tools.command({ op: "actual", text: value }))) return;
                type(false);
                tools.write({ actual: undefined });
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
                aria-invalid={(badActual && draft.actual !== undefined) || undefined}
                autoFocus={typing}
                inputMode="decimal"
                readOnly={paused}
                maxLength={20}
                value={actual}
                onChange={(event) => {
                  refuseActual(false);
                  tools.write({
                    actual:
                      event.target.value === card.actual
                        ? undefined
                        : event.target.value,
                  });
                }}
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
                onClick={() => tools.write({ actual: undefined })}
              >
                취소
              </button>
            </>
          )}
          {askActual && (
            <button
              type="button"
              className="goal-plain"
              onClick={() => tools.write({ unknown: true, actual: undefined })}
            >
              모르겠어요
            </button>
          )}
          {actualGuess && draft.actual === undefined && (
            <p className="goal-guess goal-line-break">
              {actualGuess}
              <button
                type="button"
                className="goal-plain"
                aria-label={`맞습니다: 실적 ${card.actual}${card.unit}`}
                disabled={paused}
                onClick={() =>
                  void tools.command({ op: "actual", text: card.actual })
                }
              >
                맞습니다
              </button>
            </p>
          )}
          {card.gap_text && !unconfirmed && (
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
      {showsRead && unconfirmed && !card.actual_hint && (
        <p className="goal-hint">
          확인하면 목표와 견준 문장이 초안에 들어갑니다.
        </p>
      )}
      {card.notes.map((note) => (
        <p className="goal-alert" key={note}>
          {note}
        </p>
      ))}
      {unfinished.length > 0 && (
        <p className="goal-alert">
          아직 끝나지 않은 일이라 초안에 넣지 않았습니다:{" "}
          {unfinished.map(({ quote }) => quote).join(", ")}
        </p>
      )}
      {noWork && (
        <div className="goal-alert goal-alert-row">
          이 목표에 둔 한 일이 없습니다. 확정하려면 {workLabel}을 더해 주세요.
          <button className="goal-second" disabled={busy} onClick={onLines}>
            {workLabel} 더하기
          </button>
          <button
            className="goal-plain"
            disabled={paused || dirty}
            onClick={() => onSettle({ op: "leave" })}
          >
            이번에는 적지 않기
          </button>
        </div>
      )}
      {leftWork && (
        <div className="goal-question">
          <PasteField
            label={`적어 두고 아직 더하지 않은 ${workLabel}입니다`}
            value={newWork}
            rows={2}
            limit={MAX_LINE}
            busy={paused}
            onChange={(text) => tools.write({ work: text })}
          />
          <div className="goal-form-actions">
            <button
              className="goal-plain"
              disabled={paused}
              onClick={() => tools.write({ work: undefined })}
            >
              지우기
            </button>
            <button
              className="goal-second"
              disabled={paused || badWork}
              onClick={addWork}
            >
              더하기
            </button>
          </div>
        </div>
      )}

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
              <div className="goal-tools">
                <button
                  className="goal-second"
                  disabled={paused}
                  onClick={() => tools.write({ body: item.body })}
                >
                  직접 적기
                </button>
                <button
                  className="goal-plain"
                  disabled={paused}
                  onClick={() => onSettle({ op: "leave" })}
                >
                  이번에는 적지 않기
                </button>
              </div>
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
            busy={paused}
            onChange={(text) => tools.write({ work: text })}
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
            onClick={() => void tools.command({ op: "reopen" })}
          >
            다시 적기
          </button>
        </>
      )}

      {asking && (
        <QuestionBox
          data={data}
          entryKey={cardKey}
          label={question || "적던 답이 남아 있습니다. 보내거나 지워 주세요"}
          chips={downward ? chips.downward : chips.self}
          draft={draft}
          tools={tools}
          paused={paused}
          main
          onSkip={
            conflict || !currentQuestion(item)
              ? undefined
              : () => void tools.command({ op: "skip" })
          }
        />
      )}

      {blank && (
        <div className="goal-alert">
          <p className="goal-text">
            적은 내용만으로는 초안을 만들지 못했습니다. 직접 적거나 이번에는 적지 않을
            수 있습니다.
          </p>
          <div className="goal-tools">
            <button
              className="goal-second"
              disabled={paused}
              onClick={() => tools.write({ body: "" })}
            >
              직접 적기
            </button>
            <button
              className="goal-plain"
              disabled={paused}
              onClick={() => onSettle({ op: "leave" })}
            >
              이번에는 적지 않기
            </button>
          </div>
        </div>
      )}
      {hasContent && (item.body || editing) && (
        <div className="goal-draft">
          <DraftText
            data={data}
            entryKey={cardKey}
            label={commentLabel(data)}
            as="h2"
            draft={draft}
            tools={tools}
            expired={expired}
            paused={paused}
            locked={analyzing}
            fixing={fixing}
          />
          <div className="goal-row">
            {state !== "failed" && (
              <FixButtons
                name={cardKey}
                item={item}
                draft={draft}
                tools={tools}
                paused={paused}
                locked={analyzing}
                fixing={fixing}
                onFix={fix}
              />
            )}
            <GradeSelect
              data={data}
              entryKey={cardKey}
              tools={tools}
              paused={paused}
            />
            <small id={GRADE_NOTE_ID} className="goal-hint">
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
        <UnsentHint show={dirty && !busy} />
        <ProposalHint show={Boolean(item.proposal)} />
        <button
          className={asking ? "goal-second" : "goal-primary"}
          disabled={primary.disabled || (paused && primary.act !== onNext)}
          onClick={primary.act}
        >
          {primary.label}
        </button>
      </div>
    </section>
  );
}
