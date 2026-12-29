import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { Data } from "../api";
import { samples } from "./sample";
import { StartStep } from "./StartStep";

const render = (data: Data, over: object = {}) =>
  renderToStaticMarkup(
    <StartStep
      data={data}
      choice={{ goalsOnly: false, role: "팀원", stage: "셀프 평가" }}
      busy={false}
      expired={false}
      onChoose={() => {}}
      onStart={() => {}}
      onContinue={() => {}}
      onReset={() => {}}
      {...over}
    />,
  );

it("외부 AI가 켜졌을 때만 서버가 알려 준 이름으로 전송을 안내한다", () => {
  expect(render(samples.empty)).not.toContain("전송됩니다");
  const live = { ...samples.empty, provider: "p", provider_name: "가상 AI" };
  expect(render(live)).toContain("입력한 내용은 가상 AI에 전송됩니다.");
});

it("역할은 셀프 평가에서만 묻는다", () => {
  const question = "팀원인가요, 직책자인가요?";
  const choice = (goalsOnly: boolean, stage: string) => ({
    choice: { goalsOnly, role: "팀원", stage },
  });
  expect(render(samples.empty)).toContain(question);
  expect(render(samples.empty, choice(false, "하향 1차"))).not.toContain(question);
  expect(render(samples.empty, choice(true, "셀프 평가"))).not.toContain(question);
});

it("쓰던 리뷰가 있으면 고르기 대신 이어서 쓰기와 새로 시작을 보여 준다", () => {
  const html = render(samples.writing);
  expect(html).toContain("이어서 쓰기");
  expect(html).toContain("새로 시작");
  expect(html).not.toContain("무엇을 하시나요?");
  expect(html).not.toContain("?ui=old");
});

it("목표 없이 쓰던 리뷰는 지금 화면에서 이어 쓰게 한다", () => {
  expect(render(samples.oldReview)).toContain('href="?ui=old"');
});

it("세션이 만료되면 새로 시작만 누를 수 있다", () => {
  const html = render(samples.empty, { expired: true });
  expect(html).toMatch(/<button[^>]*disabled[^>]*>시작하기/);
  expect(html).toMatch(/<button(?![^>]*disabled)[^>]*>새로 시작/);
});
