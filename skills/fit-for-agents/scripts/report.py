#!/usr/bin/env python3
"""fit-for-agents HTML report: one self-contained page from a scan.

Usage: report.py [REPO] [-o report.html] [--from-json scan.json]

Layout: brand bar (+ how-to-read drawer) · hero (segmented level ring, verdict, KPIs, level bars, checks by area) ·
level tabs + panels · opportunities / strengths · all criteria. Plain CSS, no CDN, works offline.
No cost score: no evidence links checks to job cost yet.
"""
from __future__ import annotations

import html
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from scan import POINTS, scan  # noqa: E402

GLYPH = {"pass": ("✓", "Pass"), "warn": ("!", "Partial"), "fail": ("✕", "Fail"), "skip": ("–", "Skipped")}
CATEGORY_HELP = {
    "Feedback loop": "Can the agent check its work fast? Test, single test, type check, lint, format, hooks, CI.",
    "Context": "What every session loads: guide size, stale references, freshness, skills for topic rules.",
    "Navigability": "Can the code be read in pieces: giant files, tracked build output, README.",
    "Environment": "Can it run without asking? Env var template, reproducible local services.",
    "Guardrails": "Is there a definition of done? Tests exist in proportion to the code.",
    "Autonomy guards": "What replaces the human reviewer: ownership, dependency bots, architecture and mutation tests, ratchets, flags, runtime signals.",
}


_WM = Path(__file__).with_name("newsreader-wordmark.woff2")
WORDMARK_FONT = (f"@font-face{{font-family:'Newsreader WM';font-weight:600;src:url(data:font/woff2;base64,"
                 f"{__import__('base64').b64encode(_WM.read_bytes()).decode()}) format('woff2')}}" if _WM.exists() else "")


def e(s) -> str:
    return html.escape(str(s))


def short(s: str) -> str:
    """Long repo paths -> …/last/two, so evidence stays readable."""
    return re.sub(r"(?:[\w@.-]+/){2,}([\w@.-]+/[\w@.-]+)", r"…/\1", str(s))


_LOGO_PNG = Path(__file__).with_name("logo.png")  # gauge mark, original in assets/logo-mark.png
LOGO = (f'<img class="logo" alt="" src="data:image/png;base64,{__import__('base64').b64encode(_LOGO_PNG.read_bytes()).decode()}">'
        if _LOGO_PNG.exists() else "")


import math

GAUGE_COLS = ["#cfe3c4", "#a8cf91", "#7cb46a", "#4f9450", "#2c6e34"]  # same ramp as the logo


def _arc(a0, a1, r=34, cx=44, cy=46):
    pt = lambda d: (cx + r * math.cos(math.radians(d)), cy - r * math.sin(math.radians(d)))
    (x0, y0), (x1, y1) = pt(a0), pt(a1)
    return f"M{x0:.1f} {y0:.1f}A{r} {r} 0 0 1 {x1:.1f} {y1:.1f}"


def gauge(levels: list, state: dict, lvl: int, sub: str) -> str:
    """The logo's speedometer: 5 segments = 5 levels; reached ones in the logo greens, needle on the current level."""
    segs = "".join(f'<path d="{_arc(180 - i * 36 - 2, 180 - (i + 1) * 36 + 2)}" stroke="{GAUGE_COLS[i] if state[l["level"]] == "done" else "#e4e4e7"}"/>'
                   for i, l in enumerate(levels))
    ang = 180 - (lvl - 0.5) * 36 if lvl else 176
    r = math.radians(ang)
    tx, ty, px, py = 44 + 26 * math.cos(r), 46 - 26 * math.sin(r), -math.sin(r) * 3.2, -math.cos(r) * 3.2
    needle = f"M{44 + px:.1f} {46 + py:.1f}L{tx:.1f} {ty:.1f}L{44 - px:.1f} {46 - py:.1f}Z"  # tapered, as in the logo
    label = ", ".join(f"L{l['level']} {'reached' if state[l['level']] == 'done' else 'not reached'}" for l in levels)
    return f"""<div class="ring"><svg viewBox="0 0 88 54" role="img" aria-label="Maturity level {lvl} of 5; {label}"><g fill="none" stroke-width="12">{segs}</g>
  <path d="{needle}" fill="#3d6a45" stroke="#3d6a45" stroke-width="1.5" stroke-linejoin="round"/><circle cx="44" cy="46" r="6.5" fill="#3d6a45"/></svg>
  <div class="ring-c"><b>L{lvl}</b><span>{e(sub)}</span></div></div>"""


