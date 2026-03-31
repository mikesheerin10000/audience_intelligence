const preloadedRoutes = new Set<string>();

export const loadKindleSignals = () => import("../pages/KindleSignals");
export const loadTikTokDiscovery = () => import("../pages/TikTokDiscovery");
export const loadAboutTheData = () => import("../pages/AboutTheData");
export const loadWatchlistPortfolio = () => import("../pages/WatchlistPortfolio");

const ROUTE_PRELOADERS: Record<string, () => Promise<unknown>> = {
  "/watchlist": loadWatchlistPortfolio,
  "/kindle": loadKindleSignals,
  "/tiktok": loadTikTokDiscovery,
  "/about-the-data": loadAboutTheData,
};

export function preloadRoute(path: string) {
  const loader = ROUTE_PRELOADERS[path];
  if (!loader || preloadedRoutes.has(path)) return;
  preloadedRoutes.add(path);
  void loader().catch(() => {
    preloadedRoutes.delete(path);
  });
}

export function wasRoutePreloaded(path: string) {
  return preloadedRoutes.has(path);
}

export function resetPreloadedRoutes() {
  preloadedRoutes.clear();
}
