import { expect, it } from "vitest";
import { chips } from "./chips";
import { hasBlank } from "./model";

const texts = (set: (typeof chips)["self"]) =>
  Object.values(set).flatMap((list) => list.map(({ text }) => text));

it("답 예시는 채워야 하는 틀이고, 하지 않은 일을 문장으로 대신 적지 않는다", () => {
  for (const text of [...texts(chips.self), ...texts(chips.downward)])
    if (text !== "따로 시도한 일은 없어요.") {
      const parts = text.split("…");
      expect(parts.length, text).toBeGreaterThan(1);
      // 빈칸을 하나만 남기고 채워도, 채우면서 뒤를 띄어 써도 알아봅니다.
      for (let left = 1; left < parts.length; left += 1)
        for (const blank of ["…", "… "]) {
          const filled = parts.reduce((all, part, i) => all + (i === left ? blank : "내용") + part);
          expect(hasBlank(filled), filled).toBe(true);
        }
      expect(hasBlank(parts.join("내용")), text).toBe(false);
    }
});

it("하향의 답 예시는 피평가자를 주어로 쓴다", () => {
  expect(Object.keys(chips.downward)).toEqual(Object.keys(chips.self));
  for (const text of texts(chips.downward)) {
    expect(text).not.toMatch(/제가|저는|하겠습니다/);
    // 서버가 '피평가자는'으로 바꾸면 '피평가자는 밝힌 계획은'처럼 주어가 겹칩니다.
    expect(text).not.toMatch(/^피평가자[가는] [^…]*[은는] …/);
  }
});

it("틀의 빈칸만 빈칸으로 보고, 말줄임표로 쓴 글은 막지 않는다", () => {
  expect(hasBlank("가장 큰 이유는 …입니다.")).toBe(true);
  expect(hasBlank("전표가 늦게 들어왔습니다… 그래서 밀렸습니다.")).toBe(false);
  expect(hasBlank("전표가 늦게 들어왔습니다…그래서 밀렸습니다.")).toBe(false);
  expect(hasBlank("전표가 늦게 들어왔습니다.")).toBe(false);
});