def badge(status: str) -> str:
    g, t = GLYPH[status]
    return f'<span class="bd b-{status}" title="{t}" aria-label="{t}">{g}</span>'


def render(rep: dict) -> str:
    m, a = rep["maturity"], rep["autonomy"]
    pct = int(m["threshold"] * 100)
    allc = rep["checks"] + [{**c, "category": "Autonomy guards"} for c in a["checks"]]
    scored = [c for c in allc if c["status"] in POINTS]
    passed = sum(1 for c in scored if c["status"] == "pass")
    partial = sum(1 for c in scored if c["status"] == "warn")
    failed = sum(1 for c in scored if c["status"] == "fail")
    pass_rate = round(100 * sum(POINTS[c["status"]] for c in scored) / len(scored)) if scored else 0
    lvl, levels = m["level"], m["levels"]
    lvl_name = levels[lvl - 1]["name"] if lvl else "Not yet functional"
    nxt = levels[lvl] if lvl < 5 else None
    nxt_miss = [c for c in nxt["checks"] if c["status"] in ("fail", "warn")] if nxt else []
    unblock = {c["id"] for c in nxt_miss}
    level_of = {c["id"]: l["level"] for l in levels for c in l["checks"]}
    state = {l["level"]: "na" if l["share"] is None and not l["cleared"] else "done" if l["cleared"]
             else "next" if nxt and l["level"] == nxt["level"] else "other" for l in levels}

    cats: dict[str, list] = {}
    for c in allc:
        cats.setdefault(c["category"], []).append(c)

    def frac(cs):
        s = [c for c in cs if c["status"] in POINTS]
        ok = sum(POINTS[c["status"]] for c in s)
        return ok, len(s), (round(100 * ok / len(s)) if s else None)

    # ---- hero
    if nxt:
        verdict = (f"<strong>{'Level ' + str(lvl) + ' · ' if lvl else ''}{e(lvl_name)}</strong> — "
                   f"{len(nxt_miss)} open check{'s' if len(nxt_miss) != 1 else ''} to L{nxt['level']} {e(nxt['name'])}; every level needs {pct}% of its checks.")
    else:
        verdict = "<strong>Level 5 · Autonomous</strong> — all levels reached."
    kpi_next = (f"""<div class="kpi k-next"><div>To reach L{nxt['level']}</div><b>{len(nxt_miss)} open check{'s' if len(nxt_miss) != 1 else ''}</b></div>"""
                if nxt else '<div class="kpi k-next"><div>Maturity</div><b>All levels reached</b></div>')

    def lrow(l):
        st = state[l["level"]]
        na = l["share"] is None
        return f"""<div class="lrow s-{st}"><span class="ltag">L{l['level']}</span><span class="lname">{e(l['name'])}</span>
  <div class="track">{'' if na else f'<div class="fill" style="width:{l["share"]}%"></div><div class="thr" style="left:{pct}%" title="{pct}% threshold"></div>'}</div>
  <span class="lnum">{'n/a' if na else str(l['share']) + '%'}</span></div>"""

    def arow(k, cs):
        ok, n, p = frac(cs)
        if not n:
            return ""
        tone = "good" if p >= 80 else "mid" if p >= 50 else "low" if p > 0 else "zero"
        return f"""<div class="arow" title="{e(CATEGORY_HELP.get(k, ''))}"><span class="aname">{e(k)}</span>
  <div class="track"><div class="fill t-{tone}" style="width:{p}%"></div></div><span class="anum{' zero' if tone == 'zero' else ''}">{ok:g}/{n}</span></div>"""

    # ---- level tabs + panels
    sel = nxt["level"] if nxt else 5
    tabs, panels = [], []
    for l in levels:
        n, st = l["level"], state[l["level"]]
        flag = {"done": '<span class="flag f-done">✓ Reached</span>', "next": '<span class="flag f-next">Next</span>'}.get(st, "")
        tabs.append(f"""<button type="button" role="tab" class="tab{' sel' if n == sel else ''}{' na' if st == 'na' else ''}" data-l="{n}" aria-selected="{'true' if n == sel else 'false'}">
  <span class="tab-h"><span class="mono">L{n}</span>{flag}</span><span class="tab-n">{e(l['name'])}</span></button>""")
        share = "" if l["share"] is None else f"{l['share']}% of {pct}%"
        pill = {"done": f'<span class="pill p-done">Reached{" · " + str(l["share"]) + "%" if l["share"] is not None else ""}</span>',
                "next": f'<span class="pill p-next">Next · {share}</span>',
                "na": '<span class="pill">Not applicable</span>'}.get(st, f'<span class="pill">{share}</span>')
        miss = [c for c in l["checks"] if c["status"] in ("fail", "warn")]
        met = [c for c in l["checks"] if c["status"] in ("pass", "skip")]

        def li(c):
            suffix = " (partial)" if c["status"] == "warn" else " (skipped)" if c["status"] == "skip" else ""
            return f'<li class="{"muted" if c["status"] == "skip" else ""}">{badge(c["status"])}<span>{e(c["title"])}{suffix}</span></li>'
        lists = ""
        if miss:
            lists += f'<div><div class="lh h-miss">Missing / partial ({len(miss)})</div><ul class="sig">{"".join(map(li, miss))}</ul></div>'
        if met:
            lists += f'<div><div class="lh h-met">Met &amp; skipped ({len(met)})</div><ul class="sig">{"".join(map(li, met))}</ul></div>'
        panels.append(f"""<div class="panel" data-l="{n}"{'' if n == sel else ' hidden'} role="tabpanel">
  <div class="pl"><div class="ph"><h3>Level {n}: {e(l['name'])}</h3>{pill}</div>
    <p class="tagline t-{st}">{e(l['tagline'])}</p><p class="desc">{e(l['description'])}</p>
    <div class="cap"><div class="cap-h">Agent capability</div><p>{e(l['capability'])}</p></div></div>
  <div class="pr">{lists}</div></div>""")

    # ---- opportunities + strengths
    todo = sorted((c for c in rep["checks"] if c["status"] in ("fail", "warn")),
                  key=lambda c: (c["id"] not in unblock, level_of.get(c["id"], 9), -c["weight"] * (1 - POINTS[c["status"]])))  # weight = fix priority, not a score

    def chips(c):
        if c["id"] in unblock:
            return f'<span class="chip c-next">unblocks L{nxt["level"]}</span><span class="chip">{e(c["category"])}</span>'
        lv = level_of.get(c["id"])
        return f'<span class="chip">{f"L{lv} · " if lv else ""}{e(c["category"])}</span>'
    o_html = "".join(f"""<li><span class="n">{i:02d}</span><div class="oc"><div class="oh"><a class="ot" href="#row-{e(c['id'])}" data-row="row-{e(c['id'])}">{e(c['title'])}</a>{chips(c)}</div>
  <p class="fix">{e(c['fix'])}</p><p class="evd" title="{e(c['evidence'])}">{e(short(c['evidence']))}</p></div></li>""" for i, c in enumerate(todo[:5], 1))
    strengths = sorted(((k, frac(v), v) for k, v in cats.items() if frac(v)[1] >= 2 and frac(v)[2] >= 50), key=lambda r: -r[1][2])[:3]
    s_html = "".join(f"""<li><div class="sn">{e(k)}</div><p>{e(', '.join(c['title'] for c in v if c['status'] == 'pass'))}</p></li>"""
                     for k, _, v in strengths)

    # ---- criteria
    groups = []
    for k, cs in cats.items():
        ok, n, p = frac(cs)
        rows = "".join(f"""<tr id="row-{e(c['id'])}" class="crow{' skip' if c['status'] == 'skip' else ''}" data-open="{'1' if c['status'] in ('fail', 'warn') else '0'}">
  <td class="cg">{badge(c['status'])}</td>
  <td class="ct"><span class="ctt" title="{e(c['id'])}">{e(c['title'])}</span>{f'<span class="lv{" lv-next" if c["id"] in unblock else ""}">L{level_of[c["id"]]}</span>' if c['id'] in level_of else ''}</td>
  <td class="cp">{'–/–' if c['status'] == 'skip' else f"{POINTS[c['status']]:g}/1"}</td>
  <td class="ce" title="{e(c['evidence'])}">{'Skipped – not applicable to this repo' if c['status'] == 'skip' and not c['evidence'] else e(short(c['evidence']))}</td></tr>""" for c in cs)
        groups.append(f"""<div class="grp"><div class="gh"><h3>{e(k)} <span class="mono">{ok:g}/{n}{f' ({p}%)' if p is not None else ''}</span></h3>
  <span class="ghelp">{e(CATEGORY_HELP.get(k, ''))}</span></div><div class="tw"><table>{rows}</table></div></div>""")

    name = Path(rep["repo"]).name
    stacks = ", ".join(rep["stacks"]) or "no stack"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="color-scheme" content="light"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>fit-for-agents · {e(name)}</title>
