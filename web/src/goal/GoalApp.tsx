import { useEffect, useRef, useState } from "react";
import {
  joinNotice,
  request,
  RequestPending,
  SessionExpired,
  type Data,
} from "../api";
import { CardStep, type CardDraft, type Chips } from "./CardStep";
import { GoalsStep, type Body, type Drafts } from "./GoalsStep";
import {
  cardKeys,
  defaultChoice,
  isGoalsOnly,
  isSettled,
  nextCard,
  reachable,
  startCommands,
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

// '올해 목표 적기'를 골랐는지만 브라우저에 둡니다. 적은 글은 두지 않습니다.
const GOALS_ONLY = "goal-goals-only";
function keepGoalsOnly(on: boolean) {
  try {
    if (on) sessionStorage.setItem(GOALS_ONLY, "1");
    else sessionStorage.removeItem(GOALS_ONLY);
  } catch {
    // 브라우저가 막았으면 새로고침한 뒤 평가 쓰기로 엽니다.
  }
}
function keptGoalsOnly() {
  try {
    return sessionStorage.getItem(GOALS_ONLY) === "1";
  } catch {
    return false;
  }
}

// 카드를 쓰는 단계부터 남은 분석을 보냅니다. 줄을 나누는 동안에는 보내지 않습니다.
const analyzes = (step: Step) => step !== "start" && step !== "goals";
// 열어 둔 카드입니다. 목표 순서가 바뀌어도 따라가도록 목표 id로 찾습니다.
const keyOfGoal = (data: Data, goalId?: string) =>
  cardKeys(data).find((key) => data.cards![key].goal_id === goalId);

export function GoalApp({ chips }: { chips: Chips }) {
  const [data, set] = useState<Data>();
  const [step, show] = useState<Step>("start");
  const [choice, choose] = useState<StartChoice>();
  const [notice, msg] = useState("");
  const [busy, lock] = useState(false);
  const [expired, expire] = useState(false);
  // 정리하기 전의 글입니다. 다른 단계에 다녀와도 남도록 여기에 둡니다.
  const [drafts, draft] = useState(NO_DRAFTS);
  // 카드마다 보내지 않은 글입니다. 목표 순서가 바뀌어도 따라가도록 목표 id로 둡니다.
  const [writing, write] = useState<Record<string, CardDraft>>({});
  const [opened, setOpened] = useState<string>();
  const [failed, setFailed] = useState<ReadonlyMap<string, string>>(new Map());
  const latest = useRef<Data>(undefined);
  // 기다리는 동안 바뀔 수 있는 값입니다. 큐는 처음 만든 run을 계속 써서 상태를 보지 못합니다.
  const now = useRef({ step: "start" as Step, failed, opened });
  const page = useRef<HTMLElement>(null);
  const answers = useRef(new Map<Job, (data?: Data) => void>());
  const [queue] = useState(() => createQueue(run));

  function store(next: Data) {
    latest.current = next;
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
  const tell = (text?: string) => msg((now) => joinNotice(now, text));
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
      store(next);
      tell(next.notice);
      if (job.kind === "analyze") {
        if (waits())
          fail((map) => map.set(key, "한 일을 끝까지 정리하지 못했습니다."));
      } else {
        // 실적을 고쳤으면 실패했던 카드도 다시 분석합니다.
        if ("op" in body && body.op === "actual") fail((map) => map.delete(key));
        refill();
      }
      answer?.(next);
    } catch (err) {
      if (err instanceof SessionExpired) {
        expire(true);
        queue.dropAnalyses();
      } else if (job.kind === "analyze") {
        // 다른 카드를 쓰는 중일 수 있어 실패한 카드에만 알립니다.
        fail((map) => map.set(key, (err as Error).message));
        return;
      }
      tell((err as Error).message);
      answer?.();
    }
  }
  // 사용자의 요청을 차례로 보냅니다. 실패하면 안내를 띄우고 멈추고 undefined를 돌려줍니다.
  async function send<T extends Body>(
    bodies: T[],
    sent?: (body: T) => void,
    key = "성과 1",
  ): Promise<Data | undefined> {
    msg("");
    lock(true);
    const last = await sendInOrder(
      bodies,
      (body) =>
        new Promise<Data | undefined>((answer) => {
          const job: Job = { kind: "user", key, body };
          answers.current.set(job, answer);
          queue.push(job);
        }),
      sent,
    );
    lock(false);
    return last;
  }
  function top() {
    window.scrollTo(0, 0);
    page.current?.focus();
  }
  function go(next: Step) {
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
    if (!expired) refill();
  }

  useEffect(() => {
    let timer: number | undefined;
    function open() {
      request()
        .then((opened) => {
          msg("");
          store(opened);
          enter(stepOf(opened));
        })
        .catch((err) => {
          msg(err.message);
          // 처리 중에 새로고침했습니다. 요청이 끝날 때까지 다시 엽니다.
          if (err instanceof RequestPending) timer = window.setTimeout(open, 2000);
        });
    }
    open();
    return () => window.clearTimeout(timer);
  }, []);

  if (!data) return <p className="goal-loading">{notice || "리뷰 준비 중…"}</p>;
  const chosen = choice ?? defaultChoice(data, keptGoalsOnly());
  const goalsOnly = isGoalsOnly(data, chosen);

  async function start() {
    const commands = startCommands(data!, chosen);
    if (commands.length && !(await send(commands))) return;
    choose(chosen);
    keepGoalsOnly(chosen.goalsOnly);
    go("goals");
  }
  async function reset() {
    if (!confirm("지금까지 쓴 내용이 모두 지워집니다. 새로 시작할까요?")) return;
    queue.dropAnalyses();
    if (!(await send([RESET]))) return;
    expire(false);
    keepGoalsOnly(false);
    choose(undefined);
    draft(NO_DRAFTS);
    write({});
    go("start");
  }

  const cardKey = keyOfGoal(data, opened) ?? cardKeys(data)[0];
  const cardId = data.cards?.[cardKey]?.goal_id ?? "";
  function openCard(key: string) {
    keepOpened(latest.current!.cards![key].goal_id);
    top();
  }
  function next() {
    const key = nextCard(latest.current!, cardKey);
    if (key) openCard(key);
    else go("competencies");
  }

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
                aria-current={name === step ? "step" : undefined}
                disabled={busy || (name !== step && !steps.includes(name))}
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
        {notice && (
          <p className="goal-alert" role="alert">
            {notice}
          </p>
        )}
        {busy && (
          <p className="goal-status" role="status">
            요청을 처리하고 있습니다…
          </p>
        )}
        {step === "start" ? (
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
        ) : step === "goals" ? (
          <GoalsStep
            data={data}
            goalsOnly={goalsOnly}
            drafts={drafts}
            busy={busy}
            expired={expired}
            onDraft={(changed) => draft((now) => ({ ...now, ...changed }))}
            send={send}
            onWrite={() => go("cards")}
          />
        ) : step === "cards" && cardKey ? (
          <CardStep
            key={cardId}
            data={data}
            cardKey={cardKey}
            failed={failed}
            draft={writing[cardId] ?? {}}
            busy={busy}
            expired={expired}
            chips={chips}
            onDraft={(change) =>
              write((all) => ({ ...all, [cardId]: change(all[cardId] ?? {}) }))
            }
            onOpen={openCard}
            onRetry={() => {
              fail((map) => map.delete(cardKey));
              refill();
            }}
            onSettle={async (body) => {
              const done = await send([body], undefined, cardKey);
              // 기다리는 동안 다른 카드로 옮겼으면 그대로 둡니다.
              if (done && now.current.opened === cardId) next();
            }}
            onNext={next}
            onLines={() => go("goals")}
            send={send}
          />
        ) : (
          <section className="goal-card">
            <h1 className="goal-title">
              {STEPS.find(({ step: name }) => name === step)!.label}
            </h1>
            <p className="goal-text">이 단계의 화면은 아직 만들고 있습니다.</p>
          </section>
        )}
      </main>
    </div>
  );
}
