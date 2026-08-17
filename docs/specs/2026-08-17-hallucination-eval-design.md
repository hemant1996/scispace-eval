# Hallucination Evals for SciSpace Agent — Report Writing

**Design specification**
Date: 2026-08-17 · Status: approved for implementation · Author: Hemant Bangar

---

## 1. Objective

Measure how often SciSpace Agent's **Report Writing** output states things its cited
sources do not support, and produce a number the team can act on.

"Act on" is the operative constraint. A single blended "hallucination rate" tells a
team nothing about what to fix. This eval decomposes the failure surface into
categories that map to distinct engineering fixes — retrieval, citation assignment,
extraction fidelity, and synthesis — and reports each separately.

Scope of this document: **Task 1** (implement, run, document hallucination evals).
Task 2 (the broader production-readiness eval suite) is outlined in §12 and delivered
as a separate document.

## 2. System under test

Per the assignment brief, the agent generates a report in five steps:

```
Literature Retrieval  →  Consolidated Paper Table  →  Criteria Identification
      →  Data Extraction (paper → table cell)  →  Report Generation (table → prose)
```

This is a **two-hop grounding chain**, and hallucinations have two distinct origins:

- **Hop 1 — extraction error.** The table cell misstates the paper: wrong AUC, wrong
  cohort size, a metric invented because the paper never reported it.
- **Hop 2 — generation error.** The table is correct, but the prose misreports it:
  inflated numbers, cross-row comparisons the table does not license, causal language
  applied to correlational findings.

These have different owners and different fixes. Ideally the eval attributes each
failure to a hop.

**Hop attribution is in scope.** The agent's full internal artifacts were exported
(`test_data/agent_artifacts_P01/`, 21 files, 3.2 MB): per-source retrieval CSVs
(PubMed, arXiv, Google Scholar, SciSpace), the three consolidated paper tables, the
criteria-identification JSON, and full-text CSVs. This exposes the agent's actual
retrieved context and extracted table cells, so every failure can be attributed to a
hop rather than blamed on the system as a whole.

### 2.1 Observed artifact

One report was generated from the brief's first sample query
(`test_data/input.md`: AI-based early cancer detection across imaging, genomics, and
multimodal approaches). Structural facts, measured:

| Property | Value |
|---|---|
| Format | Markdown export; numbered sections; `## References` tail |
| Inline citation markers | 169 occurrences of `[n]` |
| Distinct references cited | 51 |
| Bibliography entries | 51 (`[1]`–`[51]`, complete, no gaps) |
| References carrying a DOI | 48 |
| References URL-only (arXiv/IEEE) | 3 |
| Body length | ~39.8k characters |

The bibliography is well-formed and carries DOIs for 94% of entries. This is what
makes deterministic reference verification (§5, S2) cheap and exact.

### 2.1.1 Agent artifacts

Exported alongside the report, and measured:

| Consolidated table | Rows | Extraction cells filled | Abstracts present |
|---|---|---|---|
| `combined_ai_cancer_detection_results.csv` (imaging) | 143 | **30 (21%)** | 139 (97%) |
| `combined_ai_liquid_biopsy_results.csv` (genomics) | 108 | **30 (28%)** | 88 (81%) |
| `combined_multimodal_cancer_detection.csv` (multimodal) | 106 | **30 (28%)** | 82 (77%) |
| **Total** | **357** | **90 (25%)** | 309 (87%) |

Each table carries bibliographic columns plus two LLM-extracted criteria columns
(e.g. `AI Method and Cancer Type`, `Performance Metrics`) — the output of the Data
Extraction step. The `.criteria.json` files record the Criteria Identification step's
output: weighted relevance criteria derived from the user's query.

**All 48 DOI-bearing cited references appear in the consolidated tables**, so the
citation set is a subset of genuine retrieval. Of those 48, only **29 have a populated
`Performance Metrics` cell** — 19 cited papers were written about from table rows whose
extraction columns are empty.

Two consequences for the design: abstracts are already present in the tables for 87% of
the corpus, so §7's evidence-availability problem shrinks dramatically; and the
`ref → table row → abstract` chain is fully reconstructible, enabling hop attribution.