<style>{WORDMARK_FONT}{CSS}</style></head>
<body><div class="shell">
<header class="top"><div class="brand">{LOGO}<div><div class="wm">fit-for-agents</div><div class="btag">Repository readiness check</div></div></div>
  <div class="tr"><span class="date">{date.today()}</span>
  <button id="toggle-howto" class="btn" type="button" aria-expanded="false" aria-controls="howto">
  <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M18 10a8 8 0 11-16 0 8 8 0 0116 0zm-7-4a1 1 0 11-2 0 1 1 0 012 0zM9 9a.75.75 0 000 1.5h.253a.25.25 0 01.244.304l-.459 2.066A1.75 1.75 0 0010.747 15H11a.75.75 0 000-1.5h-.253a.25.25 0 01-.244-.304l.459-2.066A1.75 1.75 0 009.253 9H9z" clip-rule="evenodd"/></svg>How to read</button></div></header>

<section id="howto" class="howto" hidden><div class="hg">
  <div><div class="hk">01 · Maturity L1–L5</div><div class="ht">Stacked capability levels</div><p>What agents can do here without you. A level counts once {pct}% of its checks pass and every lower level is reached.</p></div>
  <div><div class="hk">02 · Evidence-based</div><div class="ht">Checks are repo facts</div><p>Each check is verified against the working tree, with evidence. There is no cost score: no measured link between checks and job cost yet.</p></div>
  <div><div class="hk">03 · Scoring</div><div class="ht">Result weights</div><p class="lg">{badge('pass')} Pass = 1 {badge('warn')} Partial = ½ {badge('fail')} Fail = 0 {badge('skip')} Skipped, not counted</p></div>
  <div><div class="hk">04 · Workflow</div><div class="ht">Start with blockers</div><p>Work through <em>Opportunities</em> top-down. Items tagged <span class="chip c-next">unblocks L{nxt['level'] if nxt else 5}</span> lift the repo to the next level.</p></div>
