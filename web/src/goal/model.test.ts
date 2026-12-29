import { describe, expect, it } from "vitest";
import type { Data, Entry } from "../api";
import {
  cardState,
  fromOldScreen,
  reachable,
  showsGoalScreens,
  startCommands,
  started,
  stepOf,
  type CardState,
} from "./model";
import { card, entry, samples } from "./sample";

it.each([
  ["", false],
  ["?ui=goal", true],
  ["?ui=old", false],
])("showsGoalScreens(%s)", (search, shown) => {
  expect(showsGoalScreens(search)).toBe(shown);
});

describe("stepOf", () => {
  it.each([
    ["empty", "start"],
    ["goalsOnly", "goals"],
    ["toCheck", "goals"],
    ["writing", "cards"],
    ["performancesDone", "competencies"],
    ["allDone", "finish"],
    ["oldReview", "start"],
  ] as const)("새로고침하면 하던 단계로 돌아간다: %s → %s", (name, step) => {
    expect(stepOf(samples[name])).toBe(step);
    expect(reachable(samples[name])).toContain(step);
  });

  it("새 칸을 주지 않는 서버의 빈 리뷰는 시작 화면이다", () => {
    const { goals, lines, ...review } = samples.empty.review;
    expect(stepOf({ ...samples.empty, review })).toBe("start");
  });

  it("1차 의견만 넣은 리뷰는 목표 화면으로 돌아간다", () => {
    const review = { ...samples.empty.review, reference: "가상 1차 의견" };
    const data = { ...samples.empty, role_change_allowed: false, review };
    expect(stepOf(data)).toBe("goals");
  });

  it("확정한 글에 수정 제안이 남으면 끝난 것으로 보지 않는다", () => {
    const { entries } = samples.performancesDone.review;
    const data = withEntry(samples.performancesDone, {
      ...entries["성과 1"],
      proposal: "바꾼 문안입니다.",
    });
    expect(stepOf(data)).toBe("cards");
  });
});

describe("reachable", () => {
  it("간 단계까지만 연다", () => {
    expect(reachable(samples.empty)).toEqual(["start"]);
    expect(reachable(samples.oldReview)).toEqual(["start"]);
    expect(reachable(samples.goalsOnly)).toEqual(["start", "goals", "cards"]);
    expect(reachable(samples.allDone)).toHaveLength(5);
  });

  it("확인할 줄이 남으면 성과로 넘어가지 못한다", () => {
    expect(reachable(samples.toCheck)).toEqual(["start", "goals"]);
  });

  it("성과를 하나라도 끝냈으면 역량으로 갈 수 있다", () => {
    expect(reachable(samples.writing)).toEqual([
      "start",
      "goals",
      "cards",
      "competencies",
    ]);
  });
});

function withEntry(data: Data, item: Entry, over: Partial<Data> = {}): Data {
  const entries = { ...data.review.entries, "성과 1": item };
  return { ...data, ...over, review: { ...data.review, entries } };
}

describe("cardState", () => {
  const pending = { pending_analysis: ["성과 1"] };
  const lines = { cards: { "성과 1": card({ lines: [
    { quote: "점검표를 만듦", text: "", status: "pending", values: [] },
  ] }) } };
  const asked = [{ message: "업무 분석", reply: "이유는 무엇인가요?", action: "ASK" }];
  it.each<[CardState, Partial<Entry>, Partial<Data>, string[]]>([
    ["empty", {}, {}, []],
    ["analyzing", { source: "w" }, pending, []],
    ["failed", { source: "w" }, pending, ["성과 1"]],
    ["writing", { turns: asked }, {}, []],
    ["writing", {}, lines, []],
    ["writing", { body: "초안입니다." }, {}, ["성과 1"]],
    ["recheck", { status: "NEEDS_REVIEW", body: "초안입니다." }, {}, []],
    ["recheck", { status: "CONFIRMED", proposal: "바꾼 문안" }, {}, []],
    ["done", { status: "CONFIRMED", body: "초안입니다." }, {}, []],
    ["skipped", { status: "SKIPPED" }, {}, []],
  ])("카드 상태 %s", (state, item, over, failed) => {
    const data = withEntry(samples.goalsOnly, entry(item), over);
    expect(cardState(data, "성과 1", new Set(failed))).toBe(state);
  });
});

describe("시작", () => {
  const at = (role: string, stage: Data["stage"]): Data => ({
    ...samples.empty,
    stage,
    review: { ...samples.empty.review, user: { role, evaluation_type: stage } },
  });
  const evaluate = { goalsOnly: false, role: "팀원", stage: "셀프 평가" } as const;

  it("바꿀 것이 없으면 보내지 않는다", () => {
    expect(startCommands(at("팀원", "셀프 평가"), evaluate)).toEqual([]);
  });

  it("하향은 역할을 먼저 직책자로 바꾼다", () => {
    expect(
      startCommands(at("팀원", "셀프 평가"), { ...evaluate, stage: "하향 1차" }),
    ).toEqual([
      { op: "role", text: "직책자" },
      { op: "stage", text: "하향 1차" },
    ]);
  });

  it("하향에서 팀원으로 돌아갈 때는 단계를 먼저 바꾼다", () => {
    expect(startCommands(at("직책자", "하향 2차"), evaluate)).toEqual([
      { op: "stage", text: "셀프 평가" },
      { op: "role", text: "팀원" },
    ]);
  });

  it("올해 목표는 본인 것이라 셀프 평가로 두고 역할은 그대로 둔다", () => {
    expect(
      startCommands(at("직책자", "하향 1차"), {
        goalsOnly: true,
        role: "팀원",
        stage: "하향 1차",
      }),
    ).toEqual([{ op: "stage", text: "셀프 평가" }]);
  });

  it("쓰던 리뷰와 지금 화면에서 쓰던 리뷰를 가른다", () => {
    expect(started(samples.empty)).toBe(false);
    expect(started(samples.goalsOnly)).toBe(true);
    expect(started(samples.oldReview)).toBe(true);
    expect(fromOldScreen(samples.oldReview)).toBe(true);
    expect(fromOldScreen(samples.writing)).toBe(false);
  });
});
