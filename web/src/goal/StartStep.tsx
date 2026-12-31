import type { Data, EvaluationStage } from "../api";
import { InputNotice } from "./InputNotice";
import {
  fromOldScreen,
  gradeNote,
  LEAD_ROLE,
  SELF_STAGE,
  stageOf,
  started,
  type StartChoice,
} from "./model";

const STAGES: EvaluationStage[] = ["셀프 평가", "하향 1차", "하향 2차"];

function Choices<T extends string>({
  legend,
  options,
  value,
  disabled,
  onChange,
}: {
  legend: string;
  options: readonly { value: T; label: string; hint?: string }[];
  value: T;
  disabled: boolean;
  onChange: (value: T) => void;
}) {
  return (
    <fieldset className="goal-choices" disabled={disabled}>
      <legend className="goal-legend">{legend}</legend>
      {options.map((option) => (
        <label className="goal-choice" key={option.value}>
          <input
            className="goal-radio"
            type="radio"
            name={legend}
            checked={option.value === value}
            onChange={() => onChange(option.value)}
          />
          <span>
            {option.label}
            {option.hint && <small className="goal-hint">{option.hint}</small>}
          </span>
        </label>
      ))}
    </fieldset>
  );
}

export function StartStep({
  data,
  choice,
  busy,
  expired,
  onChoose,
  onStart,
  onContinue,
  onReset,
}: {
  data: Data;
  choice: StartChoice;
  busy: boolean;
  expired: boolean;
  onChoose: (choice: StartChoice) => void;
  onStart: () => void;
  onContinue: () => void;
  onReset: () => void;
}) {
  const writing = started(data);
  const old = fromOldScreen(data);
  const chosenStage = choice.goalsOnly ? SELF_STAGE : choice.stage;
  const stage = writing ? stageOf(data) : chosenStage;
  const paused = busy || expired;
  return (
    <section className="goal-card">
      <h1 className="goal-title" tabIndex={-1}>
        성과리뷰 작성 지원
      </h1>
      {writing ? (
        <p className="goal-text">
          {old
            ? "목표 없이 쓰던 리뷰가 있습니다. 이 리뷰는 전에 쓰던 화면에서 이어 쓸 수 있습니다."
            : `쓰던 리뷰가 있습니다. (${stage})`}
        </p>
      ) : (
        <>
          <Choices
            legend="무엇을 하시나요?"
            options={[
              {
                value: "goals",
                label: "올해 목표 적기",
                hint: "복사해 두었다가 평가하는 날 붙여넣습니다.",
              },
              {
                value: "review",
                label: "리뷰 쓰기",
                hint: "목표와 한 일을 견주어 초안을 만듭니다.",
              },
            ]}
            value={choice.goalsOnly ? "goals" : "review"}
            disabled={paused}
            onChange={(value) =>
              onChoose({ ...choice, goalsOnly: value === "goals" })
            }
          />
          {!choice.goalsOnly && (
            <Choices
              legend="어떤 평가인가요?"
              options={STAGES.map((value) => ({ value, label: value }))}
              value={choice.stage}
              disabled={paused}
              onChange={(value) => onChoose({ ...choice, stage: value })}
            />
          )}
          {!choice.goalsOnly && choice.stage === SELF_STAGE && (
            <Choices
              legend="팀원인가요, 직책자인가요?"
              options={["팀원", LEAD_ROLE].map((value) => ({
                value,
                label: value,
              }))}
              value={choice.role}
              disabled={paused}
              onChange={(value) => onChoose({ ...choice, role: value })}
            />
          )}
        </>
      )}
      <div className="goal-notice">
        <InputNotice data={data} />
        <p className="goal-text">
          1시간 동안 쓰지 않으면 지워지니 필요한 글은 복사해 두세요. 실제
          평가로 제출되지 않습니다.
        </p>
        <details className="goal-scope">
          <summary className="goal-summary">시연 범위 안내</summary>
          <ul className="goal-list">
            <li>
              역할과 평가 단계는 질문과 안내 문구만 바꿉니다. 실제 조직, 사내
              계정, 평가 권한은 확인하지 않습니다.
            </li>
            <li>{gradeNote(stage)}</li>
            <li>
              글을 보관할 DB와 보안 환경이 아직 없습니다. 쓴 글은 지금 웹 세션에만
              잠시 두며, 서버를 다시 시작하면 1시간이 지나기 전에도 지워집니다.
            </li>
            <li>
              한 컴퓨터를 함께 쓰면 앞사람이 쓰던 글이 보일 수 있습니다. 다 쓴 글은
              복사한 뒤 새로 시작을 눌러 지우세요.
            </li>
            <li>
              Lemonbase·Works와 연동하지 않습니다. 실제 직원 이름과 사번은
              입력하지 마세요.
            </li>
          </ul>
        </details>
      </div>
      <div className="goal-actions">
        {(writing || expired) && (
          <button className="goal-plain" disabled={busy} onClick={onReset}>
            새로 시작
          </button>
        )}
        {old ? (
          <a className="goal-primary" href="?ui=old">
            이어서 쓰기
          </a>
        ) : (
          <button
            className="goal-primary"
            disabled={paused}
            onClick={writing ? onContinue : onStart}
          >
            {writing ? "이어서 쓰기" : "시작하기"}
          </button>
        )}
      </div>
    </section>
  );
}
