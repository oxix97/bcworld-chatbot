import { useEffect, useRef, useState } from "react";
import {
  request,
  RequestPending,
  SessionExpired,
  type Data,
} from "../api";
import { ResponseTime } from "../responseTime";
import { CardStep } from "./CardStep";
import { chips } from "./chips";
import { CompetencyStep } from "./CompetencyStep";
import {
  hasUnsent,
  losesText,
  unsentTexts,
  type ChangeDraft,
  type EntryDraft,
} from "./EntryParts";
import { useExpiry } from "./expiry";
import { FinishStep } from "./FinishStep";
import { GoalsStep, type Body, type Drafts, type Refuse } from "./GoalsStep";
import { useKeepFocus } from "./keepFocus";
import {
  addNotice,
  autoCommand,
  busyText,
  cardKeys,
  changeNotice,
  defaultChoice,
  goneNotice,
  isGoalsOnly,
  isOldServer,
  isReplaced,
  isSettled,
  keyOfGoal,
  nextCard,
  reachable,
  refusedText,
  LIST_KEY,
  startCommands,
  started,
  STEPS,
  stepOf,
  toAnalyze,
  type StartChoice,
  type Step,
} from "./model";
import { createQueue, refillAnalyses, sendInOrder, type Job } from "./queue";
import { StartStep } from "./StartStep";
import "./goal.css";

const RESET = { op: "reset" };
const NO_DRAFTS: Drafts = { goals: "", work: "" };

// 새로고침해도 이어야 하는 표시만 브라우저에 둡니다. 적은 글은 두지 않습니다.
// goals-only는 '올해 목표 적기'를 골랐다는 것이고, writing은 쓰던 리뷰가 있다는 것이고, 나머지는 저절로 보내는 명령을 이미 보냈다는 것입니다.
type Mark = "goals-only" | "writing" | "linked" | "summarized";
// 브라우저가 막았으면 새로고침하기 전까지만 기억합니다.
const marks = new Set<Mark>();
function mark(name: Mark, on: boolean) {
  if (on) marks.add(name);
  else marks.delete(name);
  try {
    if (on) sessionStorage.setItem(`goal-${name}`, "1");
    else sessionStorage.removeItem(`goal-${name}`);
  } catch {
    // marks에는 남습니다.
  }
}
function marked(name: Mark) {
  if (marks.has(name)) return true;
  try {
    return sessionStorage.getItem(`goal-${name}`) === "1";
  } catch {
    return false;
  }
}
function forgetSent() {
  mark("linked", false);
  mark("summarized", false);
}

// 카드를 쓰는 단계부터 남은 분석을 보냅니다. 줄을 나누는 동안에는 보내지 않습니다.
const analyzes = (step: Step) => step !== "start" && step !== "goals";

