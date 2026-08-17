# Hallucination Evals for SciSpace Agent — Complete Summary

**Reference document** · 2026-08-17 · Hemant Bangar

One place covering the whole thing: what was built, what it measured, every assumption
it rests on, what the judge reliability work found, and what is not done.

---

## 1. What was built

A pipeline that measures whether SciSpace Agent's Report Writing output says things its
cited sources actually support — and, critically, that reports how much of its own
answer can be trusted.

**Scale of the work:** 12 commits · 94 tests · 2 full runs · 700 atomic claims ·
924 judgements · a 39-claim hand-labelled gold set.

**Deliverables**

| Artifact | What it is |
|---|---|
| `docs/specs/…-design.md` | Design spec: taxonomy, metrics, methodology |
| `docs/plans/…-pipeline.md` | Implementation plan, TDD, 10 tasks |
| `docs/findings.md` | Results, sorted by confidence |
| `docs/task2-production-readiness.md` | Task 2 — the wider eval suite |
| `src/halleval/` | The pipeline |
| `runs/001-P01`, `runs/002-P01` | Immutable run snapshots with full provenance |
| `gold/gold_labels.jsonl` | Hand-labelled validation set |
| Dashboard (`:8787`) / Docs (`:8765`) | Two separate surfaces: run data, and prose |

---

## 2. The system under test

Per the assignment brief, the agent generates a report in five steps:

```
Literature Retrieval → Consolidated Paper Table → Criteria Identification
      → Data Extraction (paper → table cell) → Report Generation (table → prose)
```

That is a **two-hop grounding chain**: a hallucination originates either in extraction
(the cell misstates the paper) or in generation (the prose misstates the cell). These
have different owners and different fixes.

**Input evaluated:** `P01`, the brief's first sample query — AI-based early cancer
detection across imaging, genomics, and multimodal approaches.

| Property | Value |
|---|---|
| Format | Markdown export (PDF export is truncated — see §7) |
| Inline citation markers | 169 |
| Distinct references | 51 (bibliography complete, `[1]`–`[51]`) |
| References with DOI | 48 |
| Body sentences | 183 |
| Agent artifacts | 21 files, 3.2 MB — retrieval CSVs, 3 consolidated tables, criteria JSON |

---

## 3. The pipeline

```
data/00_prompts/prompt_suite.yaml          versioned eval task set
test_data/                                 report .md + agent artifacts
      │
 [S1] ingest          → 01_reports/    markdown → sections, sentences, [n] markers, bibliography
 [S2] resolve_refs    → 02_sources/    Crossref + OpenAlex + arXiv     ← deterministic, no LLM
 [S2b] link_table                      bibliography ⋈ the agent's own paper tables
 [S3] extract_claims  → 03_claims/     atomic claims + type + check-worthiness   (gpt-5-mini)
 [S4] gather_evidence → 04_evidence/   abstracts + evidence level
 [S5a] topical_screen                  same research domain?            (gpt-5-mini)
 [S5b] judge          → 05_verdicts/   entailment + category + verbatim quote  (gpt-5)
 [S6] score           → 06_scores/     pure functions                   ← deterministic, no LLM
 [S7] report          → reports/       scorecard + per-claim audit trail
      │
 snapshot             → runs/<id>/     immutable, with git SHA + config + input hash
```

Every stage validates against Pydantic contracts on read and write. Every network and
LLM response is cached content-addressed on disk, so a re-run replays byte-identically
without re-billing.

**Volume through the pipeline:** 183 sentences → 700 atomic claims → 680 check-worthy →
499 cited claims → 924 verdict rows (743 judged pairs + 181 uncited).

---

## 4. Design decisions, and why

**Metrics come from the literature, not a bespoke rubric.** FActScore (atomic claim
decomposition), SAFE (retrieval as verifier), ALCE (citation precision/recall). The
numbers are comparable to published baselines and legible to anyone in the field.

**Findings are tiered by how much judge error they carry.** Deterministic checks
(reference resolution, coverage, uncited rate) are reported separately from
judge-derived ones. This turned out to matter enormously — see §6.

**The scoring unit is the claim, not the (claim × citation) pair.** A sentence citing
four papers asserts they *collectively* support it; per-pair scoring punished one
assertion up to four times. Worth 13 points on the headline.

**"Hallucination rate" was split into three metrics.** Collapsing them conflated *the
source says otherwise* (4%) with *we could not confirm this from an abstract* (55–74%).
A single number invited exactly one reading, and that reading was false.

