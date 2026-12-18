<img src="assets/logo-mark.png" alt="" width="120">

# fit-for-agents

Free, local assessment of how well coding agents can work in a repository: how much they have to read, guess and retry, and how much you can hand over to them. Plus a Claude Code skill that proposes and applies fixes.

Unlike compliance checklists (Factory: 60+ checks, Larridin: 84), this checks only what changes how an agent works. The hypothesis is that the same things drive agent cost; that is not measured yet:

| Category | Why it costs tokens |
|---|---|
| Feedback loop | No single-test command, type check or hook → the agent runs the full suite, retries, reasons where a tool should fail |
| Context | A bloated or stale CLAUDE.md is paid for in every session and misleads |
| Navigability | Giant files, tracked build output → expensive reads and noisy greps |
| Environment | Undocumented env vars and services → the agent stalls or guesses |
| Guardrails | No tests → no definition of done |

## Use
```sh
python3 skills/fit-for-agents/scripts/scan.py /path/to/repo           # markdown report
python3 skills/fit-for-agents/scripts/scan.py /path/to/repo --json    # for tools
python3 skills/fit-for-agents/scripts/report.py /path/to/repo -o report.html   # visual report (self-contained, works offline)
python3 skills/fit-for-agents/scripts/erosion.py /path/to/repo --base main [--strict]   # erosion of one change
python3 skills/fit-for-agents/scripts/erosion.py /path/to/repo --diff job/changes.diff  # e.g. a factory job
python3 skills/fit-for-agents/scripts/correlate.py --kind job         # vs. schmidthappens factory cost
```
Skill: link `skills/fit-for-agents` into `~/.claude/skills/` and run `/fit-for-agents [path] [--fix]`.

Stacks: TypeScript/Node, Java/Kotlin (Maven/Gradle), Python. Stdlib-only Python 3.10+, no network.

## Checks
Readiness checks (`scan.py`). A check that does not apply to the detected stacks is skipped.

| Check | Level | Passes when | Warn / fail |
|---|---|---|---|
| **Feedback loop** | | | |
| `loop.test_cmd` | L1 | One test entry point: `npm test` script, `src/test` (JVM), pytest/unittest configured | fail if missing for a stack |
| `loop.wrapper` | L1 | `gradlew`/`mvnw` committed (JVM only) | fail |
| `loop.lockfile` | L1 | Lockfile committed (npm/pnpm/yarn/bun, uv/poetry/pdm, or pinned `==` requirements) | fail |
| `loop.single_test` | L2 | Guide, README, CONTRIBUTING, docs or skills show how to run **one** test (`--tests`, `-Dtest=`, `pytest x::y`, `-k`, `-t` …) | fail |
| `loop.typecheck` | L3 | TS with a `tsc --noEmit`/`vue-tsc`/`svelte-check` script and `strict`; mypy/pyright for Python. JVM: skipped (compiler) | warn: not strict; fail: plain JS or no type check |
| `loop.lint` | L3 | eslint/biome/oxlint, ruff/flake8/pylint, detekt/ktlint/checkstyle/errorprone/PMD | fail |
| `loop.format` | L3 | prettier/biome, ruff format/black, spotless/ktlint/ktfmt | fail |
| `loop.hooks` | L3 | Claude Code hooks in `.claude/settings.json` | warn: git hooks only (husky, pre-commit, lefthook); fail: none |
| `loop.ci` | L3 | CI config in repo (GitHub Actions, GitLab, Jenkins, TeamCity, Azure, CircleCI, Bitbucket) | fail |
| **Context** | | | |
| `ctx.guide_size` | L2 | CLAUDE.md/AGENTS.md incl. `@imports` ≤ 120 lines (a symlinked guide counts once; nested guides are reported and warn above 120) | warn ≤ 250; fail above |
| `ctx.stale_refs` | L2 | Every path in backticks in the guide exists in the repo | fail, lists missing paths |
| `ctx.guide_fresh` | L2 | Guide touched < 100 commits ago | warn < 400; fail above |
| `ctx.guide_present` | – | A guide exists | warn only: no guide is fine if nothing undiscoverable needs saying |
| `ctx.guide_sync` | – | AGENTS.md and CLAUDE.md are one source: symlink, `@import` or identical text | warn if both exist and differ |
| `ctx.skills` | – | Topic rules have somewhere to go: `.claude/skills`, `commands`, `agents`, nested AGENTS.md/CLAUDE.md, or docs the guide points to | warn |
| **Navigability** | | | |
| `nav.artifacts` | L1 | No tracked build output (`node_modules/`, `dist/`, `build/`, `target/` …) and no text files > 500 KB | warn: huge text files; fail: build output |
| `nav.readme` | L1 | README with at least 10 lines | fail |
| `nav.large_files` | L2 | No source file > 800 lines | warn: 1–5 files; fail: more |
| **Environment** | | | |
| `env.template` | L2 | Code reads env vars and an `.env.example` (or similar) exists | fail; skipped if no env vars read |
| `env.services` | L2 | Dependencies on Postgres, Redis, Kafka … come with docker-compose, devcontainer or Testcontainers | fail; skipped without such dependencies |
| **Guardrails** | | | |
| `guard.tests` | L1 | Test files ≥ 15% of source files | warn: some tests; fail: none |