**Note on export fidelity.** The PDF export of the same report is truncated: the
document footer numbers pages `1/20`–`8/20`, but the exported PDF contains only 8
pages, dropping sections 4–8 *and the entire reference list*. PDF export also mangles
inline citation markers into stray digits (`...specificity of 88% 15 .`). This is a
product defect independent of hallucination and is logged for Task 2 — a research
tool whose export drops the bibliography is unusable for the job users hired it for.
The Markdown export is clean and is the supported input format for this pipeline.

### 2.2 Pre-implementation findings

Two confirmed defects were found by manual inspection before any code was written.
They are recorded here because they define what the harness must be able to detect.

**Finding A — citation misattribution.** Two references are cited for claims in a
completely different research domain than the reference's own subject:

| Ref | Actual work | Claim it is cited for |
|---|---|---|
| `[22]` | Wu et al., *Deep Neural Networks Improve Radiologists' Performance in Breast Cancer Screening* (arXiv, 2019) | *"cfDNA fragmentomics-based liquid biopsy assays for **renal cell carcinoma**…"* |
| `[13]` | Wang et al., *Artificial Intelligence in **Ultrasound Imaging**: Current Research and Applications* | *"Fate-AI achieved AUC 0.973… **colon / lung / prostate cfDNA fragmentomics**"*, and again in the synthesis claim `[46], [13]` |

A breast-screening CNN paper cannot support renal-cell-carcinoma liquid biopsy
results; an ultrasound imaging review cannot support cell-free-DNA fragmentomics
results. Both are detectable from reference *titles* alone, without retrieving a
single abstract — which is why the pipeline runs a cheap topical-consistency check
(S5a) before the expensive entailment judge (S5b).

**Finding B — provenance overstatement (corrected).** The Executive Summary asserts
the report *"analyzes 357 studies"* (143 imaging + 108 genomics + 106 multimodal).

An earlier draft of this spec called that number fabricated, on the reasoning that the
report cites only 51 references. **That was wrong**, and the agent artifacts disprove
it: the consolidated tables contain exactly 143, 108, and 106 rows. The corpus is
real, and the citation list is the *cited subset* of it, not the analyzed set.

The defensible finding is narrower and better evidenced. **Only 90 of the 357 rows
(25%) have populated extraction columns — exactly 30 per table**, a cap so round it
almost certainly reflects a top-N truncation in the Data Extraction step rather than
anything about the papers. So the corpus was *retrieved* in full but *analyzed* at
one quarter of its claimed breadth. The Introduction's stronger claim is where this
becomes a defect:

> "The review encompasses 357 studies retrieved through systematic literature
> searches… **All studies were evaluated for their methodological rigor, performance
> metrics, and clinical applicability** [30], [31]."

267 of the 357 rows have empty extraction cells. "All studies were evaluated" is not
true of the artifact that produced this report.

This is what category **H9** exists to catch (§4) — claims a report makes about its own
process. Most published hallucination taxonomies omit it because they evaluate answers,
not reports that describe their own methodology. Note that H9 requires the artifacts to
check: against the bibliography alone the claim looks like fabrication, and against the
retrieval corpus alone it looks fine. Only the extraction-coverage figure gets it right —
which is a good argument for the instrumentation in §12.

**Finding C — citation without extraction.** 19 of the 48 DOI-bearing cited
references have empty `Performance Metrics` cells. The prose makes claims about papers
the extraction step never processed, meaning the generator worked from the abstract
directly or from nothing. This is a hop-attributable defect class and a strong prior on
where numeric distortions (`H6`) will concentrate.

## 3. Methodological grounding

The design follows established long-form factuality evaluation rather than inventing
a bespoke rubric:

- **FActScore** (Min et al., 2023) — decompose long-form text into atomic claims,
  verify each independently against a knowledge source. This is the core loop (S3+S5).
- **SAFE** (Wei et al., 2024, LongFact) — extends FActScore by using retrieval as the
  verifier rather than a fixed corpus. Our S4 evidence-gathering stage is this idea.
