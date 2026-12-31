import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { Data } from "../api";
import { CompetencyStep } from "./CompetencyStep";
import { COMPETENCIES, controlNames, entry, recommend, samples, withEntries } from "./sample";

const chips = { default: [{ label: "예시 답", text: "예시 답입니다." }] };
const render = (data: Data, over: object = {}) =>
  renderToStaticMarkup(
    <CompetencyStep
      data={data}
      drafts={{}}
      busy={false}
      expired={false}
      chips={{ self: chips, downward: chips }}
      onDraft={() => {}}
      onCards={() => {}}
      onFinish={() => {}}
      send={async () => undefined}
      {...over}
    />,
  );
const primaries = (html: string) =>
  [...html.matchAll(/<button[^>]*class="goal-primary"[^>]*>([^<]*)/g)].map(
    ([, label]) => label,
  );
const visible = (html: string) => html.replace(/<details.*?<\/details>/gs, "");
const [solving, expert, talk] = COMPETENCIES;
const found = recommend(samples.performancesDone, [solving, expert, talk], [solving, expert]);
const question = "직접 하신 일은 무엇인가요?";
const drafted = withEntries(found, {
  "성과 1": entry({ source: "w1", status: "CONFIRMED", body: "성과 글" }),
  [solving]: entry({ source: "w1", body: "원인을 찾았습니다." }),
  [expert]: entry({
    source: "w1",
    body: "기준을 정리했습니다.",
    turns: [{ message: "기존 사례 활용", reply: question, action: "ASK" }],
  }),
});

it("근거가 없어도 역량 7개를 모두 보여 주고 확정 전 초안은 접지 않는다", () => {
  const html = render(drafted);
  for (const name of COMPETENCIES) expect(visible(html)).toContain(name);
  expect(visible(html)).toContain("원인을 찾았습니다.");
  expect(visible(html)).toContain("기준을 정리했습니다.");
  expect(html).toContain("3개는 성과에서 근거를 찾았습니다");
  expect(html).toContain("근거: 성과 1");
  expect(html.match(/성과에서 근거를 찾지 못했습니다/g)).toHaveLength(4);
  expect(html).toContain("경험 적기");
  expect(html).toContain("적지 않기");
});

it("질문이 남은 역량은 그 줄에서 답한다", () => {
  const html = render(drafted);
  expect(html).toContain(question);
  expect(html.match(/보내기/g)).toHaveLength(1);
});

it.each<[string, Data, string]>([
  ["초안이 있다", drafted, "2개 확정하기"],
  ["연결하지 못했다", recommend(samples.performancesDone, [solving, expert]), "근거를 찾은 2개 초안 만들기"],
  ["더 할 것이 없다", samples.allDone, "종합으로"],
])("주 버튼은 하나다: %s", (_, data, label) => {
  expect(primaries(render(data))).toEqual([label]);
});

it("다시 확인할 역량과 정하지 않은 성과를 위에서 알린다", () => {
  const data = withEntries(drafted, {
    [solving]: entry({ source: "w1", body: "글", status: "NEEDS_REVIEW" }),
    "성과 2": entry({ source: "w2", body: "글", status: "NEEDS_REVIEW" }),
  });
  const html = render(data);
  expect(html).toContain("다시 확인할 역량이 1개 있습니다");
  expect(html).toContain("아직 정하지 않은 성과가 1개 있습니다");
  expect(html).toContain("성과로 돌아가기");
  expect(render(drafted)).not.toContain("성과로 돌아가기");
});

it("보내지 않은 글이 있는 역량은 한꺼번에 확정하지 않는다", () => {
  const html = render(drafted, { drafts: { [solving]: { body: "고치던 글" } } });
  expect(html).toContain("고치던 글");
  expect(html).toMatch(/class="goal-primary" disabled=""/);
});

it("하향은 평가자의 문구를 쓴다", () => {
  const html = render({ ...drafted, stage: "하향 1차" });
  expect(html).toContain("등급은 평가자가 선택합니다.");
  expect(html).not.toContain("셀프 코멘트");
  expect(render(drafted)).toContain("등급은 본인이 선택합니다.");
});

it("근거로 쓴 성과에 목표 이름을 붙인다", () => {
  expect(render(drafted)).toContain("근거: 성과 1 (월 마감 처리 시간 줄이기)");
  expect(render(found)).toContain("성과 1 (월 마감 처리 시간 줄이기)에서 근거를 찾았습니다");
});

it("적은 경험으로 초안을 만들지 못했으면 적은 글과 까닭을 보여 준다", () => {
  const turns = [
    { message: "후배에게 정산을 알려 줬습니다", reply: question, action: "ASK" },
    { message: "건너뛰기", reply: "추가 작성하거나 현재 근거를 검토하세요.", action: "PARTIAL" },
  ];
  const html = render(withEntries(samples.performancesDone, { [talk]: entry({ source: "w9", turns }) }));
  expect(html).toContain("후배에게 정산을 알려 줬습니다");
  expect(html).toContain("적은 내용만으로는 초안을 만들지 못했습니다.");
  expect(html).toContain("이 역량을 보여 준 경험을 적어 주세요");
  expect(html).toMatch(/<details[^>]*open/);
  expect(render(samples.performancesDone)).not.toContain("초안을 만들지 못했습니다");
});

it("버튼마다 어느 역량인지 이름에 들어 있다", () => {
  const skipped = withEntries(drafted, {
    [COMPETENCIES[3]]: entry({ status: "SKIPPED" }),
    [COMPETENCIES[4]]: entry({ status: "SKIPPED" }),
    [COMPETENCIES[5]]: entry({ source: "w5", status: "CONFIRMED", body: "글" }),
    [COMPETENCIES[6]]: entry({ source: "w6", status: "CONFIRMED", body: "글" }),
  });
  const revising = { [solving]: { revise: "짧게" }, [expert]: {} };
  for (const [data, drafts] of [[found, {}], [skipped, {}], [drafted, revising]] as const) {
    const names = controlNames(render(data, { drafts }));
    expect(names.length).toBeGreaterThan(7);
    expect(names.filter((name, i) => names.indexOf(name) !== i)).toEqual([]);
  }
  // 직접 고치는 칸, 질문, AI 수정 칸은 묶음의 이름으로 어느 역량인지 알립니다.
  expect(render(drafted, { drafts: revising })).toContain(
    `role="group" aria-label="${solving} AI 수정"`,
  );
  expect(render(drafted, { drafts: { [solving]: { body: "고치던 글" } } })).toContain(
    `role="group" aria-label="${solving} 직접 고치기"`,
  );
  expect(render(drafted)).toContain(`role="group" aria-label="${expert} 질문"`);
});

it("셀프 평가에서만 필요한 역량을 골라 적어도 된다고 알린다", () => {
  const guide =
    "실제 사내 평가에서는 7개를 모두 적습니다. 여기서는 도움이 필요한 역량만 골라 적어도 됩니다.";
  expect(render(drafted)).toContain(guide);
  expect(render({ ...drafted, stage: "하향 1차" })).not.toContain(guide);
});
