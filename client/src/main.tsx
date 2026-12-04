import { createRoot } from "react-dom/client";
import App from "./App";
import { prepareNativeShell } from "./lib/native_shell";
import "./index.css";

void prepareNativeShell();
createRoot(document.getElementById("root")!).render(<App />);