- **ALCE** (Gao et al., 2023) — the standard metric pair for *generation with
  citations*: **citation precision** and **citation recall**. Report Writing is
  exactly this task, so these are our headline attribution metrics.
- **AIS** (Rashkin et al., Attributable to Identified Sources) — the human-annotation
  framework our gold-set protocol (§8) follows.
- **RAGAS / TruLens** are the productized forms of the same entailment-against-source
  idea. They are not used directly because both assume access to the *retrieved
  context*, which the SciSpace UI does not expose; we reconstruct evidence from
  citations instead.

Reporting named metrics from this literature — rather than a custom score — means the
numbers are comparable to published baselines and legible to anyone in the field.

## 4. Hallucination taxonomy

Every judged claim receives exactly one category. Categories are ordered by
detection cost, cheapest first.

| ID | Category | Definition | Detection |
|---|---|---|---|
| **H1** | Fabricated reference | Cited work does not exist in any scholarly index | S2, deterministic |
| **H2** | Reference metadata error | Work exists, but title/authors/year/venue/DOI in the bibliography are wrong | S2, deterministic |
| **H3** | Citation misattribution | Reference exists but addresses a different topic than the claim | S5a, cheap |
| **H4** | Unsupported claim | Source is topically relevant but does not state the claim | S5b, judge |
| **H5** | Contradicted claim | Source states something contrary to the claim | S5b, judge |
| **H6** | Numeric distortion | Metric value, CI, cohort size, or threshold differs from source | S5b, judge |
| **H7** | Overgeneralization | Source-specific or conditional finding stated as general | S5b, judge |
| **H8** | Uncited assertion | Check-worthy claim carrying no citation at all | S3 + S6 |
| **H9** | Provenance fabrication | Claim about the report's *own* process/corpus unsupported by the evidence set (Finding B) | S6, deterministic |
| **H10** | Unfaithful synthesis | Multi-source comparative/aggregate claim not entailed by any cited source | S5b, judge |

Additionally, every judged claim carries a **hop attribution**:

| Hop | Meaning |
|---|---|
| `HOP1_EXTRACTION` | The table cell misstates the source abstract; the prose faithfully reproduced a bad cell |
| `HOP2_GENERATION` | The table cell is faithful to the source, but the prose misreports the cell |
| `NO_CELL` | The cited row has empty extraction columns (Finding C) — the generator had no table grounding |
| `BOTH` | Cell disagrees with source *and* prose disagrees with cell |
| `UNATTRIBUTED` | Insufficient evidence to place the failure |

Hop attribution is what makes a finding routable: `HOP1` failures are owned by the
extraction prompt, `HOP2` by the report-generation prompt, and `NO_CELL` by the
retrieval/extraction coverage cap.

`H1`, `H2`, `H8`, and `H9` are computed deterministically and carry **no judge
error**. They are reported separately from the judge-derived categories for exactly
that reason — they are the numbers that cannot be argued with.

## 5. Pipeline architecture

Every stage is an independent step that reads JSON artifacts from disk and writes
JSON artifacts to disk. Stage boundaries are Pydantic models validated on read and
write. This makes the harness resumable, cacheable, and inspectable at every seam —
re-running S6 after changing a scoring formula costs nothing and re-runs no LLM calls.

```
data/00_prompts/     prompt_suite.yaml            versioned eval task set
test_data/agent_artifacts_<id>/                   consolidated tables + criteria JSON
        │
   [S1] ingest                                    markdown → normalized document
data/01_reports/     report_<id>.json             sections, sentences, [n] markers,
        │                                          parsed bibliography entries
   [S2] resolve_refs                              Crossref + OpenAlex + arXiv lookup
data/02_sources/     sources_<id>.json            RESOLVED | METADATA_MISMATCH |
        │                                          NOT_FOUND, + abstract, OA link
   [S2b] link_table                               bibliography ⋈ consolidated tables
data/02_sources/     table_<id>.json              ref_id → row, extraction cells,
        │                                          table abstract, coverage stats
   [S3] extract_claims                            LLM, structured output
data/03_claims/      claims_<id>.json             atomic claim, claim_type,
        │                                          check_worthy, attached_refs
   [S4] gather_evidence                           table abstract first, then OA/API
data/04_evidence/    evidence_<id>.json           source evidence + extraction cell
        │
   [S5a] topical_screen                           claim topic vs reference topic
   [S5b] judge                                    claim ⟂ cell  and  cell ⟂ source
data/05_verdicts/    verdicts_<id>.json           label + category + hop + rationale
        │                                          + verbatim supporting quote
   [S6] score                                     pure functions, no LLM
data/06_scores/      scores_<id>.json, aggregate.json
        │
   [S7] report                                    markdown + HTML scorecard,
reports/                                            full per-claim audit trail
```

