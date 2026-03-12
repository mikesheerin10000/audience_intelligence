import { useSyncExternalStore } from "react";

function getSnapshot(): "light" | "dark" {
  return (document.documentElement.getAttribute("data-theme") as "light" | "dark") ?? "light";
}

function subscribe(cb: () => void): () => void {
  const observer = new MutationObserver(cb);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return () => observer.disconnect();
}

export function useTheme(): "light" | "dark" {
  return useSyncExternalStore(subscribe, getSnapshot);
}

export function useIsDark(): boolean {
  return useTheme() === "dark";
}
