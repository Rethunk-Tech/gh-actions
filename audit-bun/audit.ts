import { lstat } from "node:fs/promises";

// Fails only on advisories whose fix has shipped and the repo has not ignored; the rest warn.

interface Advisory {
	url: string;
	title: string;
	severity: string;
	vulnerable_versions: string;
}

/** `bun audit --json`: advisories by package name. */
export type Report = Record<string, Advisory[]>;

export function parseAuditOutput(raw: string, exitCode: number): Report | string {
	let parsed: unknown;
	try {
		parsed = JSON.parse(raw);
	} catch {
		return `bun audit did not print JSON: ${raw.slice(0, 500)}`;
	}
	if (
		parsed === null ||
		typeof parsed !== "object" ||
		Array.isArray(parsed) ||
		Object.getPrototypeOf(parsed) !== Object.prototype
	) {
		return "bun audit JSON was not an object";
	}
	if (Object.keys(parsed).length === 0 && exitCode !== 0) {
		return `bun audit exited with code ${exitCode} without reporting advisories`;
	}
	return parsed as Report;
}

interface Finding {
	pkg: string;
	advisory: Advisory;
	latest: string | undefined;
}

/**
 * An advisory is fixable when the package's latest published version falls outside its
 * vulnerable range. A package whose latest version is unknown counts as fixable: failing
 * closed beats passing an advisory because the registry was unreachable.
 */
export function classify(
	report: Report,
	latest: Record<string, string | undefined>,
): { fixable: Finding[]; unfixable: Finding[] } {
	const fixable: Finding[] = [];
	const unfixable: Finding[] = [];
	for (const [pkg, advisories] of Object.entries(report)) {
		if (!Array.isArray(advisories)) {
			throw new TypeError(
				`bun audit JSON for ${JSON.stringify(pkg)} is not an advisory list`,
			);
		}
		const version = latest[pkg];
		for (const advisory of advisories) {
			if (
				advisory === null ||
				typeof advisory !== "object" ||
				typeof advisory.vulnerable_versions !== "string"
			) {
				throw new TypeError(
					`bun audit JSON for ${JSON.stringify(pkg)} has a malformed advisory`,
				);
			}
			const finding = { pkg, advisory, latest: version };
			const stillVulnerable =
				version !== undefined &&
				Bun.semver.satisfies(version, advisory.vulnerable_versions);
			(stillVulnerable ? unfixable : fixable).push(finding);
		}
	}
	return { fixable, unfixable };
}