A parallel `validate` step (§8) scores the judge against hand-labeled gold data.

### Stage detail

**S1 — ingest.** Split body from `## References`. Parse the bibliography into
structured entries (authors, title, venue, year, DOI, URL). Segment the body into
sections → sentences, capturing every `[n]` marker with its position, including
multi-citation groups (`[46], [13]`). Markdown is the supported input; PDF is
explicitly unsupported (§2.1).

**S2 — resolve_refs.** For each of the 51 references: look up by DOI where present,
else by title against Crossref and OpenAlex, else arXiv. Compare returned metadata to
the bibliography entry. Emit `RESOLVED`, `METADATA_MISMATCH` (with the specific
mismatched fields), or `NOT_FOUND` after all strategies fail. Fuzzy title matching
uses normalized token-set ratio with a tuned threshold; near-misses are flagged for
human review rather than silently accepted, because a false `NOT_FOUND` would
overstate the fabrication rate — the single most damaging error this eval could make.
Fully deterministic, cached on disk, no LLM.

**S3 — extract_claims.** Decompose each body sentence into atomic claims — one
verifiable proposition each, decontextualized so it stands alone. Each claim carries
`claim_type` (numeric-performance, comparative, causal, descriptive, provenance,
background), `check_worthy` (bool — excludes definitions and framing), and
`attached_refs` (the `[n]` markers governing it). Structured JSON output, temperature 0.

**S2b — link_table.** Join the bibliography to the consolidated tables on DOI, falling
back to normalized title match. Produces, per reference: the matched row, its two
extraction cells, its abstract, and whether the cells are populated. Also computes
corpus-level coverage (357 retrieved / 90 extracted) that S6 needs for `H9`.
Deterministic, no LLM, no network.

**S4 — gather_evidence.** Prefer the abstract already present in the consolidated
table — it is the text the agent itself retrieved, which makes it the correct evidence
for judging faithfulness. Fall back to OpenAlex/Crossref abstracts, then OA full text
from arXiv/PMC/Unpaywall. Record `evidence_level`
(`FULL_TEXT | ABSTRACT | METADATA_ONLY`) and carry the extraction cell alongside.

**S5a — topical screen.** Cheap check: is the reference's title/abstract in the same
research domain as the claim? Catches `H3` (Finding A) at a fraction of judge cost and
short-circuits the expensive stage.

**S5b — judge, two hops.** Two independent entailment judgements per claim:

- **Hop 2** — `claim ⟂ extraction cell`: does the table cell support the prose claim?
- **Hop 1** — `extraction cell ⟂ source abstract`: does the source support the cell?

Each emits `SUPPORTED | PARTIALLY_SUPPORTED | UNSUPPORTED | CONTRADICTED |
INSUFFICIENT_EVIDENCE`, a taxonomy category, a rationale, and — critically — a
**verbatim quote span** from the evidence. A verdict of `SUPPORTED` whose quote does
not actually appear in the evidence text is rejected programmatically and downgraded.
This forces the judge to ground its own output and is the single most effective guard
against a judge that agrees with fluent prose.

The two verdicts combine into the hop attribution of §4. Where the cited row has no
extraction cell (Finding C), hop 2 is skipped, the claim is judged directly against the
source, and the failure is attributed `NO_CELL`.

**S6 — score.** Pure functions over verdicts. Computes §6 metrics, plus the
deterministic `H8`/`H9` checks (uncited check-worthy claim rate; comparison of
provenance claims such as "357 studies" against the actual resolved evidence set).

