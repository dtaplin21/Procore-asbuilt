import { createRoot } from "react-dom/client";
import App from "./App";
import { prepareNativeShell } from "./lib/native_shell";
import { installRouterHistorySync } from "./lib/router_history_sync";
import "./index.css";

installRouterHistorySync();

void prepareNativeShell();
createRoot(document.getElementById("root")!).render(<App />);
