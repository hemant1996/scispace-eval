#!/usr/bin/env python3
"""Serve the design spec as a styled, live-reloading page on localhost.

Usage:  python3 tools/serve_spec.py [--port 8765]
"""
from __future__ import annotations

import argparse
import http.server
import json
import pathlib
import socketserver

import markdown

ROOT = pathlib.Path(__file__).resolve().parent.parent

DOCS = {
    "/": ROOT / "docs" / "specs" / "2026-08-17-hallucination-eval-design.md",
    "/plan": ROOT / "docs" / "plans" / "2026-08-17-hallucination-eval-pipeline.md",
    "/scorecard": ROOT / "reports" / "scorecard_P01.md",
    "/findings": ROOT / "docs" / "findings.md",
    "/task2": ROOT / "docs" / "task2-production-readiness.md",
    "/readme": ROOT / "README.md",
}
NAV = [("/findings", "Findings"), ("/task2", "Task 2"), ("/scorecard", "Scorecard"),
       ("/", "Spec"), ("/plan", "Plan"), ("/readme", "README")]

# Pipeline stages, shown as a live progress strip so the run is visible while it works.
STAGES = [
    ("S1 ingest", ROOT / "data" / "01_reports" / "P01.json"),
    ("S2 refs", ROOT / "data" / "02_sources" / "P01.json"),
    ("S3 claims", ROOT / "data" / "03_claims" / "P01.json"),
    ("S4 evidence", ROOT / "data" / "04_evidence" / "P01.json"),
    ("S5 verdicts", ROOT / "data" / "05_verdicts" / "P01.json"),
    ("S6 scores", ROOT / "data" / "06_scores" / "P01.json"),
    ("S7 report", ROOT / "reports" / "scorecard_P01.md"),
]


def _pipeline_strip() -> str:
    cells = []
    for label, path in STAGES:
        done = path.exists()
        size = f"{path.stat().st_size // 1024}K" if done else "pending"
        cells.append(
            f'<div class="stage {"done" if done else "todo"}">'
            f'<span class="sname">{label}</span><span class="ssize">{size}</span></div>'
        )
    return f'<div class="pipeline">{"".join(cells)}</div>'

CSS = """
:root {
  --bg: #fbfbf9; --panel: #fff; --fg: #1c1c1a; --muted: #6b6b66;
  --rule: #e4e4de; --accent: #7a4522; --code-bg: #f2f1ec; --shadow: rgba(0,0,0,.05);
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #17171a; --panel: #1e1e22; --fg: #e8e8e4; --muted: #9a9a94;
    --rule: #33333a; --accent: #d99a63; --code-bg: #26262c; --shadow: rgba(0,0,0,.35);
  }
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--bg); color: var(--fg);
  font: 16px/1.68 -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
  -webkit-font-smoothing: antialiased;
}
.wrap { max-width: 860px; margin: 0 auto; padding: 64px 28px 140px; }
.nav { display: flex; gap: 8px; margin-bottom: 30px; flex-wrap: wrap; }
.nav a {
  font-size: 12px; letter-spacing: .07em; text-transform: uppercase; text-decoration: none;
  color: var(--muted); border: 1px solid var(--rule); border-radius: 100px;
  padding: 6px 15px; background: var(--panel);
}
.nav a.on { color: var(--accent); border-color: var(--accent); }
.nav a.off { opacity: .42; }
.pipeline { display: flex; gap: 6px; flex-wrap: wrap; margin: 0 0 34px; }
.stage {
  display: flex; flex-direction: column; gap: 3px; padding: 8px 12px;
  border: 1px solid var(--rule); border-radius: 7px; background: var(--panel); min-width: 92px;
}
.stage .sname { font-size: 12px; font-weight: 600; }
.stage .ssize { font-size: 11px; color: var(--muted); font-variant-numeric: tabular-nums; }
.stage.done { border-color: var(--accent); }
.stage.done .sname { color: var(--accent); }
.stage.todo { opacity: .45; }
h1 { font-size: 2.05rem; line-height: 1.2; letter-spacing: -.02em; margin: 0 0 .5em; }
h2 {
  font-size: 1.32rem; letter-spacing: -.01em; margin: 2.6em 0 .7em;
  padding-bottom: .34em; border-bottom: 1px solid var(--rule);
}
h3 { font-size: 1.06rem; margin: 2em 0 .5em; }
p, li { color: var(--fg); }
strong { font-weight: 650; }
hr { border: 0; border-top: 1px solid var(--rule); margin: 2.6em 0; }
a { color: var(--accent); }
code {
  background: var(--code-bg); padding: .13em .4em; border-radius: 4px;
  font: 13.5px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace;
}
pre {
  background: var(--code-bg); padding: 17px 19px; border-radius: 9px;
  overflow-x: auto; border: 1px solid var(--rule); line-height: 1.52;
}
pre code { background: none; padding: 0; font-size: 12.7px; }
blockquote {
  margin: 1.4em 0; padding: .1em 1.1em; border-left: 3px solid var(--rule); color: var(--muted);
}
.tablewrap { overflow-x: auto; margin: 1.5em 0; }
table { border-collapse: collapse; width: 100%; font-size: 14.5px; }
th, td { text-align: left; padding: 9px 13px; border-bottom: 1px solid var(--rule); vertical-align: top; }
th { font-weight: 620; color: var(--muted); font-size: 12.5px; text-transform: uppercase; letter-spacing: .05em; }
tbody tr:last-child td { border-bottom: 0; }
.foot { margin-top: 70px; padding-top: 22px; border-top: 1px solid var(--rule); color: var(--muted); font-size: 13px; }
"""