export function GoalApp() {
  const [data, set] = useState<Data>();
  const [step, show] = useState<Step>("start");
  const [choice, choose] = useState<StartChoice>();
  const [notice, msg] = useState("");
  // 안내를 마지막으로 지운 뒤에 다시 봐야 하게 된 항목입니다. 응답이 이어지면 더하지 않고 새로 씁니다.
  const [changes, change] = useState("");
  const base = useRef<Data>(undefined);
  // 보낸 요청이 하는 일입니다. 비었으면 기다리는 요청이 없습니다.
  const [doing, lock] = useState("");
  const busy = Boolean(doing);
  const [expired, expire] = useState(false);
  // 정리하기 전의 글입니다. 다른 단계에 다녀와도 남도록 여기에 둡니다.
  const [drafts, draft] = useState(NO_DRAFTS);
  // 항목마다 보내지 않은 글입니다. 성과는 목표 순서가 바뀌어도 따라가도록 목표 id로 둡니다.
  const [writing, write] = useState<Record<string, EntryDraft>>({});
  const [opened, setOpened] = useState<string>();
  const [failed, setFailed] = useState<ReadonlyMap<string, string>>(new Map());
  // 다른 리뷰로 바뀌어 갈 곳이 없어진 글입니다.
  const [rescued, rescue] = useState("");
  const latest = useRef<Data>(undefined);
  // 기다리는 동안 바뀔 수 있는 값입니다. 큐는 처음 만든 run을 계속 써서 상태를 보지 못합니다.
  const now = useRef({ step: "start" as Step, failed, opened, unsent: "", leaving: false });
  now.current.unsent = unsentTexts(drafts, writing);
  now.current.leaving =
    Boolean(rescued) || Boolean(data && losesText(data, drafts, writing));
  // 서버의 리뷰와 보내지 않은 글 가운데 만료되면 잃을 것이 있는지입니다.
  const holdsText = () => started(latest.current!) || now.current.leaving;
  const { warning, keep } = useExpiry(data, expired, holdsText, endReview, () =>
    tell("1시간 더 쓸 수 있습니다."),
  );
  // 안내 상자는 하나만 둡니다. 경고 중에 누른 버튼이 실패한 까닭도 함께 보입니다.
  const told = [warning, notice, changes].filter(Boolean).join("\n");
  const page = useRef<HTMLElement>(null);
  useKeepFocus(page, busy, told);
  const answers = useRef(
    new Map<Job, { done: (data?: Data) => void; refuse?: Refuse }>(),
  );
  const [queue] = useState(() => createQueue(run));

  function store(next: Data) {
    latest.current = next;
    base.current ??= next;
    mark("writing", started(next));
    set(next);
  }
  function fail(change: (failed: Map<string, string>) => void) {
    const next = new Map(now.current.failed);
    change(next);
    now.current.failed = next;
    setFailed(next);
  }
  // 줄, 목표, 실적이 바뀌면 기다리던 분석은 옛 내용의 것이라 마지막 응답으로 다시 채웁니다.
  function refill() {
    const data = latest.current;
    if (!data || !analyzes(now.current.step)) return queue.dropAnalyses();
    refillAnalyses(queue, {
      ...data,
      pending_analysis: toAnalyze(data, now.current.failed),
    });
  }
  const tell = (text?: string) => msg((now) => addNotice(now, text));
  function clear() {
    msg("");
    change("");
    base.current = latest.current;
  }
  // 만료됐습니다. 잃을 글이 없으면 말없이 새 리뷰를 엽니다.
  function endReview(reason: string) {
    if (!holdsText()) return open();
    expire(true);
    queue.dropAnalyses();
    clear();
    tell(reason);
  }
  // 다른 탭에서 새로 시작했습니다. 쓰던 글은 잃지 않게 따로 보여 주고 이 리뷰의 단계로 갑니다.
  function moveToReplaced(next: Data) {
    queue.dropAnalyses();
    // 앞서 남겨 둔 글도 사용자가 지울 때까지 둡니다.
    const { unsent } = now.current;
    rescue((kept) => [kept, unsent].filter(Boolean).join("\n\n"));
    write({});
    draft(({ goals, work }) => ({ goals, work }));
    choose(undefined);
    mark("goals-only", false);
    // 누르지 않은 명령이 다른 리뷰로 가지 않게 합니다. 화면에 버튼이 남습니다.
    mark("linked", true);
    mark("summarized", true);
    go(stepOf(next));
    msg(
      "다른 탭에서 리뷰를 새로 시작해 여기서 쓰던 리뷰는 이어 쓸 수 없습니다. 지금 있는 리뷰를 보여 줍니다.",
    );
  }
  async function run(job: Job) {
    const answer = answers.current.get(job);
    answers.current.delete(job);
    const { key } = job;
    const waits = () => toAnalyze(latest.current!, now.current.failed).includes(key);
    // 앞의 분석이 이미 끝낸 카드입니다.
    if (job.kind === "analyze" && !waits()) return;
    try {
      // 기다리는 동안 응답이 바뀌었을 수 있어 보내기 직전에 만듭니다.
      const body =
        typeof job.body === "function" ? job.body(latest.current) : job.body;
      const next = await request(job.body === RESET ? "DELETE" : "POST", {
        key,
        text: "",
        source: "",
        ...body,
      });
      const op = "op" in body ? body.op : "";
      // 목표를 고치거나 지우는 명령은 목표를 모두 바꿀 수 있습니다.
      const replaced =
        !["reset", "goals", "goals_read"].includes(String(op)) &&
        isReplaced(latest.current, next);
      store(next);
      if (replaced) {
        moveToReplaced(next);
        answer?.done();
        return;
      }
      tell(next.notice);
      change(changeNotice(base.current!, next, op === "revise" ? key : undefined));
      if (job.kind === "analyze") {
        if (waits())
          fail((map) => map.set(key, "한 일을 끝까지 정리하지 못했습니다."));
      } else {
        // 실적을 고쳤으면 실패했던 카드도 다시 분석합니다.
        if (op === "actual") fail((map) => map.delete(key));
        refill();
      }
      answer?.done(next);
    } catch (err) {
      if (err instanceof SessionExpired) {
        endReview(err.message);
        return answer?.done();
      }
      if (job.kind === "analyze") {
        // 다른 카드를 쓰는 중일 수 있어 실패한 카드에만 알립니다.
        fail((map) => map.set(key, (err as Error).message));
        return;
      }
      const refuse = answer?.refuse;
      const reason = (err as Error).message;
      if (!refuse?.(reason)) tell(refusedText(latest.current!, key, job.body, reason));
      answer?.done();
    }
  }
  // 사용자의 요청을 차례로 보냅니다. 실패하면 안내를 띄우고 멈추고 undefined를 돌려줍니다.
  async function send<T extends Body>(
    bodies: T[],
    sent?: (body: T) => void,
    key?: string,
    refuse?: Refuse,
  ): Promise<Data | undefined> {
    clear();
    return deliver(bodies, sent, key, refuse);
  }
  async function deliver<T extends Body>(
    bodies: T[],
    sent?: (body: T) => void,
    key = LIST_KEY,
    refuse?: Refuse,
  ): Promise<Data | undefined> {
    const last = await sendInOrder(
      bodies,
      (body) =>
        new Promise<Data | undefined>((done) => {
          lock(busyText(body));
          const job: Job = { kind: "user", key, body };
          answers.current.set(job, { done, refuse });
          queue.push(job);
        }),
      sent,
    );
    lock("");
    return last;
  }
  function top() {
    window.scrollTo(0, 0);
    // 그대로 옮기면 제목이 위에 붙은 단계 표시줄에 가립니다.
    page.current?.focus({ preventScroll: true });
  }
  // 지난 안내는 지웁니다. 방금 보낸 명령의 안내를 들고 갈 때만 남깁니다.
  function go(next: Step, keepNotice = false) {
    // 만료됐으면 어느 단계에서나 막힌 까닭이 보여야 합니다.
    if (!keepNotice && !expired) clear();
    enter(next);
    top();
  }
  function keepOpened(goalId?: string) {
    now.current.opened = goalId;
    setOpened(goalId);
  }
  function enter(next: Step) {
    const data = latest.current!;
    show(next);
    now.current.step = next;
    if (next === "cards") {
      const keys = cardKeys(data);
      const key =
        keyOfGoal(data, now.current.opened) ??
        keys.find((name) => !isSettled(data.review.entries[name])) ??
        keys[0];
      keepOpened(data.cards?.[key]?.goal_id);
      // 다시 들어오면 실패했던 카드도 한 번 더 보냅니다.
      fail((map) => map.clear());
    }
    if (expired) return;
    // 저절로 보내는 명령은 실패해도 되풀이하지 않습니다. 화면에 버튼이 남습니다.
    const command = autoCommand(data, next);
    if (command && !marked(command.name)) {
      mark(command.name, true);
      // 앞서 확정할 때 받은 안내를 지우지 않습니다.
      void deliver([command.body], undefined, command.key);
    }
    refill();
  }

  const reopening = useRef<number>(undefined);
  function open() {
    request()
      .then((opened) => {
        if (isOldServer(opened)) return window.location.replace("?ui=old");
        msg(goneNotice(opened, marked("writing")));
        store(opened);
        // 다른 리뷰에서 남은 표시입니다.
        if (!started(opened)) forgetSent();
        enter(stepOf(opened));
      })
      .catch((err) => {
        msg(err.message);
        // 처리 중에 새로고침했습니다. 요청이 끝날 때까지 다시 엽니다.
        if (err instanceof RequestPending)
          reopening.current = window.setTimeout(open, 2000);
      });
  }
  useEffect(() => {
    open();
    return () => window.clearTimeout(reopening.current);
  }, []);

  // 보내지 않은 글은 이 화면에만 있습니다. 새로고침하거나 닫기 전에 브라우저가 묻게 합니다.
  useEffect(() => {
    const ask = (event: BeforeUnloadEvent) => {
      if (now.current.leaving) event.preventDefault();
    };
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, []);

  if (!data) return <p className="goal-loading">{notice || "리뷰 준비 중…"}</p>;
  const chosen = choice ?? defaultChoice(data, marked("goals-only"));
  const goalsOnly = isGoalsOnly(data, chosen);

  async function start() {
    const commands = startCommands(data!, chosen);
    if (commands.length && !(await send(commands))) return;
    choose(chosen);
    mark("goals-only", chosen.goalsOnly);
    go("goals", true);
  }
  async function reset() {
    if (!confirm("지금까지 쓴 내용이 모두 지워집니다. 새로 시작할까요?")) return;
    queue.dropAnalyses();
    if (!(await send([RESET]))) return;
    expire(false);
    mark("goals-only", false);
    forgetSent();
    choose(undefined);
    draft(NO_DRAFTS);
    write({});
    keepOpened(undefined);
    go("start");
  }

  const cardKey = keyOfGoal(data, opened) ?? cardKeys(data)[0];
  const cardId = data.cards?.[cardKey]?.goal_id ?? "";
  function openCard(key: string) {
    keepOpened(latest.current!.cards![key].goal_id);
    top();
  }
  function next(keepNotice = false) {
    const key = nextCard(latest.current!, cardKey);
    if (key) openCard(key);
    else go("competencies", keepNotice);
  }

  const changeDraft = (id: string, change: Parameters<ChangeDraft>[0]) =>
    write((all) => ({ ...all, [id]: change(all[id] ?? {}) }));

  // 카드가 없으면 목표부터 적어야 합니다.
  const shown = step === "cards" && !cardKey ? "goals" : step;
  // 올해 목표 적기는 목표를 복사하면 끝납니다.
  const steps = reachable(data).filter(
    (name) => !goalsOnly || name === "start" || name === "goals",
  );
  return (
    <div className="goal-app">
      {/* nav 태그에는 지금 화면의 왼쪽 목록 모양(style.css)이 걸립니다. */}
      <div className="goal-steps" role="navigation" aria-label="작성 단계">
        <ol className="goal-track">
          {STEPS.map(({ step: name, label }, index) => (
            <li className="goal-step" key={name}>
              <button
                className="goal-step-button"
                aria-current={name === shown ? "step" : undefined}
                disabled={busy || (name !== shown && !steps.includes(name))}
                onClick={() => go(name)}
              >
                <b className="goal-step-number">{index + 1}</b>
                <span className="goal-step-label">{label}</span>
              </button>
            </li>
          ))}
        </ol>
      </div>
      <main className="goal-page" ref={page} tabIndex={-1}>
        {/* 상자는 늘 두고 글만 바꿉니다. 까닭은 Live.tsx에 있습니다. */}
        <div className="goal-messages">
          <div role="alert">
            {told && <p className="goal-alert">{told}</p>}
          </div>
          {/* 만료되면 막힌 까닭이 여기에만 나옵니다. */}
          {told && !expired && (
            <button
              className={`goal-plain goal-close${warning ? " goal-extend" : ""}`}
              aria-label={warning ? undefined : "안내 닫기"}
              onClick={warning ? keep : clear}
            >
              {warning ? "계속 쓰기" : "닫기"}
            </button>
          )}
          <div role="status">
            {busy && <p className="goal-status">{doing}</p>}
          </div>
        </div>
        {rescued && (
          <div className="goal-alert">
            <label className="goal-field">
              보내지 않은 글입니다. 필요하면 골라서 복사해 두세요.
              <textarea className="goal-input" rows={5} readOnly value={rescued} />
            </label>
            <button className="goal-second" onClick={() => rescue("")}>
              지우기
            </button>
          </div>
        )}
        {shown === "start" ? (
          <StartStep
            data={data}
            choice={chosen}
            busy={busy}
            expired={expired}
            onChoose={choose}
            onStart={start}
            onContinue={() => go(stepOf(data))}
            onReset={reset}
          />
        ) : shown === "goals" ? (
          <GoalsStep
            data={data}
            goalsOnly={goalsOnly}
            drafts={drafts}
            unsent={(goalId) => hasUnsent(writing, goalId)}
            onSorted={(ids) =>
              ids.forEach((id) => changeDraft(id, ({ goal }) => ({ goal })))
            }
            busy={busy}
            expired={expired}
            onDraft={(changed) => draft((now) => ({ ...now, ...changed }))}
            send={send}
            onWrite={() => go("cards")}
            onReview={() => {
              choose({ ...chosen, goalsOnly: false });
              mark("goals-only", false);
            }}
          />
        ) : shown === "cards" ? (
          <CardStep
            key={cardId}
            data={data}
            cardKey={cardKey}
            failed={failed}
            draft={writing[cardId] ?? {}}
            busy={busy}
            expired={expired}
            chips={chips}
            onDraft={(change) => changeDraft(cardId, change)}
            onOpen={openCard}
            onRetry={() => {
              fail((map) => map.delete(cardKey));
              refill();
            }}
            onSettle={async (body, refuse) => {
              const done = await send([body], undefined, cardKey, refuse);
              // 기다리는 동안 다른 카드로 옮겼으면 그대로 둡니다.
              if (done && now.current.opened === cardId) next(true);
            }}
            onNext={() => next()}
            onLines={() => go("goals")}
            send={send}
          />
        ) : shown === "competencies" ? (
          <CompetencyStep
            data={data}
            drafts={writing}
            busy={busy}
            expired={expired}
            chips={chips}
            onDraft={changeDraft}
            onCards={() => go("cards")}
            onFinish={(keepNotice) => go("finish", keepNotice)}
            send={send}
          />
        ) : (
          <FinishStep
            data={data}
            drafts={writing}
            busy={busy}
            expired={expired}
            onDraft={changeDraft}
            onGo={(key) => {
              const goalId = data.cards?.[key]?.goal_id;
              if (goalId) keepOpened(goalId);
              go(goalId ? "cards" : "competencies");
            }}
            send={send}
          />
        )}
        {data.provider !== "mock" && (
          <div className="goal-time">
            <ResponseTime />
          </div>
        )}
      </main>
    </div>
  );
}
