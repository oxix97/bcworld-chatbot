// 지금 화면(main.tsx)과 목표를 먼저 적는 화면이 함께 쓰는 AI 수정 요청입니다.
import { useState } from "react";
import { Lightbulb } from "lucide-react";
import type { Entry } from "../api";

// 코멘트 개선 화면에서 고르는 방향입니다(#295). request를 그대로 AI에 보냅니다.
export const reviseOptions: readonly {
  label: string;
  request: string;
  needsResult?: boolean;
}[] = [
  {
    label: "간결하게",
    request:
      "겹치는 말과 없어도 뜻이 통하는 말을 줄여 더 짧게 쓴다. 지금 문안에 없는 내용은 더하지 않고, 수치, 기간, 직접 한 일은 빼지 않는다. 원인과 계획은 한 문장으로 합치지 않는다.",
  },
  {
    label: "문장 다듬기",
    request:
      "어색한 표현과 문장 연결을 다듬고, 근거에 있는데 문안에 빠진 대상과 방법을 넣어 구체적으로 쓴다. 원인과 계획은 한 문장으로 합치지 않는다.",
  },
  {
    label: "결과를 앞에",
    request:
      "확인된 결과를 첫 문장에 쓰고, 이어서 직접 한 일을 쓴다. 첫 문장은 '다음 날'처럼 앞 문장이 있어야 뜻이 통하는 말로 시작하지 않고, 같은 결과를 뒤에서 되풀이하지 않는다.",
    needsResult: true,
  },
];
export function MissingItems({
  items,
  className = "amber missingItems",
}: {
  items?: string[];
  className?: string;
}) {
  if (!items?.length) return null;
  return (
    <p className={className} role="status">
      초안에 넣지 못한 내용 {items.length}건: {items.join(", ")}
    </p>
  );
}
export function ReviseRequest({
  entry,
  options,
  missing,
  unsaved,
  disabled,
  typed,
  onType,
  onRevise,
  as: Heading = "h5",
  onApply,
  onKeep,
}: {
  entry: Entry;
  options: typeof reviseOptions;
  missing?: string[];
  unsaved: boolean;
  disabled: boolean;
  // 화면을 떠나도 적던 요청을 남기려면 밖에서 갖고 있습니다.
  typed?: string;
  onType?: (text: string) => void;
  // 응답의 제안입니다. 실패하면 undefined입니다.
  onRevise: (request: string) => Promise<string | undefined>;
  // 새 화면이 주는 제목 단계입니다. 주지 않으면 옛 화면의 모양으로 그립니다.
  as?: "h2" | "h3" | "h5";
  onApply: () => void;
  onKeep: () => void;
}) {
  const [own, setOwn] = useState("");
  const text = typed ?? own;
  const setText = onType ?? setOwn;
  const [waiting, setWaiting] = useState("");
  const [proposedBy, setProposedBy] = useState("");
  const goal = Heading !== "h5";
  const look = (name: string, old?: string) => (goal ? name : old);
  const written = (body: string) =>
    goal ? <p className="goal-written">{body}</p> : body;
  async function ask(label: string, request: string) {
    setWaiting(label);
    const proposal = await onRevise(request);
    setWaiting("");
    // 실패했거나 바뀐 것이 없으면 이전 제안의 이름과 적은 글을 그대로 둡니다.
    if (proposal === undefined || proposal === entry.proposal) return false;
    setProposedBy(label);
    return true;
  }
  const apply = (
    <button
      key="apply"
      className={look("goal-second", "primary")}
      disabled={disabled}
      onClick={onApply}
    >
      제안 적용
    </button>
  );
  const keep = (
    <button
      key="keep"
      className={look("goal-plain")}
      disabled={disabled}
      onClick={onKeep}
    >
      제안 거절
    </button>
  );
  return (
    <>
      <article className={look("goal-revise")}>
        <Heading className={look("goal-legend")}>AI에게 수정 요청</Heading>
        <div className={look("goal-options", "actions chipRow")}>
          {options.map(({ label, request }) => (
            <button
              key={label}
              type="button"
              className={look("goal-option", "chip")}
              aria-pressed={waiting === label}
              disabled={disabled}
              onClick={() => ask(label, request)}
            >
              {label}
            </button>
          ))}
        </div>
        <form
          className={look("goal-revise-form")}
          onSubmit={async (ev) => {
            ev.preventDefault();
            if (disabled || !text.trim()) return;
            if (await ask("직접 입력", text.trim())) setText("");
          }}
        >
          <input
            className={look("goal-input")}
            aria-label="수정 요청 직접 입력"
            placeholder="예) 두 문장으로 줄여 주세요"
            maxLength={200}
            disabled={disabled}
            value={text}
            onChange={(ev) => setText(ev.target.value)}
          />
          <button
            className={look("goal-second")}
            disabled={disabled || !text.trim()}
          >
            제안 받기
          </button>
        </form>
        <small className={look("goal-hint")}>
          확인된 사실 안에서만 고칩니다. 새 내용은 더하지 않습니다.
        </small>
        {unsaved && (
          <p className={look("goal-warning goal-text", "amber")}>
            적용하지 않은 편집은 제안에 들어가지 않습니다.
          </p>
        )}
        {waiting && (
          <p role="status">'{waiting}' 요청으로 고치고 있습니다…</p>
        )}
      </article>
      {entry.proposal && (
        <div className={look("goal-compare", "compare")}>
          <article className={look("goal-revise", "light")}>
            <Heading className={look("goal-legend")}>기존 코멘트</Heading>
            {written(entry.body)}
          </article>
          <article className={look("goal-revise", "suggest")}>
            <Heading className={look("goal-legend")}>
              AI 개선 제안{proposedBy && ` · ${proposedBy}`}
            </Heading>
            {written(entry.proposal)}
            <div className={look("goal-form-actions", "actions")}>
              {/* 새 화면은 '취소'와 '반영'처럼 할 일을 오른쪽 끝에 둡니다. */}
              {goal ? [keep, apply] : [apply, keep]}
            </div>
          </article>
        </div>
      )}
      <MissingItems items={missing} />
      {entry.proposal && (
        <article className={look("goal-revise", "note")}>
          {!goal && <Lightbulb />}
          <div className={look("goal-hint")}>
            개선 제안 이유
            <p>
              {entry.feedback.suggestion ||
                "확인된 사실을 바탕으로 표현을 검토하세요."}
            </p>
          </div>
        </article>
      )}
    </>
  );
}
