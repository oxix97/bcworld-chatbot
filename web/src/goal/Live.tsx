import type { ReactNode } from "react";

// 상자와 글이 함께 생기면 읽지 않는 화면 읽기 프로그램이 있어, 알릴 것이 없을 때도 빈 상자를 둡니다.
export function Live({ className, children }: { className: string; children: ReactNode }) {
  return (
    <span className={`goal-live ${className}`} role="status">
      {children}
    </span>
  );
}
