"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { cn } from "@/lib/cn";

/** Plays once the scene's top has passed 70% of the viewport height, so it is seen playing. */
export const SCENE_MARGIN = "0px 0px -30% 0px";
const REDUCE = "(prefers-reduced-motion: reduce)";

/**
 * A product story that plays once when it scrolls into view (FR-UI-058; docs/17 §5.6).
 *
 * The children are the finished picture; the steps inside (`.mk-step`, marketing.css) are only
 * held back while this component says so, through one `data-play` attribute written to the
 * DOM after hydration (no state, no style attribute: CSP and no re-render):
 * `wait` while the scene is still below the fold, `run` once it is seen. A scene already on
 * screen stays as painted. Without script, IntersectionObserver or motion, and when reduced
 * motion is switched on while the page is open, there is no attribute and the story is simply
 * told. Nothing inside a scene is focusable, so keyboard focus never waits for it.
 */
export function Scene({ children, className }: { children: ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const scene = ref.current;
    if (
      !scene ||
      typeof IntersectionObserver === "undefined" ||
      typeof window.matchMedia !== "function"
    )
      return;
    const reduce = window.matchMedia(REDUCE);
    if (reduce.matches || scene.getBoundingClientRect().top < window.innerHeight) return;

    scene.dataset.play = "wait";
    const observer = new IntersectionObserver(
      (entries) => {
        if (!entries.some((entry) => entry.isIntersecting)) return;
        observer.disconnect();
        if (scene.dataset.play === "wait") scene.dataset.play = "run";
      },
      { rootMargin: SCENE_MARGIN, threshold: 0 },
    );
    observer.observe(scene);
    const showAll = () => {
      observer.disconnect();
      delete scene.dataset.play;
    };
    const onReduce = () => {
      if (reduce.matches) showAll();
    };
    reduce.addEventListener("change", onReduce);
    return () => {
      reduce.removeEventListener("change", onReduce);
      showAll();
    };
  }, []);

  return (
    <div ref={ref} data-scene="" className={cn(className)}>
      {children}
    </div>
  );
}
