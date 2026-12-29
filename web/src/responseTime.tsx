// 임시 기능(#309): 답변이 나오기까지 걸린 시간을 모델 이름 옆에 보입니다. 2027-01-11 주의 직원 테스트 전에 지웁니다.
// 지울 곳: 이 파일과 responseTime.test.tsx, api.ts의 timed, main.tsx의 <ResponseTime />, style.css의 responseTime 묶음,
// api.test.ts와 test_provider_ui.py의 확인, README의 개발 주소 설명
import { useSyncExternalStore } from "react";

// 실제 AI를 부르는 명령만 잽니다.
const LABELS: Record<string, string> = {
  chat: "질문 답변",
  import: "메모 정리",
  analyze: "업무 분석",
  feedback: "AI 피드백",
  revise: "수정 요청",
  overall: "종합평가",
};
const MAX_RECORDS = 5;
type Timing = { label: string; start: number; end?: number; failed?: boolean };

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
  const label = LABELS[(body as { op?: string } | undefined)?.op ?? ""];
  if (!label) return send();
  const timing: Timing = { label, start: performance.now() };
  update([timing, ...state.timings].slice(0, MAX_RECORDS));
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

export function ResponseTime() {
  const { timings, now } = useSyncExternalStore(subscribe, snapshot, snapshot);
  if (!timings.length) return null;
  const [latest, ...previous] = timings.map(
    ({ label, start, end, failed }) => {
      const seconds = (((end ?? now) - start) / 1000).toFixed(1);
      return `${label}${failed ? " 실패" : ""} ${seconds}초${end === undefined ? "…" : ""}`;
    },
  );
  return (
    <div className="responseTime">
      <div>{`⏱ ${latest}`}</div>
      {previous.length > 0 && <div>{`이전: ${previous.join(" · ")}`}</div>}
    </div>
  );
}
