import { useState } from "react";
import type { Data } from "../api";
import { CopyFallback, copyText } from "./CopyText";
import {
  Achievement,
  DraftText,
  entryTools,
  FixButtons,
  GRADE_NOTE_ID,
  GradeSelect,
  GradeText,
  isUnsaved,
  NOT_FAILED,
  ProposalHint,
  StateBadge,
  UnsentHint,
  useFixing,
  type ChangeDraft,
  type EntryDraft,
} from "./EntryParts";
import type { Send } from "./GoalsStep";
import { Live } from "./Live";
import {
  anyConfirmed,
  canSummarize,
  cardState,
  commentLabel,
  competencies,
  confirmOp,
  copyAll,
  copyNotice,
  entryText,
  finishButton,
  gradeNote,
  isSettled,
  NEEDS_BOTH,
  OVERALL,
  performances,
  readingOrder,
  stageOf,
  withTopic,
} from "./model";

export function FinishStep({
  data,
  drafts,
  busy,
  expired,
  onDraft,
  onGo,
  send,
}: {
  data: Data;
  drafts: Record<string, EntryDraft>;
  busy: boolean;
  expired: boolean;
  onDraft: (key: string, change: Parameters<ChangeDraft>[0]) => void;
  // 이 항목을 고치는 화면으로 갑니다.
  onGo: (key: string) => void;
  send: Send;
}) {
  // 복사를 시도한 글입니다. 항목 이름이 없으면 전체입니다. 글이 바뀌면 안내도 사라집니다.
  const [copied, setCopied] = useState({ key: "", text: "", ok: false });

  const { entries } = data.review;
  const works = performances(data);
  const keys = readingOrder(data);
  const paused = busy || expired;
  const overall = entries[OVERALL];
  const draft = drafts[OVERALL] ?? {};
  const [fixing, fix] = useFixing(draft);
  const tools = entryTools(
    OVERALL,
    draft,
    (change) => onDraft(OVERALL, change),
    send,
  );
  const primary = finishButton(data);
  const unsaved = isUnsaved(data, OVERALL, draft);
  const stale =
    Boolean(overall.body) &&
    (primary.act === "make" || overall.status === "NEEDS_REVIEW");
  // 종합을 만들려면 먼저 확정해야 하는 단계입니다.
  const lacking = anyConfirmed(data, works) ? competencies(data)[0] : works[0];
  const all = copyAll(data).text;
  const recheck = keys.filter(
    (key) => cardState(data, key, NOT_FAILED) === "recheck",
  );
  const missing = (data.overall_scope?.pending ?? []).filter(
    (key) => entries[key] && !isSettled(entries[key]),
  );

  async function copy(key: string, text: string) {
    setCopied({ key, text, ok: await copyText(text) });
  }
  const tried = (key: string, text: string) =>
    Boolean(text) && copied.key === key && copied.text === text;
  const act = {
    make: () => void tools.command({ op: "overall" }),
    confirm: () =>
      void tools.command(
        { op: confirmOp(data, OVERALL) },
        tools.fixOnRefusal(overall.body),
      ),
    copy: () => void copy("", all),
  }[primary.act];

  return (
    <section className="goal-card">
      <h1 className="goal-title" tabIndex={-1}>
        종합과 복사
      </h1>
      <p className="goal-text">
        이 글은 실제 평가로 제출되지 않습니다. 1시간 동안 쓰지 않으면 지워지니
        복사해 두세요.
      </p>
      {recheck.length > 0 && (
        <p className="goal-alert">
          확정한 뒤 바뀌어 다시 확인할 항목이 있습니다: {recheck.join(", ")}
        </p>
      )}
      {keys.map((key) => {
        const item = entries[key];
        const state = cardState(data, key, NOT_FAILED);
        const text = entryText(data, key);
        const goLabel = works.includes(key) ? "성과로 가기" : "역량으로 가기";
        return (
          <article className="goal-entry" key={key}>
            <div className="goal-skill-head">
              <h2 className="goal-skill-name" tabIndex={-1}>
                {key}
              </h2>
              <StateBadge state={state} />
              {key !== OVERALL && item.body && state !== "skipped" && (
                <GradeText data={data} entryKey={key} />
              )}
              <span className="goal-skill-act">
                <Live className="goal-copied">
                  {tried(key, text) &&
                    copied.ok &&
                    (isSettled(item)
                      ? "복사했습니다."
                      : "아직 확정하지 않은 글을 복사했습니다.")}
                </Live>
                {key !== OVERALL && (state === "skipped" || !isSettled(item)) && (
                  <button
                    className="goal-second"
                    aria-label={`${goLabel}: ${key}`}
                    disabled={busy}
                    onClick={() => onGo(key)}
                  >
                    {goLabel}
                  </button>
                )}
                {item.body && state !== "skipped" && (
                  <button
                    className="goal-plain"
                    aria-label={`${key} 복사`}
                    onClick={() => void copy(key, text)}
                  >
                    복사
                  </button>
                )}
              </span>
            </div>
            {tried(key, text) && !copied.ok && (
              <CopyFallback text={text} rows={6} />
            )}
            {key === OVERALL ? (
              <>
                {!canSummarize(data) && (
                  <div className="goal-alert goal-alert-row">
                    {NEEDS_BOTH}
                    <button
                      className="goal-second"
                      disabled={busy}
                      onClick={() => onGo(lacking)}
                    >
                      {works.includes(lacking)
                        ? "성과로 돌아가기"
                        : "역량으로 돌아가기"}
                    </button>
                  </div>
                )}
                {stale ? (
                  <p className="goal-warning goal-text">
                    종합을 만든 뒤 성과나 역량이 바뀌었습니다. 다시 만들어 주세요.
                  </p>
                ) : (
                  data.overall_scope?.partial &&
                  missing.length > 0 && (
                    <p className="goal-alert">
                      임시 종합입니다. {withTopic(missing.join(", "))} 담기지
                      않았습니다.
                    </p>
                  )
                )}
                {overall.body && (
                  <>
                    <DraftText
                      data={data}
                      entryKey={OVERALL}
                      label={commentLabel(data)}
                      draft={draft}
                      tools={tools}
                      expired={expired}
                      paused={paused}
                      locked={stale}
                      fixing={fixing}
                    />
                    <div className="goal-tools">
                      {!stale && (
                        <FixButtons
                          name={OVERALL}
                          item={overall}
                          draft={draft}
                          tools={tools}
                          paused={paused}
                          fixing={fixing}
                          onFix={fix}
                        />
                      )}
                      <GradeSelect
                        data={data}
                        entryKey={OVERALL}
                        tools={tools}
                        paused={paused}
                      />
                    </div>
                    <small id={GRADE_NOTE_ID} className="goal-hint">
                      {gradeNote(stageOf(data))}
                    </small>
                  </>
                )}
              </>
            ) : (
              state !== "skipped" && (
                <>
                  {item.title && <p className="goal-text">{item.title}</p>}
                  <Achievement text={item.achievement} />
                  {works.includes(key) && item.body && (
                    <h3 className="goal-legend">{commentLabel(data)}</h3>
                  )}
                  {item.body && <p className="goal-written">{item.body}</p>}
                </>
              )
            )}
          </article>
        );
      })}
      {tried("", all) && !copied.ok && <CopyFallback text={all} rows={10} />}
      <div className="goal-actions">
        <Live className="goal-copied">
          {tried("", all) && copied.ok && copyNotice(data)}
        </Live>
        <UnsentHint show={unsaved && !busy && primary.act !== "copy"} />
        {primary.act === "confirm" && <ProposalHint show={Boolean(overall.proposal)} />}
        {primary.act !== "copy" && (
          <button
            className="goal-second"
            disabled={!all}
            onClick={() => void copy("", all)}
          >
            전체 복사
          </button>
        )}
        <button
          className="goal-primary"
          disabled={
            primary.disabled || (primary.act !== "copy" && (paused || unsaved))
          }
          onClick={act}
        >
          {primary.label}
        </button>
      </div>
    </section>
  );
}
