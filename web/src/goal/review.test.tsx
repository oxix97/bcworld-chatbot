// 독립 리뷰(#307)에서 나온 문제를 다시 만들지 않는지 봅니다.
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { Card, Data, Entry, EvaluationStage } from "../api";
import { CardStep } from "./CardStep";
import { CompetencyStep } from "./CompetencyStep";
import { unsentTexts } from "./EntryParts";
import { FinishStep } from "./FinishStep";
import { GoalsStep } from "./GoalsStep";
import {
  addNotice,
  answered,
  askBeforeRemove,
  askBeforeSort,
  defaultChoice,
  isGoalsOnly,
  isReplaced,
  KEPT_REPLY,
} from "./model";
import { card, COMPETENCIES, entry, samples, withEntries } from "./sample";

const KEY = "성과 1";
const SKILL = COMPETENCIES[1];
const nothing = () => {};
const send = async () => undefined;
const chip = (label: string) => [{ label, text: `${label}입니다.` }];
const set = {
  default: chip("기본 예시"),
  원인: chip("원인 예시"),
  대응: chip("대응 예시"),
  결과: chip("결과 예시"),
  [SKILL]: chip("전문성 예시"),
};
const chips = { self: set, downward: set };
const shared = { busy: false, expired: false, send };

const renderCard = (item: Entry, over: object = {}, read: Partial<Card> = {}) => {
  const data = withEntries(samples.goalsOnly, { [KEY]: item });
  data.cards = {
    ...data.cards,
    [KEY]: card({ actual: "2.5", needs_actual: false, ...read }),
  };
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
      {...over}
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
const renderGoals = (data: Data, drafts: object = {}, over: object = {}) =>
  renderToStaticMarkup(
    <GoalsStep
      {...shared}
      data={data}
      goalsOnly={false}
      drafts={{ goals: "", work: "", ...drafts }}
      unsent={() => false}
      onSorted={nothing}
      onDraft={nothing}
      onWrite={nothing}
      onReview={nothing}
      {...over}
    />,
  );
const at = (data: Data, stage: EvaluationStage): Data => ({ ...data, stage });
const primary = (html: string) => html.match(/<button[^>]*class="goal-primary"[^>]*>/)![0];

const question = "목표보다 0.5시간 많았던 이유는 무엇인가요?";
const ask = { message: "업무 분석", reply: question, action: "ASK" };
const kept = {
  message: "전표가 늦게 들어왔습니다.",
  reply: `${KEPT_REPLY}원문에 없는 수치가 있습니다.`,
  action: "PARTIAL",
};
const written = { source: "w", quality: "PARTIAL", body: "점검표를 만들었습니다." } as const;

// 1번
it("반영하지 못한 답은 성과에서 안내와 함께 보여 주고 다시 적게 한다", () => {
  const html = renderCard(entry({ ...written, turns: [ask, kept] }));
  for (const text of [kept.reply, kept.message, question, "보내기"])
    expect(html).toContain(text);
});
it("반영하지 못한 답은 역량에서도 보여 준다", () => {
  const item = entry({ ...written, turns: [ask, kept] });
  const html = renderSkills(withEntries(samples.performancesDone, { [SKILL]: item }));
  for (const text of [kept.reply, kept.message, question])
    expect(html).toContain(text);
});
it("질문 없이 적은 경험을 반영하지 못해도 다시 적을 수 있고 건너뛰기는 없다", () => {
  const item = entry({ source: "w", turns: [kept] });
  const html = renderSkills(withEntries(samples.performancesDone, { [SKILL]: item }));
  expect(html).toContain(kept.message);
  expect(html).toContain("내용을 다시 적어 주세요.");
  expect(html).not.toContain("건너뛰기");
});
it("다시 적은 답은 원래 질문의 답으로 보여 준다", () => {
  const again = { message: "전표가 이틀 늦었습니다.", reply: "", action: "DRAFT" };
  expect(answered(entry({ turns: [ask, kept, again] }))).toEqual([
    { question, answer: kept.message },
    { question, answer: again.message },
  ]);
});
it("평범한 마지막 답은 안내로 보여 주지 않는다", () => {
  const done = { message: "답", reply: "확인된 내용만 검토해 주세요.", action: "PARTIAL" };
  expect(renderCard(entry({ ...written, turns: [ask, done] }))).not.toContain(done.reply);
});

// 2번
it("넣지 않은 1차 의견은 남아 있고 주 버튼을 막는다", () => {
  const data = at(samples.goalsOnly, "하향 2차");
  const html = renderGoals(data, { reference: "적던 1차 의견" });
  expect(html).toContain("적던 1차 의견");
  expect(html).toContain("적던 1차 의견을 넣거나 지워 주세요.");
  expect(primary(html)).toContain("disabled");
  expect(primary(renderGoals(data))).not.toContain("disabled");
});
it("1차 의견이 길면 자르지 않고 줄일 글자 수를 알린다", () => {
  const data = at(samples.goalsOnly, "하향 2차");
  const html = renderGoals(data, { reference: "가".repeat(3500) });
  expect(html).toContain("가".repeat(3500));
  expect(html).toContain("500자를 줄여 주세요.");
  expect(html).not.toMatch(/<textarea[^>]*maxlength/i);
});
it("고치던 한 일과 목표는 다른 단계에 다녀와도 남는다", () => {
  const line = renderGoals(samples.toCheck, { fix: { id: "l1", text: "고치던 한 일" } });
  expect(line).toContain("고치던 한 일");
  expect(primary(line)).toContain("disabled");
  const goal = renderGoals(samples.toCheck, {
    fix: { id: "g1", goal: { name: "고치던 목표" } },
  });
  expect(goal).toContain('value="고치던 목표"');
});
it("없어진 줄을 고치던 글은 다른 고치기를 막지 않는다", () => {
  const html = renderGoals(samples.goalsOnly, { fix: { id: "없음", text: "글" } });
  expect(primary(html)).not.toContain("disabled");
});
it("목표를 고친 응답을 기다리는 동안에는 더 적을 수 없다", () => {
  const html = renderGoals(samples.goalsOnly, { fix: { id: "g1" } }, { busy: true });
  const form = html.match(/<div class="goal-form">.*?<\/div>/s)![0];
  const inputs = form.match(/<input[^>]*>/g)!;
  expect(inputs).toHaveLength(5);
  for (const input of inputs) expect(input).toMatch(/readonly/i);
  for (const select of form.match(/<select[^>]*>/g)!) expect(select).toContain("disabled");
});
it("적던 AI 수정 요청은 다른 목표에 다녀와도 열린 채 남는다", () => {
  const html = renderCard(entry(written), { draft: { revise: "두 문장으로" } });
  expect(html).toContain('value="두 문장으로"');
});

// 4번
it("질문이 끝났는데 초안이 비었으면 직접 적거나 적지 않을 수 있다", () => {
  const skipped = { message: "건너뛰기", reply: "확인된 내용만 검토해 주세요.", action: "PARTIAL" };
  const item = entry({ source: "w", turns: [ask, skipped] });
  const html = renderCard(item);
  expect(html).toContain("직접 적기");
  expect(html).toContain("이번에는 적지 않기");
  expect(renderCard(item, { draft: { body: "" } })).toContain("반영");
  // 질문이 남았거나 초안이 있으면 두지 않습니다.
  expect(renderCard(entry({ source: "w", turns: [ask] }))).not.toContain("이번에는 적지 않기");
  expect(renderCard(entry(written))).not.toContain("이번에는 적지 않기");
});

// 5번
it("목표가 모두 다른 응답은 다른 리뷰로 본다", () => {
  expect(isReplaced(samples.writing, samples.empty)).toBe(true);
  expect(isReplaced(samples.writing, samples.toCheck)).toBe(false);
  expect(isReplaced(samples.empty, samples.goalsOnly)).toBe(false);
  expect(isReplaced(undefined, samples.empty)).toBe(false);
});
it("다른 리뷰로 바뀌면 보내지 않은 글을 모아 돌려준다", () => {
  const drafts = { goals: "", work: "", reference: "1차 의견", fix: { id: "l1", text: "고친 줄" } };
  const writing = { g1: { answer: "쓰던 답", actual: "3" }, [SKILL]: { body: "고친 글", revise: " " } };
  expect(unsentTexts(drafts, writing)).toBe("1차 의견\n\n고친 줄\n\n쓰던 답\n\n고친 글");
});

// 7번
it("초점을 옮길 제목이 있다", () => {
  expect(renderCard(entry(written))).toMatch(/<h1[^>]*tabindex="-1"/i);
  expect(renderSkills(samples.performancesDone).match(/<h2[^>]*tabindex="-1"/gi)).toHaveLength(7);
  expect(renderGoals(samples.goalsOnly)).toMatch(/goal-goal-name"[^>]*tabindex="-1"/i);
});

// 8번
it("다시 확인할 까닭을 직접 고친 글과 바뀐 근거로 나눠 알린다", () => {
  const item = { ...written, status: "NEEDS_REVIEW" } as const;
  const html = (edited: boolean) =>
    renderSkills(withEntries(samples.performancesDone, { [SKILL]: entry({ ...item, edited }) }));
  expect(html(true)).toContain("글을 고쳤습니다. 다시 확정해 주세요.");
  expect(html(true)).not.toContain("근거로 쓴 성과가 바뀌었습니다");
  expect(html(false)).toContain("근거로 쓴 성과가 바뀌었습니다");
});

// 9번
it("처음에는 리뷰 쓰기가 골라져 있다", () => {
  expect(isGoalsOnly(samples.empty, defaultChoice(samples.empty))).toBe(false);
});
it("목표만 적는 화면에서 리뷰 쓰기로 넘어갈 수 있다", () => {
  const only = { goalsOnly: true };
  const button = (html: string) => html.match(/<button[^>]*>이 목표로 리뷰 쓰기/)?.[0];
  expect(button(renderGoals(samples.goalsOnly, {}, only))).not.toContain("disabled");
  const unsent = renderGoals(samples.goalsOnly, { goals: "적던 목표" }, only);
  expect(button(unsent)).toContain("disabled");
  expect(unsent).toContain("적던 목표를 정리하거나 지워 주세요.");
  expect(button(renderGoals(samples.empty, {}, only))).toBeUndefined();
  expect(button(renderGoals(samples.goalsOnly))).toBeUndefined();
});

// 10번
it("같은 안내는 한 번만 보여 준다", () => {
  const once = addNotice("", "일부만 읽었습니다.");
  expect(addNotice(once, "일부만 읽었습니다.")).toBe("일부만 읽었습니다.");
  expect(addNotice(once, "다른 안내입니다.")).toBe("일부만 읽었습니다. 다른 안내입니다.");
  expect(addNotice(once)).toBe(once);
});

// 11번
it("모두 적지 않음이어도 돌아가는 버튼이 있다", () => {
  const left = Object.keys(samples.allDone.review.entries).slice(0, -1);
  const data = withEntries(
    samples.allDone,
    Object.fromEntries(left.map((key) => [key, entry({ status: "SKIPPED" })])),
  );
  const html = renderToStaticMarkup(
    <FinishStep {...shared} data={data} drafts={{}} onDraft={nothing} onGo={nothing} />,
  );
  expect(html.match(/>성과로 가기</g)).toHaveLength(2);
  expect(html.match(/>역량으로 가기</g)).toHaveLength(7);
});

// 12번
it("하향에서는 피평가자의 업무와 확인한 일로 적는다", () => {
  expect(renderGoals(at(samples.empty, "하향 1차"))).toContain("피평가자가 맡은 업무 이름");
  expect(askBeforeRemove("월 마감", "확인한 일")).toContain("확인한 일은 목표를 다시 골라야 합니다");
  expect(askBeforeSort("확인한 일")).toContain("확인한 일이 새 글로");
});

// 답 예시
const asking = (key: string, asked: string[], asks = 1) => {
  const turns = Array.from({ length: asks }, () => ask);
  const data = withEntries(samples.performancesDone, { [key]: entry({ ...written, turns }) });
  data.review = {
    ...data.review,
    experiences: { w: { asked, conflict: false, result: "" } } as never,
  };
  return data;
};
it.each<[string, string[], number, string]>([
  ["역량을 물은 뒤 성과에서 다른 것을 물었다", ["원인", SKILL, "대응"], 1, "전문성 예시"],
  ["다른 역량이 나중에 물었다", ["원인", SKILL, COMPETENCIES[2]], 1, "전문성 예시"],
  ["역량에서 결과를 물었다", ["결과"], 1, "결과 예시"],
  ["역량을 물은 다음 결과를 물었다", [SKILL, "결과"], 2, "결과 예시"],
])("답 예시는 지금 질문에 맞춘다: %s", (_, asked, asks, label) => {
  const html = renderSkills(asking(SKILL, asked, asks));
  expect(html).toContain(label);
  expect(html.match(/ 예시<\/button>/g)).toHaveLength(1);
});

// 다시 확인한 뒤의 지적
it("요청을 기다리는 동안에는 곧 사라질 수 있는 칸에 더 적을 수 없다", () => {
  const area = (html: string) => html.match(/<textarea[^>]*>/)![0];
  const asked = entry({ ...written, turns: [ask] });
  expect(area(renderCard(asked, { busy: true }))).toMatch(/readonly/i);
  expect(area(renderCard(asked))).not.toMatch(/readonly/i);
  expect(renderCard(asked, { busy: true })).toMatch(/<button[^>]*disabled[^>]*>기본 예시/);
  expect(area(renderCard(entry(), { busy: true }))).toMatch(/readonly/i);
});
it("분석이 실패한 카드도 적지 않고 끝낼 수 있다", () => {
  const data = withEntries(samples.goalsOnly, { [KEY]: entry({ source: "w" }) });
  const over = {
    data: { ...data, pending_analysis: [KEY] },
    failed: new Map([[KEY, "분석하지 못했습니다."]]),
  };
  expect(renderCard(entry(), over)).toContain("이번에는 적지 않기");
});
it("리뷰 쓰기로 넘어가기 전에 이어질 역할과 평가를 알린다", () => {
  const note =
    "팀원의 셀프 평가로 이어집니다. 직책자이거나 하향 평가를 쓰려면 목표를 복사하고 새로 시작하세요.";
  expect(renderGoals(samples.goalsOnly, {}, { goalsOnly: true })).toContain(note);
  expect(renderGoals(samples.goalsOnly)).not.toContain(note);
});
