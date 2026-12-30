import { describe, expect, it } from "vitest";
import type { Data, Entry, Experience } from "../api";
import {
  KEPT_REPLY,
  answered,
  cardKeys,
  cardState,
  confirmButton,
  currentQuestion,
  nextCard,
  resortText,
  toAnalyze,
} from "./model";
import { entry, samples } from "./sample";

const none = new Set<string>();
const ask = (message: string, reply: string) => ({ message, reply, action: "ASK" });
const ready = entry({ source: "w", quality: "SUFFICIENT", body: "초안입니다." });
const at = (entries: Record<string, Entry>, over: Partial<Data> = {}): Data => ({
  ...samples.goalsOnly,
  ...over,
  review: {
    ...samples.goalsOnly.review,
    entries: { ...samples.goalsOnly.review.entries, ...entries },
  },
});
const conflicted = (data: Data): Data => ({
  ...data,
  review: { ...data.review, experiences: { w: { conflict: true } as Experience } },
});

describe("confirmButton", () => {
  const left = { remaining_questions: { "성과 1": 1 } };
  it.each<[string, Partial<Entry>, Partial<Data>, string, string]>([
    ["남은 질문이 없다", {}, {}, "확정하고 다음 목표", "confirm"],
    ["남은 질문이 있다", {}, left, "질문을 남기고 확정", "accept"],
    ["건너뛰어 근거가 일부다", { quality: "PARTIAL" }, {}, "확정하고 다음 목표", "accept"],
    ["근거가 일부고 질문이 남았다", { quality: "PARTIAL" }, left, "질문을 남기고 확정", "accept"],
  ])("%s", (_, item, over, label, op) => {
    const data = at({ "성과 1": { ...ready, ...item } }, over);
    expect(confirmButton(data, "성과 1", none)).toEqual({ label, op, disabled: false });
  });

  it("다른 카드가 모두 끝났으면 역량으로 간다", () => {
    const data = at({ "성과 1": ready, "성과 2": entry({ status: "SKIPPED" }) });
    expect(confirmButton(data, "성과 1", none).label).toBe("확정하고 역량으로");
  });

  it("초안이 없거나, 분석 중이거나, 제안이나 충돌이 남았으면 누를 수 없다", () => {
    const pending = { pending_analysis: ["성과 1"] };
    const disabled = (data: Data) => confirmButton(data, "성과 1", none).disabled;
    expect(disabled(at({ "성과 1": entry() }))).toBe(true);
    expect(disabled(at({ "성과 1": ready }, pending))).toBe(true);
    expect(disabled(at({ "성과 1": { ...ready, proposal: "제안" } }))).toBe(true);
    expect(disabled(conflicted(at({ "성과 1": ready })))).toBe(true);
  });

  it("분석이 실패한 카드는 직접 적은 글만 확정한다", () => {
    const pending = { pending_analysis: ["성과 1"] };
    const failed = new Set(["성과 1"]);
    const old = at({ "성과 1": ready }, pending);
    const written = at({ "성과 1": { ...ready, quality: "PARTIAL", edited: true } }, pending);
    expect(confirmButton(old, "성과 1", failed).disabled).toBe(true);
    expect(cardState(old, "성과 1", failed)).toBe("failed");
    expect(confirmButton(written, "성과 1", failed)).toMatchObject({
      op: "accept",
      disabled: false,
    });
    expect(cardState(written, "성과 1", failed)).toBe("writing");
  });
});

it("질문은 마지막 대화가 ASK일 때만 있다", () => {
  const turns = [ask("업무 분석", "이유는 무엇인가요?")];
  expect(currentQuestion(entry({ turns }))).toBe("이유는 무엇인가요?");
  expect(currentQuestion(entry())).toBe("");
  const done = { message: "늦게 받았습니다", reply: "확인", action: "DRAFT" };
  expect(currentQuestion(entry({ turns: [...turns, done] }))).toBe("");
});