</div></section>

<main>
<section class="card hero">
  <div class="hero-top">
    <div class="hid">{gauge(levels, state, lvl, f'{lvl_name}' if lvl else 'not yet L1')}
      <div class="hname"><div class="hn"><h1>{e(name)}</h1><span class="stack">{e(stacks)}</span></div><p class="verdict">{verdict}</p></div></div>
    <div class="kpis"><div class="kpi"><div>Checks passed</div><b>{passed}<span>/{len(scored)}</span> <small>(+{partial} partial)</small></b></div>{kpi_next}</div>
  </div>
  <div class="hero-bot">
    <div><div class="sh"><h2>Maturity levels</h2><span>{pct}% required per level</span></div>{''.join(lrow(l) for l in levels)}</div>
    <div class="areas"><div class="sh"><h2>Checks by area</h2><span>Partial counts ½</span></div>{''.join(arow(k, v) for k, v in cats.items())}</div>
  </div>
</section>

<section class="card">
  <div class="sech"><div><h2>Five maturity levels</h2><p class="sub">Select a level to see what agents can do there and which signals are missing.</p></div></div>
  <div class="tabs" role="tablist" aria-label="Maturity levels">{''.join(tabs)}</div>
  <div class="panels">{''.join(panels)}</div>
</section>

<section class="two">
  <div class="card opp"><h2>Opportunities · next level first</h2>
    <p class="sub">{f"Fixes that unblock L{nxt['level']} {e(nxt['name'])} first, then the rest by priority." if nxt else 'Remaining gaps by priority.'}</p>
    <ol class="olist">{o_html or '<li>Nothing to fix.</li>'}</ol></div>
  <div class="card str"><h2>Strengths</h2><p class="sub">Areas with at least half of their checks met.</p>
    <ol class="slist">{s_html or '<li><p>None yet.</p></li>'}</ol></div>
