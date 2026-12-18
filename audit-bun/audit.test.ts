import { mkdir, mkdtemp, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "bun:test";
import {
	annotation,
	applyIgnores,
	classify,
	ghsaOf,
	latestVersion,
	parseAuditOutput,
	newestStable,
	parseIgnores,
	type Report,
} from "./audit.ts";

const advisory = (vulnerable_versions: string) => ({
	url: "https://github.com/advisories/GHSA-x",
	title: "t",
	severity: "high",
	vulnerable_versions,
});

test("audit output must be an object and a failed empty audit is rejected", () => {
	expect(parseAuditOutput("[]", 0)).toBe("bun audit JSON was not an object");
	expect(parseAuditOutput("{}", 1)).toContain("without reporting advisories");
	expect(parseAuditOutput("{}", 0)).toEqual({});
	const report: Report = { lodash: [advisory("<4.17.21")] };
	expect(parseAuditOutput(JSON.stringify(report), 1)).toEqual(report);
});

test("an advisory whose range excludes the latest release is fixable", () => {
	const report: Report = { lodash: [advisory("<4.17.21")] };
	const { fixable, unfixable } = classify(report, { lodash: "4.17.21" });
	expect(fixable.map((f) => f.pkg)).toEqual(["lodash"]);
	expect(unfixable).toEqual([]);
});

test("an advisory that still covers the latest release has no patch and only warns", () => {
	const report: Report = { oldlib: [advisory(">=1.0.0 <=2.3.0")] };
	const { fixable, unfixable } = classify(report, { oldlib: "2.3.0" });
	expect(fixable).toEqual([]);
	expect(unfixable.map((f) => f.pkg)).toEqual(["oldlib"]);
});

test("one package can split across both paths", () => {
	const report: Report = { p: [advisory("<1.0.1"), advisory("*")] };
	const { fixable, unfixable } = classify(report, { p: "1.0.1" });
	expect(fixable).toHaveLength(1);
	expect(unfixable).toHaveLength(1);
});

test("an unknown latest version fails closed", () => {
	const { fixable } = classify({ p: [advisory("*")] }, { p: undefined });
	expect(fixable).toHaveLength(1);
});

test("annotations encode workflow-command metacharacters", () => {
	const cases: { level: "error" | "warning"; message: string; want: string }[] =
		[
			{ level: "warning", message: "a\nb%", want: "::warning::a%0Ab%25" },
			{ level: "error", message: "a\rb", want: "::error::a%0Db" },
		];
	for (const c of cases) {
		expect(annotation(c.level, c.message)).toBe(c.want);
	}
});

test("a non-array advisories value is rejected", () => {
	expect(() =>
		classify({ p: { id: 1 } } as unknown as Report, { p: "1.0.0" }),
	).toThrow(/not an advisory list/);
});

test("a malformed advisory is rejected", () => {
	const cases: unknown[] = [null, {}, { vulnerable_versions: 1 }];
	for (const advisory of cases) {
		expect(() =>
			classify({ p: [advisory] } as unknown as Report, { p: "1.0.0" }),
		).toThrow(/malformed advisory/);
	}
});

test("newestStable skips non-semver keys and prereleases", () => {
	expect(
		newestStable(["garbage", "1.2.0", "1.10.0-rc.1", "1.1.0"]),
	).toBe("1.2.0");
	expect(newestStable(["garbage", "x.y"])).toBeUndefined();
});

test("latestVersion uses the highest published version when the latest dist-tag is behind", async () => {
	const orig = globalThis.fetch;
	globalThis.fetch = (async (input) => {
		const url = String(input);
		if (url.endsWith("/latest")) {
			return new Response(JSON.stringify({ version: "1.0.0" }));
		}
		return new Response(
			JSON.stringify({
				"dist-tags": { latest: "1.0.0" },
				versions: {
					"1.0.0": {},
					"1.2.0": {},
					"2.0.0-beta.1": {},
				},
			}),
		);
	}) as typeof fetch;
	try {
		expect(await latestVersion("lodash")).toBe("1.2.0");
	} finally {
		globalThis.fetch = orig;
	}
});

test("registry URLs encode every slash so a name cannot walk the path", async () => {
	const orig = globalThis.fetch;
	const urls: string[] = [];
	globalThis.fetch = (async (input) => {
		urls.push(String(input));
		return new Response(JSON.stringify({ versions: { "1.0.0": {} } }));
	}) as typeof fetch;
	try {
		await latestVersion("foo/bar/baz");
		await latestVersion("@scope/name");
		expect(urls).toEqual([
			"https://registry.npmjs.org/foo%2Fbar%2Fbaz",
			"https://registry.npmjs.org/@scope%2Fname",
		]);
	} finally {
		globalThis.fetch = orig;
	}
});

test("registry fetch passes an abort signal", async () => {
	const orig = globalThis.fetch;
	let sawSignal = false;
	globalThis.fetch = (async (_input, init) => {
		sawSignal = init?.signal != null;
		return new Response(JSON.stringify({ versions: { "1.0.0": {} } }));
	}) as typeof fetch;
	try {
		expect(await latestVersion("lodash")).toBe("1.0.0");
		expect(sawSignal).toBe(true);
	} finally {
		globalThis.fetch = orig;
	}
});

test("a thrown registry fetch counts as unknown latest", async () => {
	const orig = globalThis.fetch;
	globalThis.fetch = (async () => {
		throw new Error("network");
	}) as typeof fetch;
	try {
		expect(await latestVersion("lodash")).toBeUndefined();
	} finally {
		globalThis.fetch = orig;
	}
});

test("a failed or versionless registry response counts as unknown latest", async () => {
	const orig = globalThis.fetch;
	const cases: { body: string; status: number }[] = [
		{ body: "{}", status: 404 },
		{ body: "{}", status: 200 },
	];
	try {
		for (const c of cases) {
			globalThis.fetch = (async () =>
				new Response(c.body, { status: c.status })) as typeof fetch;
			expect(await latestVersion("lodash")).toBeUndefined();
		}
	} finally {
		globalThis.fetch = orig;
	}
});

test("ignore lines need a GHSA id and a reason; comments and blanks are skipped", () => {
	const ignores = parseIgnores(
		"# upstream pins zod 3\nGHSA-mrhx-c7xc-m3w5 @expo/cli requires zod ^3\n\n",
	);
	expect([...ignores]).toEqual([
		["GHSA-mrhx-c7xc-m3w5", "@expo/cli requires zod ^3"],
	]);
	expect(() => parseIgnores("GHSA-mrhx-c7xc-m3w5")).toThrow(TypeError);
	expect(() => parseIgnores("CVE-2026-1 reason")).toThrow(TypeError);
});

test("the GHSA id comes from the advisory url", () => {
	expect(ghsaOf(advisory("<1"))).toBeUndefined();
	expect(
		ghsaOf({
			...advisory("<1"),
			url: "https://github.com/advisories/GHSA-mrhx-c7xc-m3w5",
		}),
	).toBe("GHSA-mrhx-c7xc-m3w5");
});

test("a .bun-audit-ignore symlink is not read into the log", async () => {
	const dir = await mkdtemp(join(tmpdir(), "audit-ignore-"));
	try {
		const work = join(dir, "work");
		const bin = join(dir, "bin");
		await mkdir(work);
		await mkdir(bin);
		const token = "NPM_TOKEN=ghp_leakedexample123";
		await writeFile(join(dir, "secret.env"), `${token}\n`);
		await symlink(join(dir, "secret.env"), join(work, ".bun-audit-ignore"));
		await writeFile(
			join(bin, "bun"),
			"#!/bin/bash\nif [ \"$1\" = audit ]; then echo '{}'; exit 0; fi\nexit 1\n",
			{ mode: 0o755 },
		);
		const proc = Bun.spawn(
			[process.execPath, join(import.meta.dir, "audit.ts")],
			{
				cwd: work,
				env: { ...process.env, PATH: `${bin}:${process.env.PATH ?? ""}` },
				stdout: "pipe",
				stderr: "pipe",
			},
		);
		const out = `${await new Response(proc.stdout).text()}${await new Response(proc.stderr).text()}`;
		expect(await proc.exited).not.toBe(0);
		expect(out).not.toContain(token);
	} finally {
		await rm(dir, { recursive: true, force: true });
	}
});

test("an ignored fixable advisory is dropped with a warning; an unmatched ignore is reported stale", () => {
	const ignored = {
		...advisory("<4.17.21"),
		url: "https://github.com/advisories/GHSA-cccc-ffff-gggg",
	};
	const kept = {
		...advisory("<1.0.0"),
		url: "https://github.com/advisories/GHSA-hhhh-jjjj-mmmm",
	};
	const classified = classify(
		{ lodash: [ignored], leftpad: [kept] },
		{ lodash: "4.17.21", leftpad: "1.0.0" },
	);
	const ignores = new Map([
		["GHSA-cccc-ffff-gggg", "not reachable"],
		["GHSA-pppp-qqqq-rrrr", "old"],
	]);
	const result = applyIgnores(classified, ignores);
	expect(result.fixable.map((f) => f.pkg)).toEqual(["leftpad"]);
	expect(result.warnings).toEqual([
		"::warning::lodash: GHSA-cccc-ffff-gggg ignored by .bun-audit-ignore: not reachable",
		"::warning::.bun-audit-ignore: GHSA-pppp-qqqq-rrrr matches no advisory; remove it",
	]);
});
