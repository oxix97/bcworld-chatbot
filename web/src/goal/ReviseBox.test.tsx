import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CardStep } from "./CardStep";
import { CompetencyStep } from "./CompetencyStep";
import { reviseOptions, ReviseRequest } from "./ReviseBox";
import { card, COMPETENCIES, entry, samples, withEntries } from "./sample";

const KEY = "성과 1";
const nothing = () => {};
const chips = { self: { default: [] }, downward: { default: [] } };
const shared = { busy: false, expired: false, send: async () => undefined };
const proposed = entry({
  source: "w",
  quality: "ENOUGH",
  body: "점검표를 만들었습니다.",
  proposal: "점검표를 새로 만들었습니다.",
});

const renderCard = () => {
  const data = withEntries(samples.goalsOnly, { [KEY]: proposed });
  data.cards = { ...data.cards, [KEY]: card({ actual: "2.5", needs_actual: false }) };
  data.missing_items = { [KEY]: ["기간"] };
  return renderToStaticMarkup(
    <CardStep
      {...shared}
      data={data}
      cardKey={KEY}
      failed={new Map()}
      // 적용하지 않은 편집과 적던 요청이 함께 있습니다.
      draft={{ body: "고치던 글", revise: "두 문장으로" }}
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
const renderSkills = () =>
  renderToStaticMarkup(
    <CompetencyStep
      {...shared}
      data={withEntries(samples.performancesDone, { [COMPETENCIES[1]]: proposed })}
      drafts={{}}
      chips={chips}
      onDraft={nothing}
      onCards={nothing}
      onFinish={nothing}
    />,
  );

const screens: [string, () => string][] = [
  ["성과", renderCard],
  ["역량", renderSkills],
];

describe("새 화면의 AI 수정 칸", () => {
  it.each(screens)("%s에서 새 화면의 모양만 쓴다", (_, render) => {
    const html = render();
    expect(html).toContain("AI 개선 제안");
    const classes = [...html.matchAll(/class="([^"]*)"/g)].flatMap(([, names]) => names.split(" "));
    expect(classes.filter((name) => !name.startsWith("goal-"))).toEqual([]);
  });

  it.each(screens)("%s에서 제목 단계를 건너뛰지 않는다", (_, render) => {
    const levels = [...render().matchAll(/<h(\d)/g)].map(([, level]) => Number(level));
    levels.forEach((level, index) =>
      expect(level - (levels[index - 1] ?? 0)).toBeLessThanOrEqual(1),
    );
  });
});

it("옛 화면은 옛 모양 그대로 둔다", () => {
  const html = renderToStaticMarkup(
    <ReviseRequest
      entry={proposed}
      options={reviseOptions}
      missing={["기간"]}
      unsaved
      disabled={false}
      onRevise={async () => undefined}
      onApply={nothing}
      onKeep={nothing}
    />,
  );
  expect(html).not.toContain("goal-");
  for (const part of ["<h5>", 'class="chip"', 'class="compare"', 'class="primary"', 'class="note"'])
    expect(html).toContain(part);
});
