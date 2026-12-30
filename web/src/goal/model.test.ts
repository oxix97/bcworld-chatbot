import { describe, expect, it } from "vitest";
import type { Data, Entry } from "../api";
import {
  actualGuessText,
  addLine,
  busyText,
  canWriteCards,
  changeNotice,
  cardState,
  defaultChoice,
  editGoal,
  editLine,
  fromOldScreen,
  goalSummary,
  guessText,
  isGoalsOnly,
  linesByPlace,
  moveGoalUp,
  moveLine,
  organizeCommands,
  primaryAction,
  reachable,
  refusedField,
  removeGoal,
  removeLine,
  showsGoalScreens,
  sortReplacesText,
  startCommands,
  started,
  stepOf,
  type CardState,
} from "./model";
import { card, entry, samples, withEntries } from "./sample";

it.each([
  ["", true],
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
    { id: "l1", quote: "점검표를 만듦", text: "", status: "pending", values: [] },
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

describe("목표와 한 일", () => {
  const { goalsOnly, toCheck, writing, empty } = samples;
  const [g1, g2] = goalsOnly.review.goals!;
  const withReview = (data: Data, over: Partial<Data["review"]>): Data => ({
    ...data,
    review: { ...data.review, ...over },
  });

  it("줄은 네 묶음 가운데 하나에 꼭 들어간다", () => {
    const line = { ...toCheck.review.lines![0], periods: "" };
    const lines = [
      ...toCheck.review.lines!,
      { ...line, id: "x1", place: "목표 외 업무" },
      { ...line, id: "x2", place: "지운 목표" },
    ];
    const { ask, goals, off, unused } = linesByPlace(withReview(toCheck, { lines }));
    expect(ask.map(({ id }) => id)).toEqual(["l4", "x2"]);
    expect(off.map(({ id }) => id)).toEqual(["x1"]);
    expect(unused.map(({ id }) => id)).toEqual(["l3"]);
    const placed = goals.flatMap((group) => group.lines);
    expect(ask.length + off.length + unused.length + placed.length).toBe(
      lines.length,
    );
  });

  it("목표가 있고 확인할 줄이 없어야 성과를 쓴다", () => {
    expect(canWriteCards(empty)).toBe(false);
    expect(canWriteCards(toCheck)).toBe(false);
    expect(canWriteCards(goalsOnly)).toBe(true);
    expect(canWriteCards(writing)).toBe(true);
    const lines = [{ ...writing.review.lines![0], place: "지운 목표" }];
    const lost = withReview(writing, { lines });
    expect(canWriteCards(lost)).toBe(false);
    expect(reachable(lost)).toEqual(["start", "goals"]);
    expect(stepOf(lost)).toBe("goals");
  });

  it("짐작한 방향만 묻고 조사를 맞춘다", () => {
    expect(guessText(g1)).toBe("");
    expect(guessText(g2)).toBe("40명 이상으로 읽었습니다. 맞나요?");
    expect(guessText({ ...g2, target: "0", unit: "건", direction: "이하" })).toBe(
      "0건 이하로 읽었습니다. 맞나요?",
    );
    expect(guessText({ ...g2, target: "20", unit: "%", kind: "줄인 양" })).toBe(
      "20% 이상 줄이기로 읽었습니다. 맞나요?",
    );
    expect(guessText({ ...g2, target: "" })).toBe(
      "목표값을 읽지 못했습니다. 고쳐 적어 주세요.",
    );
    expect(guessText({ ...g2, target: "", guessed: false })).toBe("");
  });

  it.each([
    ["2.5", "시간", "2.5시간으로 읽었습니다. 맞나요?"],
    ["3", "일", "3일로 읽었습니다. 맞나요?"],
    ["70", "%", "70%로 읽었습니다. 맞나요?"],
    ["28", "", "28로 읽었습니다. 맞나요?"],
    ["30", "", "30으로 읽었습니다. 맞나요?"],
  ])("실적 %s%s은 확인 요청이 있을 때만 묻는다", (actual, unit, text) => {
    expect(actualGuessText(card({ actual, unit, actual_guessed: true }))).toBe(text);
    expect(actualGuessText(card({ actual, unit, actual_guessed: false }))).toBe("");
    // 확인 요청 칸이 없는 서버의 응답입니다.
    expect(actualGuessText(card({ actual, unit }))).toBe("");
  });

  it("목표를 한 줄로 보여 준다", () => {
    expect(goalSummary(g1)).toBe("기준 3시간 → 목표 2시간 이하");
    expect(goalSummary(g2)).toBe("목표 40명 이상");
    expect(goalSummary({ ...g2, target: "10", unit: "%p", kind: "늘린 양" })).toBe(
      "10%p 이상 늘리기",
    );
    expect(goalSummary({ ...g2, target: "" })).toBe("");
  });

  it("글이 있는 칸의 명령만 목표, 한 일 순서로 보낸다", () => {
    expect(organizeCommands("목표", " \n")).toEqual([
      { op: "goals_read", text: "목표" },
    ]);
    expect(organizeCommands("", "한 일")).toEqual([{ op: "sort", text: "한 일" }]);
    expect(organizeCommands("목표", "한 일").map(({ op }) => op)).toEqual([
      "goals_read",
      "sort",
    ]);
  });

  it.each([
    ["평가: 빈 화면", empty, false, "", "", "목표별로 정리하기", "organize", true],
    ["평가: 한 일만 적음", empty, false, "", "한 일", "목표별로 정리하기", "organize", false],
    ["평가: 목표만 있음", goalsOnly, false, "", "", "성과 쓰기", "write", false],
    ["평가: 새 글이 남음", goalsOnly, false, "", "한 일", "목표별로 정리하기", "organize", false],
    ["평가: 확인할 줄이 남음", toCheck, false, "", "", "성과 쓰기", "write", true],
    ["평가: 너무 긴 글", empty, false, "", "가".repeat(3001), "목표별로 정리하기", "organize", true],
    ["연초: 목표 없음", empty, true, "", "", "목표 정리하기", "organize", true],
    ["연초: 목표 적음", empty, true, "목표", "", "목표 정리하기", "organize", false],
    ["연초: 목표 있음", goalsOnly, true, "", "", "목표 복사", "copy", false],
    ["연초: 더 적는 중", goalsOnly, true, "목표", "", "목표 정리하기", "organize", false],
  ] as const)("주 버튼 — %s", (_, data, only, goals, work, label, act, disabled) => {
    expect(
      primaryAction({ ...data, goals_text: "[성과 목표]" }, only, goals, work),
    ).toEqual({ label, act, disabled });
  });

  it("목표를 고치면 받은 목록에서 고친 칸만 바꾼다", () => {
    // 고치는 동안 다른 요청으로 g2의 기한이 바뀐 응답
    const latest = withReview(goalsOnly, { goals: [g1, { ...g2, due: "6월" }] });
    expect(editGoal("g2", { target: "50" })(latest)).toEqual({
      op: "goals",
      goals: [g1, { ...g2, due: "6월", target: "50" }],
    });
    expect(removeGoal("g1")(latest).goals.map(({ id }) => id)).toEqual(["g2"]);
    expect(moveGoalUp("g2")(latest).goals.map(({ id }) => id)).toEqual(["g2", "g1"]);
    expect(moveGoalUp("g1")(latest).goals.map(({ id }) => id)).toEqual(["g1", "g2"]);
  });

  it("줄을 옮기면 받은 목록에서 그 줄의 자리만 바꾼다", () => {
    const body = moveLine("l4", "g2")(toCheck);
    expect(body.op).toBe("lines");
    expect(body.lines).toHaveLength(4);
    expect(body.lines.map(({ place }) => place)).toEqual([
      "g1",
      "g2",
      "사용 안 함",
      "g2",
    ]);
  });

  it("줄을 고치고 지우고 더해도 다른 줄은 받은 그대로다", () => {
    const lines = toCheck.review.lines!;
    expect(editLine("l3", "비품 정리")(toCheck).lines).toEqual(
      lines.map((line) => (line.id === "l3" ? { ...line, text: "비품 정리" } : line)),
    );
    expect(removeLine("l1")(toCheck).lines).toEqual(lines.slice(1));
    expect(addLine("g2", "안내문을 새로 씀")(toCheck).lines).toEqual([
      ...lines,
      { id: "", text: "안내문을 새로 씀", place: "g2", periods: "" },
    ]);
  });

  it("확정했거나 직접 고친 글이 있을 때만 다시 정리하기 전에 묻는다", () => {
    expect(sortReplacesText(toCheck)).toBe(false);
    expect(sortReplacesText(writing)).toBe(true);
    const edited = withEntry(toCheck, entry({ body: "고친 글", edited: true }));
    expect(sortReplacesText(edited)).toBe(true);
  });

  it("올해 목표 적기는 새로고침해도 남고 줄이 있으면 언제나 평가 쓰기다", () => {
    const only = (data: Data, kept: boolean) =>
      isGoalsOnly(data, defaultChoice(data, kept));
    expect(only(empty, false)).toBe(false);
    expect(only(empty, true)).toBe(true);
    expect(only(goalsOnly, true)).toBe(true);
    expect(only(goalsOnly, false)).toBe(false);
    expect(only(toCheck, true)).toBe(false);
    const chosen = { goalsOnly: true, role: "팀원", stage: "셀프 평가" } as const;
    expect(isGoalsOnly(toCheck, chosen)).toBe(false);
  });
});

it("기다리는 동안 무엇을 하는지 알린다", () => {
  expect(busyText({ op: "goals_read" })).toBe("목표를 읽고 있습니다…");
  expect(busyText({ op: "overall" })).toBe("종합을 쓰고 있습니다…");
  // 목록을 바꾸는 명령은 보내기 직전에 만드는 함수입니다.
  for (const body of [{ op: "grade" }, () => ({})])
    expect(busyText(body)).toBe("요청을 처리하고 있습니다…");
});

describe("보내고 나서 다시 봐야 할 항목을 알린다", () => {
  const done = (over: Partial<Entry> = {}) => entry({ source: "w", status: "CONFIRMED", body: "글", ...over });
  const before = withEntries(samples.goalsOnly, { "성과 1": done(), 전문성: done(), 종합평가: done() });
  const again = { status: "NEEDS_REVIEW" } as const;

  it("확정한 글이 바뀌었거나 새 제안이 생긴 항목을 나눠 알린다", () => {
    const after = withEntries(before, {
      "성과 1": done({ ...again, proposal: "새 글" }),
      종합평가: done(again),
    });
    expect(changeNotice(before, after)).toBe(
      "새 글을 제안했습니다: 성과 1. 적용하거나 거절해 주세요. 종합은 다시 만들어 주세요.",
    );
    const linked = withEntries(before, { "성과 1": done(again), 전문성: done(again) });
    expect(changeNotice(before, linked)).toBe("다시 확인할 항목이 있습니다: 성과 1, 전문성.");
  });
  it("이미 알렸거나 바뀌지 않았으면 알리지 않는다", () => {
    const after = withEntries(before, { "성과 1": done({ ...again, proposal: "새 글" }) });
    expect(changeNotice(after, after)).toBe("");
    expect(changeNotice(before, before)).toBe("");
    // 처음 만든 초안은 다시 볼 글이 아닙니다.
    expect(changeNotice(samples.goalsOnly, before)).toBe("");
  });
  it("직접 고친 종합은 다시 만들지 않고 다시 확인하라고 한다", () => {
    const after = withEntries(before, { 종합평가: done({ status: "EDITING", edited: true }) });
    expect(changeNotice(before, after)).toBe("다시 확인할 항목이 있습니다: 종합평가.");
    // 고친 뒤 확정하기 전에 근거가 바뀌면 다시 만들어야 합니다. 이미 알렸으면 거듭 알리지 않습니다.
    const stale = withEntries(after, { 종합평가: done(again) });
    expect(changeNotice(after, stale)).toBe("종합은 다시 만들어 주세요.");
    expect(changeNotice(stale, stale)).toBe("");
    // 새로 시작하면 종합의 글도 없습니다.
    const empty = withEntries(before, { 종합평가: entry() });
    expect(changeNotice(before, empty)).toBe("");
  });
  it("전부터 있던 제안은 글이 조금 바뀌어도 새 제안이라고 하지 않는다", () => {
    const offered = (proposal: string) =>
      withEntries(before, { "성과 1": done({ ...again, proposal }) });
    // 목표의 이름이나 값을 고치면 서버가 남아 있는 제안의 문장도 고칩니다.
    expect(changeNotice(offered("새 글"), offered("고친 새 글"))).toBe("");
    // AI 수정을 다시 받았을 때는 바뀐 제안이 답입니다.
    expect(changeNotice(offered("새 글"), offered("고친 새 글"), "성과 1")).toContain("성과 1");
    expect(changeNotice(offered("새 글"), offered("새 글"), "성과 1")).toBe("");
  });
  it("목표를 지워 성과의 번호가 당겨져도 같은 목표끼리 견준다", () => {
    const two = withEntries(samples.goalsOnly, { "성과 1": done(), "성과 2": done(again) });
    const left = withEntries(samples.goalsOnly, { "성과 1": done(again) });
    left.cards = { "성과 1": card({ goal_id: "g2" }) };
    expect(changeNotice(two, left)).toBe("");
  });
});

it.each([
  ["목표값에는 숫자만 적어 주세요. 수치가 없는 목표는 비워 두세요.", "target"],
  ["기준값에는 숫자만 적어 주세요. 모르면 비워 두세요.", "baseline"],
  ["실적에는 숫자만 적어 주세요. 단위는 시간입니다.", "actual"],
  // 어느 칸인지 말하지 않거나 값과 상관없는 까닭이면 칸이 틀렸다고 표시하지 않습니다.
  ["민감정보를 제거하고 다시 입력하세요.", undefined],
  ["현재 요청이 많습니다. 잠시 후 다시 시도하세요.", undefined],
  ["서버 응답을 받지 못했습니다. 입력 내용을 복사하고 다시 시도하세요.", undefined],
])("거절한 까닭에서 고칠 칸을 찾는다: %s", (reason, field) => {
  expect(refusedField(reason)).toBe(field);
});
