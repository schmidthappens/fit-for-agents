---
name: fit-for-agents
description: Assess how well coding agents can work in a repository (how much they read, guess and retry, and how much can be handed over) and propose (or apply) fixes ranked by expected impact. Use for /fit-for-agents [path] [--fix], "is this repo fit-for-agents", "why are agent jobs in this repo expensive", or to correlate readiness with factory job cost.
argument-hint: "[path] [--fix] | correlate"
---

# fit-for-agents

Goal: lower agent cost per task. Every finding must answer "how does this make the agent burn fewer tokens or retry less?" Compliance items that don't change agent behavior (DAST, canary rollouts, analytics) are out of scope.

## Principles
- **Tools over prose.** A failing linter, type check or hook beats a sentence in CLAUDE.md. Prefer the fix that makes a mistake fail fast in a tool.
- **The guide is a cost, not a feature.** CLAUDE.md/AGENTS.md loads in every session. It holds only facts that are both *undiscoverable* (not in package.json, build files, code, README) and *globally relevant* (true for most tasks). Topic rules go behind a pointer in the guide: a doc (`docs/<topic>.md`), a nested `AGENTS.md` for one package, or `.claude/skills/<topic>/SKILL.md`. Never generate an architecture overview or command list the agent can read from config.
- **Stale is worse than missing.** A wrong path or command in the guide sends the agent down a dead end. Describe capabilities and domain concepts, not file maps: paths rot first.
- **One guide.** `CLAUDE.md` is a symlink to `AGENTS.md` (or imports it), so every tool reads the same text.
- **Feedback loops dominate cost.** One test, one type check, one lint run, each fast and documented, saves more tokens than any doc.

## Assess (`/fit-for-agents [path]`)
1. Run `python3 ${CLAUDE_SKILL_DIR}/scripts/scan.py <path> --json`. It is deterministic; don't re-derive its results.
2. Judgment pass, on the repo itself (read, don't guess):
   - **Guide audit.** For each line of CLAUDE.md/AGENTS.md (and @imports), classify it: `keep` (undiscoverable + global), `move` (true but topic-specific → which doc, nested guide or skill), `delete` (discoverable from files, name the file), `structure` (file or directory map that will rot → delete or replace by a capability hint), `wrong` (contradicts the repo, give evidence), `conflict` (contradicts another line → ask the user which one stays), `no-op` (vague or already default behavior, e.g. "write clean code" → delete).
   - **Commands really work.** Run the documented test/typecheck/lint commands once, each with a timeout (5 min). Record wall time and whether they pass on a clean checkout. Run one single test. A slow (>60 s) or broken loop is a top finding. Skip if it needs secrets or network services that aren't up, and say so.
   - **Scanner corrections.** Where the scanner is wrong (vendored code, generated files, intentional `dist/`), override it and say why.
   - **Missing undiscoverables.** Things an agent would have to ask about: required env vars, services, OS quirks, forbidden actions (e.g. never touch generated code in X).
3. Write `fit-for-agents.md` in the repo root (don't commit it): maturity level and passed/applicable checks from the scanner (adjusted for overrides, show both). Never invent a cost score or grade: there is no evidence for one, a table of findings, then **Fixes by priority**: for each, what, why (cost mechanism), effort (S/M/L) and the concrete change. Then the guide audit table.
4. Render the visual report: `python3 ${CLAUDE_SKILL_DIR}/scripts/report.py <path> -o fit-for-agents.html` (don't commit it), then `open` it.
5. Summarize in chat: maturity level, passed checks, top 3 fixes, and an offer to run `--fix`.

## Fix (`/fit-for-agents [path] --fix`)
Only after the user picks which fixes to apply (AskUserQuestion, multiSelect, top fixes by impact, S effort pre-listed first).
1. Branch `chore/fit-for-agents` from the default branch (or a worktree if the main checkout is dirty).
2. Apply the chosen fixes with the smallest change that works. Typical ones:
   - Guide: apply the audit (delete/move/fix lines; create the target docs or skills and link them from the guide with a plain pointer). The result is usually shorter.
   - Scripts: add `typecheck`/`lint`/`format` entries; document single-test syntax in the guide (one line per stack).
   - Hooks: `.claude/settings.json` PostToolUse hook running the formatter (and the fast linter) on edited files.
   - `.env.example` from the variables the code reads; `.gitignore` for tracked build output (`git rm --cached`).
   - Don't add linters/formatters that reformat the whole codebase without asking. That diff is noise.
3. Re-run the scanner, and the commands from the judgment pass. Show before→after.
4. Commit using the repo's convention and open a PR with `gh pr create`. The body has before/after maturity level and passed checks, fixes applied, and fixes skipped with the reason. Ask before pushing.

## Maturity (part of every scan)
`maturity` places the repo on five cumulative levels: L1 Functional, L2 Navigable, L3 Agent-ready (the target), L4 Erosion-proof and L5 Autonomous. A level counts as reached when 80% of its applicable checks pass (a warn counts half) and every level below it is reached too. The report leads with the level; the cost score explains where tokens go.

## Autonomy (part of every scan)
The scan also returns `autonomy`: level A0–A3, which says how much human review the repo can safely drop. A0 means a human reviews every PR, A1 auto-merges routine changes, A2 auto-merges bounded features, A3 means a human approves only the spec. Levels are cumulative and kept separate from the cost score. The gates are CODEOWNERS, dependency bots, architecture tests, ratchets, mutation testing, contract tests, flags/rollout and runtime signals. In the report, list `next_needs` as the path to the next level. Never recommend auto-merge above the level the scan reports.

## Erosion (`/fit-for-agents erosion [path] [--base REF | --diff FILE]`)
Run `python3 ${CLAUDE_SKILL_DIR}/scripts/erosion.py <path> [--base REF] [--diff FILE] [--strict]`. It checks one change for typical agent damage:
- deleted or skipped tests, and removed assertions
- code duplicated from elsewhere in the repo
- new lint/type suppressions and TODOs
- files growing past 800 lines
- new dependencies
- source changes with no test changes

Verdict is OK, WATCH or ERODES. For each finding, read the code and decide whether it is real erosion or justified, for example a test deleted together with the feature it tested. Run it on a branch or worktree before merge: with `--diff`, duplication is matched against the current tree.

## Correlate (`/fit-for-agents correlate`)
`python3 ${CLAUDE_SKILL_DIR}/scripts/correlate.py [--kind job|pr-review|all]` scans every repo in `~/.claude/factory-hub/projects.json` and sets its pass rate against the median token cost of its factory jobs. Report the table and the Spearman value with its caveat (small n, task size not controlled). Never present it as proof.
