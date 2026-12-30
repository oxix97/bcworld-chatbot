import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { Card, Data, Entry, EvaluationStage } from "../api";
import { CardStep } from "./CardStep";
import { card, entry, samples } from "./sample";

const KEY = "성과 1";
const question = "목표보다 0.5시간 많았던 이유는 무엇인가요?";
const asked = entry({
  source: "w",
  quality: "PARTIAL",
  body: "점검표를 만들었습니다.",
  turns: [{ message: "업무 분석", reply: question, action: "ASK" }],
});
const line = {
  id: "l1",
  quote: "점검표를 만들어 2.5시간에 끝냄",
  text: "",
  status: "included" as const,
  values: [],
};
const read = { actual: "2.5", needs_actual: false, lines: [line] };
const at = (item: Entry, over: Partial<Card> = read, more: Partial<Data> = {}): Data => ({
  ...samples.goalsOnly,
  ...more,
  cards: { ...samples.goalsOnly.cards, [KEY]: card(over) },
  review: {
    ...samples.goalsOnly.review,
    entries: { ...samples.goalsOnly.review.entries, [KEY]: item },
  },
});
const chips = { default: [{ label: "예시 답", text: "예시 답입니다." }] };
const render = (data: Data, over: object = {}) =>
  renderToStaticMarkup(
    <CardStep
      data={data}
      cardKey={KEY}
      failed={new Map()}
      draft={{}}
      busy={false}
      expired={false}
      chips={{ self: chips, downward: chips }}
      onDraft={() => {}}
      onOpen={() => {}}
      onRetry={() => {}}
      onSettle={() => {}}
      onNext={() => {}}
      onLines={() => {}}
      send={async () => undefined}
      {...over}
    />,
  );
const primaries = (html: string) =>
  [...html.matchAll(/<button[^>]*class="goal-primary"[^>]*>([^<]*)/g)].map(
    ([, label]) => label,
  );
const confirmButton = (html: string) => html.match(/<button[^>]*>확정하고 다음 목표/)![0];
const pending = { pending_analysis: [KEY] };
const failed = { failed: new Map([[KEY, "AI 요청 한도를 다 썼습니다."]]) };
const visible = (html: string) => html.replace(/<details.*?<\/details>/gs, "");

it.each<[string, Data, object, string]>([
  ["질문", at(asked), {}, "보내기"],
  ["질문 없음", at({ ...asked, turns: [] }), {}, "확정하고 다음 목표"],
  ["분석 중", at(entry({ source: "w" }), read, pending), {}, "확정하고 다음 목표"],
  ["실패", at(entry({ source: "w" }), read, pending), failed, "다시 시도"],
  ["빈 카드", at(entry(), {}), {}, "한 일 정리하기"],
  ["적지 않음", at(entry({ status: "SKIPPED" }), {}), {}, "다음 목표"],
  ["확정", at({ ...asked, status: "CONFIRMED" }), {}, "다음 목표"],
])("주 버튼은 하나다: %s", (_, data, over, label) => {
  expect(primaries(render(data, over))).toEqual([label]);
});

it("목표, 실적, 질문, 초안 순서로 보인다", () => {
  const html = render(at(asked, { ...read, gap_text: "목표보다 0.5시간 많습니다" }));
  const places = [
    "2시간 이하 (기준 3시간)",
    'value="2.5"',
    "목표보다 0.5시간 많습니다",
    question,
    asked.body,
  ].map((text) => html.indexOf(text));
  expect(places).not.toContain(-1);
  expect(places).toEqual([...places].sort((a, b) => a - b));
  expect(html).toContain("예시 답");
  expect(html).toContain("건너뛰기");
});

it("실적이 비었으면 실적부터 묻고, 모른다고 하면 질문으로 넘어간다", () => {
  const data = at(asked, { ...read, actual: "", needs_actual: true });
  const first = render(data);
  expect(first).toContain("모르겠어요");
  expect(first).not.toContain(question);
  const next = render(data, { draft: { unknown: true } });
  expect(next).not.toContain("모르겠어요");
  expect(next).toContain(question);
});

