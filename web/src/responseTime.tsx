// 임시 기능(#309): 답변이 나오기까지 걸린 시간을 모델 이름 옆에 보입니다. 2027-01-11 주의 직원 테스트 전에 지웁니다.
// 지울 곳: 이 파일과 responseTime.test.tsx, api.ts의 timed, main.tsx와 goal/GoalApp.tsx의 <ResponseTime />,
// style.css의 responseTime 묶음, goal.css의 .goal-time,
// api.test.ts와 test_provider_ui.py의 확인, README의 개발 주소 설명
import { useState, useSyncExternalStore } from "react";

// 실제 AI를 부르는 명령만 잽니다.
const LABELS: Record<string, string> = {
  chat: "질문 답변",
  import: "메모 정리",
  goals_read: "목표 읽기",
  sort: "한 일 나누기",
  analyze: "업무 분석",
  feedback: "AI 피드백",
  revise: "수정 요청",
  overall: "종합평가",
};
const MAX_ROWS = 10;
// 항목 하나가 아니라 리뷰 전체를 다루는 명령입니다.
const WHOLE = ["import", "goals_read", "sort", "overall"];
type Usage = { elapsed_ms?: number; attempts?: number };
type Timing = {
  name: string;
  start: number;
  end?: number;
  failed?: boolean;
  aiMs?: number;
  calls?: number;
};

let state = { timings: [] as Timing[], now: 0 };
// 바로 앞 응답의 세션 누적값입니다. 요청이 실패하면 얼마나 늘었는지 알 수 없어 비웁니다.
let base: Usage | undefined;
const listeners = new Set<() => void>();
const update = (timings: Timing[]) => {
  state = { timings, now: performance.now() };
  listeners.forEach((listener) => listener());
};
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};
const snapshot = () => state;
// 다른 탭에서 새 리뷰를 시작하면 누적값이 줄어 늘어난 만큼을 알 수 없습니다.
const increase = (after?: number, before?: number) =>
  after === undefined || before === undefined || after < before
    ? undefined
    : after - before;

export async function timed<T>(
  body: object | undefined,
  send: () => Promise<T>,
): Promise<T> {
  const { op = "", key } = (body ?? {}) as { op?: string; key?: string };
  const label = LABELS[op];
  const timing: Timing = {
    name: WHOLE.includes(op) ? label : `${label} · ${key}`,
    start: performance.now(),
  };
  let timer: ReturnType<typeof setInterval> | undefined;
  if (label) {
    update([...state.timings, timing]);
    timer = setInterval(() => update(state.timings), 100);
  }
  const before = base;
  let usage: Usage | undefined;
  let failed = true;
  try {
    const result = await send();
    usage = (result as { usage?: Usage }).usage;
    failed = false;
    return result;
  } finally {
    // 재지 않는 요청의 응답으로도 기준을 맞춥니다.
    base = usage;
    clearInterval(timer);
    const done = {
      ...timing,
      end: performance.now(),
      failed,
      aiMs: increase(usage?.elapsed_ms, before?.elapsed_ms),
      calls: increase(usage?.attempts, before?.attempts),
    };
    if (label)
      update(state.timings.map((item) => (item === timing ? done : item)));
  }
}

const seconds = (ms: number) => `${(ms / 1000).toFixed(1)}초`;
const spent = ({ start, end = state.now }: Timing) => end - start;
const waiting = ({ end }: Timing) => (end === undefined ? "…" : "");

// 총 시간은 화면을 연 뒤 AI 답변을 기다린 시간을 모두 더한 값입니다.
export function ResponseTime() {
  const { timings } = useSyncExternalStore(subscribe, snapshot, snapshot);
  const [open, setOpen] = useState(false);
  const latest = timings.at(-1);
  if (!latest) return null;
  const total = timings.reduce((sum, timing) => sum + spent(timing), 0);
  const failed = latest.failed ? "실패 " : "";
  return (
    <>
      <button
        type="button"
        className="responseTime"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {`⏱ ${failed}${seconds(spent(latest))}${waiting(latest)} · 총 ${seconds(total)}`}
        <span aria-hidden="true">{open ? "▴" : "▾"}</span>
      </button>
      {open && <ResponseTimeTable />}
    </>
  );
}

export function ResponseTimeTable() {
  const { timings } = useSyncExternalStore(subscribe, snapshot, snapshot);
  const shown = timings.slice(-MAX_ROWS);
  const longest = Math.max(1, ...shown.map(spent));
  return (
    <table className="responseTimeTable">
      <thead>
        <tr>
          <th scope="col">작업</th>
          <th scope="col" colSpan={2}>
            걸린 시간
          </th>
          <th scope="col">AI</th>
          <th scope="col">AI 호출</th>
        </tr>
      </thead>
      <tbody>
        {shown.map((timing) => (
          <tr key={timing.start}>
            <th scope="row">{`${timing.name}${timing.failed ? " 실패" : ""}`}</th>
            <td>{`${seconds(spent(timing))}${waiting(timing)}`}</td>
            <td>
              <div
                aria-hidden="true"
                style={{ width: `${(spent(timing) / longest) * 100}%` }}
              />
            </td>
            <td>{timing.aiMs === undefined ? "—" : seconds(timing.aiMs)}</td>
            <td>{timing.calls === undefined ? "—" : `${timing.calls}회`}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
