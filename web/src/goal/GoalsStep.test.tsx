import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { Data, EvaluationStage } from "../api";
import { GoalsStep } from "./GoalsStep";
import { samples } from "./sample";

const render = (data: Data, over: object = {}) =>
  renderToStaticMarkup(
    <GoalsStep
      data={data}
      goalsOnly={false}
      drafts={{ goals: "", work: "" }}
      unsent={() => false}
      onSorted={() => {}}
      busy={false}
      expired={false}
      onDraft={() => {}}
      send={async () => undefined}
      onWrite={() => {}}
      onReview={() => {}}
      {...over}
    />,
  );
const primaries = (html: string) =>
  [...html.matchAll(/<button[^>]*class="goal-primary"[^>]*>([^<]*)/g)].map(
    ([, label]) => label,
  );
const at = (data: Data, stage: EvaluationStage): Data => ({ ...data, stage });

it.each([
  ["empty", false, "목표별로 정리하기"],
  ["goalsOnly", false, "성과 쓰기"],
  ["toCheck", false, "성과 쓰기"],
  ["empty", true, "목표 정리하기"],
  ["goalsOnly", true, "목표 복사"],
] as const)("주 버튼은 하나다: %s", (name, goalsOnly, label) => {
  expect(primaries(render(samples[name], { goalsOnly }))).toEqual([label]);
});

it("올해 목표 적기에는 한 일 칸이 없고 복사해 두라고 안내한다", () => {
  const html = render(samples.goalsOnly, { goalsOnly: true });
  expect(html).not.toContain("한 일");
  expect(html).toContain(
    "목표는 1시간 동안 쓰지 않으면 지워집니다. 지금 복사해 두었다가 평가하는 날 여기에 붙여넣으세요.",
  );
});

it("실패해 남은 글은 접지 않고 그대로 보여 준다", () => {
  const drafts = { goals: "남은 목표 글", work: "남은 한 일 글" };
  const html = render(samples.toCheck, { drafts });
  expect(html).toContain("남은 목표 글");
  expect(html).toContain("남은 한 일 글");
  expect(render(samples.toCheck)).not.toContain("<textarea");
});

it("넣은 줄을 모두 보여 준다", () => {
  const html = render(samples.toCheck);
  for (const { text } of samples.toCheck.review.lines!) expect(html).toContain(text);
});

it("하향은 피평가자를 기준으로 쓰고 1차 의견 칸은 하향 2차에만 둔다", () => {
  const opinion = "1차 의견 붙여넣기(참고용)";
  const first = render(at(samples.empty, "하향 1차"));
  expect(first).toContain("피평가자의 목표");
  expect(first).toContain("직접 보거나 확인한 일");
  expect(first).not.toContain("내 목표");
  expect(first).not.toContain(opinion);
  expect(render(at(samples.empty, "하향 2차"))).toContain(opinion);
});

it("글을 붙여넣는 곳에서도 외부 AI가 켜졌을 때만 전송을 안내한다", () => {
  expect(render(samples.empty)).not.toContain("전송됩니다");
  const live = { ...samples.empty, provider: "p", provider_name: "가상 AI" };
  expect(render(live)).toContain("입력한 내용은 가상 AI에 전송됩니다.");
});

it("평가 쓰기에서는 줄마다 고치기가, 목표마다 한 일 더하기가 있다", () => {
  const html = render(samples.toCheck);
  for (const { text } of samples.toCheck.review.lines!)
    expect(html).toContain(`aria-label="한 일 고치기: ${text}"`);
  expect(html.match(/한 일 더하기/g)).toHaveLength(2);
});
