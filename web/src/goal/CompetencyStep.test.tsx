import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { Data } from "../api";
import { CompetencyStep } from "./CompetencyStep";
import { COMPETENCIES, entry, recommend, samples, withEntries } from "./sample";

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