it("실적 후보는 고른 뒤에도 버튼으로 남고 고른 것을 표시한다", () => {
  const choices = [
    { value: "12", label: "12건" },
    { value: "32", label: "합계 32건" },
  ];
  const html = render(at(asked, { ...read, actual: "32", choices }));
  expect(html).toMatch(/aria-pressed="false"[^>]*>12건/);
  expect(html).toMatch(/aria-pressed="true"[^>]*>합계 32건/);
  expect(html).toContain("직접 적기");
});

it("목표값이 없는 카드는 실적 칸을 숨긴다", () => {
  const off = { goal_id: "목표 외 업무", goal_text: "", actual: "", needs_actual: false };
  const html = render(at(asked, { ...off, lines: [line] }));
  expect(html).not.toContain("실적 고치기");
  expect(html).toContain("목표 외 업무");
});

it("맞지 않는 점과 초안에 넣지 못한 내용은 접지 않고 한 일은 접는다", () => {
  const note = "메모에는 목표가 30명으로 적혀 있습니다";
  const html = render(
    at(asked, { ...read, notes: [note] }, { missing_items: { [KEY]: ["점검표 3장"] } }),
  );
  expect(visible(html)).toContain(note);
  expect(visible(html)).toContain("점검표 3장");
  expect(html).toContain(line.quote);
  expect(visible(html)).not.toContain(line.quote);
  expect(html).toContain("한 일 고치기");
});

it("분석이 실패하면 이유와 함께 다시 시도와 직접 적기를 둔다", () => {
  const data = at(entry({ source: "w" }), read, pending);
  const html = render(data, failed);
  expect(html).toContain("AI 요청 한도를 다 썼습니다.");
  expect(html).toContain("직접 적기");
  const writing = render(data, { ...failed, draft: { body: "직접 적은 글" } });
  expect(writing).toContain("직접 적은 글");
});

it("한 일이 없으면 적게 하거나 적지 않게 한다", () => {
  const html = render(at(entry(), {}));
  expect(html).toContain("이 목표로 하신 일을 적어 주세요");
  expect(html).toContain("이번에는 적지 않기");
});

it("수치가 충돌하면 안내와 답 칸을 보여 준다", () => {
  const reply = "수치가 충돌합니다.";
  const item = { ...asked, turns: [{ message: "업무 분석", reply, action: "PARTIAL" }] };
  const data = at(item, read, pending);
  data.review = { ...data.review, experiences: { w: { conflict: true, asked: [], result: "" } } as never };
  const html = render(data);
  expect(html).toContain(reply);
  expect(html).toContain("보내기");
});

it("보내지 않은 글이 있으면 보여 주고 확정하지 않는다", () => {
  const html = render(at(asked), { draft: { answer: "쓰던 답" } });
  expect(html).toContain("쓰던 답");
  expect(confirmButton(html)).toContain("disabled");
  expect(confirmButton(render(at(asked)))).not.toContain("disabled");
});

it("수정 제안이 있으면 바꾸기 전후를 바로 보여 준다", () => {
  const html = render(at({ ...asked, proposal: "바꾼 문안입니다." }));
  expect(html).toContain("바꾼 문안입니다.");
  expect(html).toContain("제안 적용");
  expect(html).toContain("제안 거절");
});

it.each<[EvaluationStage, string, string]>([
  ["셀프 평가", "셀프 코멘트", "등급은 본인이 선택합니다."],
  ["하향 1차", "평가자 코멘트", "등급은 평가자가 선택합니다."],
])("%s의 코멘트 제목과 등급 안내", (stage, title, note) => {
  const html = render(at(asked, read, { stage }));
  expect(html).toContain(title);
  expect(html).toContain(note);
});

