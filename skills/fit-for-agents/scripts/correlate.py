#!/usr/bin/env python3
"""Correlate fit-for-agents pass rates with real agent cost from the schmidthappens factory hub.

Usage: correlate.py [--hub ~/.claude/factory-hub] [--kind job|pr-review|all] [--json]

Cost proxy = input-token-equivalents, using Anthropic's price ratios:
input 1x, cache write 1.25x, cache read 0.1x, output 5x. Model-independent, so
haiku and opus jobs land on one scale of "work", not of dollars. Jobs that share
a session (identical token counts in one repo) are counted once.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from scan import scan  # noqa: E402

RATIO = {"input": 1.0, "cache_write": 1.25, "cache_read": 0.1, "output": 5.0}


def proxy(tokens: dict) -> float:
    return sum(RATIO[k] * (tokens.get(k) or 0) for k in RATIO)


def ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(a: list[float], b: list[float]) -> float | None:
    if len(a) < 3:
        return None
    ra, rb = ranks(a), ranks(b)
    try:
        return statistics.correlation(ra, rb)
    except statistics.StatisticsError:
        return None


def main(argv: list[str]) -> int:
    hub = Path(argv[argv.index("--hub") + 1] if "--hub" in argv else "~/.claude/factory-hub").expanduser()
    kind = argv[argv.index("--kind") + 1] if "--kind" in argv else "job"
    projects = json.loads((hub / "projects.json").read_text())["projects"]
    rows = []
    for p in projects:
        path = Path(p["path"])
        board = path / "factory" / "board.json"
        if not board.exists() or not path.is_dir():
            continue
        jobs = json.loads(board.read_text()).get("jobs", [])
        seen, costs = set(), []
        for j in jobs:
            t = j.get("tokens")
            if not t or (kind != "all" and j.get("kind") != kind):
                continue
            key = tuple(sorted(t.items()))
            if key in seen:
                continue
            seen.add(key)
            costs.append(proxy(t))
        if not costs:
            continue
        rep = scan(path)
        rows.append({"repo": p["name"], "score": rep["pass_rate"], "jobs": len(costs),
                     "median_mtok": round(statistics.median(costs) / 1e6, 2),
                     "categories": rep["categories"]})
    rows.sort(key=lambda r: -r["score"])
    usable = [r for r in rows if r["jobs"] >= 2]
    rho = spearman([r["score"] for r in usable], [r["median_mtok"] for r in usable])
    if "--json" in argv:
        print(json.dumps({"kind": kind, "spearman": rho, "repos": rows}, indent=2))
        return 0
    print(f"kind={kind} · cost = median input-token-equivalents per job (M)\n")
    print(f"{'repo':38} {'score':>5} {'jobs':>4} {'median M':>9}")
    for r in rows:
        print(f"{r['repo']:38} {r['score']:>5} {r['jobs']:>4} {r['median_mtok']:>9}")
    if rho is None:
        print("\nSpearman: n/a (need >= 3 repos with >= 2 jobs)")
    else:
        print(f"\nSpearman(score, cost) over {len(usable)} repos with >= 2 jobs: {rho:+.2f}  (negative = readier repos are cheaper)")
        print("Caveat: small n, and task size is not controlled. Treat as a hint, not proof.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
