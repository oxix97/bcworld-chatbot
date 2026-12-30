import { useEffect, useRef, type RefObject } from "react";

const PLACES = ".goal-skill, .goal-entry, .goal-goal, .goal-card";
const GAP = 12;

// 위아래에 붙은 막대에 가린 만큼 움직일 거리입니다. 다 담을 수 없으면 위쪽부터 보입니다.
export function hiddenBy(
  { top, bottom }: { top: number; bottom: number },
  above: number,
  below: number,
): number {
  if (top < above) return top - above - GAP;
  if (bottom > below)
    return Math.max(0, Math.min(bottom - below + GAP, top - above - GAP));
  return 0;
}
// 초점을 받은 칸이 단계 표시줄, 안내, 좁은 화면의 아래 버튼에 가렸으면 보이게 옮깁니다.
// 브라우저는 붙박이 막대를 모르고, scroll-margin은 글 칸에 듣지 않습니다.
function uncover(page: HTMLElement | null, onlyCovered: boolean) {
  const active = document.activeElement;
  if (!page || !active || active === page || !page.contains(active)) return;
  const box = active.getBoundingClientRect();
  if (onlyCovered && (box.bottom <= 0 || box.top >= innerHeight)) return;
  const end = (selector: string) =>
    document.querySelector(selector)?.getBoundingClientRect().bottom ?? 0;
  const bar = page.querySelector(".goal-actions");
  const stuck = bar && getComputedStyle(bar).position === "sticky";
  if (stuck && bar.contains(active)) return;
  window.scrollBy(
    0,
    hiddenBy(
      box,
      Math.max(end(".goal-steps"), end(".goal-messages")),
      stuck ? bar.getBoundingClientRect().top : innerHeight,
    ),
  );
}

// 기다리는 동안 다른 곳에서 글을 쓰고 있으면 초점을 빼앗지 않습니다.
export function focusIn(place: HTMLElement | null, selector: string) {
  const active = document.activeElement;
  if (place && (active === document.body || place.contains(active)))
    place.querySelector<HTMLElement>(selector)?.focus();
}

// 누른 버튼이나 쓰던 칸이 사라지면 초점이 문서 처음으로 돌아갑니다.
// 버튼이 남았으면 그대로 두고, 없어졌으면 그 자리의 제목(tabIndex -1)으로 옮깁니다.
export function useKeepFocus(
  page: RefObject<HTMLElement | null>,
  busy: boolean,
  notice: string,
) {
  const last = useRef<{ from: HTMLElement; places: Element[]; answering: boolean }>(
    undefined,
  );
  useEffect(() => {
    let pressing = false;
    function hold({ target }: FocusEvent) {
      const from = target as HTMLElement;
      const places: Element[] = [];
      for (
        let place = from.closest(PLACES);
        place;
        place = place.parentElement?.closest(PLACES) ?? null
      )
        places.push(place);
      const answering = Boolean(from.closest("[data-question]"));
      last.current = page.current?.contains(from)
        ? { from, places, answering }
        : undefined;
      // 누르는 동안 화면이 움직이면 다른 곳이 눌립니다. 옮겨 둔 제목은 화면 밖이면 그대로 둡니다.
      if (!pressing)
        requestAnimationFrame(() => uncover(page.current, from.tabIndex < 0));
    }
    // 마우스로 다른 곳을 눌러 초점을 뺐으면 되돌리지 않습니다.
    function release({ target }: PointerEvent) {
      pressing = true;
      if (!last.current?.from.contains(target as Node)) last.current = undefined;
    }
    const lift = () => {
      pressing = false;
    };
    document.addEventListener("focusin", hold);
    document.addEventListener("pointerdown", release);
    document.addEventListener("pointerup", lift);
    document.addEventListener("pointercancel", lift);
    return () => {
      document.removeEventListener("focusin", hold);
      document.removeEventListener("pointerdown", release);
      document.removeEventListener("pointerup", lift);
      document.removeEventListener("pointercancel", lift);
    };
  }, [page]);
  // 새 안내가 쓰던 칸을 덮을 수 있습니다.
  useEffect(() => {
    if (notice) uncover(page.current, true);
  }, [page, notice]);
  // 무엇이 사라졌는지는 그린 뒤에만 알 수 있어 그릴 때마다 봅니다.
  useEffect(() => {
    // 기다리는 동안 잠긴 버튼은 곧 다시 열립니다.
    if (busy || !last.current) return;
    const active = document.activeElement;
    if (active && active !== document.body && !active.matches(":disabled")) return;
    const { from, places, answering } = last.current;
    const place = places.find(({ isConnected }) => isConnected);
    // 답을 보냈으면 다음 질문에 이어서 답하게 합니다.
    const next =
      (answering && place?.querySelector<HTMLElement>("[data-question] textarea")) ||
      place?.querySelector<HTMLElement>("[tabindex='-1']");
    const target = from.isConnected && !from.matches(":disabled") ? from : next;
    (target ?? page.current)?.focus({ preventScroll: true });
  });
}