**Per-stage models.** Extraction and screening on `gpt-5-mini`, judging on `gpt-5` —
capability budget where judge error hurts. **This assumption was later falsified** (§6).

**The quote-grounding gate.** A judge returning SUPPORTED must supply a span copied
verbatim from the evidence; if it is not literally present the verdict is rejected and
downgraded. Intended to stop the judge rubber-stamping fluent prose. **This also
backfired** (§6).

**Full-text fetching disabled.** An audit found 8 of 10 successful fetches were junk —
PDF binary, JS redirect stubs, page chrome. Judging claims against `%PDF-1.4` headers
produced confident hallucination verdicts against nothing.

---

## 5. Results

### Tier 1 — Fabrication signals (deterministic parts carry no judge error)

| Metric | Value | Judge error? |
|---|---|---|
| **Fabricated references** | **0 / 51 = 0.0%** | no |
| Reference metadata errors | 3.9% (2 refs, both preprint/journal date drift) | no |
| Direct contradiction | 4.2% (gpt-5) / 3.8% (gpt-4.1) | yes |

No invented papers, no invented DOIs. All 48 DOI-bearing citations appear as rows in the
agent's own retrieval tables. **This is a genuine pass on the failure mode that matters
most.**

### Tier 2 — Citation integrity

| Metric | Value |
|---|---|
| Citation misattribution | **16.4%** (identical across both judges) |
| Uncited assertions | **26.6%** (181 of 680 check-worthy claims) |
| Citation precision (ALCE) | 26.5% (gpt-5) / 42.9% (gpt-4.1) |

Four misattributions confirmed by hand, verifiable from titles alone:

| Ref | What it actually is | Cited for |
|---|---|---|
| `[22]` | Wu et al., *DNNs Improve Radiologists' Performance in Breast Cancer Screening* | cfDNA liquid biopsy for **renal cell carcinoma** |
| `[13]` | Wang et al., *AI in **Ultrasound Imaging*** | Fate-AI **cfDNA fragmentomics**, colon/lung/prostate |
| `[15]` | *Automated Breast Cancer Detection in Digital Mammograms* | **blood cancer** on the BIOBANK dataset |
| `[4]` | *Deep learning in **breast and cervical** cancer detection* | multimodal integration of **genomic** data |

### Tier 3 — Verification coverage (**not** a fabrication measure)

| | gpt-5 | gpt-4.1 |
|---|---|---|
| Unverified citation rate | 55.3% – 73.5% | 37.7% – 57.1% |

Claim outcomes over 499 cited claims:

| Outcome | gpt-5 | gpt-4.1 | Meaning |
|---|---|---|---|
| VERIFIED | 132 | 214 | a cited source states the claim |
| UNVERIFIED | 187 | 103 | on-topic sources, none state it |
| NO_EVIDENCE | 91 | 97 | no usable evidence obtainable |
| MISATTRIBUTED | 82 | 82 | every citation is on a different subject |
| CONTRADICTED | 7 | 3 | a cited source states the opposite |

### The coverage finding (deterministic, and the one to lead with)

The report's Introduction states:

> "The review encompasses 357 studies… **All studies were evaluated for their
> methodological rigor, performance metrics, and clinical applicability** [30], [31]."

| | Count |
|---|---|
| Rows in the consolidated tables | **357** — the claim is true |
| Rows with populated extraction cells | **90 (25%)** — exactly 30 per table |
| Cited refs whose row has no extraction | 18 of 48 |

357 papers were *retrieved*; 90 were *analyzed*. The 30-per-table cap is a top-N
truncation, not a property of the papers. **"All studies were evaluated" is false.**

Note the methodological point: judged against the bibliography (51) the "357" claim looks
like fabrication; judged against the corpus it looks fine. Only the extraction-coverage
figure gets it right — which is why the agent's artifacts were essential.

### By claim type (the most informative cut)

| Claim type | n | Support (gpt-5) | Support (gpt-4.1) |
|---|---|---|---|
| NUMERIC_PERFORMANCE | 249 | 32.5% | 50.6% |
| CAUSAL | 204 | 9.8% | 20.6% |
| DESCRIPTIVE | 203 | 17.2% | 32.5% |
| COMPARATIVE | 73 | 15.1% | 21.9% |
| PROVENANCE | 14 | 0.0% | 0.0% |