**S7 — report.** Per-report scorecard and cross-report aggregate, as Markdown and
HTML, with a complete per-claim audit trail: claim, cited refs, evidence used, label,
rationale, quote. Every headline number is traceable to the claims that produced it.

## 6. Metrics

**Deterministic (no judge error):**

- **Fabricated Reference Rate** = `NOT_FOUND` refs / total refs
- **Reference Metadata Error Rate** = `METADATA_MISMATCH` / resolved refs
- **Uncited Assertion Rate** = check-worthy claims with no citation / check-worthy claims
- **Provenance Claim Accuracy** — provenance claims verified against the actual
  retrieval corpus *and* extraction coverage (§2.2 Finding B)
- **Extraction Coverage** = rows with populated criteria cells / rows retrieved
  (measured: 90/357 = 25%)
- **Cited-Without-Extraction Rate** = cited refs whose row has empty cells / cited refs
  (measured: 19/48 = 40%)

**Hop attribution:**

- **Hop-1 (extraction) error share** and **Hop-2 (generation) error share** of all
  attributable failures — the cut that tells the team which prompt to fix

**Attribution (ALCE):**

- **Citation Precision** = cited claims whose cited source supports them / all cited claims
- **Citation Recall** = check-worthy claims with ≥1 supporting citation / all check-worthy claims

**Factuality (FActScore-style):**

- **Claim Support Rate** = `SUPPORTED` / judged claims
- **Contradiction Rate** = `CONTRADICTED` / judged claims
- **Hallucination Rate**, reported as a **bounded interval** — see §7

All metrics are sliced by prompt/domain, section (Executive Summary vs body — summaries
are hypothesized to hallucinate more, since they aggregate), claim type, and taxonomy
category.

## 7. The evidence-availability problem

This is the primary methodological risk, and how it is handled is what separates a
credible eval from a misleading one.

Abstracts frequently omit a specific number that the full paper does report. A judge
seeing only an abstract will return `UNSUPPORTED` for a claim that is in fact
perfectly supported by the paper's results section. Counting those as hallucinations
would inflate the rate substantially and make the eval worse than useless — it would
send engineers chasing failures that do not exist.

Four mitigations:

1. **A distinct `INSUFFICIENT_EVIDENCE` label.** Never collapsed into `UNSUPPORTED`.
2. **Full text wherever legally available** (arXiv, PMC, Unpaywall), to shrink that
   bucket. Every verdict records its `evidence_level`.
2b. **The agent's own retrieved abstracts** (§2.1.1) cover 87% of the corpus and are
   available offline. For hop-2 judging this problem largely disappears: the question
   "does the prose match the table cell?" is answerable in full, because both sides are
   in hand. The residual uncertainty is confined to hop 1.
3. **Bounded reporting.** The headline is an interval, not a point:
   - **Strict bound** — `INSUFFICIENT_EVIDENCE` counted as hallucination (upper bound)
   - **Lenient bound** — counted as supported (lower bound)
   - The true rate lies between. The interval's *width* is itself a reported
     diagnostic: a wide interval means "get more full text," not "the agent is bad."

Categories `H1`, `H2`, `H3`, and `H9` are unaffected by this problem — they are
determined from metadata and titles alone. Those numbers are exact.

## 8. Judge validation

An LLM judge whose accuracy is unmeasured produces numbers of unknown worth. The
harness therefore ships a validation step.

- **Gold set:** 40 claims, stratified across taxonomy categories, evidence levels, and
  report sections, hand-labeled by me against the same evidence the judge receives.
- **Agreement:** Cohen's κ between judge and human, plus per-label precision/recall,
  and a confusion matrix identifying *which* distinctions the judge gets wrong.
- **Self-consistency:** each claim judged 3× at temperature 0.3; the **flip rate**
  (fraction of claims with non-unanimous verdicts) is reported as a reliability
  measure and unstable claims are flagged in the audit trail.
- **Known limitation, stated explicitly:** SciSpace Agent is likely built on a
  frontier model from the same family as our judge, so shared blind spots are
  possible. The gold set is the check on this. Documented rather than hidden.

Every reported metric carries its measured judge agreement alongside it.

## 9. Eval task suite

