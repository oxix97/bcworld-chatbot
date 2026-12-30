import { afterEach, expect, it, vi } from "vitest";
import { extend, lastSent, lastTried, request, SessionExpired } from "../api";
import { expiryState, warningText } from "./expiry";

const MINUTE = 60_000;
const at = (hour: number, minute: number) => new Date(2026, 11, 30, hour, minute).getTime();
const answer = (status: number, headers?: HeadersInit, id = "a") =>
  Response.json({ review: { id, entries: {} } }, { status, headers });
const expired = { "X-Review-Expired": "1" };
const respond = (...args: Parameters<typeof answer>) => {
  const fetchMock = vi.fn().mockResolvedValue(answer(...args));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it.each([
  [50 * MINUTE - 1, ""],
  [50 * MINUTE, "soon"],
  // 정각에 물으면 조금 늦은 서버가 시간을 늘립니다.
  [60 * MINUTE, "soon"],
  [61 * MINUTE, "over"],
])("마지막 요청에서 %d ms가 지나면 '%s'이다", (idle, state) => {
  expect(expiryState(idle)).toBe(state);
});

it.each([
  [at(0, 5), "오전 12:05"],
  [at(9, 30), "오전 9:30"],
  [at(12, 0), "오후 12:00"],
  [at(15, 40), "오후 3:40"],
])("지워지는 시각을 오전과 오후로 적는다", (until, text) => {
  expect(warningText(until, false)).toBe(`쓰던 리뷰가 ${text}에 지워집니다.`);
});
it("늘리지 못했으면 할 일을 덧붙인다", () => {
  expect(warningText(at(15, 40), true)).toBe(
    "쓰던 리뷰가 오후 3:40에 지워집니다.\n시간을 늘리지 못했습니다. 필요한 글을 복사해 두고 다시 눌러 주세요.",
  );
});

it("성공한 요청을 보낸 때부터 센다", async () => {
  vi.useFakeTimers({ now: at(9, 0) });
  respond(200);
  await request();
  expect(lastSent()).toBe(at(9, 0));
  vi.setSystemTime(at(9, 10));
  respond(400);
  await expect(request("POST", {})).rejects.toThrow();
  expect(lastSent()).toBe(at(9, 0));
  expect(lastTried()).toBe(at(9, 10));
  const fetchMock = respond(200);
  await extend("성과 1");
  expect(lastSent()).toBe(at(9, 10));
  expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ key: "성과 1", op: "extend" });
});

it("만료, 처리 중, 실패를 구분한다", async () => {
  vi.useFakeTimers({ now: at(9, 0) });
  respond(200);
  await request();
  vi.setSystemTime(at(9, 10));
  respond(409, expired);
  await expect(extend("성과 1")).rejects.toThrow(SessionExpired);
  respond(503);
  const failed = await extend("성과 1").catch((err) => err);
  expect(failed).toBeInstanceOf(Error);
  expect(failed).not.toBeInstanceOf(SessionExpired);
  expect(lastSent()).toBe(at(9, 0));
  // 처리 중인 요청이 이미 시간을 늘렸습니다.
  respond(409);
  await extend("성과 1");
  expect(lastSent()).toBe(at(9, 10));
});

it("새로 시작한 뒤 늦게 온 만료 응답은 새 리뷰를 잠그지 않는다", async () => {
  vi.useFakeTimers({ now: at(9, 0) });
  respond(200);
  await request();
  let arrive = (_: Response) => {};
  vi.stubGlobal("fetch", () => new Promise<Response>((done) => (arrive = done)));
  vi.setSystemTime(at(9, 10));
  const late = extend("성과 1");
  vi.setSystemTime(at(9, 11));
  respond(200, undefined, "b");
  await request("DELETE", {});
  arrive(answer(409, expired));
  await expect(late).resolves.toBeUndefined();
  expect(lastSent()).toBe(at(9, 11));
});

it.each(['{"review":{"id":"a"', "<html>로그인</html>", "{}"])(
  "본문을 읽지 못한 답으로 리뷰를 잠그지 않는다: %s",
  async (body) => {
    vi.useFakeTimers({ now: at(9, 0) });
    respond(200);
    await request();
    vi.setSystemTime(at(9, 10));
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body)));
    const failed = await extend("성과 1").catch((err) => err);
    expect(failed).toBeInstanceOf(Error);
    expect(failed).not.toBeInstanceOf(SessionExpired);
    expect(lastSent()).toBe(at(9, 0));
  },
);

it("다른 탭이 새 리뷰를 열었으면 쓰던 리뷰는 만료된 것이다", async () => {
  respond(200);
  await request();
  respond(200, undefined, "b");
  await expect(extend("성과 1")).rejects.toThrow(SessionExpired);
});
