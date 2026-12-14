const fs = require("fs");
const path = require("path");

const target = process.env.SETUP_RUST_TARGET_DIR;
const stamp = Date.now();
// Cargo leaves a fresh unit's fingerprint unwritten but reads it. Setting atime below mtime lets
// relatime record that read, so post can tell a reused unit from a stale one.
const age = (dir) => {
	let entries;
	try {
		entries = fs.readdirSync(dir, { withFileTypes: true });
	} catch {
		return;
	}
	for (const e of entries) {
		const p = path.join(dir, e.name);
		if (e.isDirectory()) {
			age(p);
		} else if (e.isFile() && /(^|\/)(\.fingerprint|fingerprint)\//.test(p)) {
			fs.utimesSync(p, 0, fs.statSync(p).mtime);
		}
	}
};
// On a noatime mount a read leaves no mark, and every reused unit would look stale: sweep nothing.
const probe = path.join(target || ".", ".sweep-probe");
let reads = false;
try {
	fs.mkdirSync(path.dirname(probe), { recursive: true });
	fs.writeFileSync(probe, "x");
	fs.utimesSync(probe, 0, fs.statSync(probe).mtime);
	fs.readFileSync(probe);
	reads = fs.statSync(probe).atimeMs > 0;
	fs.rmSync(probe, { force: true });
	if (reads) age(target);
} catch (error) {
	console.log(`::warning::Rust cache sweep off: ${String(error).replace(/[\r\n%]/g, " ")}`);
}
fs.appendFileSync(
	process.env.GITHUB_STATE,
	`SWEEP=${Buffer.from(JSON.stringify({ target, stamp, reads })).toString("base64")}\n`,
);
