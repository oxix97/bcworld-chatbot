export type Entry = {
  source: string;
  status: string;
  quality: string;
  body: string;
  proposal: string;
  grade: string | null;
  feedback: { suggestion: string };
  turns: { message: string; reply: string }[];
  title?: string;
  achievement?: string;
};
export type Data = {
  review: {
    entries: Record<string, Entry>;
    experiences: Record<
      string,
      { action: string; result: string; asked: string[]; conflict: boolean }
    >;
  };
  provider: "mock" | "gemini";
  model: string;
  level: string | null;
  usage: {
    attempts?: number;
    elapsed_ms?: number;
    input_tokens?: number;
    output_tokens?: number;
    thinking_tokens?: number;
  };
  reasons: Record<string, Record<string, string>>;
  count: number;
  criteria: { active: Record<string, string>; inactive: string[] };
  examples: Record<string, string[]>;
  recommendations: Record<string, string[]>;
};
export async function request(method = "GET", body?: object): Promise<Data> {
  if (import.meta.env.MODE === "preview") {
    if (method === "POST") throw Error("미리보기에서는 AI 작성과 저장을 사용할 수 없습니다.");
    return (await import("./preview.json")).default as unknown as Data;
  }
  const res = await fetch("/api/review", {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok)
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : "입력 형식과 길이를 확인하세요.",
    );
  return data;
}
