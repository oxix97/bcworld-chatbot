import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

// 기록이 모듈에 남으므로 테스트마다 새로 불러옵니다.
let mod: typeof import("./responseTime");
beforeEach(async () => {
  vi.useFakeTimers();
  vi.resetModules();
  mod = await import("./responseTime");
});
afterEach(() => {
  vi.useRealTimers();
});

const markup = () => renderToStaticMarkup(<mod.ResponseTime />);
const lines = () =>
  markup()
    .split(/<[^>]+>/)
    .filter(Boolean);
const wait = (ms: number) =>
  new Promise<string>((resolve) => setTimeout(() => resolve("응답"), ms));
const run = async (op: string, ms: number) => {
  const sent = mod.timed({ op }, () => wait(ms));
  await vi.advanceTimersByTimeAsync(ms);
  return sent;
};

it("기다리는 동안 시간이 올라가고 끝나면 걸린 시간을 남긴다", async () => {
  const sent = mod.timed({ op: "chat" }, () => wait(8400));
  await vi.advanceTimersByTimeAsync(3200);
  expect(lines()).toEqual(["⏱ 질문 답변 3.2초…"]);
  await vi.advanceTimersByTimeAsync(5200);
  expect(await sent).toBe("응답");
  expect(lines()).toEqual(["⏱ 질문 답변 8.4초"]);
  expect(vi.getTimerCount()).toBe(0);
});

it("새 요청을 앞에 두고 최근 5건만 남긴다", async () => {
  await run("import", 12700);
  await run("analyze", 6100);
  await run("chat", 8400);
  expect(lines()).toEqual([
    "⏱ 질문 답변 8.4초",
    "이전: 업무 분석 6.1초 · 메모 정리 12.7초",
  ]);

  const sent = mod.timed({ op: "revise" }, () => wait(1000));
  expect(lines()).toEqual([
    "⏱ 수정 요청 0.0초…",
    "이전: 질문 답변 8.4초 · 업무 분석 6.1초 · 메모 정리 12.7초",
  ]);
  await vi.advanceTimersByTimeAsync(1000);
  await sent;

  await run("feedback", 2000);
  await run("overall", 3000);
  expect(lines()).toEqual([
    "⏱ 종합평가 3.0초",
    "이전: AI 피드백 2.0초 · 수정 요청 1.0초 · 질문 답변 8.4초 · 업무 분석 6.1초",
  ]);
});

it("실패하면 원래 오류를 그대로 전달하고 실패로 적는다", async () => {
  const error = new Error("가상 오류");
  const caught = mod
    .timed({ op: "revise" }, async () => {
      await wait(2000);
      throw error;
    })
    .catch((err) => err);
  await vi.advanceTimersByTimeAsync(2000);
  expect(await caught).toBe(error);
  expect(lines()).toEqual(["⏱ 수정 요청 실패 2.0초"]);
  expect(vi.getTimerCount()).toBe(0);
});

it("AI를 부르지 않는 요청은 재지 않고 기록도 지우지 않는다", async () => {
  expect(markup()).toBe("");
  await run("chat", 1000);
  const before = markup();
  expect(before).toContain("질문 답변 1.0초");
  expect(await mod.timed({ op: "grade" }, async () => "등급")).toBe("등급");
  expect(await mod.timed(undefined, async () => "조회")).toBe("조회");
  expect(markup()).toBe(before);
});
