#!/usr/bin/env python3
"""Eval dashboard — runs, metrics, and the per-claim audit trail.

Separate from the docs site (tools/serve_docs.py) on purpose: that one serves
prose, this one serves data. Every number here belongs to a specific run with a
recorded config, and every number drills down to the claims that produced it.

Usage:  python3 tools/serve_dashboard.py [--port 8787]
"""
from __future__ import annotations

import argparse
import html
import json
import pathlib
import socketserver
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from halleval.compare import compare_runs  # noqa: E402
from halleval.runs import list_runs, load_run  # noqa: E402

CATEGORY_NAMES = {
    "H1": "Fabricated reference", "H2": "Reference metadata error",
    "H3": "Citation misattribution", "H4": "Unsupported claim",
    "H5": "Contradicted claim", "H6": "Numeric distortion",
    "H7": "Overgeneralization", "H8": "Uncited assertion",
    "H9": "Provenance fabrication", "H10": "Unfaithful synthesis",
}
# Which metrics involve an LLM judgement. This distinction is the whole point of
# the eval's design, so the dashboard makes it visible rather than burying it.
DETERMINISTIC = {"fabricated_reference_rate", "reference_metadata_error_rate",
                 "uncited_assertion_rate"}

CSS = """
:root{--bg:#fbfbf9;--panel:#fff;--fg:#1c1c1a;--muted:#6b6b66;--rule:#e6e6e0;
--accent:#7a4522;--ok:#2f6b46;--warn:#8a6d1f;--bad:#8f3a2f;--code:#f2f1ec;}
@media (prefers-color-scheme:dark){:root{--bg:#161619;--panel:#1d1d21;--fg:#e9e9e5;
--muted:#9a9a94;--rule:#31313a;--accent:#d99a63;--ok:#7fc39a;--warn:#dcbc63;
--bad:#e08c7d;--code:#26262c;}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif;
-webkit-font-smoothing:antialiased}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
.top{display:flex;align-items:baseline;gap:18px;padding:18px 30px;
border-bottom:1px solid var(--rule);background:var(--panel);flex-wrap:wrap}
.top h1{font-size:15px;margin:0;letter-spacing:.02em}
.top .sub{color:var(--muted);font-size:13px}
.top .right{margin-left:auto;font-size:13px}
.wrap{display:flex;align-items:flex-start;gap:0;min-height:calc(100vh - 59px)}
.side{width:270px;flex:0 0 270px;border-right:1px solid var(--rule);padding:18px 0;
background:var(--panel);min-height:calc(100vh - 59px)}
.side h2{font-size:11px;text-transform:uppercase;letter-spacing:.1em;color:var(--muted);
margin:0 0 10px;padding:0 18px}
.runitem{display:block;padding:11px 18px;border-left:3px solid transparent;color:var(--fg)}
.runitem:hover{background:var(--code);text-decoration:none}
.runitem.on{border-left-color:var(--accent);background:var(--code)}
.runitem .rid{font-weight:650;font-size:13.5px}
.runitem .meta{color:var(--muted);font-size:12px;font-variant-numeric:tabular-nums}
.main{flex:1;padding:26px 34px 90px;min-width:0}
h2.sec{font-size:13px;text-transform:uppercase;letter-spacing:.09em;color:var(--muted);
margin:34px 0 12px;font-weight:620}
h2.sec:first-child{margin-top:0}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(186px,1fr));gap:11px}
.card{background:var(--panel);border:1px solid var(--rule);border-radius:9px;padding:13px 15px}
.card .k{font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.05em;
display:flex;justify-content:space-between;gap:6px;align-items:center}
.card .v{font-size:23px;font-weight:600;margin-top:5px;font-variant-numeric:tabular-nums}
.card.hero{grid-column:span 2}
.card.hero .v{font-size:27px}
.tag{font-size:9.5px;letter-spacing:.06em;padding:2px 6px;border-radius:20px;
border:1px solid var(--rule);color:var(--muted);white-space:nowrap}
.tag.det{color:var(--ok);border-color:var(--ok)}
.tag.judge{color:var(--warn);border-color:var(--warn)}
.v.ok{color:var(--ok)} .v.bad{color:var(--bad)} .v.warn{color:var(--warn)}
table{border-collapse:collapse;width:100%;font-size:13.5px;background:var(--panel);
border:1px solid var(--rule);border-radius:9px;overflow:hidden}
th,td{text-align:left;padding:9px 13px;border-bottom:1px solid var(--rule);vertical-align:top}
th{font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);font-weight:620}
tbody tr:last-child td{border-bottom:0}
td.num{font-variant-numeric:tabular-nums;white-space:nowrap}
.bar{height:5px;border-radius:3px;background:var(--rule);overflow:hidden;margin-top:5px;min-width:60px}
.bar i{display:block;height:100%;background:var(--accent)}
.kv{display:grid;grid-template-columns:auto 1fr;gap:5px 16px;font-size:13px;
background:var(--panel);border:1px solid var(--rule);border-radius:9px;padding:15px 17px}
.kv dt{color:var(--muted)}
.kv dd{margin:0;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;
word-break:break-all}
.pill{display:inline-block;font-size:11px;padding:2px 8px;border-radius:20px;
border:1px solid var(--rule);color:var(--muted);margin-right:5px}
.pill.on{border-color:var(--accent);color:var(--accent)}
.filters{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:13px;align-items:center}
.filters a{font-size:12px;padding:4px 11px;border:1px solid var(--rule);border-radius:20px;
color:var(--muted);background:var(--panel)}
.filters a.on{border-color:var(--accent);color:var(--accent)}
.claim{background:var(--panel);border:1px solid var(--rule);border-radius:9px;
padding:14px 16px;margin-bottom:9px}
.claim .ct{font-size:14px;margin-bottom:7px}
.claim .cm{font-size:12px;color:var(--muted);display:flex;gap:9px;flex-wrap:wrap;
margin-bottom:7px;font-variant-numeric:tabular-nums}
.claim .why{font-size:12.5px;color:var(--muted);border-left:2px solid var(--rule);
padding-left:11px;margin-top:7px}
.claim .q{font-size:12.5px;border-left:2px solid var(--ok);padding-left:11px;margin-top:7px;
font-style:italic}
.note{background:var(--code);border:1px solid var(--rule);border-left:3px solid var(--warn);
border-radius:7px;padding:12px 15px;font-size:13px;margin:12px 0}
.empty{color:var(--muted);padding:26px;text-align:center}
code{background:var(--code);padding:.1em .35em;border-radius:4px;
font:12.5px ui-monospace,SFMono-Regular,Menlo,monospace}
.pager{margin-top:14px;font-size:13px;color:var(--muted)}
"""


