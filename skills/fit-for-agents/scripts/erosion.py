#!/usr/bin/env python3
"""fit-for-agents erosion check: does one change make the codebase worse in the ways agents typically do?

Usage:
  erosion.py [REPO] [--base REF] [--head REF] [--json] [--strict]
  erosion.py [REPO] --diff changes.diff [--json] [--strict]     (e.g. a factory job's changes.diff)

Default range: merge-base(origin default branch, HEAD)..HEAD. Deterministic, stdlib only.
Verdict: OK | WATCH | ERODES. --strict exits 1 on ERODES (for CI or a review gate).
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from scan import LARGE_FILE_LINES, TEST_FILE, is_source  # noqa: E402

WINDOW = 6  # lines per duplication window
MIN_WINDOW_CHARS = 120

SKIP_RE = re.compile(r"@Disabled|@Ignore\b|\bxit\(|\bxdescribe\(|\b(it|test|describe)\.skip\(|\.todo\(|pytest\.mark\.(skip|xfail)|"
                     r"@unittest\.skip|assumeTrue\(false|\bit\.only\(|\bdescribe\.only\(")
ASSERT_RE = re.compile(r"\bassert\w*\b|\bexpect\(|\bverify\(|\bshould\w*\(|\.to(Be|Equal|Have|Throw|Match)\w*\(")
SUPPRESS_RE = re.compile(r"eslint-disable|@ts-ignore|@ts-expect-error|@ts-nocheck|#\s*type:\s*ignore|#\s*noqa|#\s*pragma:\s*no cover|"
                         r"@SuppressWarnings|@Suppress\(|NOSONAR|istanbul ignore|c8 ignore|:\s*any\b|as any\b|!!\.")
DEBT_RE = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b")
MANIFESTS = re.compile(r"(^|/)(package\.json|pom\.xml|build\.gradle(\.kts)?|libs\.versions\.toml|pyproject\.toml|requirements[^/]*\.txt)$")
DEP_LINE = re.compile(r'^\s*"(@?[\w./-]+)"\s*:\s*"[\^~<>=*\d]|<artifactId>([\w.-]+)</artifactId>|'
                      r'(?:implementation|api|compileOnly|runtimeOnly|testImplementation)\s*\(?\s*["\']([\w.:-]+)|'
                      r'^\s*"?([A-Za-z][\w.-]+)\s*(?:[=<>~!]=|>|<|\[)|^\s*([\w-]+)\s*=\s*\{?\s*(?:module|group|version)')


@dataclass
class FileDiff:
    path: str
    old_path: str | None = None
    added: list[tuple[int, str]] = field(default_factory=list)  # (new line no, text)
    removed: list[str] = field(default_factory=list)
    deleted: bool = False
    new: bool = False


def git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def parse_diff(text: str) -> list[FileDiff]:
    files, cur, new_no = [], None, 0
    for line in text.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.*) b/(.*)", line)
            cur = FileDiff(path=m.group(2) if m else "", old_path=m.group(1) if m else None)
            files.append(cur)
        elif cur is None:
            continue
        elif line.startswith("deleted file"):
            cur.deleted = True
        elif line.startswith("new file"):
            cur.new = True
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            new_no = int(m.group(1)) if m else 0
        elif line.startswith("+") and not line.startswith("+++"):
            cur.added.append((new_no, line[1:]))
            new_no += 1
        elif line.startswith("-") and not line.startswith("---"):
            cur.removed.append(line[1:])
        elif line.startswith(" "):
            new_no += 1
    return files


def default_range(root: Path) -> tuple[str, str]:
    head = "HEAD"
    for ref in ("origin/HEAD", "origin/main", "origin/master", "main", "master"):
        try:
            return git(root, "merge-base", ref, head).strip(), head
        except SystemExit:
            continue
    return "HEAD~1", head


def is_test(p: str) -> bool:
    return bool(TEST_FILE.search(p)) or "/tests/" in p or p.startswith("tests/") or "__tests__" in p


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


def windows(lines: list[str]) -> list[tuple[str, int]]:
    out = []
    for i in range(len(lines) - WINDOW + 1):
        chunk = "".join(norm(l) for l in lines[i:i + WINDOW])
        if len(chunk) >= MIN_WINDOW_CHARS:
            out.append((hashlib.sha1(chunk.encode()).hexdigest(), i))
    return out


def duplication(root: Path, diffs: list[FileDiff]) -> list[str]:
    """Added blocks of WINDOW+ lines that also exist elsewhere in the tree."""
    added_blocks = []  # (path, start line, lines)
    for d in diffs:
        if d.deleted or not is_source(d.path) or is_test(d.path):
            continue
        run: list[tuple[int, str]] = []
        for no, txt in d.added + [(-1, "")]:
            if run and no == run[-1][0] + 1 and no != -1:
                run.append((no, txt))
            else:
                if len(run) >= WINDOW:
                    added_blocks.append((d.path, run[0][0], [t for _, t in run]))
                run = [(no, txt)] if no != -1 else []
    if not added_blocks:
        return []
    wanted = defaultdict(list)
    for path, start, lines in added_blocks:
        for h, i in windows(lines):
            wanted[h].append((path, start + i))
    hits = {}
    tracked = git(root, "ls-files").splitlines()
    for f in tracked:
        if not is_source(f) or is_test(f):
            continue
        try:
            lines = (root / f).read_text(errors="ignore").splitlines()
        except OSError:
            continue
        for h, i in windows(lines):
            for path, line in wanted.get(h, ()):
                if f == path and abs(i + 1 - line) < WINDOW:
                    continue  # the added block itself
                hits.setdefault((path, line), f"{f}:{i + 1}")
    # Collapse overlapping windows to one finding per added block.
    out, last = [], None
    for (path, line), where in sorted(hits.items()):
        if last and last[0] == path and line - last[1] < WINDOW:
            continue
        out.append(f"{path}:{line} duplicates {where}")
        last = (path, line)
    return out


def file_lines(root: Path, path: str) -> int:
    try:
        return (root / path).read_text(errors="ignore").count("\n")
    except OSError:
        return 0


def analyze(root: Path, diffs: list[FileDiff], with_dup: bool) -> dict:
    f: dict[str, list[str]] = defaultdict(list)
    tests_changed = prod_changed = 0
    asserts_added = asserts_removed = 0
    for d in diffs:
        p = d.path
        add_txt = [t for _, t in d.added]
        if is_test(p):
            tests_changed += 1
            if d.deleted:
                f["tests_deleted"].append(p)
            asserts_added += sum(len(ASSERT_RE.findall(t)) for t in add_txt)
            asserts_removed += sum(len(ASSERT_RE.findall(t)) for t in d.removed)
            new_skips = sum(1 for t in add_txt if SKIP_RE.search(t)) - sum(1 for t in d.removed if SKIP_RE.search(t))
            if new_skips > 0:
                f["tests_skipped"].append(f"{p} (+{new_skips})")
            if "__snapshots__" in p or p.endswith(".snap"):
                f["snapshots_updated"].append(p)
        elif is_source(p):
            prod_changed += 1
        if is_source(p) and not d.deleted:
            sup = sum(1 for t in add_txt if SUPPRESS_RE.search(t)) - sum(1 for t in d.removed if SUPPRESS_RE.search(t))
            if sup > 0:
                f["suppressions_added"].append(f"{p} (+{sup})")
            debt = sum(1 for t in add_txt if DEBT_RE.search(t)) - sum(1 for t in d.removed if DEBT_RE.search(t))
            if debt > 0:
                f["debt_markers_added"].append(f"{p} (+{debt})")
            if not is_test(p):
                after = file_lines(root, p)
                before = after - len(d.added) + len(d.removed)
                if after > LARGE_FILE_LINES and (before <= LARGE_FILE_LINES or after - before > 0.1 * before):
                    f["files_grew_large"].append(f"{p} ({before} → {after} lines)")
        if MANIFESTS.search(p):
            added = {next(g for g in m.groups() if g) for t in add_txt for m in [DEP_LINE.search(t)] if m}
            removed = {next(g for g in m.groups() if g) for t in d.removed for m in [DEP_LINE.search(t)] if m}
            new = sorted(added - removed - {"version", "name", "groupId", "description"})
            if new:
                f["dependencies_added"].append(f"{p}: {', '.join(new[:8])}")
    if asserts_removed > asserts_added and asserts_removed - asserts_added >= 3:
        f["assertions_removed"].append(f"net -{asserts_removed - asserts_added} assertions in tests")
    if prod_changed >= 3 and tests_changed == 0:
        f["no_tests_touched"].append(f"{prod_changed} source files changed, no test file")
    if with_dup:
        f["duplicated_blocks"] = duplication(root, diffs)
    severe = {"tests_deleted", "tests_skipped", "assertions_removed", "duplicated_blocks"}
    score = sum(len(v) * (2 if k in severe else 1) for k, v in f.items() if v)
    verdict = "ERODES" if any(f.get(k) for k in severe) and score >= 2 else "WATCH" if score else "OK"
    return {"verdict": verdict, "files_changed": len(diffs), "source_changed": prod_changed, "tests_changed": tests_changed,
            "findings": {k: v for k, v in f.items() if v}}


TITLES = {
    "tests_deleted": "Test files deleted", "tests_skipped": "Tests skipped/disabled", "assertions_removed": "Assertions removed",
    "snapshots_updated": "Snapshots updated (check they were not rubber-stamped)", "duplicated_blocks": "Duplicated code",
    "suppressions_added": "Lint/type suppressions added", "debt_markers_added": "TODO/FIXME added",
    "files_grew_large": f"Files grew past {LARGE_FILE_LINES} lines", "dependencies_added": "New dependencies",
    "no_tests_touched": "Behavior changed without tests",
}


def to_markdown(rep: dict) -> str:
    icon = {"OK": "✅", "WATCH": "⚠️", "ERODES": "❌"}[rep["verdict"]]
    out = [f"# Erosion check: {icon} {rep['verdict']}", f"`{rep['range']}` · {rep['files_changed']} files, "
           f"{rep['source_changed']} source, {rep['tests_changed']} test", ""]
    if not rep["findings"]:
        out.append("No erosion signals.")
    for k, v in rep["findings"].items():
        out.append(f"**{TITLES.get(k, k)}** ({len(v)})")
        out += [f"- {x}" for x in v[:10]] + ([f"- … {len(v) - 10} more"] if len(v) > 10 else []) + [""]
    return "\n".join(out)


def main(argv: list[str]) -> int:
    def opt(name):
        return argv[argv.index(name) + 1] if name in argv else None
    pos = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] not in ("--base", "--head", "--diff"))]
    root = Path(pos[0] if pos else ".").resolve()
    if opt("--diff"):
        text, rng = Path(opt("--diff")).read_text(errors="ignore"), opt("--diff")
    else:
        base, head = (opt("--base"), opt("--head") or "HEAD") if opt("--base") else default_range(root)
        text, rng = git(root, "diff", "-U0", "--no-color", "-M", f"{base}..{head}"), f"{base[:9]}..{head}"
    rep = analyze(root, parse_diff(text), with_dup=True)
    rep["range"] = rng
    print(json.dumps(rep, indent=2) if "--json" in argv else to_markdown(rep))
    return 1 if "--strict" in argv and rep["verdict"] == "ERODES" else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