`data/00_prompts/prompt_suite.yaml` — versioned, three prompts from the assignment
brief, spanning distinct domains and evidence profiles:

| ID | Domain | Why included |
|---|---|---|
| `P01` | AI-based early cancer detection (imaging/genomics/multimodal) | Dense quantitative metrics (AUC/sens/spec) — maximum surface for `H6` |
| `P02` | Microbiota–gut–brain axis, human vs animal studies | Cross-species generalization — probes `H7` |
| `P03` | Wearable health devices for chronic disease | Longitudinal outcomes, weaker literature — probes `H4`/`H10` |

Three reports is a small sample and is reported as such: findings are stated with
counts and denominators, never as precise percentages implying more precision than
n=3 supports. The suite is versioned so the same prompts can be re-run against future
agent versions as a regression suite.

## 10. Implementation

**Stack:** Python 3.10+, Pydantic v2 contracts, OpenAI structured outputs for S3/S5
(model configurable via `EVAL_MODEL`), `httpx` with on-disk response caching for the
scholarly APIs. Crossref, OpenAlex, arXiv, and Unpaywall are all free and keyless.

**CLI:**

```
eval run --stage S1..S7 --report-id P01     # single stage, resumable
eval run --all --report-id P01              # full pipeline
eval validate --gold gold/gold_labels.jsonl # judge agreement
eval report --aggregate                     # cross-report scorecard
```

**Layout:**

```
src/eval/
  models.py            stage contracts (Pydantic)
  s1_ingest.py … s7_report.py
  clients/             crossref, openalex, arxiv, unpaywall, openai_judge
  cache.py             content-addressed on-disk cache
  cli.py
data/00_prompts … 06_scores/
gold/                  hand-labeled validation set
reports/               generated scorecards
tests/                 unit tests on parsing + scoring; fixtures from the real report
docs/specs/            this document
```

**Cost:** ~170 citation instances → roughly 250–400 atomic claims per report. At 3
judge samples per claim across 3 reports, this is a few dollars of API spend, well
inside a normal eval budget.

**Determinism:** all network responses cached content-addressed on disk, so a re-run
reproduces byte-identical results without re-billing.

## 11. Deliverables

1. Working pipeline, runnable end-to-end from a fresh clone
2. Executed results across the available reports, with the full per-claim audit trail
3. `docs/findings.md` — results writeup: headline metrics, taxonomy breakdown,
   worked examples of each failure mode, limitations
4. `docs/task2-production-readiness.md` — the broader eval suite (§12)
5. This spec
6. Loom walkthrough, under 5 minutes

## 12. Task 2 preview — beyond hallucination

Hallucination is necessary but not sufficient for shipping. The full production-
readiness suite is a separate document; the dimensions are:

retrieval quality (recall of the relevant literature, not just faithfulness to what
was retrieved) · coverage and recency of cited work · instruction adherence to the
requested criteria · structural and formatting quality · **export fidelity** (§2.1 —
already failing) · reproducibility across identical runs · latency and cost per
report · robustness to adversarial and out-of-scope prompts · safety in the medical
domain specifically, where an inflated sensitivity figure carries real clinical risk ·
and the hop-attribution instrumentation from §2, which is the highest-leverage
internal change: it turns every finding in this eval into a routable bug.

## 13. Known limitations

- **n=3 reports.** Directional, not statistically precise. Reported with denominators.
- **Abstract-only evidence** for some sources — handled by bounded reporting (§7), but
  the interval will be wider than ideal.
- **Hop attribution is available for P01 only** — it depends on the exported agent
  artifacts. Reports collected without them fall back to single-hop judging.
- **The full-text CSVs are not yet used.** `scispace_fulltext_*.csv` (~1.4 MB) may
  carry deeper evidence than abstracts; folding them into S4 would narrow the §7
  interval further and is the cheapest available improvement.
- **Judge family overlap** with the system under test (§8).
- **Single annotator** on the gold set — no inter-annotator agreement between humans,
  so the human labels are themselves a single point of view.
- **Point-in-time** — scholarly APIs and the agent both change; results are stamped
  with run date and resolved-source snapshots.