/** `.bun-audit-ignore`: one `GHSA-xxxx-xxxx-xxxx reason` per line; `#` starts a comment. */
export function parseIgnores(text: string): Map<string, string> {
	const ignores = new Map<string, string>();
	for (const raw of text.split("\n")) {
		const line = raw.replace(/#.*/, "").trim();
		if (line === "") {
			continue;
		}
		const [id = "", ...words] = line.split(/\s+/);
		if (
			!/^GHSA(-[23456789cfghjmpqrvwx]{4}){3}$/.test(id) ||
			words.length === 0
		) {
			throw new TypeError(
				`.bun-audit-ignore: ${JSON.stringify(raw)} is not "GHSA-id reason"`,
			);
		}
		ignores.set(id, words.join(" "));
	}
	return ignores;
}

export const ghsaOf = (advisory: Advisory): string | undefined =>
	/GHSA(-[23456789cfghjmpqrvwx]{4}){3}/.exec(advisory.url)?.[0];

/** Workflow commands end at the first newline, so a multi-line message is percent-encoded. */
export const annotation = (
	level: "error" | "warning",
	message: string,
): string =>
	`::${level}::${message.replaceAll("%", "%25").replaceAll("\r", "%0D").replaceAll("\n", "%0A")}`;

/**
 * Drops fixable findings the repo ignored (each becomes a warning), and warns about an
 * ignore entry that matches no advisory so it gets removed.
 */
export function applyIgnores(
	classified: { fixable: Finding[]; unfixable: Finding[] },
	ignores: Map<string, string>,
): { fixable: Finding[]; unfixable: Finding[]; warnings: string[] } {
	const warnings: string[] = [];
	const seen = new Set<string>();
	const fixable = classified.fixable.filter((f) => {
		const id = ghsaOf(f.advisory);
		const reason = id === undefined ? undefined : ignores.get(id);
		if (id === undefined || reason === undefined) {
			return true;
		}
		seen.add(id);
		warnings.push(
			annotation(
				"warning",
				`${f.pkg}: ${id} ignored by .bun-audit-ignore: ${reason}`,
			),
		);
		return false;
	});
	for (const f of classified.unfixable) {
		const id = ghsaOf(f.advisory);
		if (id !== undefined) {
			seen.add(id);
		}
	}
	for (const id of ignores.keys()) {
		if (!seen.has(id)) {
			warnings.push(
				annotation(
					"warning",
					`.bun-audit-ignore: ${id} matches no advisory; remove it`,
				),
			);
		}
	}
	return { fixable, unfixable: classified.unfixable, warnings };
}

/** Highest non-prerelease semver among packument keys. Non-semver keys are ignored. */
export function newestStable(keys: string[]): string | undefined {
	let best: string | undefined;
	for (const v of keys) {
		if (v.includes("-")) {
			continue;
		}
		try {
			Bun.semver.order(v, "0.0.0");
		} catch {
			continue;
		}
		if (best === undefined || Bun.semver.order(v, best) > 0) {
			best = v;
		}
	}
	return best;
}

/** Highest non-prerelease version on the registry, not the `latest` dist-tag — that tag can be moved onto an older release. */
export async function latestVersion(pkg: string): Promise<string | undefined> {
	try {
		const res = await fetch(
			`https://registry.npmjs.org/${pkg.replaceAll("/", "%2F")}`,
			{ signal: AbortSignal.timeout(10_000) },
		);
		if (!res.ok) {
			return undefined;
		}
		const body: unknown = await res.json();
		if (
			body === null ||
			typeof body !== "object" ||
			!("versions" in body) ||
			body.versions === null ||
			typeof body.versions !== "object"
		) {
			return undefined;
		}
		return newestStable(Object.keys(body.versions));
	} catch {
		return undefined;
	}
}

function isEnoent(err: unknown): boolean {
	return (
		typeof err === "object" &&
		err !== null &&
		"code" in err &&
		err.code === "ENOENT"
	);
}

/** Regular file only: a symlink would be read into the parse error annotation. */
async function ignoreFileText(): Promise<string> {
	try {
		const st = await lstat(".bun-audit-ignore");
		if (!st.isFile()) {
			throw new TypeError(".bun-audit-ignore must be a regular file");
		}
		return await Bun.file(".bun-audit-ignore").text();
	} catch (err) {
		if (isEnoent(err)) {
			return "";
		}
		throw err;
	}
}

async function why(pkg: string): Promise<string> {
	const proc = Bun.spawn(["bun", "why", pkg], {
		stdout: "pipe",
		stderr: "inherit",
		timeout: 30_000,
	});
	const out = await new Response(proc.stdout).text();
	await proc.exited;
	return out.trim();
}

async function main(): Promise<number> {
	const proc = Bun.spawn(["bun", "audit", "--json"], {
		stdout: "pipe",
		stderr: "inherit",
		timeout: 120_000,
	});
	const raw = await new Response(proc.stdout).text();
	await proc.exited;
	const report = parseAuditOutput(raw, proc.exitCode);
	if (typeof report === "string") {
		console.log(annotation("error", report));
		return 1;
	}
	const names = Object.keys(report);
	const versions = await Promise.all(names.map((n) => latestVersion(n)));
	const latest = Object.fromEntries(names.map((n, i) => [n, versions[i]]));
	const ignores = parseIgnores(await ignoreFileText());
	const classified = classify(report, latest);
	const { fixable, unfixable, warnings } = applyIgnores(classified, ignores);
	for (const w of warnings) {
		console.log(w);
	}

	for (const f of unfixable) {
		const chain = await why(f.pkg);
		console.log(
			annotation(
				"warning",
				`${f.pkg} ${f.advisory.severity}: ${f.advisory.title} (${f.advisory.url}); no patched release (latest ${f.latest}).\n${chain}`,
			),
		);
	}
	for (const f of fixable) {
		console.log(
			annotation(
				"error",
				`${f.pkg} ${f.advisory.severity}: ${f.advisory.title} (${f.advisory.url}); vulnerable ${f.advisory.vulnerable_versions}, latest ${f.latest ?? "unknown"}.`,
			),
		);
	}
	console.log(
		`bun audit: ${fixable.length} fixable, ${unfixable.length} without a patched release`,
	);
	return fixable.length > 0 ? 1 : 0;
}

if (import.meta.main) {
	try {
		process.exit(await main());
	} catch (err) {
		const message = err instanceof Error ? err.message : String(err);
		console.log(annotation("error", message));
		process.exit(1);
	}
}
