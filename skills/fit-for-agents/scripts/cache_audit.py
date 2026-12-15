#!/usr/bin/env python3
"""Where do cache writes in factory jobs come from? Classifies every API call's cache_creation tokens.

fresh     first call of a transcript (new session or new subagent): unavoidable per agent
expired   context rewritten after a pause (cache read collapsed, gap >= 5 min)
miss      context rewritten without a pause (prefix changed: compaction, model/tool switch)
growth    normal: only the new turn is written
"""
import datetime
import glob
import json
import os
import re
import sys
from collections import defaultdict

HOME = os.path.expanduser("~/.claude")
W = {"in": 1.0, "w5": 1.25, "w1h": 2.0, "read": 0.1, "out": 5.0}


def tdir(path):
    return os.path.join(HOME, "projects", re.sub(r"[^A-Za-z0-9]", "-", path))


def ts(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def calls(path):
    seen = {}
    with open(path, errors="ignore") as f:
        for line in f:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            m = o.get("message")
            if isinstance(m, dict) and m.get("role") == "assistant" and m.get("usage") and o.get("timestamp"):
                seen.setdefault(m.get("id") or o.get("uuid"), (ts(o["timestamp"]), m["usage"], m.get("model", "")))
    return sorted(seen.values(), key=lambda x: x[0])


def main():
    hub = json.load(open(os.path.join(HOME, "factory-hub/projects.json")))["projects"]
    cls = defaultdict(float)          # cost-proxy by class
    cnt = defaultdict(int)
    gaps = defaultdict(float)         # expired cost by gap bucket
    ttl = defaultdict(int)
    other = defaultdict(float)
    per_job = []
    done = set()
    for p in hub:
        try:
            board = json.load(open(os.path.join(p["path"], "factory/board.json")))
        except OSError:
            continue
        base = tdir(p["path"])
        for job in board["jobs"]:
            jc = defaultdict(float)
            for sid in job.get("sessions", []):
                for f in [os.path.join(base, sid + ".jsonl")] + glob.glob(os.path.join(base, sid, "subagents", "*.jsonl")):
                    if not os.path.exists(f) or f in done:
                        continue
                    done.add(f)
                    prev = None
                    for t, u, model in calls(f):
                        cc = u.get("cache_creation") or {}
                        w1h = cc.get("ephemeral_1h_input_tokens") or 0
                        w5 = cc.get("ephemeral_5m_input_tokens")
                        wtot = u.get("cache_creation_input_tokens") or 0
                        if w5 is None:
                            w5 = wtot - w1h
                        ttl["1h"] += w1h
                        ttl["5m"] += w5
                        wcost = W["w5"] * w5 + W["w1h"] * w1h
                        read = u.get("cache_read_input_tokens") or 0
                        other["read"] += W["read"] * read
                        other["out"] += W["out"] * (u.get("output_tokens") or 0)
                        other["in"] += u.get("input_tokens") or 0
                        if prev is None:
                            c = "fresh"
                        else:
                            pt, pctx = prev
                            gap = t - pt
                            rebuilt = wtot > 20_000 and wtot > 0.5 * pctx and read < 0.5 * pctx
                            if rebuilt and gap >= 300:
                                c = "expired"
                                b = "5–60 min" if gap < 3600 else "1–8 h" if gap < 8 * 3600 else "> 8 h"
                                gaps[b] += wcost
                            elif rebuilt:
                                c = "miss"
                            else:
                                c = "growth"
                        cls[c] += wcost
                        jc[c] += wcost
                        cnt[c] += 1
                        prev = (t, read + wtot + (u.get("input_tokens") or 0))
            if jc:
                per_job.append((p["name"], job["id"], dict(jc)))
    total = sum(cls.values()) + sum(other.values())
    wsum = sum(cls.values())
    print(f"transcripts: {len(done)}  ·  cost proxy total {total / 1e6:.1f}M input-equivalents\n")
    print("cache WRITE cost by cause         share of writes  share of total  events")
    for c in ("fresh", "growth", "expired", "miss"):
        print(f"  {c:30} {cls[c] / wsum:14.1%} {cls[c] / total:15.1%} {cnt[c]:7}")
    print(f"\nother: cache read {other['read'] / total:.1%} · output {other['out'] / total:.1%}")
    print("expired rebuilds by pause length:", {k: f"{v / total:.1%}" for k, v in sorted(gaps.items())})
    print("write TTL tokens:", {k: f"{v / 1e6:.1f}M" for k, v in ttl.items()})
    per_job.sort(key=lambda x: -x[2].get("expired", 0))
    print("\ntop jobs by expiry cost (M input-eq):")
    for proj, jid, jc in per_job[:6]:
        print(f"  {proj:34} {jid:40} expired {jc.get('expired', 0) / 1e6:5.1f}  fresh {jc.get('fresh', 0) / 1e6:5.1f}  growth {jc.get('growth', 0) / 1e6:5.1f}")


main()
