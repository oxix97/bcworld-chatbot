// 앱이 확인하지 못한 목표와 실적을 사용자에게 묻는 화면입니다(#308).
import { cloneElement, isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { Card, Data, Goal } from "../api";
import { CardStep } from "./CardStep";
import { CompetencyStep } from "./CompetencyStep";
import { QuestionBox, unsentTexts } from "./EntryParts";
import { FinishStep } from "./FinishStep";
import { GoalForm, GoalsStep, type Refuse } from "./GoalsStep";
import { OVERALL, refusedText } from "./model";
import { card, COMPETENCIES, entry, samples, withEntries } from "./sample";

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
const cardStep = (goal: Partial<Goal>, read: Partial<Card>, over: object = {}) => {
  const item = entry({ source: "w", quality: "SUFFICIENT", body: "점검표를 만들었습니다." });
  const data = withEntries(withGoal(goal), { [KEY]: item });
  data.cards = {
    ...data.cards,
    [KEY]: card({ actual: "2.5", needs_actual: false, ...read }),
  };
  return (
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
    />
  );
};
const renderCard = (...step: Parameters<typeof cardStep>) =>
  renderToStaticMarkup(cardStep(...step));
const goalsStep = (goal: Partial<Goal>, fix?: object, over: object = {}) => (
    <GoalsStep
      data={withGoal(goal)}
      goalsOnly={false}
      drafts={{ goals: "", work: "", fix: fix as never }}
      unsent={() => false}
      onSorted={nothing}
      busy={false}
      expired={false}
      onDraft={nothing}
      send={async () => undefined}
      onWrite={nothing}
      onReview={nothing}
      {...over}
    />
);
const renderGoals = (...step: Parameters<typeof goalsStep>) =>
  renderToStaticMarkup(goalsStep(...step));

// 화면을 그리면서 요소를 모아, 브라우저 없이 버튼의 onClick을 부릅니다.
type Drawn = ReactElement<Record<string, any>>;
function inside(node: ReactNode): Drawn[] {
  if (Array.isArray(node)) return node.flatMap(inside);
  if (!isValidElement<Record<string, any>>(node)) return [];
  const { type, props } = node;
  if (typeof type === "function")
    return inside((type as (props: object) => ReactNode)(props));
  return [node, ...inside(props.children)];
}
function draw(step: ReactElement): Drawn[] {
  let drawn: Drawn[] = [];
  function Probe() {
    drawn = inside(step);
    return null;
  }
  renderToStaticMarkup(<Probe />);
  return drawn;
}
const press = (drawn: Drawn[], label: string) =>
  drawn
    .find(({ type, props }) => type === "button" && props.children === label)!
    .props.onClick();
// 보낸 명령을 지금 응답으로 만들어 돌려줍니다.
const sentBy = (send: ReturnType<typeof vi.fn>, data = withGoal({})) => {
  const [body] = send.mock.calls[0][0];
  return typeof body === "function" ? body(data) : body;
};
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

describe("누르면", () => {
  const [g1, g2] = samples.goalsOnly.review.goals!;
  const sender = (answer?: Data) => vi.fn(async (..._: unknown[]) => answer);

  it("목표의 '맞습니다'는 화면에서 본 목표 그대로 확인 요청만 끈다", () => {
    const steps = [
      (send: unknown) => cardStep({ guessed: true }, {}, { send }),
      (send: unknown) => goalsStep({ guessed: true }, undefined, { send }),
    ];
    for (const step of steps) {
      const send = sender();
      press(draw(step(send)), "맞습니다");
      // 기다리는 동안 다른 탭에서 목표값이 바뀌었습니다.
      expect(sentBy(send, withGoal({ target: "3", guessed: true }))).toEqual({
        op: "goals",
        goals: [{ ...g1, guessed: false }, g2],
      });
    }
  });

  it("실적의 '맞습니다'는 화면의 값을 보낸다", () => {
    const send = sender();
    press(draw(cardStep({}, { actual_guessed: true }, { send })), "맞습니다");
    expect(sentBy(send)).toEqual({ op: "actual", text: "2.5" });
  });

  it.each<[string, Partial<Goal>, Partial<Goal>, boolean]>([
    ["짐작한 목표를 고쳤다", { guessed: true }, { name: "새 이름" }, false],
    ["읽지 못한 목표값을 적었다", { guessed: true, target: "" }, { target: "2" }, false],
    ["읽지 못한 목표의 이름만 고쳤다", { guessed: true, target: "" }, { name: "새 이름" }, true],
    ["읽지 못한 목표에 빈칸만 적었다", { guessed: true, target: "" }, { target: " " }, true],
    ["읽은 목표값을 스스로 비웠다", { guessed: true }, { target: "" }, false],
    ["수치 없는 목표를 고쳤다", { target: "" }, { name: "새 이름" }, false],
  ])("'고친 내용 반영'의 확인 요청: %s", (_, goal, changed, guessed) => {
    const steps = [
      (send: unknown) => cardStep(goal, {}, { send, draft: { goal: changed } }),
      (send: unknown) => goalsStep(goal, { id: "g1", goal: changed }, { send }),
    ];
    for (const step of steps) {
      const send = sender();
      press(draw(step(send)), "고친 내용 반영");
      expect(sentBy(send, withGoal(goal)).goals[0]).toEqual({
        ...g1,
        ...goal,
        ...changed,
        guessed,
      });
      // 거절된 까닭을 이 칸에서 받습니다.
      expect(send.mock.calls[0][3]).toBeTypeOf("function");
    }
  });

  it("고치는 칸이 남아 있을 때만 거절된 까닭을 그 자리에서 받는다", () => {
    const onSubmit = vi.fn();
    const drawn = draw(
      <GoalForm
        goal={g1}
        changed={{}}
        paused={false}
        onChange={nothing}
        onSubmit={onSubmit}
        onClose={nothing}
      />,
    );
    press(drawn, "고친 내용 반영");
    const [, refuse] = onSubmit.mock.calls[0];
    // 칸이 닫혔으면 GoalApp이 화면 위에 보여 줍니다.
    expect(refuse("가상 거절")).toBe(false);
    drawn.find(({ props }) => props.className === "goal-form")!.props.ref.current = {};
    expect(refuse("가상 거절")).toBe(true);
  });

  it("거절되면 고치던 목표를 그대로 두고, 받아들여지면 칸을 닫는다", async () => {
    for (const [answer, closed] of [
      [undefined, 0],
      [samples.goalsOnly, 1],
    ] as const) {
      const send = sender(answer);
      const onDraft = vi.fn();
      const draft = { goal: { target: "두 시간 반" } };
      press(draw(cardStep({}, {}, { send, draft, onDraft })), "고친 내용 반영");
      await send.mock.results[0].value;
      await Promise.resolve();
      expect(onDraft).toHaveBeenCalledTimes(closed);
    }
  });
});

it("다른 리뷰로 바뀌면 카드에서 고치던 목표 이름을 따로 보여 준다", () => {
  const drafts = { goals: "", work: "" };
  expect(unsentTexts(drafts, { g1: { goal: { name: "고치던 이름" } } })).toBe("고치던 이름");
});

it("확인 전에는 AI 수정에서 결과를 앞세우지 않는다", () => {
  const lines = [{ quote: "월 마감을 2시간에 끝냄", text: "", status: "applied", values: [] }];
  const read = { lines: lines as never };
  const revising = (over: Partial<Card>, goal: Partial<Goal> = {}) => {
    const step = cardStep(goal, { ...read, ...over }, { draft: { revise: "" } });
    const { data } = step.props as { data: Data };
    data.review.experiences = { w: { result: "2시간에 끝냄" } as never };
    data.review.entries[KEY].proposal = "제안";
    return renderToStaticMarkup(step);
  };
  expect(revising({})).toContain("결과를 앞에");
  expect(revising({ actual_guessed: true })).not.toContain("결과를 앞에");
  expect(revising({}, { guessed: true })).not.toContain("결과를 앞에");
});

it("다른 값을 적어야 견줄 수 있으면 확인만 하면 된다고 말하지 않는다", () => {
  const html = renderCard({}, { actual_guessed: true, actual_hint: "줄인 양을 적어 주세요" });
  expect(html).toContain(ACTUAL_ASK);
  expect(html).not.toContain(NOTE);
});

it("확인 버튼의 이름이 서로 다르다", () => {
  const names = (html: string) =>
    [...html.matchAll(/aria-label="((?:맞습니다|고치기|수치 없는)[^"]*)"/g)].map(([, name]) => name);
  const goal = "월 마감 처리 시간 줄이기";
  expect(names(renderCard({ guessed: true }, { actual_guessed: true }))).toEqual([
    `고치기: ${goal}`,
    `맞습니다: ${goal}`,
    "맞습니다: 실적 2.5시간",
  ]);
  const all = names(renderGoals({ target: "", guessed: true }));
  expect(all).toContain(`수치 없는 목표입니다: ${goal}`);
  expect(all).toContain("맞습니다: 신입 교육 참여 늘리기");
});

it("기다리는 동안에는 실적 칸에 더 적을 수 없다", () => {
  const field = (busy: boolean) =>
    renderCard({}, {}, { busy }).match(/<input[^>]*aria-label="실적 고치기"[^>]*>/)![0];
  expect(field(true)).toContain("readOnly");
  expect(field(false)).not.toContain("readOnly");
});

it("확인을 요청한 목표를 고치면 목표값 칸부터 연다", () => {
  const focused = (goal: Partial<Goal>) =>
    draw(cardStep(goal, {}, { draft: { goal: {} } })).find(
      ({ type, props }) => type === "input" && props.autoFocus,
    )!.props.value;
  expect(focused({ guessed: true })).toBe("2");
  expect(focused({})).toBe("월 마감 처리 시간 줄이기");
});

it.each([
  ["확정한 뒤 바뀐 글", "NEEDS_REVIEW", { op: "edit", text: "내가 쓴 글" }],
  ["쓰는 중인 글", "EDITING", { op: "keep" }],
] as const)("제안을 거절하면 내 글을 남긴다: %s", (_, status, body) => {
  const send = vi.fn(async () => undefined);
  const step = cardStep({}, { lines: [] }, { send });
  const item = entry({ source: "w", status, body: "내가 쓴 글", proposal: "새 글" });
  const drawn = draw(cloneElement(step, { data: withEntries(step.props.data, { [KEY]: item }) }));
  press(drawn, "제안 거절");
  expect(sentBy(send)).toEqual(body);
});

describe("서버가 거절하면 까닭을 위에 보이고 내 글을 고치는 칸을 연다", () => {
  const NUMBERS = "수치의 항목과 기간을 입력한 근거 그대로 확인해 주세요.";
  const mine = { source: "w", quality: "SUFFICIENT", body: "12건" } as const;
  // GoalApp처럼 거절된 까닭을 넘깁니다. false를 돌려줘야 화면 위에도 까닭이 나옵니다.
  const refusing = (reason = NUMBERS) =>
    vi.fn(async (_bodies: object[], _sent?: unknown, _key?: string, refuse?: Refuse) => {
      expect(refuse?.(reason)).toBe(false);
      return undefined;
    });
  // 앞서 취소하면 빈 칸이 남아 있습니다. 고치던 글이 있으면 그대로 둡니다.
  const opens = (change: (now: object) => object) => {
    expect(change({ body: undefined })).toEqual({ body: "12건" });
    expect(change({ body: "고치던 글" })).toEqual({ body: "고치던 글" });
  };
  const pressPrimary = (drawn: Drawn[]) =>
    drawn.find(({ props }) => props.className === "goal-primary")!.props.onClick();

  it("제안 거절", () => {
    const [onDraft, send] = [vi.fn(), refusing()];
    const step = cardStep({}, { lines: [] }, { onDraft, send });
    const item = entry({ ...mine, status: "NEEDS_REVIEW", proposal: "15건" });
    press(
      draw(cloneElement(step, { data: withEntries(step.props.data, { [KEY]: item }) })),
      "제안 거절",
    );
    opens(onDraft.mock.lastCall![0]);
  });

  it("성과 확정", () => {
    const onDraft = vi.fn();
    const onSettle = vi.fn((_body: object, refuse?: Refuse) => void refuse?.(NUMBERS));
    const step = cardStep({}, {}, { onDraft, onSettle });
    pressPrimary(
      draw(cloneElement(step, { data: withEntries(step.props.data, { [KEY]: entry(mine) }) })),
    );
    opens(onDraft.mock.lastCall![0]);
  });

  const [first, second] = COMPETENCIES;
  const skills = (send: ReturnType<typeof refusing>, onDraft: () => void) =>
    draw(
      <CompetencyStep
        data={withEntries(samples.performancesDone, { [first]: entry(mine), [second]: entry(mine) })}
        drafts={{}}
        busy={false}
        expired={false}
        chips={{ self: { default: [] }, downward: { default: [] } }}
        onDraft={onDraft}
        onCards={nothing}
        onFinish={nothing}
        send={send}
      />,
    );
  it("역량 하나 확정", () => {
    const onDraft = vi.fn();
    press(skills(refusing(), onDraft), "이 역량만 확정");
    expect(onDraft.mock.lastCall![0]).toBe(first);
    opens(onDraft.mock.lastCall![1]);
  });
  it("역량을 묶어 확정하면 거절된 역량만 연다", () => {
    const onDraft = vi.fn();
    pressPrimary(skills(refusing(`${second}: ${NUMBERS}`), onDraft));
    expect(onDraft.mock.calls.map(([name]) => name)).toEqual([second]);
    opens(onDraft.mock.lastCall![1]);
    // 어느 역량인지 모르는 까닭이면 열지 않습니다.
    onDraft.mockClear();
    pressPrimary(skills(refusing("서버 응답을 받지 못했습니다."), onDraft));
    expect(onDraft).not.toHaveBeenCalled();
  });

  it("종합 확정", () => {
    const onDraft = vi.fn();
    pressPrimary(
      draw(
        <FinishStep
          data={withEntries(samples.allDone, { [OVERALL]: entry({ ...mine, source: "" }) })}
          drafts={{}}
          busy={false}
          expired={false}
          onDraft={onDraft}
          onGo={nothing}
          send={refusing()}
        />,
      ),
    );
    expect(onDraft.mock.lastCall![0]).toBe(OVERALL);
    opens(onDraft.mock.lastCall![1]);
  });

  it("수치 때문에 거절됐을 때만 옛 수치를 확인하라고 한 줄 더한다", () => {
    const hint = "글에 고치기 전 수치가 남아 있는지 확인해 주세요.";
    for (const op of ["confirm", "accept", "edit"])
      expect(refusedText(op, NUMBERS)).toBe(`${NUMBERS}\n${hint}`);
    expect(refusedText("confirm_all", `${first}: ${NUMBERS}`)).toBe(`${first}: ${NUMBERS}\n${hint}`);
    expect(refusedText("accept", "근거를 먼저 추가하세요.")).toBe("근거를 먼저 추가하세요.");
    // 답이나 한 일을 보낸 것이면 고칠 글이 아직 없습니다.
    expect(refusedText("chat", NUMBERS)).toBe(NUMBERS);
    expect(refusedText(undefined, NUMBERS)).toBe(NUMBERS);
  });
});

it("답을 적기 시작한 질문을 기억하고, 이어 적을 때는 바꾸지 않는다", () => {
  const write = vi.fn();
  const type = (draft: object, text: string) => {
    const box = (
      <QuestionBox
        data={samples.writing}
        entryKey="성과 2"
        label="새 질문"
        chips={{ default: [] }}
        draft={draft}
        tools={{ write } as never}
        paused={false}
      />
    );
    draw(box)
      .find(({ type }) => type === "textarea")!
      .props.onChange({ target: { value: text } });
    return write.mock.lastCall![0];
  };
  expect(type({}, "답")).toEqual({ answer: "답", asked: "새 질문" });
  expect(type({ answer: "답", asked: "앞 질문" }, "답변")).toEqual({
    answer: "답변",
    asked: "앞 질문",
  });
});

it("지워진다고 안내하고 정리했을 때만 보내지 않은 글을 비운다", async () => {
  vi.stubGlobal("confirm", () => true);
  const sort = async (place: string, accepts: string[]) => {
    const onSorted = vi.fn();
    const send = vi.fn(async (bodies: { op: string }[], sent: (body: object) => void) => {
      bodies.filter(({ op }) => accepts.includes(op)).forEach(sent);
      return undefined;
    });
    const drafts = { goals: "새 목표", work: "점검표를 만듦" };
    const unsent = (id: string) => id === place;
    press(draw(goalsStep({}, undefined, { drafts, send, unsent, onSorted })), "목표별로 정리하기");
    await vi.waitFor(() => expect(send).toHaveBeenCalledOnce());
    return onSorted.mock.calls;
  };
  const ids = withGoal({}).review.goals!.map(({ id }) => id);
  expect(await sort("g1", ["goals_read", "sort"])).toEqual([[["목표 외 업무", ...ids]]]);
  // 정리하지 못했거나 안내하지 않았으면 남깁니다.
  expect(await sort("g1", ["goals_read"])).toEqual([]);
  expect(await sort("", ["goals_read", "sort"])).toEqual([]);
  vi.unstubAllGlobals();
});

it("보내지 않은 글이 있는 카드가 있으면 다시 정리하기 전에 묻는다", () => {
  const ask = vi.fn(() => false);
  vi.stubGlobal("confirm", ask);
  const sort = (place: string) => {
    const send = vi.fn(async () => undefined);
    const drafts = { goals: "", work: "점검표를 만듦" };
    press(draw(goalsStep({}, undefined, { drafts, send, unsent: (id: string) => id === place })), "목표별로 정리하기");
    return send;
  };
  expect(sort("목표 외 업무")).not.toHaveBeenCalled();
  expect(sort("g1")).not.toHaveBeenCalled();
  expect(ask).toHaveBeenCalledTimes(2);
  expect(sort("")).toHaveBeenCalledOnce();
  expect(ask).toHaveBeenCalledTimes(2);
  vi.unstubAllGlobals();
});
