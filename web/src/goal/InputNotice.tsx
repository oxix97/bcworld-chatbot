import type { Data } from "../api";

// 시작 화면과 글을 붙여넣는 곳에 함께 둡니다.
export function InputNotice({ data }: { data: Data }) {
  return (
    <p className="goal-text">
      지금은 시험 단계라 가상 사례만 입력하세요.{" "}
      {data.provider !== "mock" && (
        <>입력한 내용은 {data.provider_name || data.provider}에 전송됩니다.</>
      )}
    </p>
  );
}
