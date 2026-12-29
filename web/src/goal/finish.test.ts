import { describe, expect, it } from "vitest";
import type { Data, Entry } from "../api";
import {
  autoCommand,
  canSummarize,
  competencies,
  confirmable,
  copyAll,
  copyNotice,
  finishButton,
  linkable,
  questionText,
} from "./model";
import { COMPETENCIES, entry, recommend, samples, withEntries } from "./sample";

const confirmed = (body: string) => entry({ source: "w", status: "CONFIRMED", body });
const skipped = entry({ status: "SKIPPED" });
const [solving, expert, talk, challenge] = COMPETENCIES;
const found = (data: Data, ...linked: string[]) =>
  recommend(data, [solving, expert, talk], linked);

describe("역량", () => {
  it("아직 연결하지 않았고 근거가 있는 역량만 연결한다", () => {
    const { performancesDone } = samples;
    expect(linkable(performancesDone)).toEqual([]);
    expect(linkable(found(performancesDone))).toEqual([solving, expert, talk]);
    expect(linkable(found(performancesDone, expert))).toEqual([solving, talk]);
    expect(competencies(found(performancesDone))).toEqual(COMPETENCIES);
  });

  it("적지 않기로 했거나 직접 적은 역량은 연결해 덮지 않는다", () => {
    const data = withEntries(found(samples.performancesDone), {
      [solving]: skipped,
      [expert]: entry({ source: "own", body: "직접 적은 경험입니다." }),
    });
    expect(linkable(data)).toEqual([talk]);
  });

  it("초안이 있고 확정하지 않은 역량을 확정하며 제안과 충돌이 남은 것은 뺀다", () => {
    const data = withEntries(samples.performancesDone, {
      [solving]: entry({ source: "w", body: "초안" }),
      [expert]: entry({ source: "w", body: "초안", status: "NEEDS_REVIEW" }),
      [talk]: entry({ source: "w", body: "초안", proposal: "제안" }),
      [challenge]: confirmed("확정"),
      책임감: entry({ source: "x", body: "초안" }),
    });
    data.review.experiences = { x: { conflict: true } as never };
    expect(confirmable(data)).toEqual([solving, expert]);
  });

  it("충돌은 마지막 대화가 다른 말이어도 알린다", () => {
    const turns = [{ message: "가", reply: "확인하세요.", action: "DRAFT" }];
    const data = withEntries(samples.performancesDone, {
      [solving]: entry({ source: "x", turns }),
    });
    expect(questionText(data, solving)).toBe("");
    data.review.experiences = { x: { conflict: true } as never };
    expect(questionText(data, solving)).toContain("맞는 값");
  });
});

describe("저절로 보내는 명령", () => {
  it("역량에 들어오면 근거가 있는 역량을 한 번에 연결한다", () => {
    const { performancesDone } = samples;
    expect(autoCommand(found(performancesDone), "competencies")).toEqual({
      name: "linked",
      key: "역량 전체",
      body: { op: "link_all", text: [solving, expert, talk].join("\n") },
    });
    expect(autoCommand(performancesDone, "competencies")).toBeUndefined();
    expect(autoCommand(found(performancesDone), "cards")).toBeUndefined();
  });

  it("모두 정했고 종합이 없을 때만 종합을 만든다", () => {
    expect(autoCommand(samples.allDone, "finish")).toEqual({
      name: "summarized",
      key: "종합평가",
      body: { op: "overall" },
    });
    const none = (entries: Record<string, Entry>) =>
      expect(autoCommand(withEntries(samples.allDone, entries), "finish")).toBeUndefined();
    none({ 종합평가: entry({ body: "종합 초안" }) });
    none({ 종합평가: entry({ body: "종합", status: "NEEDS_REVIEW" }) });
    none({ [expert]: entry() });
    none(Object.fromEntries(COMPETENCIES.map((key) => [key, skipped])));
  });
});

describe("종합과 복사", () => {
  const overall = (over: Partial<Entry>, data = samples.allDone) =>
    withEntries(data, { 종합평가: entry({ body: "종합 초안", ...over }) });

  it("성과와 역량을 하나 이상씩 확정해야 종합을 만든다", () => {
    expect(canSummarize(samples.allDone)).toBe(true);
    expect(canSummarize(samples.performancesDone)).toBe(false);
  });

  it.each<[string, Data, string, string]>([
    ["모두 정했다", samples.allDone, "종합 만들기", "make"],
    ["남은 것이 있다", withEntries(samples.allDone, { [expert]: entry() }), "지금까지 확정한 내용으로 만들기", "make"],
    ["종합을 확정하기 전이다", overall({}), "종합 확정하기", "confirm"],
    ["확정한 뒤 성과나 역량이 바뀌었다", overall({ status: "NEEDS_REVIEW" }), "종합 다시 만들기", "make"],
    [
      "임시로 만든 뒤 나머지를 모두 정했다",
      { ...overall({}), overall_scope: { items: [], pending: ["성과 2"], partial: true } },
      "종합 다시 만들기",
      "make",
    ],
    ["종합까지 확정했다", overall({ status: "CONFIRMED" }), "전체 복사", "copy"],
    ["종합을 만들 수 없다", samples.performancesDone, "전체 복사", "copy"],
  ])("주 버튼: %s", (_, data, label, act) => {
    expect(finishButton(data)).toEqual({ label, act, disabled: false });
  });

  it("종합의 수정 제안이 남았으면 확정하지 않는다", () => {
    expect(finishButton(overall({ proposal: "제안" })).disabled).toBe(true);
  });

  it("확정한 글만 성과, 역량, 종합 순서로 담는다", () => {
    const data = withEntries(overall({ status: "CONFIRMED" }), {
      "성과 1": entry({
        status: "CONFIRMED",
        title: "월 마감 처리 시간 줄이기",
        achievement: "실적은 2.5시간입니다.",
        body: "점검표를 만들었습니다.",
      }),
      [expert]: entry({ status: "NEEDS_REVIEW", body: "바뀌기 전 글" }),
      [talk]: entry({ status: "CONFIRMED", body: "확정한 글", proposal: "제안" }),
    });
    const { text, left } = copyAll(data);
    const places = [
      "월 마감 처리 시간 줄이기",
      "실적은 2.5시간입니다.",
      "셀프 코멘트",
      "점검표를 만들었습니다.",
      "도전성",
      "종합 초안",
    ].map((part) => text.indexOf(part));
    expect(places).not.toContain(-1);
    expect(places).toEqual([...places].sort((a, b) => a - b));
    expect(text).not.toContain("바뀌기 전 글");
    expect(text).not.toContain("확정한 글");
    expect(left).toEqual(["성과 2", solving, expert, talk]);
    expect(copyAll({ ...data, stage: "하향 1차" }).text).toContain("평가자 코멘트");
  });

  it("복사한 수와 빠진 항목을 알린다", () => {
    expect(copyNotice(samples.allDone)).toBe(
      "확정한 7개를 복사했습니다. 성과 2, 문제해결능력, 종합평가는 빠졌습니다.",
    );
    const last = withEntries(overall({ status: "CONFIRMED" }), {
      "성과 2": confirmed("글"),
      [solving]: confirmed("글"),
    });
    expect(copyNotice(last)).toBe("확정한 10개를 복사했습니다.");
    expect(copyNotice(withEntries(last, { [solving]: skipped }))).toContain("문제해결능력은");
    expect(copyNotice(withEntries(last, { "성과 1": skipped }))).toContain("성과 1은");
  });
});
