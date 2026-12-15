<img src="assets/logo-mark.png" alt="" width="120">

# fit-for-agents

Free, local assessment of how **cheap** a repository is for coding agents, plus a Claude Code skill that proposes and applies fixes.

Unlike compliance checklists (Factory: 60+ checks, Larridin: 84), this checks only what is expected to change agent cost (hypothesis, not yet measured):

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
| `nav.large_files` (no giant source files) | **Supported.** Better code health goes with 3.5–6.1% fewer tokens per point (465 agent PRs, 3 LLMs); the effect runs through file size. | [Gullstrand Heander et al. 2026](https://arxiv.org/abs/2610.21914) |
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
- **Matt Pocock**, [Never run claude /init](https://www.aihero.dev/never-run-claude-init): the lean-guide principle behind the context checks.

Own additions: deterministic scan without an LLM, context-hygiene checks (guide size, stale references, freshness), erosion and autonomy guards, the cost correlation against real factory jobs, and no score without evidence.
Not affiliated with Factory or Larridin. Their product names and marks belong to them.

Wordmark font: [Newsreader](https://github.com/productiontype/Newsreader), SIL Open Font License 1.1; a 2.6 KB subset is embedded in the report (`skills/fit-for-agents/scripts/newsreader-OFL.txt`).
