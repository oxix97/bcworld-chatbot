// 1시간 만료 경고와 연장입니다. 로그인과 저장을 넣으면 지웁니다.
// 지울 곳: 이 파일과 expiry.test.ts, api.ts의 extend, lastSent, lastTried, GoalApp.tsx의 useExpiry, goal.css의 goal-extend,
// 서버 api.py의 extend, test_session_expiry.py, test_goal_screens.py의 닫기 버튼 확인, 문서의 만료 설명
import { useEffect, useState } from "react";
import { extend, lastSent, lastTried, SessionExpired, type Data } from "../api";
import { LIST_KEY } from "./model";

const MINUTE = 60_000;
// 서버가 마지막 요청부터 세는 시간입니다(api.py).
const LIMIT = 60 * MINUTE;
const WARN = 50 * MINUTE;
// 정각에 물으면 조금 늦은 서버가 쓰지 않는 리뷰를 1시간 더 늘릴 수 있습니다.
const CHECK = LIMIT + MINUTE;
// 쓰는 동안 조용히 늘리는 간격입니다.
const RENEW = 5 * MINUTE;
// 받아쓰기로 들어온 글은 keydown 없이 input만 옵니다.
const USES = ["click", "keydown", "input"];

export function expiryState(idle: number): "" | "soon" | "over" {
  if (idle >= CHECK) return "over";
  return idle >= WARN ? "soon" : "";
}
export function warningText(until: number, failed: boolean): string {
  const time = new Date(until);
  // toLocaleTimeString은 환경에 따라 'PM 3:40'으로 적습니다.
  const half = time.getHours() < 12 ? "오전" : "오후";
  const minutes = String(time.getMinutes()).padStart(2, "0");
  const warning = `쓰던 리뷰가 ${half} ${time.getHours() % 12 || 12}:${minutes}에 지워집니다.`;
  return failed
    ? `${warning}\n시간을 늘리지 못했습니다. 필요한 글을 복사해 두고 다시 눌러 주세요.`
    : warning;
}

// 쓰는 동안에는 시간을 조용히 늘리고, 쉬고 있으면 경고할 글을 돌려줍니다.
export function useExpiry(
  data: Data | undefined,
  expired: boolean,
  holdsText: () => boolean,
  onExpired: (reason: string) => void,
  onExtended: () => void,
) {
  const [until, warn] = useState(0);
  const [failed, fail] = useState(false);

  function check() {
    const state = expiryState(Date.now() - lastSent());
    // 이미 지난 시각으로 새로 경고하지 않습니다. 떠 있던 경고는 확인될 때까지 둡니다.
    if (state === "over") return state;
    const warns = state === "soon" && holdsText();
    warn(warns ? lastSent() + LIMIT : 0);
    if (!warns) fail(false);
    return state;
  }
  async function renew(): Promise<boolean> {
    const warned = Boolean(expiryState(Date.now() - lastSent())) && holdsText();
    try {
      await extend(LIST_KEY);
    } catch (err) {
      if (err instanceof SessionExpired) onExpired(err.message);
      return false;
    }
    check();
    // 경고가 말없이 사라지면 늘었는지 모르고, '계속 쓰기'에 있던 초점도 잃습니다.
    if (warned) onExtended();
    return true;
  }
  // 사용자의 요청이 방금 나갔으면 그 요청이 시간을 늘립니다.
  function renewOnce() {
    if (Date.now() - lastTried() >= MINUTE) void renew();
  }
  async function keep() {
    // 다시 실패해도 문구가 새로 나와야 눌린 것을 압니다.
    fail(false);
    fail(!(await renew()));
  }

  useEffect(() => {
    // 남겨 두면 새로 시작했을 때 옛 경고가 잠깐 나옵니다.
    if (!data || expired) return warn(0);
    const tick = () => {
      // 열어만 둔 숨은 탭은 돌아올 때 새 리뷰를 엽니다. 미리 열면 동시 접속 자리를 계속 차지합니다.
      if (check() === "over" && (holdsText() || !document.hidden)) renewOnce();
    };
    function use({ target }: Event) {
      // 안내의 버튼은 스스로 늘립니다. 누르는 사이에 바뀌면 다른 버튼이 눌립니다.
      if (target instanceof Element && target.closest(".goal-close")) return;
      if (Date.now() - lastSent() >= RENEW) renewOnce();
    }
    tick();
    const timer = window.setInterval(tick, MINUTE / 2);
    // 숨은 탭과 잠든 컴퓨터에서는 타이머가 늦습니다.
    document.addEventListener("visibilitychange", tick);
    // 누르는 중에 경고가 사라지면 화면이 밀려 다른 곳이 눌리므로 다 누른 뒤에 늘립니다.
    USES.forEach((name) => document.addEventListener(name, use));
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
      USES.forEach((name) => document.removeEventListener(name, use));
    };
  }, [data, expired]);

  const soon = !expired && until > 0;
  // 오래 손대지 않은 사람은 다른 창을 보고 있을 수 있습니다.
  const flag = expired ? "만료됨 · " : soon ? "곧 지워짐 · " : "";
  useEffect(() => {
    if (!flag) return;
    const { title } = document;
    document.title = flag + title;
    return () => {
      document.title = title;
    };
  }, [flag]);

  return { warning: soon ? warningText(until, failed) : "", keep };
}
