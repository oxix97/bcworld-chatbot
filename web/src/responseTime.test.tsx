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
// 화면 낭독기가 읽지 않는 펼침 표시(▾)는 빼고 봅니다.
const shown = () =>
  markup()
    .replace(/<span aria-hidden="true">.*?<\/span>/g, "")
    .replace(/<[^>]+>/g, "");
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

// 표의 줄마다 [작업, 걸린 시간, AI, AI 호출]을 읽습니다. 막대 칸은 글이 없어 빠집니다.
const table = () => renderToStaticMarkup(<mod.ResponseTimeTable />);
const rows = () =>
  table()
    .split("<tr>")
    .slice(2)
    .map((row) => row.split(/<[^>]+>/).filter(Boolean));
// 서버처럼 세션 누적값을 담아 응답합니다.
const usage = (elapsed_ms: number, attempts: number) => ({
  usage: { elapsed_ms, attempts },
});
const reply = async (body: object | undefined, ms: number, data: object) => {
  const sent = mod.timed(body, async () => {
    await wait(ms);
    return data;
  });
  await vi.advanceTimersByTimeAsync(ms);
  return sent;
};
const fail = async (body: object, ms: number) => {
  const caught = mod
    .timed(body, async () => {
      await wait(ms);
      throw new Error("가상 오류");
    })
    .catch(() => {});
  await vi.advanceTimersByTimeAsync(ms);
  await caught;
};
const analyze = (key: string) => ({ op: "analyze", key });

it("처음에는 표를 접어 두고 버튼만 보인다", async () => {
  await run("chat", 1000);
  expect(markup()).toMatch(
    /^<button[^>]* aria-expanded="false"[^>]*>.*▾<\/span><\/button>$/,
  );
});

it("먼저 한 일부터 작업별 시간과 늘어난 AI 시간, 호출 횟수를 보인다", async () => {
  await reply(undefined, 100, usage(0, 0));
  await reply({ op: "import", key: "성과 1" }, 8700, usage(8500, 2));
  await reply(analyze("성과 1"), 5200, usage(13500, 3));
  await reply(analyze("성과 2"), 4350, usage(17500, 4));
  expect(rows()).toEqual([
    ["메모 정리", "8.7초", "8.5초", "2회"],
    ["업무 분석 · 성과 1", "5.2초", "5.0초", "1회"],
    ["업무 분석 · 성과 2", "4.3초", "4.0초", "1회"],
  ]);
  expect(table().match(/width:[\d.]+%/g)).toEqual([
    "width:100%",
    expect.stringMatching(/^width:59\.7/),
    "width:50%",
  ]);
});

it("첫 조회의 누적값이 0이 아니어도 첫 작업이 늘린 만큼만 보인다", async () => {
  await reply(undefined, 100, usage(30000, 7));
  await reply({ op: "overall", key: "종합평가" }, 6000, usage(35500, 9));
  expect(rows()).toEqual([["종합평가", "6.0초", "5.5초", "2회"]]);
});

it("실패한 줄과 바로 다음 줄은 AI 값을 비우고 그다음부터 다시 보인다", async () => {
  await reply(undefined, 100, usage(0, 0));
  await fail(analyze("성과 1"), 2000);
  await reply(analyze("성과 1"), 3000, usage(4500, 2));
  await reply({ op: "feedback", key: "성과 1" }, 1000, usage(5400, 3));
  expect(rows()).toEqual([
    ["업무 분석 · 성과 1 실패", "2.0초", "—", "—"],
    ["업무 분석 · 성과 1", "3.0초", "—", "—"],
    ["AI 피드백 · 성과 1", "1.0초", "0.9초", "1회"],
  ]);
});

it("실패한 뒤 재지 않는 요청이 성공하면 다음 줄부터 AI 값이 나온다", async () => {
  await fail({ op: "revise", key: "성과 2" }, 2000);
  await reply({ op: "grade", key: "성과 2" }, 100, usage(1800, 1));
  await reply({ op: "revise", key: "성과 2" }, 3000, usage(4600, 2));
  expect(rows()).toEqual([
    ["수정 요청 · 성과 2 실패", "2.0초", "—", "—"],
    ["수정 요청 · 성과 2", "3.0초", "2.8초", "1회"],
  ]);
});

it("재지 않는 요청이 실패해도 기준을 비운다", async () => {
  await reply(undefined, 100, usage(0, 0));
  await fail({ op: "grade", key: "성과 1" }, 100);
  await reply({ op: "chat", key: "성과 1" }, 1000, usage(900, 1));
  expect(rows()).toEqual([["질문 답변 · 성과 1", "1.0초", "—", "—"]]);
});

it("응답에 누적값이 없으면 AI 값을 비운다", async () => {
  await reply(undefined, 100, usage(0, 0));
  await reply({ op: "chat", key: "성과 1" }, 1000, { usage: {} });
  await reply({ op: "chat", key: "성과 1" }, 1000, {});
  expect(rows().map((row) => row.slice(2))).toEqual([
    ["—", "—"],
    ["—", "—"],
  ]);
});

it("기다리는 줄은 시간이 올라가고 AI 값은 비운다", async () => {
  await reply(undefined, 100, usage(0, 0));
  const pending = mod.timed({ op: "chat", key: "성과 1" }, () => wait(2000));
  await vi.advanceTimersByTimeAsync(700);
  expect(rows()[0]).toEqual(["질문 답변 · 성과 1", "0.7초…", "—", "—"]);
  await vi.advanceTimersByTimeAsync(500);
  expect(rows()[0]).toEqual(["질문 답변 · 성과 1", "1.2초…", "—", "—"]);
  await vi.advanceTimersByTimeAsync(800);
  await pending;
});

it("표는 최근 10건만 보이고 총 시간은 모두 더한다", async () => {
  await run("import", 5000);
  for (let i = 0; i < 10; i += 1) await reply(analyze("성과 1"), 1000, {});
  expect(rows()).toHaveLength(10);
  expect(rows()[0][0]).toBe("업무 분석 · 성과 1");
  expect(shown()).toBe("⏱ 1.0초 · 총 15.0초");
});

it("새 리뷰로 누적값이 0이 돼도 첫 작업의 값이 맞는다", async () => {
  await reply(undefined, 100, usage(20000, 5));
  await reply({ op: "reset", key: "성과 1" }, 100, usage(0, 0));
  await reply({ op: "import", key: "성과 1" }, 4000, usage(3800, 1));
  expect(rows()).toEqual([["메모 정리", "4.0초", "3.8초", "1회"]]);
});

it("다른 탭의 새 리뷰로 누적값이 줄면 음수 대신 비운다", async () => {
  await reply(undefined, 100, usage(20000, 5));
  await reply({ op: "chat", key: "성과 1" }, 3000, usage(2900, 1));
  expect(rows()).toEqual([["질문 답변 · 성과 1", "3.0초", "—", "—"]]);
});

it("새 화면의 목표 읽기와 한 일 나누기도 잰다", async () => {
  await run("goals_read", 1000);
  await run("sort", 2000);
  expect(table()).toContain("목표 읽기</th>");
  expect(table()).toContain("한 일 나누기</th>");
});
