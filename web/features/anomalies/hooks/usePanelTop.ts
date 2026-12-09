"use client";

import { useLayoutEffect, useState } from "react";

function measure(): number {
  const anchor = document.querySelector("[data-explanation-anchor]");
  if (!anchor) return 0;
  return Math.max(0, Math.ceil(anchor.getBoundingClientRect().bottom));
}

/** Viewport y (px) of the bottom edge of the page's controls row; 0 when absent or scrolled past. */
export function usePanelTop(): number {
  const [top, setTop] = useState(0);

  useLayoutEffect(() => {
    const update = () => setTop(measure());
    update();
    window.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    const anchor = document.querySelector("[data-explanation-anchor]");
    let observer: ResizeObserver | undefined;
    if (anchor && typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(update);
      observer.observe(anchor);
    }
    return () => {
      window.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
      observer?.disconnect();
    };
  }, []);

  return top;
}
