import { useState, type ReactNode } from "react";
import type { Data, Goal, WorkLine } from "../api";
import { InputNotice } from "./InputNotice";
import {
  addLine,
  editGoal,
  editLine,
  goalSummary,
  guessText,
  hasText,
  linesByPlace,
  MAX_GOALS,
  MAX_LINE,
  MAX_TEXT,
  moveGoalUp,
  moveLine,
  OFF_GOAL,
  organizeCommands,
  primaryAction,
  removeGoal,
  removeLine,
  resortText,
  SELF_STAGE,
  sortReplacesText,
  stageOf,
  UNUSED,
} from "./model";

// 목록을 바꾸는 명령은 보내는 순간의 마지막 응답으로 만듭니다.
export type Body = object | ((data: Data) => object);
export type Send = <T extends Body>(
  bodies: T[],
  sent?: (body: T) => void,
  key?: string,
) => Promise<Data | undefined>;
export type Drafts = { goals: string; work: string };

const DIRECTIONS: Goal["direction"][] = ["이상", "초과", "이하", "미만"];
const KINDS: Goal["kind"][] = ["도달할 값", "줄인 양", "늘린 양"];
const TEXT_FIELDS = [
  { field: "name", label: "이름", max: 100 },
  { field: "baseline", label: "기준값", max: 20 },
  { field: "target", label: "목표값", max: 20 },
  { field: "unit", label: "단위", max: 20 },
  { field: "due", label: "기한", max: 20 },
] as const;
const CHOICE_FIELDS = [
  { field: "direction", label: "방향", options: DIRECTIONS },
  { field: "kind", label: "목표값의 종류", options: KINDS },
] as const;

export function PasteField({
  label,
  hint,
  value,
  rows,
  placeholder,
  limit = MAX_TEXT,
  busy,
  autoFocus,
  onChange,
}: {
  label: string;
  hint?: string;
  value: string;
  rows: number;
  placeholder?: string;
  limit?: number;
  busy: boolean;
  autoFocus?: boolean;
  onChange: (text: string) => void;
}) {
  const over = value.length - limit;
  return (
    <label className="goal-field">
      <span className="goal-legend">{label}</span>
      {hint && <small className="goal-hint">{hint}</small>}
      <textarea
        className="goal-input"
        rows={rows}
        value={value}
        placeholder={placeholder}
        readOnly={busy}
        autoFocus={autoFocus}
        onChange={(event) => onChange(event.target.value)}
      />
      {over > 0 && (
        <small className="goal-warning" role="status">
          한 번에 {limit.toLocaleString()}자까지 적을 수 있습니다.{" "}
          {over.toLocaleString()}자를 줄여 주세요.
        </small>
      )}
    </label>
  );
}

function GoalForm({
  goal,
  first,
  paused,
  onSubmit,
  onUp,
  onRemove,
  onClose,
}: {
  goal: Goal;
  first: boolean;
  paused: boolean;
  onSubmit: (changed: Partial<Goal>) => void;
  onUp: () => void;
  onRemove: () => void;
  onClose: () => void;
}) {
  const [changed, change] = useState<Partial<Goal>>({});
  const now = { ...goal, ...changed };
  return (
    <div className="goal-form">
      {TEXT_FIELDS.map(({ field, label, max }) => (
        <label
          className={field === "name" ? "goal-field goal-wide" : "goal-field"}
          key={field}
        >
          <small className="goal-hint">{label}</small>
          <input
            className="goal-input"
            value={now[field]}
            maxLength={max}
            autoFocus={field === "name"}
            onChange={(event) =>
              change({ ...changed, [field]: event.target.value })
            }
          />
        </label>
      ))}
      {CHOICE_FIELDS.map(({ field, label, options }) => (
        <label className="goal-field" key={field}>
          <small className="goal-hint">{label}</small>
          <select
            className="goal-input"
            value={now[field]}
            onChange={(event) =>
              change({ ...changed, [field]: event.target.value })
            }
          >
            {options.map((option) => (
              <option key={option}>{option}</option>
            ))}
          </select>
        </label>
      ))}
      <div className="goal-form-actions">
        <button className="goal-plain" disabled={paused} onClick={onRemove}>
          목표 지우기
        </button>
        {!first && (
          <button className="goal-plain" disabled={paused} onClick={onUp}>
            위로 옮기기
          </button>
        )}
        <button className="goal-plain" onClick={onClose}>
          취소
        </button>
        <button
          className="goal-second"
          disabled={paused || !now.name.trim()}
          onClick={() => onSubmit({ ...changed, guessed: false })}
        >
          고친 내용 반영
        </button>
      </div>
    </div>
  );
}

