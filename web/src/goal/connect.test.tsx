// 실제 서버와 맞추며 찾은 결함을 다시 만들지 않는지 봅니다(#308).
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Card, Data, Entry, ImportLine } from "../api";
import { CardStep } from "./CardStep";
import { CompetencyStep } from "./CompetencyStep";
import { hasUnsent } from "./EntryParts";
import { GoalsStep } from "./GoalsStep";
import {
  addLine,
  askBeforeSort,
  editLine,
  emptiesOffGoal,
  GONE_NOTICE,
  goneNotice,
  hasOffGoalText,
  isOldServer,
  moveLine,
  OFF_GOAL,
  removeLine,
  showsGoalScreens,
  sortReplacesText,
} from "./model";
import { card, COMPETENCIES, entry, samples, withEntries } from "./sample";

const KEY = "성과 1";
const nothing = () => {};
const chips = { self: { default: [] }, downward: { default: [] } };
const shared = { busy: false, expired: false, send: async () => undefined };
const visible = (html: string) => html.replace(/<details.*?<\/details>/gs, "");
const line = (over: Partial<ImportLine & { id: string }> = {}) => ({
  id: "l1",
  quote: "점검표를 만들어 2.5시간에 끝냄",
  text: "",
  status: "included" as const,
  values: [],
  ...over,
});

const renderCard = (item: Entry, read: Partial<Card>) => {
  const data = withEntries(samples.goalsOnly, { [KEY]: item });
  data.cards = { ...data.cards, [KEY]: card({ actual: "2.5", needs_actual: false, ...read }) };
  return renderToStaticMarkup(
    <CardStep
      {...shared}
      data={data}
      cardKey={KEY}
      failed={new Map()}
      draft={{}}
      chips={chips}
      onDraft={nothing}
      onOpen={nothing}
      onRetry={nothing}
      onSettle={nothing}
      onNext={nothing}
      onLines={nothing}
    />,
  );
};
const renderSkills = (data: Data) =>
  renderToStaticMarkup(
    <CompetencyStep
      {...shared}
      data={data}
      drafts={{}}
      chips={chips}
      onDraft={nothing}
      onCards={nothing}
      onFinish={nothing}
    />,
  );

describe("막힌 버튼 옆에 까닭을 적는다", () => {
  const hint = "역량을 하나 이상 적거나 &#x27;적지 않기&#x27;를 고르면 종합으로 갈 수 있습니다.";

  it("역량을 하나도 정하지 않아 종합으로 갈 수 없다", () => {
    expect(renderSkills(samples.performancesDone)).toContain(hint);
    const one = withEntries(samples.performancesDone, {
      [COMPETENCIES[0]]: entry({ status: "SKIPPED" }),
    });
    expect(renderSkills(one)).not.toContain(hint);
  });

  it("목표를 고르지 않은 줄이 있어 성과를 쓸 수 없다", () => {
    const render = (data: Data) =>
      renderToStaticMarkup(
        <GoalsStep
          {...shared}
          data={data}
          goalsOnly={false}
          drafts={{ goals: "", work: "" }}
          unsent={() => false}
          onDraft={nothing}
          onWrite={nothing}
          onReview={nothing}
        />,
      );
    const reason = "어느 목표인지 고르지 않은 줄이 있습니다.";
    expect(render(samples.toCheck)).toContain(reason);
    expect(render(samples.writing)).not.toContain(reason);
  });
});

