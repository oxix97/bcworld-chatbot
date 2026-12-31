import { useState } from "react";
import type { Data } from "../api";
import {
  DraftText,
  entryTools,
  fixOnRefusal,
  FixButtons,
  GRADE_NOTE_ID,
  GradeSelect,
  hasUnsent,
  isUnsaved,
  NOT_FAILED,
  ProposalHint,
  QuestionBox,
  StateBadge,
  UnsentHint,
  useFixing,
  type ChangeDraft,
  type Chips,
  type EntryDraft,
} from "./EntryParts";
import type { Send } from "./GoalsStep";
import {
  ALL_COMPETENCIES,
  answered,
  anyConfirmed,
  cardState,
  competencies,
  confirmable,
  confirmOp,
  currentQuestion,
  evidenced,
  gradeNote,
  isConflicted,
  isSettled,
  linkable,
  linkCommand,
  NEEDS_BOTH,
  performances,
  questionText,
  reachable,
  SELF_STAGE,
  settledAll,
  sourceOf,
  stageOf,
  workName,
} from "./model";

function evidenceText(data: Data, key: string): string {
  const from = sourceOf(data, key);
  if (from) return `근거: ${workName(data, from)}`;
  if (data.review.entries[key].source) return "근거: 따로 적은 경험";
  if (!data.competency_recommendations)
    return "성과를 모두 정하면 근거를 찾습니다";
  const found = evidenced(data).find(({ competency }) => competency === key);
  return found
    ? `${workName(data, found.source ?? "성과")}에서 근거를 찾았습니다`
    : "성과에서 근거를 찾지 못했습니다";
}