it("지금까지의 답은 질문과 그 답을 짝지으며 건너뛴 것과 다시 분석한 것은 뺀다", () => {
  const turns = [
    ask("업무 분석", "질문 1"),
    ask("답 1", "질문 2"),
    ask("건너뛰기", "질문 3"),
    ask("업무 분석", "질문 4"),
    { message: "답 4", reply: "확인", action: "DRAFT" },
  ];
  expect(answered(entry({ turns }))).toEqual([
    { question: "질문 1", answer: "답 1" },
    { question: "질문 4", answer: "답 4" },
  ]);
  expect(answered(entry())).toEqual([]);
});

it("질문 없이 처음 적은 글도 지금까지의 답에 남기고, 앱이 남긴 이름은 뺀다", () => {
  const first = ask("점검표를 만들었습니다", "직접 한 일은 무엇인가요?");
  const skipped = { message: "건너뛰기", reply: "추가 작성하거나 검토하세요.", action: "PARTIAL" };
  expect(answered(entry({ turns: [first, skipped] }))).toEqual([
    { question: "처음 적은 글", answer: "점검표를 만들었습니다" },
  ]);
  // 반영하지 못한 마지막 답은 바로 아래 안내에 따로 보입니다.
  const kept = (message: string) => ({ message, reply: `${KEPT_REPLY}까닭`, action: "PARTIAL" });
  expect(answered(entry({ turns: [kept("글 1")] }))).toEqual([]);
  expect(answered(entry({ turns: [kept("글 1"), kept("글 2"), kept("글 3")] }))).toEqual([
    { question: "처음 적은 글", answer: "글 1" },
    { question: "다시 적은 글", answer: "글 2" },
  ]);
  for (const name of ["기존 사례 활용", "연결된 사례 정정", "업무 분석"])
    expect(answered(entry({ turns: [ask(name, "질문")] }))).toEqual([]);
});

it("다음 카드는 아직 끝나지 않은 카드이고 끝까지 가면 앞으로 돌아온다", () => {
  expect(cardKeys(samples.goalsOnly)).toEqual(["성과 1", "성과 2"]);
  expect(nextCard(samples.goalsOnly, "성과 1")).toBe("성과 2");
  expect(nextCard(samples.goalsOnly, "성과 2")).toBe("성과 1");
  expect(nextCard(samples.writing, "성과 2")).toBeUndefined();
  expect(nextCard(samples.performancesDone, "성과 1")).toBeUndefined();
});

it("실패했거나 끝났거나 충돌한 카드는 저절로 다시 분석하지 않는다", () => {
  const pending = { pending_analysis: ["성과 1", "성과 2"] };
  const w = entry({ source: "w", turns: [ask("업무 분석", "수치가 충돌합니다.")] });
  const open = at({ "성과 1": w }, pending);
  expect(toAnalyze(open, none)).toEqual(["성과 1", "성과 2"]);
  expect(toAnalyze(open, new Set(["성과 1"]))).toEqual(["성과 2"]);
  expect(toAnalyze(conflicted(open), none)).toEqual(["성과 2"]);
  expect(cardState(conflicted(open), "성과 1", none)).toBe("writing");
  const done = at({ "성과 1": { ...w, status: "CONFIRMED" } }, pending);
  expect(toAnalyze(done, none)).toEqual(["성과 2"]);
});

describe("목표를 나중에 적었을 때 다시 나눌 한 일", () => {
  const lines = ["확인", "확인"].map((place, i) => ({
    id: `l${i}`,
    text: `한 일 ${i}`,
    place,
    periods: "",
  }));
  const of = (review: Partial<Data["review"]>): Data => ({
    ...samples.empty,
    review: { ...samples.empty.review, ...review },
  });
  it("목표가 없고 줄이 모두 확인에 있으면 그 글을 준다", () => {
    expect(resortText(of({ lines }))).toBe("한 일 0\n한 일 1");
  });
  it("한 줄이라도 자리를 정했거나 목표가 있거나 너무 길면 주지 않는다", () => {
    const placed = [lines[0], { ...lines[1], place: "목표 외 업무" }];
    expect(resortText(of({}))).toBe("");
    expect(resortText(of({ lines: placed }))).toBe("");
    expect(resortText(of({ lines, goals: samples.goalsOnly.review.goals }))).toBe("");
    const long = lines.map((line) => ({ ...line, text: "가".repeat(1500) }));
    expect(resortText(of({ lines: long }))).toBe("");
  });
});