describe("쓴 글을 묻지 않고 지우지 않는다", () => {
  const withTurns = (...turns: Entry["turns"]) =>
    withEntries(samples.toCheck, { [KEY]: entry({ source: "w", body: "초안", turns }) });
  const asked = { message: "업무 분석", reply: "이유는 무엇인가요?", action: "ASK" };

  it("답이나 고른 등급이 있으면 다시 정리하기 전에 묻는다", () => {
    expect(sortReplacesText(withTurns(asked))).toBe(false);
    expect(
      sortReplacesText(withTurns(asked, { message: "늦게 받았습니다", reply: "", action: "DRAFT" })),
    ).toBe(true);
    const graded = withEntries(samples.toCheck, { [KEY]: entry({ body: "초안", grade: "B" }) });
    expect(sortReplacesText(graded)).toBe(true);
    expect(askBeforeSort("한 일")).toContain("답과 등급은 지워집니다");
  });

  it("글을 쓴 목표 외 업무의 마지막 줄을 옮기거나 지우기 전에 묻는다", () => {
    const lines = [{ id: "l9", text: "창고 정리", place: OFF_GOAL, periods: "" }];
    const data: Data = {
      ...withEntries(samples.goalsOnly, { "성과 3": entry({ body: "창고를 정리했습니다." }) }),
      cards: { ...samples.goalsOnly.cards, "성과 3": card({ goal_id: OFF_GOAL }) },
    };
    data.review.lines = lines;
    expect(hasOffGoalText(data)).toBe(false);
    const edited = entry({ body: "직접 쓴 글", edited: true });
    expect(hasOffGoalText(withEntries(data, { "성과 3": edited }))).toBe(true);
    const drops = (body: Parameters<typeof emptiesOffGoal>[1]) => emptiesOffGoal(data, body);
    expect(drops(moveLine("l9", "g1"))).toBe(true);
    expect(drops(removeLine("l9"))).toBe(true);
    expect(drops(editLine("l9", "비품 정리"))).toBe(false);
    data.review.lines = [...lines, { ...lines[0], id: "l10" }];
    expect(drops(moveLine("l9", "g1"))).toBe(false);
    expect(emptiesOffGoal(samples.toCheck, addLine("g1", "새 줄"))).toBe(false);
  });

  it("카드에 적던 글이 있는 목표를 가려낸다", () => {
    expect(hasUnsent({ g1: { work: "보내지 않은 한 일" } }, "g1")).toBe(true);
    expect(hasUnsent({ g1: { work: " " }, g2: { answer: "답" } }, "g1")).toBe(false);
  });

  it("쓰던 리뷰가 사라졌으면 다시 열었을 때 알린다", () => {
    expect(goneNotice(samples.empty, true)).toBe(GONE_NOTICE);
    expect(goneNotice(samples.empty, false)).toBe("");
    expect(goneNotice(samples.writing, true)).toBe("");
  });

  it("제안을 적용하면 직접 고친 글이 바뀐다고 알린다", () => {
    const warning = "적용하면 직접 고친 글이 이 글로 바뀝니다.";
    const item = entry({ source: "w", body: "고친 글", proposal: "새 글" });
    expect(renderCard({ ...item, edited: true }, { lines: [line()] })).toContain(warning);
    expect(renderCard(item, { lines: [line()] })).not.toContain(warning);
  });

  it("제안이 있으면 주 버튼은 여전히 하나이고 확정이 막힌 까닭을 적는다", () => {
    const item = entry({ source: "w", body: "고친 글", proposal: "새 글" });
    const html = renderCard(item, { lines: [line()] });
    const reason = "제안을 적용하거나 거절하면 확정할 수 있습니다.";
    expect(html.match(/class="(goal-)?primary"/g)).toHaveLength(1);
    expect(html).toContain(reason);
    expect(renderCard({ ...item, proposal: "" }, { lines: [line()] })).not.toContain(reason);
  });
});

describe("초안에 넣지 않은 것과 할 일을 알린다", () => {
  const written = entry({ source: "w", body: "점검표를 만들었습니다.", edited: true });

  it("끝나지 않아 넣지 않은 줄을 접지 않고 보여 준다", () => {
    const quote = "다음 분기에 교육을 열 예정";
    const html = visible(
      renderCard(written, { lines: [line(), line({ id: "l2", quote, status: "unfinished" })] }),
    );
    expect(html).toContain(`아직 끝나지 않은 일이라 초안에 넣지 않았습니다: ${quote}`);
    expect(visible(renderCard(written, { lines: [line()] }))).not.toContain("끝나지 않은");
  });

  it("한 일이 없는 카드는 실적을 묻지 않고 한 일을 더하게 한다", () => {
    const html = visible(renderCard(written, { lines: [], actual: "", needs_actual: true }));
    expect(html).not.toContain("실적 고치기");
    expect(html).toContain("이 목표에 둔 한 일이 없습니다.");
    expect(html).toContain("한 일 더하기");
    expect(visible(renderCard(written, { lines: [line()] }))).toContain("실적 고치기");
  });
});

it("cards가 없는 예전 서버의 응답이면 옛 화면으로 보내고, 옛 화면에서는 다시 옮기지 않는다", () => {
  const { cards, goals_text, ...old } = samples.empty;
  expect(isOldServer(old)).toBe(true);
  expect(isOldServer(samples.empty)).toBe(false);
  expect(showsGoalScreens("?ui=old")).toBe(false);
});
