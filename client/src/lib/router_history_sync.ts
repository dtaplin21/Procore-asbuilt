/**
 * Wouter and React Router both drive `window.history`, but React Router only
 * updates its location from `popstate`. Wouter navigations call
 * `pushState`/`replaceState` and emit those event names, which React Router
 * ignores. The next `useSearchParams` write then targets React Router's stale
 * path and can bounce the URL in a loop.
 *
 * Wouter leaves `history.state` as null. React Router always stores `idx`.
 * When a history write is not React Router's, notify React Router with
 * `popstate` so both routers read the same URL.
 */

const INSTALLED = Symbol.for("qcqa.routerHistorySync");

type HistoryWindow = Window & { [INSTALLED]?: boolean };

function isReactRouterState(state: unknown): boolean {
  return (
    state != null &&
    typeof state === "object" &&
    "idx" in state &&
    typeof (state as { idx: unknown }).idx === "number"
  );
}

export function installRouterHistorySync(target: Window = window): void {
  const scoped = target as HistoryWindow;
  if (scoped[INSTALLED]) return;
  scoped[INSTALLED] = true;

  const notifyReactRouter = () => {
    if (isReactRouterState(target.history.state)) return;
    target.dispatchEvent(new PopStateEvent("popstate", { state: target.history.state }));
  };

  target.addEventListener("pushState", notifyReactRouter);
  target.addEventListener("replaceState", notifyReactRouter);
}
