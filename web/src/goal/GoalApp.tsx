import { useEffect, useRef, useState } from "react";
import { request, RequestPending, SessionExpired, type Data } from "../api";
import {
  defaultChoice,
  reachable,
  startCommands,
  STEPS,
  stepOf,
  type StartChoice,
  type Step,
} from "./model";
import { createQueue, type Job } from "./queue";
import { StartStep } from "./StartStep";
import "./goal.css";

const RESET = { op: "reset" };

export function GoalApp() {
  const [data, set] = useState<Data>();
  const [step, show] = useState<Step>("start");
  const [choice, choose] = useState<StartChoice>();
  const [notice, msg] = useState("");
  const [busy, lock] = useState(false);
  const [expired, expire] = useState(false);
  const page = useRef<HTMLElement>(null);
  const answers = useRef(new Map<Job, (data?: Data) => void>());
  const [queue] = useState(() => createQueue(run));

  async function run(job: Job) {
    const answer = answers.current.get(job);
    answers.current.delete(job);
    try {
      const next = await request(job.body === RESET ? "DELETE" : "POST", {
        key: job.key,
        text: "",
        source: "",
        ...job.body,
      });
      set(next);
      if (next.notice) msg(next.notice);
      answer?.(next);
    } catch (err) {
      if (err instanceof SessionExpired) {
        expire(true);
        queue.dropAnalyses();
      }
      msg((err as Error).message);
      answer?.();
    }
  }
  // 사용자의 요청을 보내고 응답을 기다립니다. 실패하면 안내를 띄우고 undefined를 돌려줍니다.
  async function send(body: object, key = "성과 1"): Promise<Data | undefined> {
    msg("");
    lock(true);
    const next = await new Promise<Data | undefined>((answer) => {
      const job: Job = { kind: "user", key, body };
      answers.current.set(job, answer);
      queue.push(job);
    });
    lock(false);
    return next;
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
          set(opened);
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
  const chosen = choice ?? defaultChoice(data);

  async function start() {
    for (const command of startCommands(data!, chosen))
      if (!(await send(command))) return;
    choose(chosen);
    go("goals");
  }
  async function reset() {
    if (!confirm("지금까지 쓴 내용이 모두 지워집니다. 새로 시작할까요?")) return;
    queue.dropAnalyses();
    if (!(await send(RESET))) return;
    expire(false);
    choose(undefined);
    go("start");
  }

  const open = reachable(data);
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
