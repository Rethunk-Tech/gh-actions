const fs = require("fs");
const path = require("path");

try {
	const { target, stamp, reads } = JSON.parse(
		Buffer.from(process.env.STATE_SWEEP, "base64").toString(),
	);
	const now = Date.now();
	const entries = (dir) => {
		try {
			return fs.readdirSync(dir, { withFileTypes: true });
		} catch (error) {
			if (error.code === "ENOENT") return [];
			throw error;
		}
	};
	const refreshed = (file) => {
		const st = fs.statSync(file);
		const time = Math.max(st.mtimeMs, st.atimeMs);
		return time >= stamp && time <= now;
	};
	const profiles = new Set();
	const scan = (dir, depth) => {
		for (const entry of entries(dir)) {
			if (!entry.isDirectory()) continue;
			const child = path.join(dir, entry.name);
			if (entry.name === ".fingerprint") {
				profiles.add(dir);
			} else if (entry.name === "build") {
				profiles.add(dir);
			} else if (depth < 2) {
				scan(child, depth + 1);
			}
		}
	};
	scan(target, 0);
	const units = [];
	const isUsed = (dir) =>
		entries(dir).some(
			(file) =>
				file.isFile() &&
				!file.name.endsWith(".json") &&
				!file.name.startsWith("dep-") &&
				refreshed(path.join(dir, file.name)),
		);
	for (const profile of profiles) {
		const fingerprints = path.join(profile, ".fingerprint");
		for (const unit of entries(fingerprints)) {
			const match = unit.name.match(/-([0-9a-f]{16})$/);
			if (!unit.isDirectory() || !match) continue;
			const dir = path.join(fingerprints, unit.name);
			const used = isUsed(dir);
			units.push({ profile, dir, hash: match[1], used });
		}
		// Cargo 1.100 groups fingerprints and outputs in build/<package>/<hash>.
		const build = path.join(profile, "build");
		for (const pkg of entries(build)) {
			if (!pkg.isDirectory()) continue;
			const packageDir = path.join(build, pkg.name);
			for (const unit of entries(packageDir)) {
				if (!unit.isDirectory() || !/^[0-9a-f]{16}$/.test(unit.name)) continue;
				const dir = path.join(packageDir, unit.name);
				const fingerprint = path.join(dir, "fingerprint");
				if (!entries(fingerprint).length) continue;
				units.push({ profile, dir, hash: unit.name, used: isUsed(fingerprint) });
			}
		}
	}
	// With no refreshed fingerprint, Cargo may never have run: leave everything intact.
	if (reads && units.some((unit) => unit.used)) {
		for (const profile of profiles) {
			const here = units.filter((unit) => unit.profile === profile);
			const used = new Set(here.filter((unit) => unit.used).map((unit) => unit.hash));
			const stale = new Set(
				here.filter((unit) => !unit.used && !used.has(unit.hash)).map((unit) => unit.hash),
			);
			for (const unit of here) {
				if (stale.has(unit.hash)) fs.rmSync(unit.dir, { recursive: true, force: true });
			}
			for (const dir of ["deps", "build", "examples"]) {
				const parent = path.join(profile, dir);
				for (const entry of entries(parent)) {
					const match = entry.name.match(/-([0-9a-f]{16})(?:[.-]|$)/);
					if (match && stale.has(match[1])) {
						fs.rmSync(path.join(parent, entry.name), { recursive: true, force: true });
					}
				}
			}
		}
	}
} catch (error) {
	// A cache optimization must never fail the caller's job.
	console.log(`::warning::Rust cache sweep skipped: ${String(error).replace(/[\r\n%]/g, " ")}`);
}