function Competency({
  data,
  name,
  draft,
  busy,
  expired,
  chips,
  onDraft,
  send,
}: {
  data: Data;
  name: string;
  draft: EntryDraft;
  busy: boolean;
  expired: boolean;
  chips: Chips;
  onDraft: ChangeDraft;
  send: Send;
}) {
  const [fixing, fix] = useFixing(draft);
  const [telling, tell] = useState(false);
  const item = data.review.entries[name];
  const state = cardState(data, name, NOT_FAILED);
  const downward = stageOf(data) !== SELF_STAGE;
  const paused = busy || expired;
  const tools = entryTools(name, draft, onDraft, send);
  const settled = isSettled(item);
  const question = settled ? "" : questionText(data, name);
  const empty = !settled && !item.body && !question;
  // 경험을 적었지만 질문을 건너뛰어 초안이 없습니다. 적은 글이 사라진 것처럼 보이지 않게 합니다.
  const stuck = empty && answered(item).length > 0;
  const unsaved = isUnsaved(data, name, draft);
  const typed = Boolean(draft.answer?.trim());
  const box = {
    data,
    entryKey: name,
    chips: downward ? chips.downward : chips.self,
    draft,
    tools,
    paused,
  };

  const written = item.body && (
    <>
      <DraftText
        data={data}
        entryKey={name}
        label={`${name} 문안`}
        heading={false}
        draft={draft}
        tools={tools}
        expired={expired}
        paused={paused}
        fixing={fixing}
      />
      <div className="goal-tools">
        <FixButtons
          name={name}
          item={item}
          draft={draft}
          tools={tools}
          paused={paused}
          fixing={fixing}
          onFix={fix}
        />
        {!settled && (
          <button
            className="goal-plain"
            aria-label={`이 역량만 확정: ${name}`}
            disabled={
              paused ||
              unsaved ||
              typed ||
              !confirmable(data).includes(name)
            }
            onClick={() =>
              void tools.command(
                { op: confirmOp(data, name) },
                tools.fixOnRefusal(item.body),
              )
            }
          >
            이 역량만 확정
          </button>
        )}
        <GradeSelect data={data} entryKey={name} tools={tools} paused={paused} />
      </div>
    </>
  );

  return (
    <li className="goal-skill">
      <div className="goal-skill-head">
        <h2 className="goal-skill-name" tabIndex={-1}>
          {name}
        </h2>
        <StateBadge state={state} />
        {state !== "skipped" && (
          <small className="goal-hint">{evidenceText(data, name)}</small>
        )}
        {state === "skipped" ? (
          <button
            className="goal-plain goal-skill-act"
            aria-label={`다시 적기: ${name}`}
            disabled={paused}
            onClick={() => void tools.command({ op: "reopen" })}
          >
            다시 적기
          </button>
        ) : (
          !settled && (
            <span className="goal-skill-act">
              {empty && !stuck && (
                <button
                  className="goal-second"
                  aria-label={`경험 적기: ${name}`}
                  aria-expanded={telling}
                  onClick={() => tell(!telling)}
                >
                  경험 적기
                </button>
              )}
              <button
                className="goal-plain"
                aria-label={`적지 않기: ${name}`}
                disabled={paused || unsaved || typed}
                onClick={() => void tools.command({ op: "leave" })}
              >
                적지 않기
              </button>
            </span>
          )
        )}
      </div>
      {state === "recheck" && !item.proposal && (
        <p className="goal-warning goal-text">
          {item.edited
            ? "글을 고쳤습니다. 다시 확정해 주세요."
            : "근거로 쓴 성과가 바뀌었습니다. 글이 맞는지 다시 확인해 주세요."}
        </p>
      )}
      {question && (
        <QuestionBox
          {...box}
          label={question}
          onSkip={
            isConflicted(data, name) || !currentQuestion(item)
              ? undefined
              : () => void tools.command({ op: "skip" })
          }
        />
      )}
      {stuck && (
        <p className="goal-alert">
          적은 내용만으로는 초안을 만들지 못했습니다. 더 적거나 적지 않을 수 있습니다.
        </p>
      )}
      {/* 질문이 사라져도 적던 답은 보여야 합니다. */}
      {!settled && !question && ((empty && telling) || stuck || draft.answer) && (
        <QuestionBox
          {...box}
          autoFocus={telling}
          label={
            downward
              ? "피평가자가 이 역량을 보여 준 일을 적어 주세요"
              : "이 역량을 보여 준 경험을 적어 주세요"
          }
          hint={data.criteria.active[name]}
        />
      )}
      {state !== "skipped" &&
        (settled && item.body ? (
          <details open={fixing || unsaved ? true : undefined}>
            <summary className="goal-summary" aria-label={`확정한 글 보기: ${name}`}>
              확정한 글 보기
            </summary>
            {written}
          </details>
        ) : (
          written
        ))}
    </li>
  );
}

