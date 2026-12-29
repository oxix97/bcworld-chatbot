import { expect, it, vi } from "vitest";
import { createQueue, refillAnalyses, sendInOrder, type Job } from "./queue";
import { samples } from "./sample";

const analyze = (key: string): Job => ({
  kind: "analyze",
  key,
  body: { op: "analyze" },
});
const user = (key: string): Job => ({ kind: "user", key, body: { op: "chat" } });

// 요청을 하나씩 손으로 끝내며 보낸 순서를 봅니다.
function manual() {
  const sent: string[] = [];
  const ends: { ok: () => void; fail: (err: Error) => void }[] = [];
  const queue = createQueue((job) => {
    sent.push(job.key);
    return new Promise<void>((ok, fail) => ends.push({ ok, fail }));
  });
  const finish = async (err?: Error) => {
    const end = ends.shift()!;
    if (err) end.fail(err);
    else end.ok();
    await new Promise((done) => setTimeout(done));
  };
  return { sent, queue, finish };
}

it("사용자의 답은 남은 분석보다 먼저 보낸다", async () => {
  const { sent, queue, finish } = manual();
  queue.push(analyze("1"));
  queue.push(analyze("2"));
  queue.push(analyze("3"));
  queue.push(user("답 1"));
  queue.push(user("답 2"));
  expect(sent).toEqual(["1"]);
  for (let i = 0; i < 5; i++) await finish();
  expect(sent).toEqual(["1", "답 1", "답 2", "2", "3"]);
});

it("한 요청이 실패해도 다음 요청을 보낸다", async () => {
  const { sent, queue, finish } = manual();
  queue.push(analyze("1"));
  queue.push(analyze("2"));
  await finish(Error("분석 실패"));
  expect(sent).toEqual(["1", "2"]);
  // 보내는 중이면 기다리고, 끝났으면 바로 보냅니다.
  queue.push(analyze("3"));
  expect(sent).toEqual(["1", "2"]);
  await finish();
  await finish();
  queue.push(analyze("4"));
  expect(sent).toEqual(["1", "2", "3", "4"]);
});

it("줄을 바꾸면 기다리던 분석을 버리고 응답의 pending_analysis로 다시 채운다", async () => {
  const { sent, queue, finish } = manual();
  queue.push(analyze("성과 1"));
  queue.push(analyze("성과 2"));
  queue.push(analyze("성과 3"));
  refillAnalyses(queue, {
    ...samples.writing,
    pending_analysis: ["성과 3", "성과 1"],
  });
  for (let i = 0; i < 3; i++) await finish();
  expect(sent).toEqual(["성과 1", "성과 3", "성과 1"]);
});

it("분석을 버려도 사용자의 요청은 남긴다", async () => {
  const { sent, queue, finish } = manual();
  queue.push(analyze("1"));
  queue.push(user("답"));
  queue.push(analyze("2"));
  queue.dropAnalyses();
  await finish();
  await finish();
  expect(sent).toEqual(["1", "답"]);
});

it("보내는 함수가 바로 오류를 던져도 멈추지 않는다", async () => {
  const run = vi.fn().mockImplementationOnce(() => {
    throw Error("보내기 실패");
  });
  const queue = createQueue(run);
  queue.push(user("1"));
  queue.push(user("2"));
  await vi.waitFor(() => expect(run).toHaveBeenCalledTimes(2));
});

it("앞의 것만 성공하면 성공한 것만 알리고 멈춘다", async () => {
  const [goals, sort, more] = [{ op: "goals_read" }, { op: "sort" }, { op: "x" }];
  const send = vi.fn(async (body: object) =>
    body === sort ? undefined : samples.goalsOnly,
  );
  const sent = vi.fn();
  expect(await sendInOrder([goals, sort, more], send, sent)).toBeUndefined();
  expect(sent.mock.calls).toEqual([[goals]]);
  expect(send).toHaveBeenCalledTimes(2);
});

it("모두 성공하면 마지막 응답을 돌려준다", async () => {
  const send = async () => samples.toCheck;
  expect(await sendInOrder([{}, {}], send)).toBe(samples.toCheck);
});
