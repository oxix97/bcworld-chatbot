import type { Data } from "../api";

export type Job = { kind: "user" | "analyze"; key: string; body: object };

// 요청을 하나씩 보냅니다. 사용자의 요청은 기다리는 분석보다 앞에 섭니다.
export function createQueue(run: (job: Job) => Promise<void>) {
  let waiting: Job[] = [];
  let running = false;
  async function drain() {
    if (running) return;
    running = true;
    for (let job = waiting.shift(); job; job = waiting.shift()) {
      try {
        await run(job);
      } catch {
        // 오류는 run이 화면에 알립니다. 남은 요청은 계속 보냅니다.
      }
    }
    running = false;
  }
  return {
    push(job: Job) {
      const analysis = waiting.findIndex(({ kind }) => kind === "analyze");
      if (job.kind === "user" && analysis >= 0) waiting.splice(analysis, 0, job);
      else waiting.push(job);
      void drain();
    },
    dropAnalyses() {
      waiting = waiting.filter(({ kind }) => kind === "user");
    },
    busy: () => running,
  };
}
export type Queue = ReturnType<typeof createQueue>;

// 줄이나 목표가 바뀌면 기다리던 분석은 옛 내용의 것이라, 응답에 남은 분석으로 바꿉니다.
export function refillAnalyses(queue: Queue, data: Data) {
  queue.dropAnalyses();
  for (const key of data.pending_analysis ?? [])
    queue.push({ kind: "analyze", key, body: { op: "analyze" } });
}

// 앞의 요청이 성공했을 때만 다음 것을 보냅니다. 성공한 것은 sent로 하나씩 알립니다.
export async function sendInOrder<T extends object>(
  bodies: T[],
  send: (body: T) => Promise<Data | undefined>,
  sent?: (body: T) => void,
): Promise<Data | undefined> {
  let last: Data | undefined;
  for (const body of bodies) {
    last = await send(body);
    if (!last) return undefined;
    sent?.(body);
  }
  return last;
}