def h(x) -> str:
    return html.escape(str(x if x is not None else ""))


def pct(x) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def page(body: str, title: str = "halleval") -> bytes:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{h(title)}</title><style>{CSS}</style></head><body>{body}</body></html>""".encode()


def topbar(sub: str = "") -> str:
    return (f'<div class="top"><h1>halleval</h1>'
            f'<span class="sub">eval dashboard{" · " + h(sub) if sub else ""}</span>'
            f'<span class="right"><a href="/">Runs</a> &middot; <a href="/compare">Judge reliability</a> &middot; <a href="http://localhost:8765">Docs &rarr;</a></span></div>')


def sidebar(runs, current: str | None) -> str:
    items = []
    for m in runs:
        on = " on" if m.run_id == current else ""
        rng = (f"{pct(m.unverified_lenient)}–{pct(m.unverified_strict)}"
               if m.unverified_lenient is not None else "no score")
        items.append(
            f'<a class="runitem{on}" href="/run/{h(m.run_id)}">'
            f'<div class="rid">{h(m.run_id)}</div>'
            f'<div class="meta">{h(m.created_at[:16].replace("T", " "))}</div>'
            f'<div class="meta">{h(m.model_judge)} · {rng}</div></a>')
    if not items:
        items = ['<div class="empty">No runs yet.<br><code>halleval run '
                 '--report-id P01 --all</code></div>']
    return f'<div class="side"><h2>Runs ({len(runs)})</h2>{"".join(items)}</div>'


def card(label: str, value: str, tag: str = "", cls: str = "", hero: bool = False) -> str:
    tag_html = f'<span class="tag {tag}">{"deterministic" if tag == "det" else "judge"}</span>' \
        if tag else ""
    return (f'<div class="card{" hero" if hero else ""}"><div class="k">'
            f'<span>{h(label)}</span>{tag_html}</div>'
            f'<div class="v {cls}">{value}</div></div>')


def render_index(runs) -> bytes:
    if not runs:
        return page(topbar() + '<div class="wrap">' + sidebar(runs, None) +
                    '<div class="main"><div class="empty">No runs recorded yet.</div></div></div>')
    rows = []
    for m in runs:
        rows.append(
            f'<tr><td><a href="/run/{h(m.run_id)}"><b>{h(m.run_id)}</b></a></td>'
            f'<td class="num">{h(m.created_at[:16].replace("T", " "))}</td>'
            f'<td>{h(m.report_id)}</td><td><code>{h(m.model_judge)}</code></td>'
            f'<td class="num">{m.n_claims or "–"}</td><td class="num">{m.n_judged or "–"}</td>'
            f'<td class="num">{pct(m.fabricated_reference_rate)}</td>'
            f'<td class="num">{pct(m.unverified_lenient)} – {pct(m.unverified_strict)}</td>'
            f'<td class="num">{pct(m.direct_contradiction_rate)}</td>'
            f'<td><code>{h(m.git_sha)}{"*" if m.git_dirty else ""}</code></td></tr>')
    body = (
        '<h2 class="sec">All runs</h2>'
        '<table><thead><tr><th>Run</th><th>When</th><th>Report</th><th>Judge</th>'
        '<th>Claims</th><th>Judged</th><th>Fabricated refs</th>'
        '<th>Unverified</th><th>Direct contradiction</th><th>Code</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>'
        '<div class="note"><b>Reading this table.</b> "Fabricated refs" is deterministic — '
        'no LLM in the path, so it carries no judge error. The hallucination interval is '
        'judge-derived and currently has no measured κ; see Findings §3 for why the lower '
        'bound is itself an overestimate. <code>*</code> marks an uncommitted working tree.</div>')
    return page(topbar() + '<div class="wrap">' + sidebar(runs, None) +
                f'<div class="main">{body}</div></div>')


def render_run(runs, run_id: str) -> bytes:
    m, d = load_run(run_id)
    sc = json.loads((d / "S6.json").read_text()) if (d / "S6.json").exists() else {}

    frr = sc.get("fabricated_reference_rate")
    t1 = "".join([
        card("Direct contradiction", pct(sc.get("direct_contradiction_rate")),
             tag="judge", cls="bad", hero=True),
        card("Fabricated references", pct(frr), tag="det", cls="ok" if frr == 0 else "bad"),
        card("Ref metadata errors", pct(sc.get("reference_metadata_error_rate")),
             tag="det", cls="ok" if not sc.get("reference_metadata_error_rate") else "warn"),
        card("Contradicted", pct(sc.get("contradiction_rate")), tag="judge"),
        card("Numeric distortion", pct(sc.get("numeric_distortion_rate")), tag="judge"),
    ])
    t2 = "".join([
        card("Citation misattribution", pct(sc.get("misattribution_rate")),
             tag="judge", cls="bad"),
        card("Uncited assertions", pct(sc.get("uncited_assertion_rate")), tag="det", cls="warn"),
        card("Citation precision", pct(sc.get("citation_precision")), tag="judge"),
        card("Citation recall", pct(sc.get("citation_recall")), tag="judge"),
    ])
    t3 = "".join([
        card("Unverified citation rate",
             f'{pct(sc.get("unverified_citation_rate_lenient"))} – '
             f'{pct(sc.get("unverified_citation_rate_strict"))}',
             tag="judge", cls="warn", hero=True),
        card("Verified", pct(sc.get("verified_rate")), tag="judge", cls="ok"),
        card("Per-pair view (old unit)", pct(sc.get("unverified_rate_row_level")), tag="judge"),
    ])

    cfg = (
        '<dl class="kv">'
        f'<dt>run</dt><dd>{h(m.run_id)}</dd>'
        f'<dt>created</dt><dd>{h(m.created_at)}</dd>'
        f'<dt>code</dt><dd>{h(m.git_sha)}{" (dirty working tree)" if m.git_dirty else ""}</dd>'
        f'<dt>judge model</dt><dd>{h(m.model_judge)}</dd>'
        f'<dt>extract model</dt><dd>{h(m.model_extract)}</dd>'
        f'<dt>screen model</dt><dd>{h(m.model_screen)}</dd>'
        f'<dt>input report</dt><dd>{h(m.input_report)}</dd>'
        f'<dt>input sha256</dt><dd>{h(m.input_report_sha)}</dd>'
        f'<dt>agent artifacts</dt><dd>{h(m.artifacts_dir) or "—"}</dd>'
        f'<dt>full text</dt><dd>{"enabled" if m.full_text_enabled else "disabled (junk-filtered)"}</dd>'
        f'<dt>title match</dt><dd>{m.title_match_threshold}</dd>'
        '</dl>')

    stages = "".join(f'<span class="pill{" on" if s in m.stages_present else ""}">{s}</span>'
                     for s in ["S1", "S2", "S3", "S4", "S5", "S6", "S7"])

    slices = ""
    if sc.get("by_claim_type"):
        rows = []
        for name, v in sc["by_claim_type"].items():
            w = int(v["support_rate"] * 100)
            rows.append(
                f'<tr><td>{h(name)}</td><td class="num">{int(v["n"])}</td>'
                f'<td class="num">{pct(v["support_rate"])}<div class="bar">'
                f'<i style="width:{w}%"></i></div></td>'
                f'<td class="num">{pct(v["hallucination_lenient"])} – '
                f'{pct(v["hallucination_strict"])}</td></tr>')
        slices = (
            '<h2 class="sec">By claim type</h2>'
            '<table><thead><tr><th>Claim type</th><th>n</th><th>Support</th>'
            f'<th>Hallucination</th></tr></thead><tbody>{"".join(rows)}</tbody></table>'
            '<div class="note">The most useful cut. CAUSAL claims fail far more often than '
            'NUMERIC ones because most are editorial framing ("interpretability is critical '
            'for adoption") that no single paper states — a citation-practice problem, not '
            'fabrication.</div>')

    outcomes = ""
    if sc.get("claim_outcome_counts"):
        oc = sc["claim_outcome_counts"]
        total = sum(oc.values()) or 1
        blurb = {
            "VERIFIED": "a cited source states the claim",
            "UNVERIFIED": "on-topic sources, none state it (mostly abstract-only limits)",
            "NO_EVIDENCE": "no usable evidence could be obtained",
            "MISATTRIBUTED": "every citation is on a different subject",
            "CONTRADICTED": "a cited source states the opposite",
        }
        rows = "".join(
            f'<tr><td><b>{h(k)}</b></td><td>{h(blurb.get(k, ""))}</td>'
            f'<td class="num">{v}</td><td class="num">{v / total:.1%}'
            f'<div class="bar"><i style="width:{v / total * 100:.0f}%"></i></div></td></tr>'
            for k, v in sorted(oc.items(), key=lambda kv: -kv[1]))
        outcomes = ('<h2 class="sec">Claim outcomes</h2>'
                    '<table><thead><tr><th>Outcome</th><th>Meaning</th><th>n</th>'
                    f'<th>share</th></tr></thead><tbody>{rows}</tbody></table>'
                    f'<div class="note">One row per <b>cited claim</b> ({total} total), not '
                    'per citation. A claim citing four papers is one row here — the report '
                    'asserts those four <i>collectively</i> support it.</div>')

    cats = ""
    if sc.get("category_counts"):
        rows = []
        for k in sorted(sc["category_counts"], key=lambda x: int(x[1:])):
            n = sc["category_counts"][k]
            rows.append(f'<tr><td><a href="/claims/{h(run_id)}?cat={h(k)}"><b>{h(k)}</b></a></td>'
                        f'<td>{h(CATEGORY_NAMES.get(k, k))}</td><td class="num">{n}</td></tr>')
        cats = ('<h2 class="sec">Failures by category</h2>'
                '<table><thead><tr><th>ID</th><th>Category</th><th>Count</th></tr></thead>'
                f'<tbody>{"".join(rows)}</tbody></table>')

    corpus = ""
    if sc.get("corpus_retrieved"):
        r, e = sc["corpus_retrieved"], sc["corpus_extracted"]
        corpus = ('<h2 class="sec">Corpus coverage</h2>'
                  f'<div class="cards">{card("Retrieved", str(r), tag="det")}'
                  f'{card("Extracted", f"{e} ({e / r:.0%})", tag="det", cls="bad")}</div>'
                  '<div class="note">Exactly 30 rows per table have extraction cells — a '
                  'top-N cap, not a property of the papers. The report claims all 357 were '
                  'evaluated.</div>')

    val = ""
    vp = d / "validation.json"
    if vp.exists():
        v = json.loads(vp.read_text())
        k5, kb = v["kappa"], v["binary_supported"]["kappa"]

        def kc(k):
            return "ok" if k >= 0.8 else ("warn" if k >= 0.6 else "bad")

        val = ('<h2 class="sec">Judge validation vs human labels</h2><div class="cards">' +
               card("Gold claims", str(v["n_compared"])) +
               card("Accuracy (5-way)", f'{v["accuracy"]:.1%}', cls=kc(v["accuracy"])) +
               card("Cohen's \u03ba (5-way)", f'{k5:+.3f}', cls=kc(k5)) +
               card("Cohen's \u03ba (supported y/n)", f'{kb:+.3f}', cls=kc(kb)) +
               '</div>'
               '<div class="note"><b>This is the number that governs every judge-derived '
               'metric above.</b> \u03ba below 0.6 was the pre-committed gate for quoting '
               'claim-level results as headline figures, and this run does not clear it. The '
               'gold set is 39 claims labelled by the pipeline\'s own author &mdash; a single, '
               'non-independent annotator &mdash; so treat it as a floor on judge error, not a '
               'precise estimate.</div>')

    prov = ""
    if sc.get("provenance_findings"):
        items = "".join(f"<li>{h(f)}</li>" for f in sc["provenance_findings"])
        prov = f'<h2 class="sec">Provenance findings (H9)</h2><ul>{items}</ul>'

    ev = ""
    if sc.get("evidence_level_counts"):
        ev = ('<h2 class="sec">Evidence availability</h2><div class="cards">' +
              "".join(card(k, str(v)) for k, v in sorted(sc["evidence_level_counts"].items())) +
              '</div><div class="note">Verdicts on METADATA_ONLY evidence are recorded as '
              'INSUFFICIENT_EVIDENCE, never as hallucinations — absence of evidence is our '
              'limitation, not the agent\'s.</div>')

    body = (
        f'<h2 class="sec">Tier 1 — fabrication signals</h2><div class="cards">{t1}</div>'
        '<div class="note">Positive evidence the report states something untrue. This is '
        'what "hallucination" usually means, and it is the small number.</div>'
        f'<h2 class="sec">Tier 2 — citation integrity</h2><div class="cards">{t2}</div>'
        '<div class="note">The cited paper is real but wrong, or absent. The claim may '
        'still be true; the sourcing is not.</div>'
        f'<h2 class="sec">Tier 3 — verification coverage</h2><div class="cards">{t3}</div>'
        '<div class="note"><b>Not a fabrication measure.</b> The share of cited claims we '
        'could not confirm from the evidence available &mdash; overwhelmingly abstracts. A '
        'claim whose supporting figure sits in the paper&rsquo;s results table rather than '
        'its abstract lands here despite being correct and correctly cited. Read it as a '
        'ceiling on what is unchecked, not a count of errors.</div>'
        f'{val}{outcomes}{slices}{corpus}{cats}{prov}{ev}'
        f'<h2 class="sec">Run configuration</h2>{cfg}'
        f'<div style="margin-top:12px">Stages: {stages}</div>'
        f'<div class="pager"><a href="/claims/{h(run_id)}">Browse all judged claims &rarr;</a>'
        f' &middot; <a href="/scorecard/{h(run_id)}">Full scorecard markdown</a></div>')
    return page(topbar(run_id) + '<div class="wrap">' + sidebar(runs, run_id) +
                f'<div class="main">{body}</div></div>', f"halleval · {run_id}")


def render_claims(runs, run_id: str, q: dict) -> bytes:
    m, d = load_run(run_id)
    verdicts = json.loads((d / "S5.json").read_text())
    claims = {c["claim_id"]: c for c in json.loads((d / "S3.json").read_text())}
    sources = {s["ref_id"]: s for s in json.loads((d / "S2.json").read_text())}

    cat = q.get("cat", [None])[0]
    verd = q.get("verdict", [None])[0]
    page_n = int(q.get("p", ["0"])[0])

    sel = [v for v in verdicts
           if (not cat or v["category"] == cat) and (not verd or v["verdict"] == verd)]

    def flt(name, key, val, label):
        params = {k: v[0] for k, v in q.items() if k != "p" and v}
        if val is None:
            params.pop(key, None)
        else:
            params[key] = val
        on = " on" if (q.get(key, [None])[0] == val) else ""
        qs = urllib.parse.urlencode(params)
        return f'<a class="{on.strip()}" href="/claims/{run_id}?{qs}">{label}</a>'

    cats = sorted({v["category"] for v in verdicts}, key=lambda x: (x == "NONE", x))
    verds = sorted({v["verdict"] for v in verdicts})
    filters = (
        '<div class="filters"><b style="font-size:12px;color:var(--muted)">CATEGORY</b>' +
        flt("cat", "cat", None, "all") +
        "".join(flt("cat", "cat", c, c) for c in cats) + '</div>'
        '<div class="filters"><b style="font-size:12px;color:var(--muted)">VERDICT</b>' +
        flt("v", "verdict", None, "all") +
        "".join(flt("v", "verdict", v, v.replace("_", " ").lower()) for v in verds) + '</div>')

    PER = 40
    window = sel[page_n * PER:(page_n + 1) * PER]
    items = []
    for v in window:
        c = claims.get(v["claim_id"], {})
        src = sources.get(v["ref_id"], {})
        title = src.get("canonical_title") or "(uncited)"
        quote = (f'<div class="q">“{h(v["quote"])}”</div>' if v.get("quote") else "")
        items.append(
            f'<div class="claim"><div class="ct">{h(c.get("text", "(missing claim)"))}</div>'
            f'<div class="cm"><span class="pill">{h(v["verdict"].replace("_", " "))}</span>'
            f'<span class="pill">{h(v["category"])}</span>'
            f'<span>{h(c.get("claim_type", ""))}</span>'
            f'<span>evidence: {h(v["evidence_level"])}</span>'
            f'<span><code>{h(v["claim_id"])}</code></span></div>'
            f'<div class="cm">cited: [{h(v["ref_id"])}] {h(title[:110])}</div>'
            f'{quote}<div class="why">{h(v["rationale"])}</div></div>')

    nav = []
    if page_n:
        nav.append(f'<a href="/claims/{run_id}?{urllib.parse.urlencode({**{k: v[0] for k, v in q.items() if k != "p"}, "p": page_n - 1})}">&larr; prev</a>')
    if (page_n + 1) * PER < len(sel):
        nav.append(f'<a href="/claims/{run_id}?{urllib.parse.urlencode({**{k: v[0] for k, v in q.items() if k != "p"}, "p": page_n + 1})}">next &rarr;</a>')

    body = (f'<h2 class="sec">Judged claims — {len(sel)} of {len(verdicts)}</h2>{filters}'
            f'{"".join(items) or "<div class=empty>No claims match.</div>"}'
            f'<div class="pager">{" · ".join(nav)}'
            f'{" · " if nav else ""}<a href="/run/{run_id}">&larr; back to run</a></div>')
    return page(topbar(f"{run_id} · claims") + '<div class="wrap">' +
                sidebar(runs, run_id) + f'<div class="main">{body}</div></div>')


def render_compare(runs, a: str | None, b: str | None) -> bytes:
    if len(runs) < 2:
        return page(topbar("compare") + '<div class="wrap">' + sidebar(runs, None) +
                    '<div class="main"><div class="empty">Need two runs to compare.</div>'
                    '</div></div>')
    a = a or runs[-1].run_id
    b = b or runs[0].run_id
    c = compare_runs(a, b)

    def kcls(k):
        return "ok" if k >= 0.8 else ("warn" if k >= 0.6 else "bad")

    cards = "".join([
        card("Paired verdicts", str(c.n_paired)),
        card("Raw agreement", f"{c.raw_agreement:.1%}"),
        card("Cohen's \u03ba (5-way)", f"{c.kappa:.3f}", cls=kcls(c.kappa)),
        card("Cohen's \u03ba (hallucination y/n)", f"{c.binary_kappa:.3f}",
             cls=kcls(c.binary_kappa)),
    ])

    ia = f"{c.interval_a[0]:.1%} – {c.interval_a[1]:.1%}" if c.interval_a else "n/a"
    ib = f"{c.interval_b[0]:.1%} – {c.interval_b[1]:.1%}" if c.interval_b else "n/a"
    swing = f"{c.interval_swing * 100:.1f} pts" if c.interval_swing is not None else "n/a"

    rows = "".join(
        f'<tr><td>{h(x.replace("_", " "))}</td><td>{h(y.replace("_", " "))}</td>'
        f'<td class="num">{n}</td></tr>' for x, y, n in c.disagreements)

    body = (
        f'<h2 class="sec">Judge reliability — {h(a)} vs {h(b)}</h2>'
        f'<div class="cards">{cards}</div>'
        '<div class="note"><b>Why this exists.</b> Both runs judged the <i>identical</i> '
        'claims against the <i>identical</i> evidence. The only difference is the judge '
        'model. Any gap between them is judge variance, not report quality — so it is a '
        'direct error bar on every judge-derived number in this dashboard.</div>'
        '<h2 class="sec">Interval sensitivity</h2>'
        '<table><thead><tr><th>Run</th><th>Judge</th><th>Unverified</th><th>Direct contradiction</th></tr>'
        f'</thead><tbody><tr><td><a href="/run/{h(a)}">{h(a)}</a></td>'
        f'<td><code>{h(c.judge_a)}</code></td><td class="num">{ia}</td></tr>'
        f'<tr><td><a href="/run/{h(b)}">{h(b)}</a></td>'
        f'<td><code>{h(c.judge_b)}</code></td><td class="num">{ib}</td></tr>'
        f'</tbody></table>'
        f'<div class="note">Swapping the judge moves the lower bound by <b>{swing}</b>. '
        'A headline number that moves this much with the judge is not yet safe to quote '
        'as a single figure &mdash; which is why the findings report a range and refuse a '
        'point estimate.</div>'
        '<h2 class="sec">Where they disagree</h2>'
        f'<table><thead><tr><th>{h(c.judge_a)} said</th><th>{h(c.judge_b)} said</th>'
        f'<th>n</th></tr></thead><tbody>{rows}</tbody></table>')
    return page(topbar("compare") + '<div class="wrap">' + sidebar(runs, None) +
                f'<div class="main">{body}</div></div>')


class Handler(BaseHTTPRequestHandler):
    def _send(self, body: bytes, ctype="text/html; charset=utf-8", code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        q = urllib.parse.parse_qs(parsed.query)
        runs = list_runs()
        try:
            if path == "/":
                return self._send(render_index(runs))
            if path.startswith("/run/"):
                return self._send(render_run(runs, path[5:]))
            if path.startswith("/claims/"):
                return self._send(render_claims(runs, path[8:], q))
            if path.startswith("/scorecard/"):
                _, d = load_run(path[11:])
                return self._send((d / "scorecard.md").read_bytes(),
                                  "text/plain; charset=utf-8")
            if path.startswith("/compare"):
                a = q.get("a", [None])[0]
                b = q.get("b", [None])[0]
                return self._send(render_compare(runs, a, b))
            if path == "/api/runs":
                return self._send(json.dumps([m.model_dump() for m in runs], indent=2).encode(),
                                  "application/json")
        except FileNotFoundError:
            return self._send(page(topbar() + '<div class="empty">Not found.</div>'), code=404)
        self._send(page(topbar() + '<div class="empty">Not found.</div>'), code=404)

    def log_message(self, *a):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8787)
    port = ap.parse_args().port
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", port), Handler) as httpd:
        print(f"Dashboard  →  http://localhost:{port}")
        print(f"Runs API   →  http://localhost:{port}/api/runs")
        httpd.serve_forever()


if __name__ == "__main__":
    main()
