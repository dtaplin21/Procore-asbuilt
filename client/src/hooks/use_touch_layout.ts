import { useEffect, useState } from "react";

/**
 * Touch shell for phones and iPads. A wide desktop window with a mouse
 * keeps the sidebar. A coarse pointer (finger) uses the touch shell even
 * when the iPad is in landscape.
 */
const TOUCH_QUERY = "(pointer: coarse), (max-width: 1023px)";

export function prefersTouchLayout(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  try {
    return window.matchMedia(TOUCH_QUERY).matches;
  } catch {
    return false;
  }
}

export function useTouchLayout(): boolean {
  const [touch, setTouch] = useState(prefersTouchLayout);

  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    let media: MediaQueryList;
    try {
      media = window.matchMedia(TOUCH_QUERY);
    } catch {
      return;
    }
    const apply = () => setTouch(media.matches);
    apply();
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, []);

  return touch;
}