Autonomy checks (erosion guards, also in every scan). Each passes when the tool shows up in config, build files or CI. Checks marked *service* are skipped for libraries (no Dockerfile or web framework).

| Check | Autonomy | Level | Looks for |
|---|---|---|---|
| `auto.codeowners` | A1 | L3 | `CODEOWNERS` |
| `auto.dep_updates` | A1 | L3 | Dependabot or Renovate config |
| `auto.arch` | A2 | L4 | ArchUnit, Konsist, dependency-cruiser, import-linter, eslint-plugin-boundaries, tach |
| `auto.ratchet` | A2 | L4 | detekt/lint baselines, betterer, spotless `ratchetFrom` |
| `auto.mutation` | A2 | L4 | PIT, Stryker, mutmut, cosmic-ray |
| `auto.contract` | A2 | L4 | *service*: Pact, Spring Cloud Contract, schemathesis, OpenAPI diff |
| `auto.flags` | A3 | L5 | *service*: Togglz, Unleash, LaunchDarkly, OpenFeature, Flagsmith, GrowthBook, Argo Rollouts, Flagger |
| `auto.obs` | A3 | L5 | *service*: Micrometer, OpenTelemetry, Sentry, Datadog, Prometheus, New Relic |

`loop.ci` and `guard.tests` also gate A1, `loop.hooks` gates A2. Every failing check comes with a fix in the report.

## Counting
Each check is pass / warn / fail / skip with evidence. Reports show plain counts (passed of applicable); skipped checks are excluded (as in Larridin), warn counts ½ toward a level.
There is deliberately **no cost score or grade**: comparing scans with real factory job cost showed no signal yet (Spearman +0.2, n = 4). A cost score comes back only once a before/after benchmark supports it.

## Maturity levels
| Level | Name | What agents can do |
|---|---|---|
| L1 | Functional | Small, fully supervised changes |
| L2 | Navigable | Well-scoped tickets at predictable cost, every PR reviewed |
| L3 | Agent-ready (target) | Routine changes auto-merge on green |
| L4 | Erosion-proof | Bounded features auto-merge in guarded modules |
| L5 | Autonomous | Humans approve the spec, not the code |

Cumulative; a level needs 80% of its applicable checks, as in Factory's model.

## Autonomy and erosion
Readiness predicts what one job costs. Erosion decides what the codebase costs in six months.
- **Autonomy level** (in every scan): A0 human reviews every PR, A1 auto-merge routine changes, A2 auto-merge bounded features, A3 human approves the spec only. Gated by CODEOWNERS, dependency bots, architecture tests, ratchets, mutation testing, contract tests, flags/rollout and runtime signals.
- **Erosion check** (per change): deleted or skipped tests, removed assertions, duplicated blocks, suppressions, TODOs, files growing past 800 lines, new dependencies, behavior changed without tests. `--strict` exits 1 on ERODES, so it can serve as a CI or review gate.