export function CompetencyStep({
  data,
  drafts,
  busy,
  expired,
  chips,
  onDraft,
  onCards,
  onFinish,
  send,
}: {
  data: Data;
  drafts: Record<string, EntryDraft>;
  busy: boolean;
  expired: boolean;
  chips: Chips;
  onDraft: (key: string, change: Parameters<ChangeDraft>[0]) => void;
  onCards: () => void;
  // 방금 확정하고 가면 그 응답의 안내를 지우지 않습니다.
  onFinish: (keepNotice?: boolean) => void;
  send: Send;
}) {
  const names = competencies(data);
  const paused = busy || expired;
  const found = evidenced(data).length;
  const drafted = confirmable(data);
  const waiting = linkable(data);
  const left = performances(data).filter(
    (key) => !isSettled(data.review.entries[key]),
  ).length;
  const recheck = names.filter(
    (key) => cardState(data, key, NOT_FAILED) === "recheck",
  ).length;
  // 근거도 적은 글도 없는 역량입니다. 성과를 모두 정하기 전에는 근거를 찾지 않아 권하지 않습니다.
  const bare = left
    ? []
    : names.filter(
        (key) =>
          cardState(data, key, NOT_FAILED) === "empty" &&
          !waiting.includes(key) &&
          !hasUnsent(drafts, key),
      );
  const proposed = names.some((key) => data.review.entries[key].proposal);
  // 이대로 넘어가면 종합을 만들 수 없습니다.
  const noneReady =
    !drafted.length &&
    !waiting.length &&
    !proposed &&
    !anyConfirmed(data, names);
  const dirty = drafted.some(
    (key) =>
      isUnsaved(data, key, drafts[key]) || Boolean(drafts[key]?.answer?.trim()),
  );

  async function confirmAll() {
    const done = await send(
      [{ op: "confirm_all", text: drafted.join("\n") }],
      undefined,
      ALL_COMPETENCIES,
      (reason) => {
        // 서버는 거절한 역량의 이름을 까닭 앞에 붙입니다.
        const key = drafted.find((name) => reason.startsWith(`${name}: `));
        if (!key) return false;
        return fixOnRefusal(data.review.entries[key].body, (change) =>
          onDraft(key, change),
        )(reason);
      },
    );
    if (done && settledAll(done, names)) onFinish(true);
  }
  const link = () => void send([linkCommand(data)], undefined, ALL_COMPETENCIES);
  const linkLabel = `근거를 찾은 ${waiting.length}개 초안 만들기`;

  let primary = {
    label: "종합으로",
    disabled: !reachable(data).includes("finish"),
    act: () => onFinish(),
  };
  if (drafted.length)
    primary = {
      label: `${drafted.length}개 확정하기`,
      disabled: paused || dirty,
      act: () => void confirmAll(),
    };
  else if (waiting.length)
    primary = { label: linkLabel, disabled: paused, act: link };

  return (
    <section className="goal-card">
      <h1 className="goal-title" tabIndex={-1}>
        역량 {names.length}개
      </h1>
      {found > 0 && (
        <p className="goal-text">{found}개는 성과에서 근거를 찾았습니다.</p>
      )}
      {stageOf(data) === SELF_STAGE && (
        <p className="goal-text">
          {`실제 사내 평가에서는 ${names.length}개를 모두 적습니다. 여기서는 도움이 필요한 역량만 골라 적어도 됩니다.`}
        </p>
      )}
      <small id={GRADE_NOTE_ID} className="goal-hint">
        {gradeNote(stageOf(data))}
      </small>
      {left > 0 && (
        <div className="goal-alert goal-alert-row">
          아직 정하지 않은 성과가 {left}개 있습니다.
          <button className="goal-second" disabled={busy} onClick={onCards}>
            성과로 돌아가기
          </button>
        </div>
      )}
      {recheck > 0 && (
        <p className="goal-alert">다시 확인할 역량이 {recheck}개 있습니다.</p>
      )}
      {drafted.length > 0 && waiting.length > 0 && (
        <button className="goal-second" disabled={paused} onClick={link}>
          {linkLabel}
        </button>
      )}
      <ul className="goal-skills">
        {names.map((name) => (
          <Competency
            key={name}
            data={data}
            name={name}
            draft={drafts[name] ?? {}}
            busy={busy}
            expired={expired}
            chips={chips}
            onDraft={(change) => onDraft(name, change)}
            send={send}
          />
        ))}
      </ul>
      {bare.length > 1 && (
        <button
          className="goal-plain goal-again"
          disabled={paused}
          onClick={() =>
            void send(
              bare.map((key) => ({ op: "leave", key })),
              undefined,
              ALL_COMPETENCIES,
            )
          }
        >
          {`남은 역량 ${bare.length}개 모두 적지 않기`}
        </button>
      )}
      <div className="goal-actions">
        <UnsentHint show={dirty && !busy} />
        <ProposalHint show={proposed} />
        {noneReady && (
          <span className="goal-hint">
            {anyConfirmed(data, performances(data))
              ? "역량을 하나 이상 적으면 종합을 만들 수 있습니다. 모두 '적지 않기'를 고르면 성과만 복사합니다."
              : NEEDS_BOTH}
          </span>
        )}
        <button
          className="goal-primary"
          disabled={primary.disabled}
          onClick={primary.act}
        >
          {primary.label}
        </button>
      </div>
    </section>
  );
}
