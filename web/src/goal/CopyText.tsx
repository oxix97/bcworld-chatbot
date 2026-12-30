// 복사가 막힌 브라우저에서는 글을 골라 직접 복사하게 합니다.
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

export function CopyFallback({ text, rows }: { text: string; rows: number }) {
  return (
    <label className="goal-field">
      <span className="goal-warning" role="alert">
        복사하지 못했습니다. 아래 글을 골라 직접 복사해 주세요.
      </span>
      <textarea
        className="goal-input"
        rows={rows}
        readOnly
        value={text}
        onFocus={(event) => event.target.select()}
      />
    </label>
  );
}