it("다시 확인할 카드에서도 새 질문을 보여 준다", () => {
  expect(render(at({ ...asked, status: "NEEDS_REVIEW" }))).toContain(question);
});

it("직접 고친 글이 있는 카드도 분석이 실패하면 다시 시도할 수 있다", () => {
  const html = render(at({ ...asked, edited: true }, read, pending), failed);
  expect(html).toContain("다시 시도");
  expect(confirmButton(html)).not.toContain("disabled");
});

it("다시 분석하는 동안에도 고치던 글과 제안을 지우지 않는다", () => {
  const data = at({ ...asked, proposal: "바꾼 문안입니다." }, read, pending);
  const html = render(data, { draft: { body: "고치던 글" } });
  expect(html).toContain("고치던 글");
  expect(html).toContain("바꾼 문안입니다.");
});

it("분석이 실패한 카드에서는 실적을 먼저 묻지 않는다", () => {
  const item = { ...asked, edited: true, turns: [] };
  const data = at(item, { ...read, actual: "", needs_actual: true }, pending);
  expect(render(data, failed)).not.toContain("모르겠어요");
});

it("카드의 상태를 기호와 글자로 함께 보여 준다", () => {
  const head = (html: string) => html.split("<h1")[0].replace(/<button.*?<\/button>/gs, "");
  expect(head(render(at(asked)))).toContain("쓰는 중");
  expect(head(render(at({ ...asked, status: "CONFIRMED" })))).toContain("확정");
  expect(head(render(at({ ...asked, status: "NEEDS_REVIEW" })))).toContain("다시 확인");
});

it("목표 고르기에는 목표의 이름과 상태가 있다", () => {
  expect(render(at(asked))).toContain('aria-label="목표 2 신입 교육 참여 늘리기, 아직 적지 않음"');
});

it("확정한 카드에서 고친 실적을 보내지 않았으면 넘어가지 못한다", () => {
  const next = (html: string) => html.match(/<button[^>]*>다음 목표/)![0];
  const done = at({ ...asked, status: "CONFIRMED" });
  const html = render(done, { draft: { actual: "3" } });
  expect(next(html)).toContain("disabled");
  expect(html).toContain("적던 내용을 보내거나 지워 주세요.");
  expect(next(render(done))).not.toContain("disabled");
});

it("보이지 않는 칸에 적던 글로는 막지 않는다", () => {
  const next = (html: string) => html.match(/<button[^>]*>다음 목표/)![0];
  const hint = "적던 내용을 보내거나 지워 주세요.";
  for (const draft of [{ actual: "3" }, { body: "쓰던 글" }]) {
    const skipped = render(at(entry({ status: "SKIPPED" }), {}), { draft });
    expect(next(skipped)).not.toContain("disabled");
    expect(skipped).not.toContain(hint);
  }
  // 실적을 고치다가 목표값을 비우면 실적 칸이 사라집니다.
  const data = at({ ...asked, turns: [], status: "NEEDS_REVIEW" });
  const [goal, ...rest] = data.review.goals!;
  data.review = { ...data.review, goals: [{ ...goal, target: "" }, ...rest] };
  const html = render(data, { draft: { actual: "3" } });
  expect(html).not.toContain("실적 고치기");
  expect(confirmButton(html)).not.toContain("disabled");
  expect(html).not.toContain(hint);
});

it("보내는 중에는 적던 내용을 보내라고 하지 않는다", () => {
  const draft = { answer: "쓰던 답" };
  const hint = "적던 내용을 보내거나 지워 주세요.";
  expect(render(at(asked), { draft })).toContain(hint);
  expect(render(at(asked), { draft, busy: true })).not.toContain(hint);
});

it("큰 제목 다음은 둘째 단계 제목이다", () => {
  const html = render(at({ ...asked, achievement: "월 마감 2.5시간" }));
  expect(html).toMatch(/<h2[^>]*>주요 실적/);
  expect(html).toMatch(/<h2[^>]*>셀프 코멘트/);
  expect(html).not.toContain("<h3");
});
