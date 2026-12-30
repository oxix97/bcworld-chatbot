import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { Data } from "../api";
import { CopyFallback } from "./CopyText";
import { FinishStep } from "./FinishStep";
import { copyAll } from "./model";
import { controlNames, entry, samples, withEntries } from "./sample";

const render = (data: Data, over: object = {}) =>
  renderToStaticMarkup(
    <FinishStep
      data={data}
      drafts={{}}
      busy={false}
      expired={false}
      onDraft={() => {}}
      onGo={() => {}}
      send={async () => undefined}
      {...over}
    />,
  );
const primaries = (html: string) =>
  [...html.matchAll(/<button[^>]*class="goal-primary"[^>]*>([^<]*)/g)].map(
    ([, label]) => label,
  );
const overall = (over: object, data = samples.allDone) =>
  withEntries(data, { 종합평가: entry({ body: "종합 초안입니다.", ...over }) });

it.each<[string, Data, string]>([
  ["종합 없음", samples.allDone, "종합 만들기"],
  ["종합 초안", overall({}), "종합 확정하기"],
  ["모두 확정", overall({ status: "CONFIRMED" }), "전체 복사"],
])("주 버튼은 하나고 전체 복사는 늘 있다: %s", (_, data, label) => {
  const html = render(data);
  expect(primaries(html)).toEqual([label]);
  expect(html.match(/전체 복사/g)).toHaveLength(1);
});

it("모든 항목을 성과, 역량, 종합 순서로 보여 주고 적지 않은 항목도 둔다", () => {
  const html = render(overall({}));
  const places = Object.keys(samples.allDone.review.entries).map((key) =>
    html.indexOf(`>${key}<`),
  );
  expect(places).not.toContain(-1);
  expect(places).toEqual([...places].sort((a, b) => a - b));
  expect(html).toContain("적지 않음");
  expect(html).toContain("종합 초안입니다.");
});

it("성과를 고친 뒤 다시 확인할 역량과 종합을 알린다", () => {
  const data = withEntries(overall({ status: "NEEDS_REVIEW" }), {
    전문성: entry({ source: "w", body: "글", status: "NEEDS_REVIEW" }),
  });
  const html = render(data);
  expect(html).toContain("전문성, 종합평가");
  expect(html).toContain("다시 확인");
  expect(html).toContain("종합 다시 만들기");
  expect(html).not.toContain("AI 수정");
});

it("정하지 않은 항목이 남은 종합은 임시라고 알린다", () => {
  const scope = { items: ["성과 1"], pending: ["성과 2", "전문성"], partial: true };
  const data = {
    ...withEntries(overall({}), { 전문성: entry() }),
    overall_scope: scope,
  };
  expect(render(data)).toContain("임시 종합입니다. 전문성은 담기지 않았습니다.");
});

it("종합을 만들 수 없으면 이유를 알린다", () => {
  expect(render(samples.performancesDone)).toContain(
    "성과와 역량을 하나 이상씩 확정하면 종합을 만들 수 있습니다.",
  );
});

it("시연 안내와 하향 문구를 둔다", () => {
  expect(render(samples.allDone)).toContain("실제 평가로 제출되지 않습니다");
  const html = render({ ...overall({}), stage: "하향 1차" });
  expect(html).toContain("평가자 코멘트");
  expect(html).toContain("등급은 평가자가 선택합니다.");
  expect(html).not.toContain("셀프 코멘트");
});

it("고른 등급을 항목마다 보여 주고 복사하는 글에는 넣지 않는다", () => {
  const data = withEntries(overall({}), {
    "성과 1": entry({ source: "w", status: "CONFIRMED", body: "성과 글", grade: "B" }),
    전문성: entry({ source: "w", status: "CONFIRMED", body: "역량 글", grade: "D" }),
  });
  const html = render(data);
  expect(html).toContain("등급 양호");
  expect(html).toContain("등급 개선필요");
  // 등급을 고르지 않은 역량 다섯입니다. 적지 않은 성과와 역량에는 없습니다.
  expect(html.match(/등급 미선택/g)).toHaveLength(5);
  expect(copyAll(data).text).not.toContain("등급");
});

it("복사하지 못했으면 바로 알린다", () => {
  expect(renderToStaticMarkup(<CopyFallback text="글" rows={2} />)).toContain('role="alert"');
});

it("가기 버튼마다 어느 항목인지 이름에 들어 있다", () => {
  const names = Object.keys(samples.allDone.review.entries).filter((key) => key !== "종합평가");
  const data = withEntries(
    samples.allDone,
    Object.fromEntries(names.map((key) => [key, entry({ status: "SKIPPED" })])),
  );
  const found = controlNames(render(data));
  expect(found).toContain("역량으로 가기: 전문성");
  expect(found).toContain("성과로 가기: 성과 1");
  expect(found.filter((name, i) => found.indexOf(name) !== i)).toEqual([]);
});

it("알림을 읽을 상자는 알릴 것이 없을 때도 있다", () => {
  expect(render(samples.allDone)).toMatch(/<span class="goal-live[^"]*" role="status"><\/span>/);
});