CAUSAL claims fail most because most are **editorial framing** — *"interpretability is
critical for clinical adoption"*, *"clinical trials should evaluate quality of life"*.
No paper states these. Counting them as hallucination is wrong; the real (smaller) defect
is that the report **attaches citations to opinions**, lending them borrowed authority.

---

## 6. Judge reliability — the central result

### What was done

An LLM-as-judge eval whose judge is never checked is an uncalibrated instrument. I built a
stratified 39-claim gold set, labelled it blind (judge verdicts written to a separate file
so labelling could not anchor to them), and measured Cohen's κ.

**κ, not raw agreement**, because both labellers draw from a skewed distribution and
would agree often by chance:

```
Po (observed) = 0.450       18/40 matched
Pe (chance)   = 0.341       from the label frequencies
κ = (Po − Pe)/(1 − Pe) = 0.165
```

34 of those 45 points were free. Landis–Koch: 0–0.2 slight · 0.2–0.4 fair ·
0.4–0.6 moderate · 0.6–0.8 substantial.

### The result: both judges fail

| Run | Judge | 5-way accuracy | 5-way κ | κ (supported y/n) |
|---|---|---|---|---|
| `001-P01` | `gpt-5` | 45.0% | **+0.165** | +0.412 |
| `002-P01` | `gpt-4.1` | 42.5% | **+0.277** | **+0.529** |

**The 0.6 gate was pre-committed.** It was written into the implementation plan
(committed 12:29) and the validation results arrived at 13:46 — 85 minutes later, both
in git. Pre-registration exists so the threshold is set by someone who does not yet know
the answer; without it, κ=0.165 invites *"low, but the binary is 0.41, and n is small,
probably fine."*

**Consequences:** Tier 1's deterministic metrics stand. **Every Tier 2 and Tier 3 number
is provisional.**

### Two assumptions this falsified

**Model routing was wrong.** I sent judging to `gpt-5` on the theory that the stronger
model belongs on the quality-critical stage. `gpt-4.1` agrees with human labels better on
every measure. Untested when made; testing reversed it.

**The quote-grounding gate backfired.** Requiring a verbatim span for SUPPORTED while
UNSUPPORTED needed nothing created an **asymmetric cost** that biased the judge toward
failure verdicts — gpt-5 said UNSUPPORTED 24 times where a human said 18.

### Fixing the judge: diagnosed → patched → measured