function LineForm({
  label,
  text = "",
  paused,
  onSubmit,
  onRemove,
  onClose,
}: {
  label: string;
  text?: string;
  paused: boolean;
  onSubmit: (text: string) => void;
  onRemove?: () => void;
  onClose: () => void;
}) {
  const [now, write] = useState(text);
  return (
    <div className="goal-line-form">
      <PasteField
        label={label}
        value={now}
        rows={2}
        limit={MAX_LINE}
        busy={paused}
        autoFocus
        onChange={write}
      />
      <div className="goal-form-actions">
        {onRemove && (
          <button className="goal-plain" disabled={paused} onClick={onRemove}>
            지우기
          </button>
        )}
        <button className="goal-plain" onClick={onClose}>
          취소
        </button>
        <button
          className="goal-second"
          disabled={paused || !now.trim() || now.length > MAX_LINE}
          onClick={() => onSubmit(now.trim())}
        >
          반영
        </button>
      </div>
    </div>
  );
}

function Lines({
  lines,
  goals,
  work,
  asking = false,
  paused,
  editing,
  onEdit,
  onChange,
  onMove,
}: {
  lines: WorkLine[];
  goals: Goal[];
  work: string;
  asking?: boolean;
  paused: boolean;
  editing: string;
  onEdit: (id: string) => void;
  onChange: (body: Body) => void;
  onMove: (body: Body) => void;
}) {
  if (!lines.length) return null;
  const move = asking ? "목표 고르기" : "옮기기";
  const places = [
    ...goals.map(({ id, name }, index) => ({
      place: id,
      label: `${index + 1}. ${name}`,
    })),
    { place: OFF_GOAL, label: OFF_GOAL },
    { place: UNUSED, label: "쓰지 않음" },
  ];
  return (
    <ul className="goal-lines">
      {lines.map((line) =>
        editing === line.id ? (
          <li key={line.id}>
            <LineForm
              label={`${work} 고치기`}
              text={line.text}
              paused={paused}
              onSubmit={(text) => onChange(editLine(line.id, text))}
              onRemove={() => onChange(removeLine(line.id))}
              onClose={() => onEdit("")}
            />
          </li>
        ) : (
          <li className="goal-line" key={line.id}>
            <span className="goal-line-text">{line.text}</span>
            <span className="goal-line-tools">
              <button
                className="goal-plain"
                aria-label={`${work} 고치기: ${line.text}`}
                disabled={paused || Boolean(editing)}
                onClick={() => onEdit(line.id)}
              >
                고치기
              </button>
              <select
                className="goal-move"
                aria-label={`${move}: ${line.text}`}
                value=""
                disabled={paused}
                onChange={(event) => onMove(moveLine(line.id, event.target.value))}
              >
                <option value="" disabled>
                  {move}
                </option>
                {places
                  .filter(({ place }) => place !== line.place)
                  .map(({ place, label }) => (
                    <option key={place} value={place}>
                      {label}
                    </option>
                  ))}
              </select>
            </span>
          </li>
        ),
      )}
    </ul>
  );
}

function FirstOpinion({
  reference,
  paused,
  onSend,
}: {
  reference: string;
  paused: boolean;
  onSend: (text: string) => Promise<unknown>;
}) {
  const [text, write] = useState(reference);
  return (
    <details className="goal-scope">
      <summary className="goal-summary">
        1차 의견 붙여넣기(참고용){reference && " · 넣었습니다"}
      </summary>
      <p className="goal-text">
        참고로만 보여 주며 초안의 근거로 쓰지 않습니다. 넣으면 평가 단계를 바꿀 수
        없습니다.
      </p>
      <textarea
        className="goal-input"
        aria-label="1차 의견"
        rows={3}
        maxLength={MAX_TEXT}
        value={text}
        onChange={(event) => write(event.target.value)}
      />
      <div className="goal-form-actions">
        {reference && (
          <button
            className="goal-plain"
            disabled={paused}
            onClick={async () => {
              if (await onSend("")) write("");
            }}
          >
            1차 의견 지우기
          </button>
        )}
        <button
          className="goal-second"
          disabled={paused || !text.trim() || text.trim() === reference}
          onClick={() => onSend(text.trim())}
        >
          1차 의견 넣기
        </button>
      </div>
    </details>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="goal-group">
      <h2 className="goal-legend">{title}</h2>
      {children}
    </div>
  );
}

