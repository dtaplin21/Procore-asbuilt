import type { CapacitorConfig } from "@capacitor/cli";

/**
 * iOS shell around the web app, opened in Xcode for Simulator and device tests.
 *
 * Simulator (with `npm run dev` already running):
 *   npm run ios:dev
 *
 * Bundled build (no Vite required inside the Simulator):
 *   npm run ios:sync
 *   npm run ios:open
 *
 * A physical iPad cannot use 127.0.0.1. Point the shell at this Mac instead:
 *   CAPACITOR_SERVER_URL=http://<mac-lan-ip>:5173 npm run ios:dev
 * and start Vite with `npx vite --host`.
 */
const devServer = process.env.CAPACITOR_SERVER_URL?.trim();

const config: CapacitorConfig = {
  appId: "com.grandgaia.qcqa",
  appName: "QC/QA",
  webDir: "dist/public",
  ios: {
    contentInset: "automatic",
    allowsLinkPreview: false,
  },
  server: devServer
    ? {
        url: devServer,
        cleartext: devServer.startsWith("http://"),
      }
    : {
        androidScheme: "https",
        iosScheme: "https",
      },
  plugins: {
    CapacitorCookies: {
      enabled: true,
    },
    CapacitorHttp: {
      enabled: true,
    },
  },
};

export default config;
