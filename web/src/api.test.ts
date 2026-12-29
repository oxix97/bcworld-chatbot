import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  joinNotice,
  request,
  RequestPending,
  resultCanLead,
  SessionExpired,
  type Experience,
  type ImportLine,
} from "./api";
import { ResponseTime } from "./responseTime";

const respond = (status: number, body: object, headers?: HeadersInit) => {
  const fetchMock = vi
    .fn()
    .mockResolvedValue(Response.json(body, { status, headers }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};
const post = () => request("POST", { op: "chat", text: "가상 사례" });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("request", () => {
  it("429면 요청이 많다고 안내한다", async () => {
    respond(429, {});
    await expect(post()).rejects.toHaveProperty(
      "message",
      "현재 요청이 많습니다. 잠시 후 다시 시도하세요.",
    );
  });

  it("422에 한국어 detail이 없으면 형식 안내를 보여 준다", async () => {
    respond(422, { detail: [{ msg: "too long" }] });
    await expect(post()).rejects.toHaveProperty(
      "message",
      "입력 형식과 길이를 확인하세요.",
    );
  });

  it("422에 한국어 detail이 있으면 그대로 보여 준다", async () => {
    respond(422, { detail: "평가 단계를 선택하세요." });
    await expect(post()).rejects.toHaveProperty(
      "message",
      "평가 단계를 선택하세요.",
    );
  });

  it("만료 헤더를 SessionExpired로 바꾼다", async () => {
    respond(409, {}, { "X-Review-Expired": "1" });
    await expect(post()).rejects.toThrow(SessionExpired);
  });

  it("처리 중 409는 GET일 때만 RequestPending으로 바꾼다", async () => {
    const detail =
      "이전 요청을 처리 중입니다. 완료될 때까지 기다려 주세요.";
    respond(409, { detail });
    const opened = await request().catch((err) => err);
    expect(opened).toBeInstanceOf(RequestPending);
    expect(opened.message).toBe(detail);
    respond(409, { detail });
    const sent = await post().catch((err) => err);
    expect(sent).not.toBeInstanceOf(RequestPending);
    expect(sent.message).toBe(detail);
  });

  it("연결에 실패하면 메서드에 맞는 안내를 보여 준다", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    await expect(request()).rejects.toThrow("서버에 연결할 수 없습니다.");
    await expect(post()).rejects.toThrow("서버 응답을 받지 못했습니다.");
  });

  it("본문이 리뷰가 아니면 불러오지 못했다고 안내한다", async () => {
    respond(200, {});
    await expect(request()).rejects.toThrow(/^리뷰를 불러오지 못했습니다\./);
  });

  it("하향 단계의 예시는 피평가자 기준으로 바꾼다", async () => {
    respond(200, { review: { entries: {} }, stage: "하향 1차" });
    const examples = (await request()).examples["성과 1"].join(" ");
    expect(examples).toContain("피평가자가");
    expect(examples).not.toContain("제가");
  });

  it("뺀 것을 알리는 notice를 그대로 돌려준다", async () => {
    const notice =
      "개인정보는 입력하시면 안 됩니다. 이름 1개를 빼고 읽었습니다. 맡은 업무와 직접 한 일만 적어 주세요.";
    respond(200, { review: { entries: {} }, notice });
    expect((await post()).notice).toBe(notice);
  });

  it("서버가 notice를 주지 않아도 응답을 받는다", async () => {
    respond(200, { review: { entries: {} } });
    expect(joinNotice((await post()).notice)).toBe("");
  });

  it("AI 요청에 걸린 시간을 화면에 남긴다", async () => {
    respond(200, { review: { entries: {} } });
    await post();
    expect(renderToStaticMarkup(createElement(ResponseTime))).toMatch(
      /⏱ \d+\.\d초 · 총 \d+\.\d초</,
    );
  });

  it("미리보기에서는 POST를 보내지 않는다", async () => {
    vi.stubEnv("MODE", "preview");
    const fetchMock = respond(200, {});
    await expect(post()).rejects.toHaveProperty(
      "message",
      "미리보기에서는 AI 작성과 저장을 사용할 수 없습니다.",
    );
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("미리보기의 GET은 내장 데이터를 돌려준다", async () => {
    vi.stubEnv("MODE", "preview");
    const fetchMock = respond(200, {});
    const data = await request();
    expect(data.review.entries["성과 1"].status).toBe("EDITING");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("joinNotice", () => {
  it("빈 안내를 빼고 한 칸으로 잇는다", () => {
    expect(joinNotice("이름 1개를 빼고 읽었습니다.", undefined, "", "정리했습니다.")).toBe(
      "이름 1개를 빼고 읽었습니다. 정리했습니다.",
    );
  });
});

describe("resultCanLead", () => {
  const work = (result: string) => ({ result }) as Experience;
  const line = (status: ImportLine["status"]): ImportLine => ({
    quote: "",
    text: "",
    status,
    values: [],
  });

  it("업무마다 결과가 있고 미달이 아니면 참이다", () => {
    expect(resultCanLead([work("누락 3건을 찾았습니다.")], false)).toBe(true);
    expect(
      resultCanLead([work("누락 3건을 찾았습니다."), work(" ")], false),
    ).toBe(false);
    expect(resultCanLead([work("28명이 참석했습니다.")], true)).toBe(false);
  });

  it("연결한 업무가 없으면 거짓이다", () => {
    expect(resultCanLead([], false)).toBe(false);
  });

  it("목표로 만든 성과는 끝낸 실적이 하나일 때만 참이다", () => {
    const works = [work("누락 3건을 찾았습니다.")];
    expect(
      resultCanLead(works, false, [line("included"), line("unfinished")]),
    ).toBe(true);
    expect(
      resultCanLead(works, false, [line("included"), line("missing")]),
    ).toBe(false);
  });
});
