#!/usr/bin/env python3
"""fit-for-agents scanner: deterministic, stdlib-only checks of how cheap a repo is for a coding agent.

Usage: scan.py [REPO] [--json]

Each check returns pass / warn / fail / skip with evidence. The report counts
checks (warn = half, skip excluded) and places the repo on maturity levels. There
is deliberately no cost score: no evidence yet links these checks to job cost.
`weight` only orders the fix list (priority), it is not a score.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

SOURCE_EXT = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".java", ".kt", ".kts", ".py", ".vue", ".svelte"}
GUIDE_NAMES = ("CLAUDE.md", "AGENTS.md", ".claude/CLAUDE.md", "CLAUDE.local.md")
ARTIFACT_DIRS = ("node_modules/", "dist/", "build/", "target/", ".gradle/", "__pycache__/", "coverage/", ".next/", "out/")
LARGE_FILE_LINES = 800
GUIDE_OK_LINES, GUIDE_MAX_LINES = 120, 250


@dataclass
class Check:
    id: str
    category: str
    title: str
    weight: int
    status: str = "skip"  # pass | warn | fail | skip
    evidence: str = ""
    fix: str = ""


@dataclass
class Repo:
    root: Path
    files: list[str] = field(default_factory=list)
    stacks: list[str] = field(default_factory=list)
    is_git: bool = False

    def has(self, *patterns: str) -> list[str]:
        return [f for f in self.files if any(fnmatch.fnmatch(f, p) for p in patterns)]

    def read(self, rel: str, limit: int = 400_000) -> str:
        p = self.root / rel
        try:
            if p.stat().st_size > limit:
                return ""
            return p.read_text(errors="ignore")
        except OSError:
            return ""

    def read_all(self, patterns: tuple[str, ...]) -> str:
        return "\n".join(self.read(f) for f in self.has(*patterns))

    def git(self, *args: str) -> str:
        try:
            return subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ""


def load_repo(root: Path) -> Repo:
    repo = Repo(root=root)
    out = repo.git("ls-files", "-z")
    if out:
        repo.is_git = True
        repo.files = [f for f in out.split("\0") if f]
    else:
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d not in {".git", "node_modules", "build", "target", "dist", ".gradle", ".venv", "venv"}]
            repo.files += [os.path.relpath(os.path.join(dp, f), root) for f in fns]
    # A stack counts only if it has a manifest AND >=10% of the source files,
    # so a legacy webapp folder does not drag a JVM repo through Node checks.
    exts = {"node": {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte"}, "jvm": {".java", ".kt", ".kts"}, "python": {".py"}}
    manifests = {"node": ("package.json", "*/package.json"),
                 "jvm": ("pom.xml", "build.gradle", "build.gradle.kts", "*/pom.xml", "*/build.gradle*"),
                 "python": ("pyproject.toml", "setup.py", "requirements*.txt", "*/pyproject.toml")}
    src = [f for f in repo.files if is_source(f)]
    for stack, pats in manifests.items():
        n = sum(1 for f in src if Path(f).suffix in exts[stack])
        if repo.has(*pats) and (n >= 0.1 * max(1, len(src)) or stack == "node" and "package.json" in repo.files and n):
            repo.stacks.append(stack)
    return repo


VENDORED = re.compile(r"(^|/)(vendor|vendors|third[_-]?party|external|static/lib|webjars)/|[-.]\d+\.\d+(\.\d+)?(\.min)?\.js$|\.min\.|\.d\.ts$|generated", re.I)


def is_source(f: str) -> bool:
    return Path(f).suffix in SOURCE_EXT and not any(a in f for a in ARTIFACT_DIRS) and not VENDORED.search(f)


def package_scripts(repo: Repo) -> dict[str, str]:
    scripts: dict[str, str] = {}
    for f in repo.has("package.json", "*/package.json", "*/*/package.json"):
        if "node_modules/" in f:
            continue
        try:
            scripts.update(json.loads(repo.read(f)).get("scripts") or {})
        except json.JSONDecodeError:
            pass
    return scripts


def guide_files(repo: Repo) -> list[str]:
    return [f for f in repo.files if f in GUIDE_NAMES]


def guide_text(repo: Repo) -> tuple[str, int]:
    """Text of root guides plus their @imports; total line count.

    A guide that is a symlink to (or a copy of) one already loaded counts once:
    the agent reads one of them, not both.
    """
    text, seen, contents = "", set(), set()
    queue = list(guide_files(repo))
    while queue:
        f = queue.pop()
        key = (repo.root / f).resolve()
        if key in seen:
            continue
        seen.add(key)
        t = repo.read(f)
        if t in contents:
            continue
        contents.add(t)
        text += t + "\n"
        for imp in re.findall(r"(?m)(?:^|\s)@([\w./-]+\.md)\b", t):
            rel = os.path.normpath(os.path.join(os.path.dirname(f), imp))
            if rel in repo.files:
                queue.append(rel)
    return text, text.count("\n")


def nested_guides(repo: Repo) -> list[str]:
    """AGENTS.md / CLAUDE.md below the root: loaded only when the agent works in that directory."""
    return [f for f in repo.files if "/" in f and Path(f).name in ("AGENTS.md", "CLAUDE.md")
            and not f.startswith(".claude/") and not any(a in f for a in ARTIFACT_DIRS)]


# ---------------------------------------------------------------- checks

def c_test_cmd(r: Repo, c: Check):
    misses = []
    if "node" in r.stacks:
        t = package_scripts(r).get("test", "")
        if not t or "no test specified" in t:
            misses.append("node: no `test` script in package.json")
    if "jvm" in r.stacks and not r.has("*src/test/*"):
        misses.append("jvm: no src/test sources")
    if "python" in r.stacks:
        cfg = r.read_all(("pyproject.toml", "pytest.ini", "tox.ini", "setup.cfg", "requirements*.txt", "noxfile.py", "Makefile"))
        if "pytest" not in cfg and "unittest" not in cfg:
            misses.append("python: pytest not configured")
    if not r.stacks:
        return
    c.status, c.evidence = ("fail", "; ".join(misses)) if misses else ("pass", "test entry point found for " + ", ".join(r.stacks))


def c_wrapper(r: Repo, c: Check):
    if "jvm" not in r.stacks:
        return
    w = r.has("gradlew", "mvnw", "*/gradlew", "*/mvnw")
    c.status, c.evidence = ("pass", ", ".join(w)) if w else ("fail", "no gradlew/mvnw committed")


def c_lockfile(r: Repo, c: Check):
    misses = []
    if "node" in r.stacks and not r.has("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock*", "*/package-lock.json"):
        misses.append("node: no lockfile")
    if "python" in r.stacks and not r.has("uv.lock", "poetry.lock", "Pipfile.lock", "pdm.lock", "requirements*.lock", "*/uv.lock"):
        reqs = r.read_all(("requirements*.txt",))
        if not re.search(r"==", reqs):
            misses.append("python: no lockfile / pinned requirements")
    if not ({"node", "python"} & set(r.stacks)):
        return
    c.status, c.evidence = ("fail", "; ".join(misses)) if misses else ("pass", "lockfile committed")


def build_files(r: Repo) -> str:
    return r.read_all(("build.gradle", "build.gradle.kts", "*/build.gradle*", "pom.xml", "*/pom.xml", "gradle/libs.versions.toml",
                       "buildSrc/*", "build-logic/*"))


def c_lint(r: Repo, c: Check):
    misses = []
    if "node" in r.stacks:
        pj = r.read_all(("package.json",))
        if not (r.has("*eslint.config.*", ".eslintrc*", "*/.eslintrc*", "biome.json*", ".oxlintrc*") or '"eslint"' in pj or "@biomejs" in pj):
            misses.append("node: no eslint/biome")
    if "python" in r.stacks:
        cfg = r.read_all(("pyproject.toml", "ruff.toml", ".ruff.toml", "setup.cfg", ".flake8", ".pylintrc", "tox.ini"))
        if not re.search(r"ruff|flake8|pylint", cfg):
            misses.append("python: no ruff/flake8/pylint")
    if "jvm" in r.stacks and not re.search(r"detekt|ktlint|checkstyle|spotless|pmd|errorprone|sonar", build_files(r), re.I):
        misses.append("jvm: no detekt/ktlint/checkstyle/errorprone")
    if not r.stacks:
        return
    c.status, c.evidence = ("fail", "; ".join(misses)) if misses else ("pass", "linter configured")


def c_format(r: Repo, c: Check):
    misses = []
    if "node" in r.stacks:
        pj = r.read_all(("package.json",))
        if not (r.has(".prettierrc*", "prettier.config.*", "biome.json*") or '"prettier"' in pj or "@biomejs" in pj):
            misses.append("node: no prettier/biome")
    if "python" in r.stacks and not re.search(r"ruff|black", r.read_all(("pyproject.toml", "ruff.toml", ".pre-commit-config.yaml"))):
        misses.append("python: no ruff format/black")
    if "jvm" in r.stacks and not re.search(r"spotless|ktlint|ktfmt|google-java-format", build_files(r), re.I):
        misses.append("jvm: no spotless/ktlint/ktfmt")
    if not r.stacks:
        return
    c.status, c.evidence = ("fail", "; ".join(misses)) if misses else ("pass", "formatter configured")


def c_typecheck(r: Repo, c: Check):
    misses, notes = [], []
    if "node" in r.stacks:
        if not r.has("tsconfig*.json", "*/tsconfig*.json"):
            misses.append("node: plain JS, no TypeScript")
        else:
            scripts = package_scripts(r)
            if not any(re.search(r"\btsc\b|vue-tsc|svelte-check", v) for v in scripts.values()):
                misses.append("node: no script runs `tsc --noEmit`")
            if not re.search(r'"strict"\s*:\s*true', r.read_all(("tsconfig*.json", "*/tsconfig*.json"))):
                notes.append("tsconfig not strict")
    if "python" in r.stacks:
        cfg = r.read_all(("pyproject.toml", "mypy.ini", "pyrightconfig.json", "setup.cfg"))
        if not (re.search(r"\[tool\.(mypy|pyright|basedpyright)\]|\[mypy\]", cfg) or r.has("pyrightconfig.json", "mypy.ini")):
            misses.append("python: no mypy/pyright")
    if not ({"node", "python"} & set(r.stacks)):
        return  # JVM: the compiler is the type checker
    if misses:
        c.status, c.evidence = "fail", "; ".join(misses + notes)
    elif notes:
        c.status, c.evidence = "warn", "; ".join(notes)
    else:
        c.status, c.evidence = "pass", "type check command available"


def c_hooks(r: Repo, c: Check):
    claude = any('"hooks"' in r.read(f) for f in r.has(".claude/settings.json"))
    git_hooks = r.has(".husky/*", ".pre-commit-config.yaml", "lefthook.y*ml", ".lefthook.y*ml", ".githooks/*")
    if claude:
        c.status, c.evidence = "pass", "Claude Code hooks in .claude/settings.json" + (" + git hooks" if git_hooks else "")
    elif git_hooks:
        c.status, c.evidence = "warn", "git hooks only (" + git_hooks[0] + "): agent learns about failures at commit time"
    else:
        c.status, c.evidence = "fail", "no hooks"


def c_ci(r: Repo, c: Check):
    ci = r.has(".github/workflows/*", ".gitlab-ci.yml", "Jenkinsfile", ".teamcity/*", "azure-pipelines.yml", ".circleci/*", "bitbucket-pipelines.yml")
    c.status, c.evidence = ("pass", ci[0]) if ci else ("fail", "no CI config in repo")


SINGLE_TEST = re.compile(r"--tests?\b|-Dtest=|pytest\s+\S+::|pytest\s+-k|vitest\s+(run\s+)?\S+\.|jest\s+\S+\.|\s-t\s+[\"']|--testNamePattern|test\s+--\s+\S")


def c_single_test(r: Repo, c: Check):
    if not r.stacks:
        return
    docs = guide_text(r)[0] + r.read_all(("README*", "CONTRIBUTING*", "docs/*.md", ".claude/skills/*/SKILL.md"))
    m = SINGLE_TEST.search(docs)
    c.status, c.evidence = ("pass", f"found `{m.group(0).strip()}`") if m else ("fail", "no doc shows how to run one test")


def c_guide_present(r: Repo, c: Check):
    g = guide_files(r)
    c.status, c.evidence = ("pass", ", ".join(g)) if g else ("warn", "no CLAUDE.md/AGENTS.md (fine if nothing undiscoverable needs saying)")


def c_guide_size(r: Repo, c: Check):
    if not guide_files(r):
        return
    _, n = guide_text(r)
    c.evidence = f"{n} lines loaded every session (incl. @imports)"
    c.status = "pass" if n <= GUIDE_OK_LINES else "warn" if n <= GUIDE_MAX_LINES else "fail"
    nested = {f: r.read(f).count("\n") for f in nested_guides(r)}
    if nested:
        big = max(nested, key=nested.get)
        c.evidence += f"; {len(nested)} nested guides, largest {nested[big]} lines ({big})"
        if nested[big] > GUIDE_OK_LINES and c.status == "pass":
            c.status = "warn"


PATH_TOKEN = re.compile(r"`([\w@.\-]+(?:/[\w@.\-]+)+/?|[\w\-]+\.(?:md|json|ya?ml|toml|ts|tsx|js|py|kt|java|gradle|kts|sh))`")


def c_stale_refs(r: Repo, c: Check):
    text, _ = guide_text(r)
    text += "\n".join(r.read(f) for f in nested_guides(r))
    if not text.strip():
        return
    dirs = {str(Path(f).parent) for f in r.files} | {str(p) for f in r.files for p in Path(f).parents}
    names = {Path(f).name for f in r.files}
    missing = []
    for tok in sorted(set(PATH_TOKEN.findall(text))):
        t = tok.rstrip("/")
        if any(ch in t for ch in "*<>{}$") or t.startswith(("http", "@", "~", "/")) or "://" in t:
            continue
        if any(t.startswith(a) or f"/{a}" in t + "/" for a in ARTIFACT_DIRS):
            continue  # build output: absent from git by design
        if t in r.files or t in dirs or ("/" not in t and t in names) \
                or any(f.endswith("/" + t) or f"/{t}/" in "/" + f for f in r.files):
            continue
        missing.append(t)
    if missing:
        c.status, c.evidence = "fail", f"{len(missing)} referenced paths do not exist: " + ", ".join(missing[:8])
    else:
        c.status, c.evidence = "pass", "all referenced paths exist"


def c_guide_fresh(r: Repo, c: Check):
    g = guide_files(r)
    if not g or not r.is_git:
        return
    last = r.git("log", "-1", "--format=%H", "--", *g).strip()
    if not last:
        return
    behind = int(r.git("rev-list", "--count", f"{last}..HEAD").strip() or 0)
    changed = r.git("diff", "--name-only", f"{last}..HEAD").split()
    src_changed = sum(1 for f in changed if Path(f).suffix in SOURCE_EXT)
    c.evidence = f"guide last touched {behind} commits ago; {src_changed} source files changed since"
    c.status = "pass" if behind < 100 else "warn" if behind < 400 else "fail"


def c_large_files(r: Repo, c: Check):
    big = []
    for f in r.files:
        if not is_source(f):
            continue
        n = r.read(f, limit=3_000_000).count("\n")
        if n > LARGE_FILE_LINES:
            big.append((n, f))
    big.sort(reverse=True)
    c.evidence = f"{len(big)} source files > {LARGE_FILE_LINES} lines" + (": " + ", ".join(f"{f} ({n})" for n, f in big[:5]) if big else "")
    c.status = "pass" if not big else "warn" if len(big) <= 5 else "fail"


def c_artifacts(r: Repo, c: Check):
    if not r.is_git:
        return
    bad = [f for f in r.files if any(f.startswith(a) or f"/{a}" in f for a in ARTIFACT_DIRS)]
    locks = ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "uv.lock", "poetry.lock")
    huge = [f for f in r.files if not f.endswith(locks) and Path(f).suffix in {".json", ".csv", ".sql", ".log", ".txt", ".xml", ".html"}
            and (r.root / f).exists() and (r.root / f).stat().st_size > 500_000]
    if bad or huge:
        c.status = "fail" if bad else "warn"
        c.evidence = "; ".join(filter(None, [f"{len(bad)} build artifacts tracked (e.g. {bad[0]})" if bad else "",
                                             f"{len(huge)} text files > 500KB that grep will hit (e.g. {huge[0]})" if huge else ""]))
    else:
        c.status, c.evidence = "pass", "no tracked build output or huge text blobs"


def c_readme(r: Repo, c: Check):
    rd = r.has("README*")
    n = r.read(rd[0]).count("\n") if rd else 0
    c.status, c.evidence = ("pass", f"{rd[0]} ({n} lines)") if n >= 10 else ("fail", "README missing or stub")


ENV_USE = re.compile(r"process\.env\.\w+|import\.meta\.env\.\w+|os\.environ|os\.getenv\(|System\.getenv\(|\$\{[A-Z][A-Z0-9_]+(?::[^}]*)?\}")


def c_env(r: Repo, c: Check):
    used = 0
    for f in r.files:
        if (Path(f).suffix in SOURCE_EXT or fnmatch.fnmatch(Path(f).name, "application*.y*ml")) and "test" not in f.lower():
            used += len(ENV_USE.findall(r.read(f)))
            if used > 3:
                break
    if used == 0:
        return
    tpl = r.has("*.env.example", ".env.example", "*.env.sample", ".env.template", "*/.env.example", ".envrc.example", "env.example")
    c.status, c.evidence = ("pass", tpl[0]) if tpl else ("fail", "code reads env vars, no .env.example")


SERVICES = re.compile(r"postgres|mysql|mariadb|redis|kafka|mongo|rabbitmq|elasticsearch|keycloak|localstack|dynamodb", re.I)


def c_services(r: Repo, c: Check):
    deps = r.read_all(("package.json", "*/package.json", "pyproject.toml", "requirements*.txt")) + build_files(r)
    m = SERVICES.search(deps)
    if not m:
        return
    local = r.has("docker-compose*.y*ml", "compose*.y*ml", "*/docker-compose*.y*ml", ".devcontainer/*")
    tc = re.search(r"testcontainers", deps, re.I)
    if tc or local:
        c.status, c.evidence = "pass", ("Testcontainers" if tc else local[0])
    else:
        c.status, c.evidence = "fail", f"depends on {m.group(0)}, no compose/devcontainer/Testcontainers"


TEST_FILE = re.compile(r"(^|/)(test_[^/]+\.py|[^/]+_test\.py|[^/]+\.(test|spec)\.[jt]sx?|[^/]*Tests?\.(java|kt))$|(^|/)src/test/")


def c_tests(r: Repo, c: Check):
    src = [f for f in r.files if is_source(f)]
    if not src:
        return
    tests = [f for f in src if TEST_FILE.search(f) or "/tests/" in f or f.startswith("tests/") or "__tests__" in f]
    ratio = len(tests) / max(1, len(src) - len(tests))
    c.evidence = f"{len(tests)} test files / {len(src) - len(tests)} source files ({ratio:.2f})"
    c.status = "pass" if ratio >= 0.15 else "warn" if tests else "fail"


DOC_REF = re.compile(r"`([\w@.\-/]+\.md)`|\]\(([\w@.\-/]+\.md)(?:#[^)]*)?\)")


def c_skills(r: Repo, c: Check):
    """Topic rules need somewhere to go besides the always-loaded guide: skills, nested guides or docs it points to."""
    found = []
    s = r.has(".claude/skills/*/SKILL.md", ".claude/commands/*.md", ".claude/agents/*.md")
    if s:
        found.append(f"{len(s)} skills/commands")
    nested = nested_guides(r)
    if nested:
        found.append(f"{len(nested)} nested guides")
    guides = set(guide_files(r)) | set(nested)
    text, _ = guide_text(r)
    docs = sorted({a or b for a, b in DOC_REF.findall(text)
                   if (a or b) in r.files and (a or b) not in guides and not Path(a or b).name.upper().startswith("README")})
    if docs:
        found.append(f"{len(docs)} docs the guide points to")
    c.status, c.evidence = ("pass", ", ".join(found)) if found else \
        ("warn", "no skills, nested guides or linked docs: topic rules have nowhere to go but the guide")


def c_guide_sync(r: Repo, c: Check):
    """CLAUDE.md and AGENTS.md must be one source of truth: symlink, @import or identical text."""
    a, b = "AGENTS.md", "CLAUDE.md"
    if not (a in r.files and b in r.files):
        return
    pa, pb = r.root / a, r.root / b
    if pa.is_symlink() or pb.is_symlink() or pa.resolve() == pb.resolve():
        c.status, c.evidence = "pass", "one is a symlink to the other"
    elif r.read(a) == r.read(b):
        c.status, c.evidence = "pass", "identical content (a symlink avoids drift)"
    elif re.search(r"(?m)(?:^|\s)@AGENTS\.md\b", r.read(b)) or re.search(r"(?m)(?:^|\s)@CLAUDE\.md\b", r.read(a)):
        c.status, c.evidence = "pass", "one imports the other"
    else:
        c.status, c.evidence = "warn", "AGENTS.md and CLAUDE.md differ: tools read different instructions"


CHECKS = [
    # id, category, title, weight, fn, fix
    ("loop.test_cmd", "Feedback loop", "Tests run with one command", 5, c_test_cmd,
     "Expose one canonical test command (npm test / ./gradlew test / pytest)."),
    ("loop.single_test", "Feedback loop", "Single-test invocation documented", 4, c_single_test,
     "Document how to run ONE test file/case. Agents otherwise run the full suite on every iteration."),
    ("loop.typecheck", "Feedback loop", "Fast type check available", 4, c_typecheck,
     "Add a `typecheck` script (tsc --noEmit) / mypy|pyright config; enable strict mode."),
    ("loop.lint", "Feedback loop", "Linter configured", 3, c_lint,
     "Configure eslint|biome / ruff / detekt|checkstyle so mistakes fail fast in a tool, not in review."),
    ("loop.format", "Feedback loop", "Formatter configured", 2, c_format,
     "Configure prettier|biome / ruff format / spotless so the agent never spends tokens on style."),
    ("loop.hooks", "Feedback loop", "Hooks enforce checks automatically", 3, c_hooks,
     "Add a Claude Code PostToolUse hook (format+lint on edit) and/or pre-commit hooks."),
    ("loop.wrapper", "Feedback loop", "Build wrapper committed (JVM)", 3, c_wrapper,
     "Commit gradlew/mvnw so no global tool version has to be guessed."),
    ("loop.lockfile", "Feedback loop", "Dependencies locked", 2, c_lockfile,
     "Commit the lockfile so installs are reproducible."),
    ("loop.ci", "Feedback loop", "CI config in repo", 2, c_ci,
     "Put CI config in the repo so the agent can read what 'green' means."),
    ("ctx.guide_size", "Context", "Agent guide is lean", 4, c_guide_size,
     f"Cut CLAUDE.md/AGENTS.md to <{GUIDE_OK_LINES} lines: keep only undiscoverable, globally relevant facts; move topic rules to docs, nested guides or skills."),
    ("ctx.stale_refs", "Context", "Guide references exist", 4, c_stale_refs,
     "Remove or fix paths in the guide that no longer exist. Stale references actively mislead."),
    ("ctx.guide_fresh", "Context", "Guide kept current", 2, c_guide_fresh,
     "Review the guide against recent changes, or shrink it so less can rot."),
    ("ctx.guide_present", "Context", "Agent guide exists", 1, c_guide_present,
     "Only if needed: add a short CLAUDE.md with facts the agent cannot discover (env quirks, forbidden actions)."),
    ("ctx.guide_sync", "Context", "AGENTS.md and CLAUDE.md are one source", 1, c_guide_sync,
     "Make CLAUDE.md a symlink to AGENTS.md (or @import it) so every tool reads the same instructions."),
    ("ctx.skills", "Context", "Progressive disclosure for topic rules", 1, c_skills,
     "Move area-specific conventions (UI state, migrations, releases) into docs/<topic>.md, a nested AGENTS.md or .claude/skills/*, and point to them from the guide."),
    ("nav.large_files", "Navigability", "No giant source files", 3, c_large_files,
     f"Split files > {LARGE_FILE_LINES} lines; every read of them costs thousands of tokens."),
    ("nav.artifacts", "Navigability", "No build output or huge data files in git", 3, c_artifacts,
     "Untrack build output and move huge fixtures out of grep's way (or into .gitattributes linguist-generated)."),
    ("nav.readme", "Navigability", "README exists", 1, c_readme,
     "Add a README with purpose and entry points."),
    ("env.template", "Environment", "Env vars documented", 3, c_env,
     "Add .env.example listing every variable the code reads."),
    ("env.services", "Environment", "Local services reproducible", 3, c_services,
     "Provide docker-compose or Testcontainers so the agent can run integration tests without asking."),
    ("guard.tests", "Guardrails", "Tests exist", 4, c_tests,
     "Add tests around the code agents change most; they are the agent's only definition of done."),
]

# ---------------------------------------------------------------- autonomy (erosion guards)

def deps_text(r: Repo) -> str:
    return r.read_all(("package.json", "*/package.json", "pyproject.toml", "requirements*.txt", "setup.cfg",
                       ".dependency-cruiser*", "*/.dependency-cruiser*", ".importlinter", "tach.toml")) + build_files(r)


SERVICE = re.compile(r"spring-boot|express|fastify|@nestjs|koa|fastapi|flask|django|quarkus|micronaut|ktor", re.I)


def is_service(r: Repo) -> bool:
    return bool(r.has("Dockerfile", "*/Dockerfile", "Containerfile")) or bool(SERVICE.search(deps_text(r)))


def _found(r: Repo, c: Check, pattern: str, files: tuple[str, ...] = (), service_only: bool = False, label: str = ""):
    if service_only and not is_service(r):
        return
    hit = r.has(*files) if files else []
    m = re.search(pattern, deps_text(r) + r.read_all((".github/workflows/*", "Jenkinsfile", ".teamcity/*")), re.I) if pattern else None
    if hit or m:
        c.status, c.evidence = "pass", hit[0] if hit else m.group(0)
    else:
        c.status, c.evidence = "fail", f"no {label}"


def a_codeowners(r, c): _found(r, c, "", ("CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS"), label="CODEOWNERS")
def a_dep_updates(r, c): _found(r, c, "", (".github/dependabot.y*ml", "renovate.json*", ".renovaterc*", ".github/renovate.json*"), label="Dependabot/Renovate")
def a_arch(r, c): _found(r, c, r"archunit|konsist|dependency-cruiser|import-linter|importlinter|eslint-plugin-boundaries|enforce-module-boundaries|\btach\b",
                         (".dependency-cruiser*", ".importlinter"), label="architecture tests (ArchUnit/Konsist/dependency-cruiser/import-linter)")
def a_ratchet(r, c): _found(r, c, r"ratchetFrom|betterer|baseline\s*=|--baseline|ratchet",
                            ("*detekt-baseline*.xml", "*lint-baseline*.xml", ".betterer.results", "*.baseline.json", "*/baseline.xml"),
                            label="ratchet/baseline (only-improve metrics)")
def a_mutation(r, c): _found(r, c, r"pitest|pit-plugin|stryker|mutmut|cosmic-ray", ("stryker.conf*", "*/stryker.conf*"), label="mutation testing (PIT/Stryker/mutmut)")
def a_contract(r, c): _found(r, c, r"\bpact\b|au\.com\.dius|spring-cloud-contract|schemathesis|oasdiff|openapi-diff", service_only=True, label="contract/API-compat tests")
def a_flags(r, c): _found(r, c, r"togglz|unleash|launchdarkly|openfeature|flagsmith|growthbook|argo-rollouts|flagger|ff4j", service_only=True, label="feature flags / progressive rollout")
def a_obs(r, c): _found(r, c, r"micrometer|opentelemetry|sentry|datadog|prometheus|prom-client|structlog|newrelic", service_only=True, label="metrics/tracing/error tracking")


AUTONOMY = [
    # id, level, title, fn, fix
    ("auto.codeowners", 1, "CODEOWNERS protects sensitive paths", a_codeowners,
     "Add CODEOWNERS; sensitive paths (auth, payments, migrations) always need a human."),
    ("auto.dep_updates", 1, "Dependency updates automated", a_dep_updates,
     "Add dependabot.yml or renovate.json: the safest class of autonomous changes."),
    ("auto.arch", 2, "Architecture rules are tests", a_arch,
     "Encode layer/module rules as tests (ArchUnit/Konsist, dependency-cruiser, import-linter)."),
    ("auto.ratchet", 2, "Quality ratchets (only improve)", a_ratchet,
     "Commit a baseline (detekt/lint baseline, betterer, spotless ratchetFrom); CI fails when it worsens."),
    ("auto.mutation", 2, "Mutation testing catches weak tests", a_mutation,
     "Run PIT/Stryker/mutmut on changed code; coverage alone is gameable by agents."),
    ("auto.contract", 2, "Contract tests at service boundaries", a_contract,
     "Add Pact/Spring Cloud Contract or an OpenAPI breaking-change check."),
    ("auto.flags", 3, "Feature flags / progressive rollout", a_flags,
     "Ship behind flags or canaries so a wrong autonomous change is cheap to undo."),
    ("auto.obs", 3, "Runtime signals detect regressions", a_obs,
     "Add metrics/tracing/error tracking so regressions surface without a human looking."),
]
# Readiness checks that also gate autonomy.
AUTONOMY_FROM_READINESS = {"loop.ci": 1, "guard.tests": 1, "loop.hooks": 2}
LEVEL_NAMES = {0: "A0 human reviews every PR", 1: "A1 auto-merge routine changes", 2: "A2 auto-merge bounded features",
               3: "A3 human approves spec only"}


def autonomy(repo: Repo, readiness: list[Check]) -> dict:
    checks = []
    for cid, lvl, title, fn, fix in AUTONOMY:
        c = Check(cid, f"A{lvl}", title, lvl, fix=fix)
        try:
            fn(repo, c)
        except Exception as e:
            c.status, c.evidence = "skip", f"error: {e}"
        if c.status == "pass":
            c.fix = ""
        checks.append(c)
    gates = [(lvl, c) for c in readiness for cid, lvl in AUTONOMY_FROM_READINESS.items() if c.id == cid] + \
            [(c.weight, c) for c in checks]
    level, missing = 0, {}
    for lvl in (1, 2, 3):
        missing[lvl] = [c for l, c in gates if l == lvl and c.status not in ("pass", "skip")]
    for lvl in (1, 2, 3):
        if missing[lvl]:
            break
        level = lvl
    nxt = level + 1 if level < 3 else None
    return {"level": level, "label": LEVEL_NAMES[level],
            "next_needs": [f"{c.title}: {c.fix}" for c in missing.get(nxt, [])] if nxt else [],
            "checks": [asdict(c) for c in checks]}


POINTS = {"pass": 1.0, "warn": 0.5, "fail": 0.0}


MATURITY = [
    # level, name, tagline, description, agent capability, check ids
    (1, "Functional", "Agents can build and test",
     "The basics run from a clean checkout with one command each. Nothing has to be guessed to get a green build.",
     "Small, fully supervised changes. Expect the agent to explore a lot and ask questions.",
     ["loop.test_cmd", "loop.wrapper", "loop.lockfile", "guard.tests", "nav.readme", "nav.artifacts"]),
    (2, "Navigable", "Cheap to understand",
     "The agent finds its way without burning context: one test at a time, a lean and correct guide, readable files, "
     "and an environment that runs without asking.",
     "Well-scoped tickets with human review of every PR, at predictable cost.",
     ["loop.single_test", "ctx.guide_size", "ctx.stale_refs", "ctx.guide_fresh", "nav.large_files", "env.template", "env.services"]),
    (3, "Agent-ready", "Mistakes fail in tools, not in review",
     "Types, lint, format and hooks catch errors while the agent works. CI defines green; ownership and dependency bots are in place.",
     "Routine changes (dependency bumps, lint and doc fixes) can auto-merge on green. Features still get a human review.",
     ["loop.typecheck", "loop.lint", "loop.format", "loop.hooks", "loop.ci", "auto.codeowners", "auto.dep_updates"]),
    (4, "Erosion-proof", "Quality can't silently degrade",
     "Architecture rules, ratchets, mutation and contract tests catch what a reviewer would catch by feel.",
     "Bug fixes and bounded features can auto-merge in guarded modules. Humans review only sensitive paths.",
     ["auto.arch", "auto.ratchet", "auto.mutation", "auto.contract"]),
    (5, "Autonomous", "Wrong changes are cheap to undo",
     "Flags or canaries limit the blast radius, and runtime signals detect regressions without a human looking.",
     "Humans approve intent (the spec), not code. Agents can pick work from the backlog and alerts.",
     ["auto.flags", "auto.obs"]),
]
MATURITY_THRESHOLD = 0.8  # share of applicable checks (warn = 0.5), cumulative, as in Factory's model
MATURITY_TARGET = 3


def maturity(checks: list[Check]) -> dict:
    by_id = {c.id: c for c in checks}
    levels, current, blocked = [], 0, False
    for n, name, tag, desc, cap, ids in MATURITY:
        cs = [by_id[i] for i in ids if i in by_id and by_id[i].status in POINTS]
        share = sum(POINTS[c.status] for c in cs) / len(cs) if cs else None
        cleared = share is None or share >= MATURITY_THRESHOLD
        if not blocked and cleared:
            current = n
        else:
            blocked = True
        levels.append({"level": n, "name": name, "tagline": tag, "description": desc, "capability": cap,
                       "share": None if share is None else round(100 * share), "cleared": cleared and not blocked,
                       "checks": [{"id": i, "title": by_id[i].title, "status": by_id[i].status} for i in ids if i in by_id]})
    return {"level": current, "target": MATURITY_TARGET, "threshold": MATURITY_THRESHOLD, "levels": levels}





def scan(root: Path) -> dict:
    repo = load_repo(root)
    results = []
    for cid, cat, title, w, fn, fix in CHECKS:
        c = Check(cid, cat, title, w, fix=fix)
        try:
            fn(repo, c)
        except Exception as e:  # never let one check kill the scan
            c.status, c.evidence = "skip", f"error: {e}"
        if c.status == "pass":
            c.fix = ""
        results.append(c)
    return {
        "repo": str(root),
        "stacks": repo.stacks,
        **tally(results),
        "categories": {cat: tally([c for c in results if c.category == cat]) for cat in dict.fromkeys(c.category for c in results)},
        "checks": [asdict(c) for c in results],
        "autonomy": (auto := autonomy(repo, results)),
        "maturity": maturity(results + [Check(**c) for c in auto["checks"]]),
    }


def tally(checks) -> dict:
    """Plain counts; warn counts half, skip is excluded."""
    st = [c.status if isinstance(c, Check) else c["status"] for c in checks]
    app = [x for x in st if x in POINTS]
    return {"passed": st.count("pass"), "partial": st.count("warn"), "failed": st.count("fail"),
            "skipped": st.count("skip"), "applicable": len(app),
            "pass_rate": round(100 * sum(POINTS[x] for x in app) / len(app)) if app else None}


ICON = {"pass": "✅", "warn": "⚠️", "fail": "❌", "skip": "·"}


def to_markdown(rep: dict) -> str:
    lines = [f"# fit-for-agents: {Path(rep['repo']).name}",
             f"**{rep['passed']}/{rep['applicable']} checks pass** ({rep['partial']} partial, {rep['skipped']} skipped) · "
             f"stacks: {', '.join(rep['stacks']) or 'none detected'}", "",
             " · ".join(f"{k} {v['passed']}/{v['applicable']}" for k, v in rep["categories"].items()), "",
             "| | Check | Evidence |", "|---|---|---|"]
    for c in rep["checks"]:
        lines.append(f"| {ICON[c['status']]} | {c['title']} | {c['evidence']} |")
    todo = sorted((c for c in rep["checks"] if c["status"] in ("fail", "warn")),
                  key=lambda c: -c["weight"] * (1 - POINTS[c["status"]]))
    if todo:
        lines += ["", "## Fixes by priority"] + [f"{i}. **{c['title']}**: {c['fix']}" for i, c in enumerate(todo, 1)]
    m = rep["maturity"]
    lines += ["", f"## Maturity: L{m['level']}" + (f" {m['levels'][m['level'] - 1]['name']}" if m["level"] else " (below L1)")]
    lines += [f"- {'✅' if l['cleared'] else '·'} L{l['level']} {l['name']}: " + ("n/a" if l["share"] is None else f"{l['share']}%")
              for l in m["levels"]]
    a = rep["autonomy"]
    lines += ["", f"## Autonomy: {a['label']}", "Erosion guards, gated cumulatively (A1 → A3). Also feeds maturity L3–L5.", "",
              "| | Level | Check | Evidence |", "|---|---|---|---|"]
    lines += [f"| {ICON[c['status']]} | {c['category']} | {c['title']} | {c['evidence']} |" for c in a["checks"]]
    if a["next_needs"]:
        lines += ["", f"**Next level needs:**"] + [f"- {n}" for n in a["next_needs"]]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    root = Path(args[0] if args else ".").resolve()
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    rep = scan(root)
    print(json.dumps(rep, indent=2) if "--json" in argv else to_markdown(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
