// 앱이 확인하지 못한 목표와 실적을 사용자에게 묻는 화면입니다(#308).
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { Card, Data, Goal } from "../api";
import { CardStep } from "./CardStep";
import { GoalsStep } from "./GoalsStep";
import { card, entry, samples, withEntries } from "./sample";

const KEY = "성과 1";
const NOTE = "확인하면 목표와 견준 문장이 초안에 들어갑니다.";
const UNREAD = "목표값을 읽지 못했습니다. 고쳐 적어 주세요.";
const GOAL_ASK = "2시간 이하로 읽었습니다. 맞나요?";
const ACTUAL_ASK = "2.5시간으로 읽었습니다. 맞나요?";
const nothing = () => {};
const judged = { outcome: "미달", gap_text: "목표보다 0.5시간 많습니다" } as const;

const withGoal = (over: Partial<Goal>): Data => {
  const [first, ...rest] = samples.goalsOnly.review.goals!;
  const { review } = samples.goalsOnly;
  return {
    ...samples.goalsOnly,
    review: { ...review, goals: [{ ...first, ...over }, ...rest] },
  };
};
const renderCard = (goal: Partial<Goal>, read: Partial<Card>, over: object = {}) => {
  const item = entry({ source: "w", quality: "SUFFICIENT", body: "점검표를 만들었습니다." });
  const data = withEntries(withGoal(goal), { [KEY]: item });
  data.cards = {
    ...data.cards,
    [KEY]: card({ actual: "2.5", needs_actual: false, ...read }),
  };
  return renderToStaticMarkup(
    <CardStep
      data={data}
      cardKey={KEY}
      failed={new Map()}
      draft={{}}
      busy={false}
      expired={false}
      chips={{ self: { default: [] }, downward: { default: [] } }}
      onDraft={nothing}
      onOpen={nothing}
      onRetry={nothing}
      onSettle={nothing}
      onNext={nothing}
      onLines={nothing}
      send={async () => undefined}
      {...over}
    />,
  );
};
const renderGoals = (goal: Partial<Goal>, fix?: object) =>
  renderToStaticMarkup(
    <GoalsStep
      data={withGoal(goal)}
      goalsOnly={false}
      drafts={{ goals: "", work: "", fix: fix as never }}
      busy={false}
      expired={false}
      onDraft={nothing}
      send={async () => undefined}
      onWrite={nothing}
      onReview={nothing}
    />,
  );
const buttons = (html: string) =>
  [...html.matchAll(/<button[^>]*>([^<]*)<\/button>/g)].map(([, label]) => label);
const primary = (html: string) => html.match(/<button[^>]*class="goal-primary"[^>]*>/)![0];

it("목표값을 읽지 못한 목표는 고치거나 수치가 없다고 답하게 한다", () => {
  const html = renderGoals({ target: "", guessed: true });
  expect(html).toContain(UNREAD);
  expect(buttons(html)).toContain("수치 없는 목표입니다");
  // 목표 두 개에 고치기가 하나씩입니다. 두 번째 목표는 방향을 짐작해 '맞습니다'가 있습니다.
  expect(buttons(html).filter((label) => label === "고치기")).toHaveLength(2);
  expect(buttons(html).filter((label) => label === "맞습니다")).toHaveLength(1);
  expect(primary(html)).not.toContain("disabled");
  expect(renderGoals({ target: "", guessed: false })).not.toContain(UNREAD);
});

it("목표값과 기준값 칸에는 숫자만 적으라고 알린다", () => {
  expect(renderGoals({}, { id: "g1" }).match(/숫자만/g)).toHaveLength(2);
});

it("카드에서 목표를 확인하거나 그 자리에서 고칠 수 있다", () => {
  const html = renderCard({ guessed: true }, judged);
  expect(html).toContain(GOAL_ASK);
  expect(html).toContain(NOTE);
  expect(buttons(html)).toContain("맞습니다");
  expect(html).not.toContain(judged.gap_text);
  expect(primary(html)).not.toContain("disabled");
  const fixing = renderCard({ guessed: true }, {}, { draft: { goal: { target: "2.5" } } });
  expect(fixing).toContain('value="2.5"');
  expect(buttons(fixing)).toContain("고친 내용 반영");
  // 카드에서는 목표를 지우거나 옮기지 않습니다.
  expect(buttons(fixing)).not.toContain("목표 지우기");
  expect(buttons(fixing)).not.toContain("위로 옮기기");
  expect(primary(fixing)).toContain("disabled");
});

it("카드에서도 읽지 못한 목표값을 묻는다", () => {
  const html = renderCard(
    { target: "", guessed: true },
    { goal_text: "", actual: "", needs_actual: false },
  );
  expect(html).toContain(UNREAD);
  expect(buttons(html)).toContain("수치 없는 목표입니다");
  expect(buttons(html)).not.toContain("맞습니다");
  // 수치가 없다고 답하면 견준 문장이 생기지 않습니다.
  expect(html).not.toContain(NOTE);
});

it("카드에서 실적을 확인할 수 있고 확인 전에는 이뤘는지 보여 주지 않는다", () => {
  const html = renderCard({}, { ...judged, actual_guessed: true });
  expect(html).toContain(ACTUAL_ASK);
  expect(html).toContain(NOTE);
  expect(buttons(html).filter((label) => label === "맞습니다")).toHaveLength(1);
  expect(html).not.toContain(judged.gap_text);
  expect(primary(html)).not.toContain("disabled");
  const typing = renderCard({}, { actual_guessed: true }, { draft: { actual: "3" } });
  expect(typing).not.toContain(ACTUAL_ASK);
});

it("목표와 실적을 함께 물어도 안내는 한 번만 한다", () => {
  const html = renderCard({ guessed: true }, { actual_guessed: true });
  expect(html.split(NOTE)).toHaveLength(2);
});

it.each([
  ["확인이 끝난 응답", { actual_guessed: false }],
  ["확인 요청 칸이 없는 응답", {}],
])("물을 것이 없으면 아무것도 더 보이지 않는다: %s", (_, over) => {
  const html = renderCard({}, { ...judged, ...over });
  expect(html).not.toContain("맞나요?");
  expect(html).not.toContain("맞습니다");
  expect(html).not.toContain(NOTE);
  expect(html).toContain(judged.gap_text);
});
