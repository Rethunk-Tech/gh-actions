const fs = require("fs");
const { spawnSync } = require("child_process");
const path = require("path");

// The record step in setup-go/action.yml writes key, prefix and hit flag, one per line.
const file = path.join(process.env.RUNNER_TEMP || "", "setup-go-supersede");
if (!fs.existsSync(file)) process.exit(0);
const args = fs.readFileSync(file, "utf8").split("\n").slice(0, 3);
const script = path.join(__dirname, "..", "supersede-caches.sh");
const result = spawnSync("bash", [script, ...args], { stdio: "inherit" });
process.exit(result.status === null ? 1 : result.status);
