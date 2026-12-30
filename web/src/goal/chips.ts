// 새 화면의 답 예시입니다. 누르기만 해서 하지 않은 일이 평가문에 실리지 않게, 빈칸(…)을 채우는 틀만 둡니다.
// 빈칸 뒤에 새 말을 쓰면 model.ts의 hasBlank에도 더해야 화면이 빈칸으로 알아봅니다.
import type { Chips } from "./EntryParts";

const self: Chips["self"] = {
  업무: [
    { label: "맡은 업무와 과제", text: "맡은 업무는 …이고, 해결해야 했던 과제는 …입니다." },
    { label: "상황과 역할", text: "당시 상황은 …였고, 맡은 역할은 …입니다." },
  ],
  행동: [
    { label: "직접 한 일", text: "제가 직접 …했습니다." },
    { label: "일한 방법", text: "제가 …하는 방법으로 …했습니다." },
  ],
  결과: [{ label: "확인한 결과", text: "확인한 결과는 …입니다." }],
  문제해결능력: [
    { label: "원인과 해결", text: "제가 …에서 원인을 찾아 …해서 해결했습니다." },
  ],
  전문성: [{ label: "기준에 맞춰 한 일", text: "제가 …에 맞춰 …했습니다." }],
  원인: [
    { label: "가장 큰 이유", text: "가장 큰 이유는 …입니다." },
    { label: "예상하지 못한 일", text: "예상하지 못한 일은 …입니다." },
  ],
  대응: [
    { label: "시도한 일", text: "제가 …했습니다." },
    { label: "따로 시도한 일 없음", text: "따로 시도한 일은 없어요." },
  ],
  계획: [{ label: "다음 계획", text: "다음에는 …하겠습니다." }],
  // 기여 질문(#242)에는 행동·결과를 적는 기본 예시가 맞지 않아 두지 않습니다.
  기여: [],
  default: [
    { label: "직접 한 일", text: "제가 직접 …했습니다." },
    { label: "확인한 결과", text: "그 결과 확인한 변화는 …입니다." },
  ],
};

// '제가 …' 문장은 서버가 평가자의 지원으로 나누므로(#106) 하향에서는 피평가자를 주어로 씁니다.
// 서버가 문장 앞의 '피평가자가'를 '피평가자는'으로 바꾸므로, 주어 바로 뒤에 '…은'이 오면 안 됩니다.
const downward: Chips["downward"] = {
  ...Object.fromEntries(
    Object.entries(self).map(([topic, list]) => [
      topic,
      list.map(({ label, text }) => ({ label, text: text.replaceAll("제가", "피평가자가") })),
    ]),
  ),
  계획: [{ label: "밝힌 계획", text: "피평가자는 다음에 …하겠다고 밝혔습니다." }],
};

export const chips: Chips = { self, downward };
