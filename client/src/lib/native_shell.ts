import { Capacitor } from "@capacitor/core";

/** Status bar and safe-area setup for the iOS shell. No-op in the browser. */
export async function prepareNativeShell(): Promise<void> {
  if (!Capacitor.isNativePlatform()) return;
  const { StatusBar, Style } = await import("@capacitor/status-bar");
  await StatusBar.setOverlaysWebView({ overlay: true });
  await StatusBar.setStyle({ style: Style.Light });
}
