import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const bridgePath = path.join(
  root,
  "node_modules/@capacitor/ios/Sources/Capacitor/CapacitorBridge.swift",
);

const mutable = "var registrationList = try JSONDecoder().decode(RegistrationList.self, from: pluginData)";
const constant = "let registrationList = try JSONDecoder().decode(RegistrationList.self, from: pluginData)";

if (!fs.existsSync(bridgePath)) {
  process.exit(0);
}

const source = fs.readFileSync(bridgePath, "utf8");
if (source.includes(constant)) {
  process.exit(0);
}
if (!source.includes(mutable)) {
  console.warn("CapacitorBridge.swift no longer contains the registrationList declaration this patch expects.");
  process.exit(0);
}

fs.writeFileSync(bridgePath, source.replace(mutable, constant));
