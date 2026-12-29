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
const shown = () => markup().replace(/<[^>]+>/g, "");
const wait = (ms: number) =>
  new Promise<string>((resolve) => setTimeout(() => resolve("응답"), ms));
const run = async (op: string, ms: number) => {
  const sent = mod.timed({ op }, () => wait(ms));
  await vi.advanceTimersByTimeAsync(ms);
  return sent;
};

it("기다리는 동안 이번 시간과 총 시간이 올라가고 끝나면 남는다", async () => {
  await run("import", 12700);
  await run("analyze", 6100);
  const sent = mod.timed({ op: "chat" }, () => wait(8400));
  await vi.advanceTimersByTimeAsync(3200);
  expect(shown()).toBe("⏱ 3.2초… · 총 22.0초");
  await vi.advanceTimersByTimeAsync(5200);
  expect(await sent).toBe("응답");
  expect(shown()).toBe("⏱ 8.4초 · 총 27.2초");
  expect(vi.getTimerCount()).toBe(0);
});

it("실패하면 원래 오류를 그대로 전달하고 기다린 시간을 총 시간에 더한다", async () => {
  await run("chat", 1000);
  const error = new Error("가상 오류");
  const caught = mod
    .timed({ op: "revise" }, async () => {
      await wait(2000);
      throw error;
    })
    .catch((err) => err);
  await vi.advanceTimersByTimeAsync(2000);
  expect(await caught).toBe(error);
  expect(shown()).toBe("⏱ 실패 2.0초 · 총 3.0초");
  expect(vi.getTimerCount()).toBe(0);
});

it("AI를 부르지 않는 요청은 재지 않고 시간도 바꾸지 않는다", async () => {
  expect(markup()).toBe("");
  await run("chat", 1000);
  expect(await mod.timed({ op: "grade" }, async () => "등급")).toBe("등급");
  expect(await mod.timed(undefined, async () => "조회")).toBe("조회");
  expect(shown()).toBe("⏱ 1.0초 · 총 1.0초");
});