## Evidence
What research says about the checks (as of December 2026). All sources are arXiv preprints. **Most checks have no study behind them yet**; they are best practice, not evidence.

| Check | Evidence | Source |
|---|---|---|
| `nav.large_files` (no giant source files) | **Supported, for code review.** In agentic code review, better code health goes with 3.5–6.1% fewer tokens per point (465 agent PRs, 3 LLMs); the effect runs through file size. | [Gullstrand Heander et al. 2026](https://arxiv.org/abs/2610.21914) |
| `ctx.guide_size`, `ctx.stale_refs` (lean, correct guide) | **Supported, indirectly.** Context files raised inference cost by over 20% without raising success; repo overviews did not help, but instructions were followed. | [Gloaguen et al. 2026](https://arxiv.org/abs/2602.11988) |
| `ctx.guide_present` (a guide exists) | **Mixed.** AGENTS.md cut median runtime by 28.6% and output tokens by 16.6% at equal task completion (10 repos, 124 PRs), but Gloaguen et al. found no success gain and higher cost. | [Lulla et al. 2026](https://arxiv.org/abs/2601.20404) |
| Navigability overall | **Supported.** Without familiar repository structure, agents perform worse and cost more, mostly from exploration and localization. | [Chen et al. 2026](https://arxiv.org/abs/2609.27891) |
| `auto.arch` (architecture rules as tests) | **Supported.** Architectural constraints are what agents fail most (dependency control 4.3% success); 13.3% of edits pass functional tests but break structure. | [Zhu et al. 2026](https://arxiv.org/abs/2603.27745) |
| Erosion check (`erosion.py`) | **Supported.** Merge success does not reliably reflect post-merge quality; issue counts scale with PR size (1,210 agent PRs). | [Cynthia et al. 2026](https://arxiv.org/abs/2601.20109) |
| `ctx.guide_fresh` | No study. Plausible because instructions are followed (Gloaguen et al.), so stale ones mislead. | – |
| All others: test command, wrapper, lockfile, single test, typecheck, lint, format, hooks, CI, env template, services, CODEOWNERS, dependency bots, ratchets, mutation, contract tests, flags, runtime signals | No study found that measures their effect on agent cost or success. | – |

Across studies, **size** is the most consistent driver of agent cost and quality, for files as well as for pull requests.

## Inspired by
This tool builds on public work by others. Ideas and methods are reused; texts, check descriptions and layouts are written independently.

- **Factory**, [Agent Readiness](https://factory.com/news/agent-readiness) ([docs](https://docs.factory.com/agent-readiness/overview)): five cumulative maturity levels, the 80% gate per level, the level names *Functional* and *Autonomous*, and the "agent capability per level" idea.
- **Larridin**, [Agent readiness](https://larridin.com/developer-intelligence/agent-readiness/) and [readiness checklist](https://larridin.com/developer-intelligence/readiness-checklist/): binary checks with evidence, skipping checks that don't apply, a fix per failing check, and the level name *Agent-ready* for L3.
- **Matt Pocock**, [Never run claude /init](https://www.aihero.dev/never-run-claude-init) and [A Complete Guide To AGENTS.md](https://www.aihero.dev/a-complete-guide-to-agents-md): the lean-guide and progressive-disclosure principles behind the context checks.

Own additions: deterministic scan without an LLM, context-hygiene checks (guide size, stale references, freshness), erosion and autonomy guards, the cost correlation against real factory jobs, and no score without evidence.
Not affiliated with Factory or Larridin. Their product names and marks belong to them.

Wordmark font: [Newsreader](https://github.com/productiontype/Newsreader), SIL Open Font License 1.1; a 2.6 KB subset is embedded in the report (`skills/fit-for-agents/scripts/newsreader-OFL.txt`).
