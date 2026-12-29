import { useEffect, useRef, type RefObject } from "react";

const PLACES = ".goal-skill, .goal-entry, .goal-goal, .goal-card";

// 누른 버튼이나 쓰던 칸이 사라지면 초점이 문서 처음으로 돌아갑니다.
// 버튼이 남았으면 그대로 두고, 없어졌으면 그 자리의 제목(tabIndex -1)으로 옮깁니다.
export function useKeepFocus(page: RefObject<HTMLElement | null>, busy: boolean) {
  const last = useRef<{ from: HTMLElement; places: Element[] }>(undefined);
  useEffect(() => {
    function hold({ target }: FocusEvent) {
      const from = target as HTMLElement;
      const places: Element[] = [];
      for (
        let place = from.closest(PLACES);
        place;
        place = place.parentElement?.closest(PLACES) ?? null
      )
        places.push(place);
      last.current = page.current?.contains(from) ? { from, places } : undefined;
    }
    // 마우스로 다른 곳을 눌러 초점을 뺐으면 되돌리지 않습니다.
    function release({ target }: PointerEvent) {
      if (!last.current?.from.contains(target as Node)) last.current = undefined;
    }
    document.addEventListener("focusin", hold);
    document.addEventListener("pointerdown", release);
    return () => {
      document.removeEventListener("focusin", hold);
      document.removeEventListener("pointerdown", release);
    };
  }, [page]);
  // 무엇이 사라졌는지는 그린 뒤에만 알 수 있어 그릴 때마다 봅니다.
  useEffect(() => {
    // 기다리는 동안 잠긴 버튼은 곧 다시 열립니다.
    if (busy || !last.current) return;
    const active = document.activeElement;
    if (active && active !== document.body && !active.matches(":disabled")) return;
    const { from, places } = last.current;
    const target =
      from.isConnected && !from.matches(":disabled")
        ? from
        : places
            .find((place) => place.isConnected)
            ?.querySelector<HTMLElement>("[tabindex='-1']");
    (target ?? page.current)?.focus({ preventScroll: true });
  });
}