JS = """
let last = null;
async function poll() {
  try {
    const r = await fetch('/mtime', {cache: 'no-store'});
    const sig = JSON.stringify((await r.json()).mtime);
    if (last !== null && sig !== last) location.reload();
    last = sig;
  } catch (e) {}
}
setInterval(poll, 1200); poll();
"""

PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>{css}</style>
</head><body><div class="wrap">
<div class="nav">{nav}</div>
{pipeline}
{body}
<div class="foot">Served from <code>{path}</code> &middot; live-reloads on save</div>
</div><script>{js}</script></body></html>
"""


def _nav(current: str) -> str:
    out = []
    for href, label in NAV:
        if href == current:
            cls = "on"
        elif DOCS[href].exists():
            cls = ""
        else:
            cls = "off"
        out.append(f'<a class="{cls}" href="{href}">{label}</a>')
    return "".join(out)


def render(path_key: str) -> str:
    doc = DOCS[path_key]
    if not doc.exists():
        body = f"<h1>Not written yet</h1><p>{doc.name} does not exist.</p>"
    else:
        md = markdown.Markdown(extensions=["tables", "fenced_code", "attr_list", "sane_lists"])
        body = md.convert(doc.read_text(encoding="utf-8"))
        # let wide tables scroll instead of blowing out the page
        body = body.replace("<table>", '<div class="tablewrap"><table>').replace(
            "</table>", "</table></div>"
        )
    return PAGE.format(
        title="Hallucination Evals — SciSpace", css=CSS, js=JS,
        nav=_nav(path_key), pipeline=_pipeline_strip(), body=body, path=doc.name,
    )


def _mtimes() -> dict[str, float]:
    watched = list(DOCS.items()) + [(n, p) for n, p in STAGES]
    return {k: (v.stat().st_mtime if v.exists() else 0.0) for k, v in watched}


class Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, body: bytes, ctype: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0].rstrip("/") or "/"
        if path == "/mtime":
            self._send(json.dumps({"mtime": _mtimes()}).encode(), "application/json")
        elif path in DOCS:
            self._send(render(path).encode("utf-8"), "text/html; charset=utf-8")
        elif path.startswith("/raw"):
            key = path[4:] or "/"
            doc = DOCS.get(key)
            if not doc or not doc.exists():
                return self.send_error(404)
            self._send(doc.read_bytes(), "text/plain; charset=utf-8")
        else:
            self.send_error(404)

    def log_message(self, *args) -> None:  # keep the console quiet
        pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    port = ap.parse_args().port
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", port), Handler) as httpd:
        for href, label in NAV:
            mark = " " if DOCS[href].exists() else "  (not written yet)"
            print(f"{label:9} →  http://localhost:{port}{href}{mark}")
        httpd.serve_forever()


if __name__ == "__main__":
    main()