</section>

<section class="card" id="crit"><div class="crit-h"><div><h2>All criteria</h2>
  <p class="sub">{passed} pass · {partial} partial · {failed} fail · {len(allc) - len(scored)} not applicable (excluded)</p></div>
  <label class="btn flt"><input type="checkbox" id="only-open"> Only open items</label></div>
  {''.join(groups)}
  <p id="empty" class="empty" hidden>No open criteria.</p>
</section>
</main>

<footer>Deterministic scan of the working tree; no LLM involved. Checks that don't apply are skipped. Level mapping and thresholds are a judgment call, not calibrated. Level model inspired by Factory and Larridin; not affiliated. A schmidthappens tool.</footer>
</div>
<script>
const hb = document.getElementById('toggle-howto'), hd = document.getElementById('howto');
hb.addEventListener('click', () => {{ hd.hidden = !hd.hidden; hb.setAttribute('aria-expanded', String(!hd.hidden)); }});
document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => {{
  document.querySelectorAll('.tab').forEach(x => {{ x.classList.toggle('sel', x === t); x.setAttribute('aria-selected', String(x === t)); }});
  document.querySelectorAll('.panel').forEach(p => p.hidden = p.dataset.l !== t.dataset.l);
}}));
const oo = document.getElementById('only-open');
oo.addEventListener('change', () => {{
  let any = 0;
  document.querySelectorAll('.grp').forEach(g => {{
    let v = 0;
    g.querySelectorAll('.crow').forEach(r => {{ const s = !oo.checked || r.dataset.open === '1'; r.hidden = !s; v += s; }});
    g.hidden = !v; any += v;
  }});
  document.getElementById('empty').hidden = !!any;
}});
document.querySelectorAll('.ot').forEach(a => a.addEventListener('click', ev => {{
  const r = document.getElementById(a.dataset.row); if (!r) return;
  ev.preventDefault(); r.scrollIntoView({{behavior: 'smooth', block: 'center'}});
  r.classList.remove('pulse'); void r.offsetWidth; r.classList.add('pulse');
}}));
</script></body></html>"""


CSS = """
:root{--sans:Inter,'Inter Variable',system-ui,-apple-system,'Segoe UI',sans-serif;--serif:Newsreader,'Newsreader Variable',Georgia,serif;
 --mono:'JetBrains Mono',ui-monospace,SFMono-Regular,Menlo,monospace;
 --forest:#183d2b;--leaf:#2c7a34;--bmute:#56695c;--canvas:#f4f4f5;--card:#fff;--subtle:#fafafa;--line:#e4e4e7;
 --ink:#09090b;--ink2:#52525b;--mute:#71717a;
 --pass:#166534;--passBg:#f0fdf4;--passBd:#bbf7d0;--warn:#b45309;--warnBg:#fffbeb;--warnBd:#fde68a;
 --fail:#b91c1c;--failBg:#fef2f2;--failBd:#fecaca;--hum:#6d28d9;--humBg:#f5f3ff;--humBd:#ddd6fe}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;background:var(--canvas);color:var(--ink);font:14px/1.6 var(--sans);-webkit-font-smoothing:antialiased;padding:16px 12px}
.mono{font-family:var(--mono)}
h1,h2,h3{margin:0;letter-spacing:-.01em}h2{font-size:16px;font-weight:600}h3{font-size:14px;font-weight:600}
.sub{font-size:12px;color:var(--mute);margin:2px 0 0}
.shell{max-width:1152px;margin:0 auto;background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:0 1px 2px rgba(0,0,0,.05);overflow:hidden}
.top{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:16px;padding:14px 24px;border-bottom:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:12px}.brand .logo{height:48px;width:auto}
.wm{font:600 24px/1 'Newsreader WM',var(--serif);color:#0f2e1e;letter-spacing:-.01em}
.btag{font-size:12px;color:#6b8a76;font-weight:500;margin-top:3px}
.tr{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.date{font:12px var(--mono);color:var(--mute);background:var(--subtle);border:1px solid var(--line);padding:4px 10px;border-radius:6px}
.btn{display:inline-flex;align-items:center;gap:6px;font:500 12px var(--sans);color:var(--ink2);background:var(--card);border:1px solid var(--line);padding:6px 12px;border-radius:8px;cursor:pointer;box-shadow:0 1px 2px rgba(0,0,0,.03)}
.btn:hover{color:var(--ink);border-color:#a1a1aa}.btn svg{width:14px;height:14px;color:var(--mute)}
:focus-visible{outline:2px solid var(--hum);outline-offset:2px}
.howto{background:var(--subtle);border-bottom:1px solid var(--line);padding:16px 24px}
.hg{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:20px;font-size:12px}
.hk{font-family:var(--mono);color:var(--mute);text-transform:uppercase;margin-bottom:4px}.ht{font-weight:600;margin-bottom:4px}
.howto p{margin:0;color:var(--ink2);line-height:1.6}.lg{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px}.lg .bd{margin-right:-4px}
main{padding:24px;display:grid;gap:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px;box-shadow:0 1px 2px rgba(0,0,0,.03);min-width:0}
.hero{padding:24px;display:grid;gap:24px}
.hero-top{display:flex;align-items:center;justify-content:space-between;gap:24px;flex-wrap:wrap}
.hid{display:flex;align-items:center;gap:20px;min-width:0;flex:1 1 420px}
.ring{width:128px;flex:none;text-align:center}.ring svg{width:100%;height:auto;display:block}
.ring-c{margin-top:6px}
.ring-c b{display:block;font-size:24px;font-weight:600;line-height:1;letter-spacing:-.02em}.ring-c span{display:block;font-size:11px;color:var(--ink2);margin-top:3px;font-weight:500}
.hname{min-width:0}.hn{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
h1{font-size:24px;font-weight:600;letter-spacing:-.02em;overflow-wrap:anywhere}
.stack{font:12px var(--mono);color:var(--ink2);background:var(--canvas);border:1px solid var(--line);padding:1px 8px;border-radius:6px}
.verdict{margin:6px 0 0;color:var(--ink2);max-width:60ch}.verdict strong{color:var(--ink)}
.kpis{display:flex;gap:10px;flex:none}
.kpi{background:var(--subtle);border:1px solid var(--line);border-radius:12px;padding:10px 16px;text-align:right}
.kpi div{font-size:11px;color:var(--mute);font-weight:500}.kpi b{font-size:16px;font-weight:600;font-variant-numeric:tabular-nums}
.kpi b span,.kpi b small{color:var(--mute);font-weight:400}.kpi b small{font-size:12px}
.k-next{background:var(--humBg);border-color:var(--humBd)}.k-next div,.k-next b{color:var(--hum)}
.hero-bot{border-top:1px solid var(--line);padding-top:20px;display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:32px}
.areas{border-left:1px solid var(--line);padding-left:32px}
.sh{display:flex;align-items:baseline;justify-content:space-between;margin-bottom:6px}.sh h2{font-size:14px}.sh span{font-size:11px;color:var(--mute)}
.lrow,.arow{display:flex;align-items:center;gap:10px;font-size:12px;margin:9px 0}
.ltag{width:32px;height:20px;display:grid;place-items:center;border-radius:4px;border:1px solid var(--line);background:var(--subtle);color:var(--mute);font-weight:600;font-size:11px;flex:none}
.lname{width:96px;color:var(--ink2);flex:none}
.track{flex:1;height:8px;background:var(--canvas);border-radius:99px;overflow:hidden;position:relative}
.fill{height:100%;border-radius:99px;background:color-mix(in srgb,var(--mute) 50%,transparent)}
.thr{position:absolute;top:0;bottom:0;width:1px;background:color-mix(in srgb,var(--mute) 60%,transparent)}
.lnum,.anum{width:40px;text-align:right;font:12px var(--mono);color:var(--mute);font-variant-numeric:tabular-nums;flex:none}
.s-done .ltag{background:var(--passBg);border-color:var(--passBd);color:var(--pass)}.s-done .fill{background:var(--pass)}.s-done .lname{color:var(--ink);font-weight:500}
.s-next .ltag{background:var(--humBg);border-color:var(--humBd);color:var(--hum)}.s-next .fill{background:var(--hum)}.s-next .lname,.s-next .lnum{color:var(--ink);font-weight:500}

.aname{width:112px;flex:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.anum{width:48px;color:var(--ink2)}.anum.zero{color:var(--fail)}
.t-good{background:var(--leaf)}.t-mid{background:var(--ink)}.t-low{background:var(--warn)}.t-zero{background:var(--fail)}
.sech{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:8px}
.tabs{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px;margin-top:16px}
.tab{text-align:left;padding:10px;border-radius:8px;border:1px solid var(--line);background:var(--card);cursor:pointer;font:inherit;color:inherit}
.tab:hover{border-color:#a1a1aa}.tab.sel{border-color:var(--hum);background:color-mix(in srgb,var(--humBg) 60%,#fff)}.tab.na{background:var(--subtle)}
.tab-h{display:flex;align-items:center;justify-content:space-between;gap:4px;font-size:12px;font-weight:600;color:var(--ink2)}
.tab-n{display:block;font-size:12px;font-weight:600;margin-top:4px}
.flag{font-size:10px;font-weight:600;text-transform:uppercase;letter-spacing:.06em;padding:0 6px;border-radius:4px}
.f-done{color:var(--pass);background:var(--passBg)}.f-next{color:var(--hum)}
.panels{margin-top:16px;padding-top:16px;border-top:1px solid var(--line)}
.panel{display:grid;grid-template-columns:5fr 7fr;gap:24px}
.ph{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.pill{font-size:11px;font-weight:500;padding:1px 8px;border-radius:4px;border:1px solid var(--line);background:var(--subtle);color:var(--mute)}
.p-done{color:var(--pass);background:var(--passBg);border-color:var(--passBd)}.p-next{color:var(--hum);background:var(--humBg);border-color:var(--humBd)}
.tagline{font-size:12px;font-weight:500;margin:4px 0 0;color:var(--ink2)}.t-next{color:var(--hum)}.t-done{color:var(--pass)}
.desc{font-size:12px;color:var(--ink2);margin:6px 0 0}
.cap{margin-top:12px;padding:12px;border-radius:8px;background:var(--subtle);border:1px solid var(--line)}
.cap-h{font-size:11px;font-weight:500;color:var(--mute);text-transform:uppercase;letter-spacing:.06em}.cap p{font-size:12px;margin:4px 0 0}
.pr{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:16px;align-content:start}
.lh{font-size:12px;font-weight:600;margin-bottom:8px}.h-miss{color:var(--fail)}.h-met{color:var(--pass)}
ul.sig{list-style:none;margin:0;padding:0;display:grid;gap:8px;font-size:12px}ul.sig li{display:flex;align-items:flex-start;gap:8px}ul.sig li.muted{color:var(--mute)}
.bd{width:16px;height:16px;border-radius:99px;display:inline-grid;place-items:center;font-size:10px;font-weight:700;border:1px solid;flex:none;margin-top:2px}
.b-pass{color:var(--pass);background:var(--passBg);border-color:var(--passBd)}.b-warn{color:var(--warn);background:var(--warnBg);border-color:var(--warnBd)}
.b-fail{color:var(--fail);background:var(--failBg);border-color:var(--failBd)}.b-skip{color:var(--ink2);background:var(--canvas);border-color:var(--line)}
.two{display:grid;grid-template-columns:8fr 4fr;gap:20px;align-items:start}
.olist,.slist{list-style:none;margin:12px 0 0;padding:0}
.olist li{display:flex;gap:14px;padding:14px 0;border-top:1px solid var(--line)}.olist li:first-child{border-top:0;padding-top:4px}
.n{font:12px var(--mono);color:var(--mute);padding-top:2px}.oc{flex:1;min-width:0}
.oh{display:flex;flex-wrap:wrap;align-items:center;gap:8px}.ot{font-weight:600;color:var(--ink);text-decoration:none}.ot:hover{text-decoration:underline}
.chip{font-size:11px;font-weight:500;padding:1px 8px;border-radius:6px;background:var(--subtle);color:var(--ink2);border:1px solid var(--line);white-space:nowrap}
.c-next{color:var(--hum);background:var(--humBg);border-color:var(--humBd)}
.fix{margin:4px 0 0;color:var(--ink2)}.evd{margin:6px 0 0;font:12px var(--mono);color:var(--mute);overflow-wrap:anywhere}
.slist li{padding:12px 0;border-top:1px solid var(--line)}.slist li:first-child{border-top:0;padding-top:4px}
.sn{font-weight:600}.slist p{margin:4px 0 0;font-size:12px;color:var(--ink2)}
.crit-h{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px;padding-bottom:16px;border-bottom:1px solid var(--line)}
.flt input{margin:0;accent-color:var(--ink)}
.grp{padding:16px 0;border-top:1px solid var(--line)}.crit-h+.grp{border-top:0}
.gh{display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin-bottom:8px}
.gh h3 .mono{font-size:12px;font-weight:400;color:var(--mute);margin-left:6px}.ghelp{font-size:12px;color:var(--mute);text-align:right}
.tw{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:12px}
td{padding:10px 12px 10px 0;border-top:1px solid var(--line);vertical-align:top}
.cg{width:28px}.ct{width:50%}.ctt{font-weight:500}.cp{width:48px;text-align:right;font-family:var(--mono);color:var(--mute)}
.ce{font-family:var(--mono);color:var(--mute);overflow-wrap:anywhere;padding-right:0}
.lv{font:11px var(--mono);color:var(--mute);margin-left:6px}.lv-next{color:var(--hum)}
.crow.skip .ctt{font-weight:400;color:var(--mute)}
@keyframes pulse{0%,70%{background:var(--humBg)}100%{background:transparent}}.pulse td{animation:pulse 2.2s ease-out}
.empty{padding:32px 0;text-align:center;font-size:12px;color:var(--mute)}
footer{padding:14px 24px;border-top:1px solid var(--line);font:11px var(--mono);color:var(--mute);background:var(--subtle)}
@media (max-width:1000px){.two{grid-template-columns:1fr}.hg{grid-template-columns:1fr 1fr}}
@media (max-width:820px){.hero-bot{grid-template-columns:1fr}.areas{border-left:0;padding-left:0}.panel{grid-template-columns:1fr}.ghelp{display:none}}
@media (max-width:640px){body{padding:8px 6px}main{padding:14px}.top{padding:12px 14px}.hg{grid-template-columns:1fr}
 .tabs{grid-template-columns:1fr 1fr}.tab:last-child{grid-column:span 2}.pr{grid-template-columns:1fr}.hid{flex-basis:100%}
 .hid{flex-direction:column;align-items:flex-start;gap:14px}.ring{width:112px}h1{font-size:20px;overflow-wrap:normal;word-break:break-word}
 .kpis{width:100%}.kpi{flex:1;text-align:left;padding:8px 12px}.kpi b small{display:none}.ce{display:none}}
"""


def main(argv: list[str]) -> int:
    out = argv[argv.index("-o") + 1] if "-o" in argv else None
    if "--from-json" in argv:
        rep = json.loads(Path(argv[argv.index("--from-json") + 1]).read_text())
    else:
        skip = {argv[i + 1] for i, a in enumerate(argv) if a in ("-o", "--from-json") and i + 1 < len(argv)}
        pos = [a for a in argv if not a.startswith("-") and a not in skip]
        rep = scan(Path(pos[0] if pos else ".").resolve())
    page = render(rep)
    if out:
        Path(out).write_text(page)
        print(out)
    else:
        print(page)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
