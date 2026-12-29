// 임시 기능(#309): 답변이 나오기까지 걸린 시간을 모델 이름 옆에 보입니다. 2027-01-11 주의 직원 테스트 전에 지웁니다.
// 지울 곳: 이 파일과 responseTime.test.tsx, api.ts의 timed, main.tsx의 <ResponseTime />, style.css의 responseTime 묶음,
// api.test.ts와 test_provider_ui.py의 확인, README의 개발 주소 설명
import { useSyncExternalStore } from "react";

// 실제 AI를 부르는 명령만 잽니다.
const TIMED = ["chat", "import", "analyze", "feedback", "revise", "overall"];
type Timing = { start: number; end?: number; failed?: boolean };

let state = { timings: [] as Timing[], now: 0 };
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

export async function timed<T>(
  body: object | undefined,
  send: () => Promise<T>,
): Promise<T> {
  if (!TIMED.includes((body as { op?: string } | undefined)?.op ?? ""))
    return send();
  const timing: Timing = { start: performance.now() };
  update([...state.timings, timing]);
  const timer = setInterval(() => update(state.timings), 100);
  let failed = true;
  try {
    const result = await send();
    failed = false;
    return result;
  } finally {
    clearInterval(timer);
    const done = { ...timing, end: performance.now(), failed };
    update(state.timings.map((item) => (item === timing ? done : item)));
  }
}

// 총 시간은 화면을 연 뒤 AI 답변을 기다린 시간을 모두 더한 값입니다.
export function ResponseTime() {
  const { timings, now } = useSyncExternalStore(subscribe, snapshot, snapshot);
  const latest = timings.at(-1);
  if (!latest) return null;
  const spent = ({ start, end = now }: Timing) => end - start;
  const seconds = (ms: number) => `${(ms / 1000).toFixed(1)}초`;
  const total = timings.reduce((sum, timing) => sum + spent(timing), 0);
  const failed = latest.failed ? "실패 " : "";
  const waiting = latest.end === undefined ? "…" : "";
  return (
    <div className="responseTime">
      {`⏱ ${failed}${seconds(spent(latest))}${waiting} · 총 ${seconds(total)}`}
    </div>
  );
}
