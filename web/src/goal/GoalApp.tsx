import { useEffect, useRef, useState } from "react";
import {
  joinNotice,
  request,
  RequestPending,
  SessionExpired,
  type Data,
} from "../api";
import { GoalsStep, type Body, type Drafts } from "./GoalsStep";
import {
  defaultChoice,
  isGoalsOnly,
  reachable,
  startCommands,
  STEPS,
  stepOf,
  type StartChoice,
  type Step,
} from "./model";
import { createQueue, sendInOrder, type Job } from "./queue";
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

export function GoalApp() {
  const [data, set] = useState<Data>();
  const [step, show] = useState<Step>("start");
  const [choice, choose] = useState<StartChoice>();
  const [notice, msg] = useState("");
  const [busy, lock] = useState(false);
  const [expired, expire] = useState(false);
  // 정리하기 전의 글입니다. 다른 단계에 다녀와도 남도록 여기에 둡니다.
  const [drafts, draft] = useState(NO_DRAFTS);
  const latest = useRef<Data>(undefined);
  const page = useRef<HTMLElement>(null);
  const answers = useRef(new Map<Job, (data?: Data) => void>());
  const [queue] = useState(() => createQueue(run));

  function store(next: Data) {
    latest.current = next;
    set(next);
  }
  const tell = (text?: string) => msg((now) => joinNotice(now, text));
  async function run(job: Job) {
    const answer = answers.current.get(job);
    answers.current.delete(job);
    try {
      // 기다리는 동안 응답이 바뀌었을 수 있어 보내기 직전에 만듭니다.
      const body =
        typeof job.body === "function" ? job.body(latest.current) : job.body;
      const next = await request(job.body === RESET ? "DELETE" : "POST", {
        key: job.key,
        text: "",
        source: "",
        ...body,
      });
      store(next);
      tell(next.notice);
      answer?.(next);
    } catch (err) {
      if (err instanceof SessionExpired) {
        expire(true);
        queue.dropAnalyses();
      }
      tell((err as Error).message);
      answer?.();
    }
  }
  // 사용자의 요청을 차례로 보냅니다. 실패하면 안내를 띄우고 멈추고 undefined를 돌려줍니다.
  async function send<T extends Body>(
    bodies: T[],
    sent?: (body: T) => void,
  ): Promise<Data | undefined> {
    msg("");
    lock(true);
    const last = await sendInOrder(
      bodies,
      (body) =>
        new Promise<Data | undefined>((answer) => {
          const job: Job = { kind: "user", key: "성과 1", body };
          answers.current.set(job, answer);
          queue.push(job);
        }),
      sent,
    );
    lock(false);
    return last;
  }
  function go(next: Step) {
    show(next);
    window.scrollTo(0, 0);
    page.current?.focus();
  }

  useEffect(() => {
    let timer: number | undefined;
    function open() {
      request()
        .then((opened) => {
          msg("");
          store(opened);
          show(stepOf(opened));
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
    go("start");
  }

  // 올해 목표 적기는 목표를 복사하면 끝납니다.
  const open = reachable(data).filter(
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
                disabled={busy || (name !== step && !open.includes(name))}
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
