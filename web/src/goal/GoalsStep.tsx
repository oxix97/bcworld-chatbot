import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import type { Data, Goal, WorkLine } from "../api";
import { CopyFallback, copyText } from "./CopyText";
import { InputNotice } from "./InputNotice";
import { focusIn } from "./keepFocus";
import { Live } from "./Live";
import {
  addLine,
  ASK_BEFORE_DROP,
  askBeforeRemove,
  askBeforeSort,
  editGoal,
  editLine,
  emptiesOffGoal,
  goalSummary,
  guessText,
  hasText,
  isTouched,
  linesByPlace,
  MAX_GOALS,
  MAX_LINE,
  MAX_TEXT,
  moveGoalUp,
  moveLine,
  OFF_GOAL,
  organizeCommands,
  primaryAction,
  refusedField,
  removeGoal,
  removeLine,
  resortText,
  SELF_STAGE,
  sortReplacesText,
  stageOf,
  UNUSED,
} from "./model";

// 보낸 자리가 이미 닫혀 보여 주지 못했으면 false를 돌려줍니다.
export type Refuse = (reason: string) => boolean;
// 목록을 바꾸는 명령은 보내는 순간의 마지막 응답으로 만듭니다.
export type Body = object | ((data: Data) => object);
export type Send = <T extends Body>(
  bodies: T[],
  sent?: (body: T) => void,
  key?: string,
  // 거절된 까닭을 화면 위가 아니라 보낸 자리에 보여 줄 때 줍니다.
  refuse?: Refuse,
) => Promise<Data | undefined>;
// 보내지 않은 글입니다. 다른 단계에 다녀와도 남도록 GoalApp이 갖고 있습니다.
export type Drafts = {
  goals: string;
  work: string;
  reference?: string;
  // 고치는 목표나 줄 하나입니다. 더하는 줄의 id는 +와 자리입니다.
  fix?: { id: string; text?: string; goal?: Partial<Goal> };
};