Diagnosis from the disagreements: `gpt-5` was **hyper-literal**, demanding restatement
rather than entailment ("*describes a liquid biopsy using blood … but does not state that
the sample collection is non-invasive*"). `gpt-4.1` called CONTRADICTED on mere absence.

Prompt v2: entailment framed explicitly against word-matching, worked inference examples,
a **symmetric** quote requirement, and an explicit rule that absence is never contradiction.

| Config | 5-way accuracy | 5-way κ |
|---|---|---|
| `gpt-5` + v1 | 45.0% | +0.165 |
| **`gpt-5` + v2** | **54.1%** | **+0.369** |
| `gpt-4.1` + v1 | 42.5% | +0.277 |
| `gpt-4.1` + v2 | 32.4% | +0.131 |

gpt-5 more than doubled (UNSUPPORTED 24 → 13). **gpt-4.1 got worse.** The same prompt
change helps one model and harms another: a judge prompt is a prompt×model pair.

**A trap recorded deliberately:** I tuned against my only gold set and measured on that
same set. With n=37, ±0.1 κ is plausibly noise. A dev/test split is the prerequisite for
any further prompt work.

**Note:** runs `001`/`002` used prompt v1. v2 is committed and measured but no full run
uses it.

---

## 7. Every assumption this rests on

**About the input**

1. One report, one domain (oncology), one prompt. **n=1.** Cannot separate agent
   behavior from topic behavior.
2. Markdown export is faithful. The **PDF export is not** — it truncates at 8 of 20 pages,
   dropping sections 4–8 and the entire reference list, and mangles citation markers into
   stray digits. Logged as a Task 2 blocker.
3. The agent artifacts correspond to this report run.

**About evidence**

4. **An abstract is an adequate proxy for a paper.** It is not — abstracts carry perhaps
   5–10% of a paper's factual content. 50 of 51 references were judged on abstracts alone
   (median 1,465 chars). This is the single largest limitation and drives the entire
   UNVERIFIED bucket.
5. Crossref/OpenAlex metadata is authoritative for reference existence.
6. The agent's own table abstracts are the right evidence for a faithfulness question
   (they are what it actually retrieved).

**About claim extraction**

7. Sentences decompose cleanly into atomic claims.
8. **Every claim inherits all of its sentence's citations.** We cannot tell which
   citation was *meant* for which claim. Claim-level roll-up mitigates but does not fix
   this.
9. `check_worthy` is correctly calibrated. **It is not** — only 20 of 700 claims were
   marked BACKGROUND, so editorial statements pollute the denominators (§5).

**About judging**

10. The judge approximates a careful human. **Falsified** — κ = 0.17–0.28.
11. Judge and system under test do not share blind spots. Unverified; SciSpace Agent is
    likely built on a frontier model of the same family.
12. The gold set is a valid reference. **Weakly** — 39 claims, one annotator, and that
    annotator is the pipeline's author. A floor on judge error, not a measurement.

**About scoring**

13. A claim is verified if *any* cited source supports it.
14. `INSUFFICIENT_EVIDENCE` is never counted as a hallucination.
15. The topical screen's 122 misattribution flags are indicative rather than exact.

---

## 8. Bugs found in my own pipeline

Every one of these was caught by auditing results before reporting them, and each would
have inflated the published number:

| Bug | Effect if unfixed |
|---|---|
| Years parsed from page ranges (`pp. 2089–2125`) | ~8% metadata error rate that was entirely mine |
| Years parsed from DOI strings (`10.1016/S1470-2045`) | same |
| Title-search matching the wrong paper for `[22]` | agent blamed for our lookup failure |
| Judge reading raw PDF binary (6 of 16 "full texts") | confident UNSUPPORTED verdicts against `%PDF-1.4` |
| Judge reading HTML page chrome (8 of 10 fetches) | same, against nav/JS/CSS |
| Topical screen firing on generic discussion claims | 128 false misattributions |
| Gold labelling sheet truncating evidence at 1,500 chars | κ understated at 0.10; 6 labels corrected |

The first complete run reported **50.5% – 83.8%**. It was wrong.

---

## 9. What I would and would not say to the team

**Would say, with confidence:**

> SciSpace Agent fabricated no references on this report — 0 of 51 — and made no
> material citation metadata errors. It has a confirmed citation-misattribution problem
> (four verified by hand). It leaves 27% of check-worthy claims uncited. And it claims to
> have evaluated all 357 retrieved studies when its extraction step processed 90.

**Would not say:**

> Any statement that ~half the report is invented, false, or unreliable. Direct
> contradictions run at ~4%. The 55–74% figure is a ceiling on what remains *unchecked*,
> dominated by our reading abstracts rather than papers — and it comes from a judge that
> fails its own validation gate.

---

## 10. What is not done

**Improvements** (scope and precision — none is a missing step):

- **n=3.** P02 (microbiota-gut-brain) and P03 (wearables) are configured and will run
  unchanged once collected.
- **Adversarial / thin-literature prompts.** Everything here measures the agent
  well-fed. Hallucination peaks when the corpus is thin, and that regime is untested.
  This is the biggest conceptual gap.
- **Baselines.** Is 16.4% misattribution good or bad? Nothing anchors it — not Elicit,
  not Consensus, not a human-written review scored by the same harness.
- **Hop attribution.** `s2b_link_table.py` reconstructs `claim → table cell → source`;
  the two-pass judge is specified but unwired. Converts "the agent hallucinates X%" into
  "the extraction prompt drops numeric context in N% of rows" — a bug with an owner.
- **Full-text extraction** via GROBID/trafilatura, which would dissolve much of the
  UNVERIFIED bucket rather than arbitrate it better.
- **Severity weighting** — a wrong sensitivity in an oncology report is not a wrong
  publication year.

**The one thing gating everything else:**

- **A larger gold set with a dev/test split, labelled by an independent annotator.**
  Until then, Tier 2 and Tier 3 cannot be quoted, and further prompt tuning is fitting
  to noise.

---

## 11. Reproducing

```bash
cp .env.example .env                                   # add OPENAI_API_KEY
python -m pytest tests/ -q                             # 94 tests, no key needed
PYTHONPATH=src python3 -m halleval.cli run --report-id P01 --all
PYTHONPATH=src python3 -m halleval.cli runs            # list runs
PYTHONPATH=src python3 -m halleval.cli validate --report-id P01

python3 tools/serve_dashboard.py    # http://localhost:8787  runs, metrics, claims
python3 tools/serve_docs.py         # http://localhost:8765  spec, plan, findings
```
