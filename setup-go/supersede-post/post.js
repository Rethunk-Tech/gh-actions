const { spawnSync } = require("child_process");
const path = require("path");

const env = process.env;
const script = path.join(__dirname, "..", "supersede-caches.sh");
const result = spawnSync(
	"bash",
	[
		script,
		env.SETUP_GO_SUPERSEDE_KEY || "",
		env.SETUP_GO_SUPERSEDE_PREFIX || "",
		env.SETUP_GO_SUPERSEDE_HIT || "",
	],
	{ stdio: "inherit" },
);
process.exit(result.status === null ? 1 : result.status);