const DIRECTIONS: Goal["direction"][] = ["이상", "초과", "이하", "미만"];
const KINDS: Goal["kind"][] = ["도달할 값", "줄인 양", "늘린 양"];
const TEXT_FIELDS = [
  { field: "name", label: "이름", max: 100 },
  { field: "baseline", label: "기준값(숫자만)", max: 20 },
  { field: "target", label: "목표값(숫자만)", max: 20 },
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
        aria-invalid={over > 0 || undefined}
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

// 앱이 확인하지 못한 목표를 묻는 한 줄입니다. 물을 것이 없으면 보이지 않습니다.
export function GoalGuess({
  goal,
  paused,
  onConfirm,
  onFix,
}: {
  goal: Goal;
  paused: boolean;
  onConfirm: (body: Body) => void;
  // 고치기 버튼이 가까이에 이미 있으면 주지 않습니다.
  onFix?: () => void;
}) {
  const text = guessText(goal);
  if (!text) return null;
  const confirmed = goal.target ? "맞습니다" : "수치 없는 목표입니다";
  return (
    <p className="goal-guess">
      {text}
      {onFix && (
        <button
          className="goal-plain"
          aria-label={`고치기: ${goal.name}`}
          disabled={paused}
          onClick={onFix}
        >
          고치기
        </button>
      )}
      <button
        className="goal-plain"
        aria-label={`${confirmed}: ${goal.name}`}
        disabled={paused}
        // 기다리는 동안 목표가 바뀌어도 화면에서 본 값을 확인합니다.
        onClick={() =>
          onConfirm(editGoal(goal.id, { ...goal, guessed: false }))
        }
      >
        {confirmed}
      </button>
    </p>
  );
}

export function GoalForm({
  goal,
  changed,
  paused,
  onChange,
  onSubmit,
  onUp,
  onRemove,
  onClose,
}: {
  goal: Goal;
  changed: Partial<Goal>;
  paused: boolean;
  onChange: (changed: Partial<Goal>) => void;
  onSubmit: (changed: Partial<Goal>, refuse: Refuse) => void;
  // 할 수 없는 자리이면 주지 않습니다.
  onUp?: () => void;
  onRemove?: () => void;
  onClose: () => void;
}) {
  const now = { ...goal, ...changed };
  const [refused, setRefused] = useState("");
  const form = useRef<HTMLDivElement>(null);
  const reasonId = useId();
  const wrong = refusedField(refused);
  // 까닭이 그려진 뒤에 옮겨야 화면 읽기 프로그램이 칸과 까닭을 함께 읽습니다.
  useEffect(() => {
    if (refused) focusIn(form.current, "[aria-invalid]");
  }, [refused]);
  function refuse(reason: string) {
    if (!form.current) return false;
    setRefused(reason);
    return true;
  }
  // 읽지 못한 목표값이 아직 비어 있으면 계속 묻습니다.
  const guessed = goal.guessed && !goal.target && !now.target.trim();
  return (
    <div className="goal-form" ref={form}>
      {TEXT_FIELDS.map(({ field, label, max }) => (
        <label
          className={field === "name" ? "goal-field goal-wide" : "goal-field"}
          key={field}
        >
          <small className="goal-hint">{label}</small>
          <input
            className="goal-input"
            aria-invalid={field === wrong || undefined}
            aria-describedby={field === wrong ? reasonId : undefined}
            value={now[field]}
            maxLength={max}
            autoFocus={field === (goal.guessed ? "target" : "name")}
            readOnly={paused}
            onChange={(event) => {
              if (field === wrong) setRefused("");
              onChange({ ...changed, [field]: event.target.value });
            }}
          />
        </label>
      ))}
      {CHOICE_FIELDS.map(({ field, label, options }) => (
        <label className="goal-field" key={field}>
          <small className="goal-hint">{label}</small>
          <select
            className="goal-input"
            value={now[field]}
            disabled={paused}
            onChange={(event) =>
              onChange({ ...changed, [field]: event.target.value })
            }
          >
            {options.map((option) => (
              <option key={option}>{option}</option>
            ))}
          </select>
        </label>
      ))}
      {refused && (
        <p className="goal-alert goal-wide" id={reasonId} role="alert">
          {refused}
        </p>
      )}
      <div className="goal-form-actions">
        {onRemove && (
          <button className="goal-plain" disabled={paused} onClick={onRemove}>
            목표 지우기
          </button>
        )}
        {onUp && (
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
          onClick={() => {
            setRefused("");
            onSubmit({ ...changed, guessed }, refuse);
          }}
        >
          고친 내용 반영
        </button>
      </div>
    </div>
  );
}

function LineForm({
  label,
  text,
  paused,
  onChange,
  onSubmit,
  onRemove,
  onClose,
}: {
  label: string;
  text: string;
  paused: boolean;
  onChange: (text: string) => void;
  onSubmit: (text: string) => void;
  onRemove?: () => void;
  onClose: () => void;
}) {
  return (
    <div className="goal-line-form">
      <PasteField
        label={label}
        value={text}
        rows={2}
        limit={MAX_LINE}
        busy={paused}
        autoFocus
        onChange={onChange}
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
          disabled={paused || !text.trim() || text.length > MAX_LINE}
          onClick={() => onSubmit(text.trim())}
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
  text,
  onEdit,
  onText,
  onChange,
  onMove,
}: {
  lines: WorkLine[];
  goals: Goal[];
  work: string;
  asking?: boolean;
  paused: boolean;
  editing: string;
  // 고치던 글입니다. 아직 고치지 않았으면 없습니다.
  text?: string;
  onEdit: (id: string) => void;
  onText: (text: string) => void;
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
              text={text ?? line.text}
              paused={paused}
              onChange={onText}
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
  saved,
  text,
  unsent,
  paused,
  onChange,
  onSend,
}: {
  saved: string;
  text: string;
  unsent: boolean;
  paused: boolean;
  onChange: (text?: string) => void;
  onSend: (text: string) => Promise<unknown>;
}) {
  // 적던 글이 있으면 열어 두고, 그 뒤에는 사용자가 접을 때까지 그대로 둡니다.
  const [open, setOpen] = useState(unsent);
  async function submit(sent: string) {
    if (await onSend(sent)) onChange(undefined);
  }
  return (
    <details
      className="goal-scope"
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary className="goal-summary">
        1차 의견 붙여넣기(참고용){saved && " · 넣었습니다"}
      </summary>
      <p className="goal-text">
        참고로만 보여 주며 초안의 근거로 쓰지 않습니다. 넣으면 평가 단계를 바꿀 수
        없습니다.
      </p>
      <PasteField
        label="1차 의견"
        value={text}
        rows={3}
        busy={paused}
        onChange={onChange}
      />
      <div className="goal-form-actions">
        {saved && (
          <button
            className="goal-plain"
            disabled={paused}
            onClick={() => void submit("")}
          >
            1차 의견 지우기
          </button>
        )}
        <button
          className="goal-second"
          disabled={paused || !unsent || !text.trim() || text.length > MAX_TEXT}
          onClick={() => void submit(text.trim())}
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
  unsent,
  onSorted,
  busy,
  expired,
  onDraft,
  send,
  onWrite,
  onReview,
}: {
  data: Data;
  goalsOnly: boolean;
  drafts: Drafts;
  // 이 목표의 카드에 보내지 않은 글이 있는지입니다.
  unsent: (goalId: string) => boolean;
  // 지워진다고 안내한 카드들입니다. 거기에 적던 글을 비웁니다.
  onSorted: (goalIds: string[]) => void;
  busy: boolean;
  expired: boolean;
  onDraft: (changed: Partial<Drafts>) => void;
  send: Send;
  onWrite: () => void;
  // 목표만 적다가 리뷰 쓰기로 바꿉니다.
  onReview: () => void;
}) {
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

  // 고치는 목표나 줄의 id입니다. 적던 글이 사라지지 않게 한 번에 하나만 엽니다.
  // 그사이 없어진 것은 열 칸이 없으므로 다른 고치기를 막지 않습니다.
  const { fix } = drafts;
  const editable = [...goals, ...lines].map(({ id }) => id);
  const editing =
    fix && editable.includes(fix.id.replace(/^\+/, "")) ? fix.id : "";
  const edit = (id: string) => onDraft({ fix: id ? { id } : undefined });
  const saved = data.review.reference ?? "";
  const reference = drafts.reference ?? saved;
  const opinionUnsent = secondReview && reference.trim() !== saved.trim();
  // 목표만 적는 화면에 적어 둔 목표가 있어 리뷰 쓰기로 넘어갈 수 있습니다.
  const canReview = goalsOnly && goals.length > 0;
  const goalsUnsent = Boolean(drafts.goals.trim() || editing);
  const hint = [
    editing && "고치던 내용을 반영하거나 취소해 주세요.",
    opinionUnsent && "적던 1차 의견을 넣거나 지워 주세요.",
    !goalsOnly &&
      primary.act === "write" &&
      groups.ask.length > 0 &&
      "어느 목표인지 고르지 않은 줄이 있습니다.",
    !goals.length &&
      lines.length > 0 &&
      !drafts.goals.trim() &&
      !drafts.work.trim() &&
      "목표를 하나 이상 적어 주세요.",
    canReview &&
      drafts.goals.trim() &&
      "적던 목표를 정리하거나 지워 주세요.",
  ]
    .filter(Boolean)
    .join(" ");

  async function organize() {
    // 목표 없이 먼저 정리한 한 일은 목표를 적은 뒤 저절로 한 번 더 나눕니다.
    const sorted = drafts.goals.trim() ? resortText(data) : "";
    const commands = organizeCommands(
      drafts.goals,
      goalsOnly ? "" : drafts.work.trim() ? drafts.work : sorted,
    );
    const places = [OFF_GOAL, ...goals.map(({ id }) => id)];
    const drops =
      commands.some(({ op }) => op === "sort") &&
      (sortReplacesText(data) || places.some(unsent));
    if (drops && !confirm(askBeforeSort(work))) return;
    // 성공한 칸만 비우고 접습니다. 실패한 칸의 글은 그대로 둡니다.
    await send(commands, ({ op }) => {
      if (op === "goals_read") {
        onDraft({ goals: "" });
        add(false);
      } else {
        onDraft({ work: "" });
        repeat(false);
        if (drops) onSorted(places);
      }
    });
  }
  async function copy() {
    setCopied({ text: goalsText, ok: await copyText(goalsText) });
  }
  // 보내도 되는지입니다. 목표 외 업무에 쓴 글이 지워지면 먼저 묻습니다.
  function maySend(body: Body) {
    const dropsText =
      emptiesOffGoal(data, body) && (hasText(data, OFF_GOAL, isTouched) || unsent(OFF_GOAL));
    return !dropsText || confirm(ASK_BEFORE_DROP);
  }
  async function change(body: Body, refuse?: Refuse) {
    if (!maySend(body)) return;
    if (await send([body], undefined, undefined, refuse)) edit("");
  }
  function remove(goal: Goal) {
    if (
      (hasText(data, goal.id) || unsent(goal.id)) &&
      !confirm(askBeforeRemove(goal.name, work))
    )
      return;
    void change(removeGoal(goal.id));
  }
  const lineProps = {
    goals,
    work,
    paused,
    editing,
    text: fix?.text,
    onEdit: edit,
    onText: (text: string) => onDraft({ fix: { id: editing, text } }),
    onChange: (body: Body) => void change(body),
    onMove: (body: Body) => {
      if (maySend(body)) void send([body]);
    },
  };

  return (
    <section className="goal-card">
      <h1 className="goal-title" tabIndex={-1}>
        {goalsOnly ? "올해 목표 적기" : "목표와 한 일"}
      </h1>
      {groups.ask.length > 0 && (
        <div className="goal-ask">
          <h2 className="goal-legend">
            {goals.length
              ? "목표와 연결되지 않은 일입니다. 맞는 목표를 골라 주세요"
              : "먼저 목표를 적어 주세요"}
          </h2>
          {goals.length > 0 && (
            <small className="goal-hint">
              목표와 관계없는 일은 목표 외 업무를, 쓰지 않을 일은 쓰지 않음을 고르세요.
            </small>
          )}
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
                  <span className="goal-goal-name" tabIndex={-1}>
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
                    changed={fix?.goal ?? {}}
                    paused={paused}
                    onChange={(changed) =>
                      onDraft({ fix: { id: goal.id, goal: changed } })
                    }
                    onSubmit={(changed, refuse) =>
                      void change(editGoal(goal.id, changed), refuse)
                    }
                    onUp={
                      index > 0
                        ? () => void send([moveGoalUp(goal.id)])
                        : undefined
                    }
                    onRemove={() => remove(goal)}
                    onClose={() => edit("")}
                  />
                ) : (
                  <GoalGuess
                    goal={goal}
                    paused={paused}
                    onConfirm={(body) => void send([body])}
                  />
                )}
                <Lines {...lineProps} lines={placed} />
                {!goalsOnly &&
                  (editing === `+${goal.id}` ? (
                    <LineForm
                      label={`${work} 더하기`}
                      text={fix?.text ?? ""}
                      paused={paused}
                      onChange={lineProps.onText}
                      onSubmit={(text) => void change(addLine(goal.id, text))}
                      onClose={() => edit("")}
                    />
                  ) : (
                    <button
                      className="goal-plain goal-add"
                      aria-label={`${work} 더하기: ${goal.name}`}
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
          hint={[
            goals.length < MAX_GOALS
              ? `한 줄에 하나씩, ${MAX_GOALS - goals.length}개까지 적어 주세요.`
              : `목표는 ${MAX_GOALS}개까지 적을 수 있습니다.`,
            !goals.length &&
              `목표를 모르면 ${downward ? "피평가자가 " : ""}맡은 업무 이름을 적어도 됩니다.`,
          ]
            .filter(Boolean)
            .join(" ")}
          value={drafts.goals}
          rows={6}
          placeholder="예) 월 마감 처리 시간 3시간에서 2시간 이하로 줄이기"
          busy={busy}
          autoFocus={adding}
          onChange={(text) => onDraft({ goals: text })}
        />
      )}
      {workField ? (
        <PasteField
          label={downward ? "직접 보거나 확인한 일" : "한 일"}
          hint={`한 줄에 하나씩 적어 주세요. ${
            lines.length
              ? "정리하면 지금 나눈 줄이 모두 새 글로 바뀝니다."
              : "없으면 비워 두고 나중에 하나씩 더해도 됩니다."
          }`}
          value={drafts.work}
          rows={6}
          placeholder={
            downward
              ? "예) 피평가자가 점검표를 만들어 월 마감을 2.5시간에 끝냄"
              : "예) 점검표를 만들어 월 마감을 2.5시간에 끝냄"
          }
          busy={busy}
          autoFocus={again}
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
          saved={saved}
          text={reference}
          unsent={opinionUnsent}
          paused={paused}
          onChange={(text) => onDraft({ reference: text })}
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
      {canReview && (
        <p className="goal-guide">
          목표는 1시간 동안 쓰지 않으면 지워집니다. 지금 복사해 두었다가 평가하는 날
          여기에 붙여넣으세요.
        </p>
      )}
      {canReview && (
        <p className="goal-hint goal-review-note">
          팀원의 셀프 평가로 이어집니다. 직책자이거나 하향 평가를 쓰려면 목표를 복사하고 새로 시작하세요.
        </p>
      )}
      {tried && !copied.ok && (
        <CopyFallback text={goalsText} rows={goals.length + 1} />
      )}
      <div className="goal-actions">
        <Live className="goal-copied">
          {tried && copied.ok && "목표를 복사했습니다."}
        </Live>
        <Live className="goal-hint">{hint}</Live>
        {canReview && (
          <button
            className="goal-plain"
            disabled={paused || goalsUnsent}
            onClick={onReview}
          >
            이 목표로 리뷰 쓰기
          </button>
        )}
        <button
          className="goal-primary"
          disabled={
            primary.disabled ||
            Boolean(editing) ||
            opinionUnsent ||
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