export function GoalsStep({
  data,
  goalsOnly,
  drafts,
  busy,
  expired,
  onDraft,
  send,
  onWrite,
}: {
  data: Data;
  goalsOnly: boolean;
  drafts: Drafts;
  busy: boolean;
  expired: boolean;
  onDraft: (changed: Partial<Drafts>) => void;
  send: Send;
  onWrite: () => void;
}) {
  // 고치는 목표나 줄의 id입니다. 적던 글이 사라지지 않게 한 번에 하나만 엽니다.
  const [editing, edit] = useState("");
  const [adding, add] = useState(false);
  const [again, repeat] = useState(false);
  // 복사를 시도한 글입니다. 목표가 바뀌면 안내도 사라집니다.
  const [copied, setCopied] = useState({ text: "", ok: false });

  const { goals = [], lines = [] } = data.review;
  const groups = linesByPlace(data);
  const stage = stageOf(data);
  const downward = stage !== SELF_STAGE;
  const secondReview = stage === "하향 2차";
  const paused = busy || expired;
  const goalField = !goals.length || adding || Boolean(drafts.goals);
  const workField =
    !goalsOnly && (!lines.length || again || Boolean(drafts.work));
  const primary = primaryAction(data, goalsOnly, drafts.goals, drafts.work);
  const goalsText = data.goals_text ?? "";
  const tried = Boolean(goalsText) && copied.text === goalsText;
  const goalsTitle = downward ? "피평가자의 목표" : "내 목표";
  const work = downward ? "확인한 일" : "한 일";

  async function organize() {
    // 목표 없이 먼저 정리한 한 일은 목표를 적은 뒤 저절로 한 번 더 나눕니다.
    const sorted = drafts.goals.trim() ? resortText(data) : "";
    const commands = organizeCommands(
      drafts.goals,
      goalsOnly ? "" : drafts.work.trim() ? drafts.work : sorted,
    );
    if (
      commands.some(({ op }) => op === "sort") &&
      sortReplacesText(data) &&
      !confirm(
        "확정했거나 직접 고친 글이 있습니다. 다시 정리하면 한 일이 새 글로 바뀌고, 그 글도 다시 확인해야 합니다. 정리할까요?",
      )
    )
      return;
    // 성공한 칸만 비우고 접습니다. 실패한 칸의 글은 그대로 둡니다.
    await send(commands, ({ op }) => {
      if (op === "goals_read") {
        onDraft({ goals: "" });
        add(false);
      } else {
        onDraft({ work: "" });
        repeat(false);
      }
    });
  }
  async function copy() {
    let ok = true;
    try {
      await navigator.clipboard.writeText(goalsText);
    } catch {
      ok = false;
    }
    setCopied({ text: goalsText, ok });
  }
  async function change(body: Body) {
    if (await send([body])) edit("");
  }
  function remove(goal: Goal) {
    if (
      hasText(data, goal.id) &&
      !confirm(
        `'${goal.name}' 목표로 쓴 글이 있습니다. 목표를 지우면 그 글도 지워지고, 한 일은 '어느 목표인지 확인해 주세요'로 돌아갑니다. 지울까요?`,
      )
    )
      return;
    void change(removeGoal(goal.id));
  }
  const lineProps = {
    goals,
    work,
    paused,
    editing,
    onEdit: edit,
    onChange: (body: Body) => void change(body),
    onMove: (body: Body) => void send([body]),
  };

  return (
    <section className="goal-card">
      <h1 className="goal-title">
        {goalsOnly ? "올해 목표 적기" : "목표와 한 일"}
      </h1>
      {groups.ask.length > 0 && (
        <div className="goal-ask">
          <h2 className="goal-legend">어느 목표인지 확인해 주세요</h2>
          <Lines {...lineProps} lines={groups.ask} asking />
        </div>
      )}
      {goals.length > 0 && (
        <Group title={goalsTitle}>
          <ol className="goal-goals">
            {groups.goals.map(({ goal, lines: placed }, index) => (
              <li className="goal-goal" key={goal.id}>
                <div className="goal-goal-head">
                  <b className="goal-step-number">{index + 1}</b>
                  <span className="goal-goal-name">
                    {goal.name}
                    <small className="goal-hint">
                      {[goalSummary(goal), goal.due].filter(Boolean).join(", ")}
                    </small>
                  </span>
                  {editing !== goal.id && (
                    <button
                      className="goal-plain"
                      aria-label={`고치기: ${goal.name}`}
                      disabled={paused || Boolean(editing)}
                      onClick={() => edit(goal.id)}
                    >
                      고치기
                    </button>
                  )}
                </div>
                {editing === goal.id ? (
                  <GoalForm
                    goal={goal}
                    first={index === 0}
                    paused={paused}
                    onSubmit={(changed) => void change(editGoal(goal.id, changed))}
                    onUp={() => void send([moveGoalUp(goal.id)])}
                    onRemove={() => remove(goal)}
                    onClose={() => edit("")}
                  />
                ) : (
                  guessText(goal) && (
                    <p className="goal-guess">
                      {guessText(goal)}
                      <button
                        className="goal-plain"
                        disabled={paused}
                        onClick={() =>
                          void send([editGoal(goal.id, { guessed: false })])
                        }
                      >
                        맞습니다
                      </button>
                    </p>
                  )
                )}
                <Lines {...lineProps} lines={placed} />
                {!goalsOnly &&
                  (editing === `+${goal.id}` ? (
                    <LineForm
                      label={`${work} 더하기`}
                      paused={paused}
                      onSubmit={(text) => void change(addLine(goal.id, text))}
                      onClose={() => edit("")}
                    />
                  ) : (
                    <button
                      className="goal-plain goal-add"
                      disabled={paused || Boolean(editing)}
                      onClick={() => edit(`+${goal.id}`)}
                    >
                      {work} 더하기
                    </button>
                  ))}
              </li>
            ))}
          </ol>
          {!goalField && (
            <div className="goal-row">
              {goals.length < MAX_GOALS ? (
                <button
                  className="goal-plain"
                  disabled={paused}
                  onClick={() => add(true)}
                >
                  목표 더 적기
                </button>
              ) : (
                <small className="goal-hint">
                  목표는 {MAX_GOALS}개까지 적을 수 있습니다.
                </small>
              )}
              {!goalsOnly && goalsText && (
                <button className="goal-plain" onClick={copy}>
                  목표 복사
                </button>
              )}
            </div>
          )}
        </Group>
      )}
      {groups.off.length > 0 && (
        <Group title="목표 외 업무">
          <Lines {...lineProps} lines={groups.off} />
        </Group>
      )}
      {goalField && (
        <PasteField
          label={goals.length ? "더 적을 목표" : goalsTitle}
          hint={
            goals.length
              ? undefined
              : "목표를 모르면 맡은 업무 이름을 적어도 됩니다."
          }
          value={drafts.goals}
          rows={4}
          placeholder={
            "한 줄에 하나씩, 5개까지 적어 주세요.\n예) 월 마감 처리 시간 3시간에서 2시간 이하로 줄이기"
          }
          busy={busy}
          onChange={(text) => onDraft({ goals: text })}
        />
      )}
      {workField ? (
        <PasteField
          label={downward ? "직접 보거나 확인한 일" : "한 일"}
          hint={
            lines.length
              ? "정리하면 지금 나눈 줄이 모두 새 글로 바뀝니다."
              : "없으면 비워 두고 나중에 하나씩 더해도 됩니다."
          }
          value={drafts.work}
          rows={6}
          placeholder={
            downward
              ? "한 줄에 하나씩 적어 주세요.\n예) 피평가자가 점검표를 만들어 월 마감을 2.5시간에 끝냄"
              : "한 줄에 하나씩 적어 주세요.\n예) 점검표를 만들어 월 마감을 2.5시간에 끝냄"
          }
          busy={busy}
          onChange={(text) => onDraft({ work: text })}
        />
      ) : (
        !goalsOnly && (
          <button
            className="goal-plain goal-again"
            disabled={paused}
            onClick={() => repeat(true)}
          >
            {work} 다시 붙여넣기
          </button>
        )
      )}
      {groups.unused.length > 0 && (
        <details className="goal-scope">
          <summary className="goal-summary">
            쓰지 않는 줄 {groups.unused.length}개
          </summary>
          <Lines {...lineProps} lines={groups.unused} />
        </details>
      )}
      {secondReview && (
        <FirstOpinion
          reference={data.review.reference ?? ""}
          paused={paused}
          onSend={(text) => send([{ op: "reference", text }])}
        />
      )}
      {(goalField || workField || secondReview) && (
        <div className="goal-notice">
          <InputNotice data={data} />
          <p className="goal-text">
            이름, 연락처, 사번, 연봉, 대외비는 적지 마세요.
          </p>
        </div>
      )}
      {goalsOnly && goals.length > 0 && (
        <p className="goal-guide">
          목표는 1시간 동안 쓰지 않으면 지워집니다. 지금 복사해 두었다가 평가하는 날
          여기에 붙여넣으세요.
        </p>
      )}
      {tried && !copied.ok && (
        <label className="goal-field">
          <span className="goal-warning">
            복사하지 못했습니다. 아래 글을 골라 직접 복사해 주세요.
          </span>
          <textarea
            className="goal-input"
            rows={goals.length + 1}
            readOnly
            value={goalsText}
            onFocus={(event) => event.target.select()}
          />
        </label>
      )}
      <div className="goal-actions">
        {tried && copied.ok && (
          <span className="goal-copied" role="status">
            목표를 복사했습니다.
          </span>
        )}
        {editing && (
          <span className="goal-hint" role="status">
            고치던 내용을 반영하거나 취소해 주세요.
          </span>
        )}
        <button
          className="goal-primary"
          disabled={
            primary.disabled ||
            Boolean(editing) ||
            (paused && primary.act !== "copy")
          }
          onClick={{ organize, write: onWrite, copy }[primary.act]}
        >
          {primary.label}
        </button>
      </div>
    </section>
  );
}
