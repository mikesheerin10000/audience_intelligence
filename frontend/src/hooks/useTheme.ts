import { useSyncExternalStore } from "react";

function getTheme(): "light" | "dark" {
  try {
    return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
  } catch {
    return "light";
  }
}

const listeners = new Set<() => void>();
let observer: MutationObserver | null = null;

function ensureObserver() {
  if (observer) return;
  if (typeof MutationObserver === "undefined" || typeof document === "undefined") return;
  observer = new MutationObserver(() => { listeners.forEach((fn) => fn()); });
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
}

function subscribe(callback: () => void) {
  ensureObserver();
  listeners.add(callback);
  return () => {
    listeners.delete(callback);
    if (listeners.size === 0 && observer) {
      observer.disconnect();
      observer = null;
    }
  };
}

export function useTheme(): "light" | "dark" {
  return useSyncExternalStore(subscribe, getTheme, () => "light");
}

export function useIsDark(): boolean {
  return useTheme() === "dark";
}
