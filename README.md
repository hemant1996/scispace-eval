# halleval — Hallucination Evals for SciSpace Agent Report Writing

A resumable, disk-cached pipeline that measures how often SciSpace Agent's Report
Writing output states things its cited sources do not support — and reports the answer
with the confidence each part of it actually deserves.

**Start here:** [`docs/findings.md`](docs/findings.md) — the results and what I would
and would not defend. Then [`docs/task2-production-readiness.md`](docs/task2-production-readiness.md)
for the wider eval suite.

---

## Quickstart

```bash
cp .env.example .env                     # add your OPENAI_API_KEY
python -m pytest tests/ -q               # 93 tests, no API key needed

PYTHONPATH=src python3 -m halleval.cli run --report-id P01 --all
open reports/scorecard_P01.md
```

Two surfaces — run data and prose are deliberately separate:

```bash
python3 tools/serve_dashboard.py         # → http://localhost:8787  runs, metrics, claims
python3 tools/serve_docs.py              # → http://localhost:8765  spec, plan, findings
```

---

## What it measures

Metrics follow the long-form factuality literature rather than a bespoke rubric —
**FActScore** (atomic claim decomposition), **SAFE** (retrieval as verifier), and
**ALCE** (citation precision/recall), so the numbers are comparable to published work.

Results are reported in **three tiers**, because collapsing them into one
"hallucination rate" conflates *the source says otherwise* with *we could not confirm
this from an abstract* — and those differ by more than an order of magnitude.

| Tier | Metrics | Reads as |
|---|---|---|
| **1 — Fabrication** | fabricated references, contradiction, numeric distortion | the report states something untrue |
| **2 — Citation integrity** | misattribution, uncited assertions, ALCE precision/recall | the sourcing is wrong; the claim may not be |
| **3 — Verification coverage** | unverified citation rate (interval) | a ceiling on what is unchecked — **not an error count** |

**The scoring unit is the claim, not the (claim × citation) pair.** A sentence citing
four papers asserts they collectively support it, so scoring per citation punishes one
assertion up to four times — worth 13 points on the headline. The per-pair figure is
still reported, for contrast only.

---

## Pipeline

```
data/00_prompts/      prompt_suite.yaml       versioned eval task set
test_data/            report .md + agent artifacts (consolidated tables)
      │
 [S1] ingest          → 01_reports/     sections, sentences, [n] markers, bibliography
 [S2] resolve_refs    → 02_sources/     Crossref + OpenAlex + arXiv, deterministic
 [S2b] link_table                       bibliography ⋈ the agent's own paper tables
 [S3] extract_claims  → 03_claims/      atomic claims, type, check-worthiness
 [S4] gather_evidence → 04_evidence/    abstracts + evidence level
 [S5] judge           → 05_verdicts/    entailment + taxonomy + verbatim quote
 [S6] score           → 06_scores/      pure functions, no LLM
 [S7] report          → reports/        scorecard + full per-claim audit trail
```

Every stage reads and writes JSON validated by Pydantic contracts, so any stage can be
re-run alone. Every network and LLM response is cached content-addressed on disk — a
re-run replays byte-identically without re-billing.

---

## Design decisions worth knowing

**Per-stage models.** Extraction and screening use `gpt-5-mini`; judging uses `gpt-5`.
Judge error is the main threat to the headline number, so the capability budget goes
there and nowhere else. Configured in `config.yaml`; `EVAL_MODEL` overrides all stages.

**The quote-grounding gate.** A judge returning `SUPPORTED` must supply a span copied
verbatim from the evidence. If that span is not actually present, the verdict is
programmatically rejected and downgraded. This is the main defence against a judge that
simply agrees with confident prose.

**`INSUFFICIENT_EVIDENCE` is never collapsed into `UNSUPPORTED`.** Absence of evidence
is our limitation, not the agent's, and conflating them would inflate the rate.

**Full-text fetching is off by default.** An audit found 8 of 10 successful fetches were
PDF binary, JS redirect stubs, or page chrome. Judging claims against `%PDF-1.4` headers
produced confident hallucination verdicts against nothing. Abstracts from the agent's
own tables cover 50 of 51 references and are the correct evidence for faithfulness
anyway. See `looks_binary` / `looks_like_page_chrome` in `s4_gather_evidence.py`.

---

## Inputs are not in this repo

`test_data/` (the generated report and the agent's internal retrieval tables) and `runs/`
are gitignored on purpose. They are SciSpace's own product output, including paper
abstracts — fine to share directly, not something to make publicly searchable. Without
them the suite runs **86 passed, 8 skipped**; the skips name what is missing.

All results are reproduced in [`docs/findings.md`](docs/findings.md) and
[`docs/summary.md`](docs/summary.md).

## Adding a report

1. Export the report from SciSpace as **Markdown** (PDF export is truncated and mangles
   citation markers — see `docs/task2-production-readiness.md` §4).
2. Drop it in `test_data/`, plus the agent-artifacts zip contents if available.
3. Point the entry in `data/00_prompts/prompt_suite.yaml` at it.
4. `PYTHONPATH=src python3 -m halleval.cli run --report-id P02 --all`

`P02` and `P03` are already configured and will run unchanged once collected.

---

## Runs and judge reliability

Every full run freezes into `runs/<id>/` with provenance — git SHA, per-stage model,
input file hash, thresholds — plus all stage artifacts and the scorecard.

```bash
PYTHONPATH=src python3 -m halleval.cli runs                      # list
PYTHONPATH=src JUDGE_MODEL=gpt-4.1 python3 tools/run_stage.py s5 P01   # swap judge only
PYTHONPATH=src python3 -m halleval.cli rescore                   # regenerate derived scores
```

`rescore` recomputes S6/S7 inside frozen runs from their own verdicts, so a metric
definition change keeps every run comparable without re-judging.

Two runs over identical claims and evidence, differing only in judge model, give
**Cohen's κ = 0.560** (0.670 binary) — below the 0.6 gate the plan committed to before
any results existed. See `/compare` on the dashboard.

## Human judge validation

Not yet done — the remaining gap. The cross-model run bounds judge *variance*, not
*accuracy*: two models can agree and both be wrong.

```bash
PYTHONPATH=src python3 tools/make_gold_template.py P01 --n 40
# label gold/gold_labels_TODO.jsonl by hand, save as gold/gold_labels.jsonl
PYTHONPATH=src python3 -m halleval.cli validate --report-id P01
```

The sampler stratifies across verdict buckets so rare labels are represented, and writes
the judge's own answers to a **separate** file — labelling anchored to the judge would
make the resulting κ meaningless.

---

## Layout

```
src/halleval/        pipeline stages, clients, contracts
tools/               stage runner, gold sampler, docs server, eval dashboard
tests/               93 tests; real-artifact assertions pin measured ground truth
docs/specs/          design spec
docs/plans/          implementation plan
docs/findings.md     results
data/, reports/      generated artifacts (gitignored)
```
