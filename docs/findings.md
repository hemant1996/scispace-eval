# Hallucination Evals — SciSpace Agent Report Writing

**Findings** · 2026-08-17 · Hemant Bangar

Report evaluated: `P01` — *"AI-based early cancer detection methods, comparing
performance across imaging, genomics, and multimodal approaches using metrics like
AUC, sensitivity, and specificity"* (the first sample query from the brief).

Pipeline: `S1 ingest → S2 resolve_refs → S2b link_table → S3 extract_claims →
S4 gather_evidence → S5 judge → S6 score → S7 report`.
Judge `gpt-5`, extraction and screening `gpt-5-mini`, all responses cached on disk.

---

## The headline, stated honestly

**I cannot give you a single trustworthy hallucination rate from one report, and I
think claiming one would be the wrong output for this exercise.** What I can give you
is a set of findings sorted by how much confidence each deserves.

The pipeline reports **60.6% – 80.2%** as a bounded interval. That number is real in
the sense that it is what the harness computes, and I would not put it in front of
your team without the four paragraphs that follow it. Sections 1 and 2 below are the
findings I would defend in a design review. Section 3 is the number I would not.

---

## 1. Findings that carry no judge error

These come from deterministic checks against external indexes and against the agent's
own artifacts. There is no LLM in the path, so there is nothing to argue about except
the method itself.

### 1.1 Reference integrity is clean — this is a real pass

| Status | Count |
|---|---|
| `RESOLVED` against Crossref/OpenAlex | 48 |
| `METADATA_MISMATCH` | 2 |
| `AMBIGUOUS` (our lookup limitation, not the agent's) | 1 |
| **`NOT_FOUND` — fabricated** | **0** |

**Fabricated reference rate: 0 / 51.** No invented papers, no invented DOIs. This is
the failure mode that produces headlines — the *Mata v. Avianca* class — and SciSpace
Agent does not exhibit it on this report. The citation set is drawn from genuine
retrieval, which the agent artifacts independently confirm: all 48 DOI-bearing
references appear as rows in the consolidated tables.

The 2 metadata mismatches are both benign preprint/journal date drift (`[12]`
arXiv 2017 cited as 2022; `[42]` arXiv 2019 vs *Media* 2021, where the report cites the
preprint date). `[22]` has no DOI and an IEEE URL, so our title search matched a
different 2006 paper; the real Wu et al. 2019 exists. **Material metadata errors: 0.**

Getting to this number required hand-verifying every non-`RESOLVED` case, which caught
three bugs in *my* code — years parsed out of page ranges (`pp. 2089–2125`) and DOI
strings (`10.1016/S1470-2045`), and a wrong-paper title match. Without that pass I
would have reported a ~8% metadata error rate that was entirely my own.

### 1.2 The report overstates its own analytical coverage

The agent artifacts make this checkable. The three consolidated tables hold
**357 rows** — exactly matching the report's claim to analyze "357 studies"
(143 imaging + 108 genomics + 106 multimodal). **That claim is true**, and an earlier
draft of my spec wrongly called it a fabrication by checking it against the 51-item
bibliography instead of the retrieval corpus.

What is *not* true is the Introduction's stronger claim:

> "The review encompasses 357 studies retrieved through systematic literature
> searches… **All studies were evaluated for their methodological rigor, performance
> metrics, and clinical applicability** [30], [31]."

**Only 90 of 357 rows (25%) have populated extraction cells — exactly 30 per table.**
A cap that round is a top-N truncation in the Data Extraction step, not a property of
the papers. 267 rows were retrieved and never analyzed.

This is the finding I would lead with in a product review. It is deterministic, it is
unambiguous, and it points at a specific fixable component. It also illustrates why
the eval needs the agent's artifacts: judged against the bibliography the claim looks
fabricated, judged against the corpus it looks fine, and only the extraction-coverage
figure gets it right.

### 1.3 Citation coverage gaps

- **Uncited assertion rate: 26.6%.** 181 of 680 check-worthy claims carry no citation
  at all, in a product whose value proposition is grounded, citable output.
- **18 of 48 cited references have empty extraction cells.** The prose makes claims
  about papers the extraction step never processed, so the generator was working from
  the abstract or from nothing. This is a strong prior on where numeric distortion
  concentrates.

---

## 2. Findings I verified by hand

### 2.1 Citation misattribution is real and confirmed

These were found by inspection before any code was written, and each is verifiable
from the reference titles alone:

| Ref | What the paper actually is | What it is cited for |
|---|---|---|
| `[22]` | Wu et al., *Deep Neural Networks Improve Radiologists' Performance in Breast Cancer Screening* | *"cfDNA fragmentomics-based liquid biopsy assays for **renal cell carcinoma**"* |
| `[13]` | Wang et al., *Artificial Intelligence in **Ultrasound Imaging*** | *"Fate-AI achieved AUC 0.973 … **colon/lung/prostate cfDNA fragmentomics**"* |
| `[15]` | *Automated Breast Cancer Detection in Digital Mammograms* | *"**blood cancer** detection on the BIOBANK dataset"* |
| `[4]` | *Deep learning in image-based **breast and cervical** cancer detection* | *"Multimodal approaches integrate individual-level **genomic** data"* |

A breast-imaging CNN paper cannot report renal cfDNA results; an ultrasound review
cannot report fragmentomics. These are unambiguous.

The automated screen flags **122 claim–citation pairs** as misattribution across 29
references. I would treat the count as indicative rather than exact — see §3.2 — but
the failure mode itself is confirmed by hand and is the most damaging one found, because
a misattributed citation is *invisible to a reader who trusts the citation*.

### 2.2 The Data Extraction cap propagates into the prose

Combining §1.2 and §1.3: the extraction step processes 30 papers per domain, the report
cites 51 papers, and 18 of those cited papers have no extracted data. The generator is
therefore writing about papers whose structured representation is empty. This is the
mechanism behind a large share of the unsupported claims, and it is a **retrieval and
extraction coverage problem, not a language-model problem** — which makes it far more
tractable to fix.

---

## 3. The number I would not defend, and why

The pipeline reports a **60.6% – 80.2%** hallucination interval, with claim support at
18.3% and ALCE citation precision at 24.4%. I do not believe the true rate is that high,
for three documented reasons.

### 3.1 A large share of "unsupported" claims are editorial, not factual

Slicing by claim type is the most informative cut in the eval:

| Claim type | n | Support rate | Hallucination (lenient – strict) |
|---|---|---|---|
| NUMERIC_PERFORMANCE | 249 | 32.5% | 42.2% – 67.5% |
| CAUSAL | 204 | 9.8% | 79.9% – 90.2% |
| DESCRIPTIVE | 203 | 17.2% | 67.0% – 82.8% |
| COMPARATIVE | 73 | 15.1% | 60.3% – 84.9% |
| PROVENANCE | 14 | 0.0% | 14.3% – 100.0% |

CAUSAL claims fail at 80–90%. Reading them explains why:

- *"Interpretability is critical for clinical adoption."*
- *"Clinical trials should evaluate impact on patient quality of life."*
- *"Standardized protocols will facilitate comparison across studies."*

These are **recommendations and framing**, not factual assertions. No specific paper
"states" them, so the judge correctly returns `UNSUPPORTED` — but counting them as
hallucinations is wrong. The real defect is subtler and worth reporting on its own
terms: **the report attaches citations to generic editorial statements**, which is a
citation-integrity problem (it lends borrowed authority to opinion) but not fabrication.

My claim extractor marked only 20 of 700 claims as `BACKGROUND`. That threshold is too
permissive and is the single biggest correction I would make next.

### 3.2 Swapping the judge moves the headline by 15 points

This is the strongest evidence that the number is not yet quotable, and it is
measured rather than argued.

Run `002-P01` re-judged the **identical claims against the identical evidence**, changing
only the judge model. Nothing about the report differed. Results:

| Run | Judge | Hallucination interval |
|---|---|---|
| `001-P01` | `gpt-5` | 60.6% – 80.2% |
| `002-P01` | `gpt-4.1` | 45.4% – 66.4% |

**The lower bound moves 15.2 points on judge choice alone.**

Agreement over 921 paired verdicts:

| Measure | Value |
|---|---|
| Raw agreement (5-way) | 74.6% |
| **Cohen's κ (5-way)** | **0.560** |
| Raw agreement (hallucination yes/no) | 84.3% |
| **Cohen's κ (hallucination yes/no)** | **0.670** |

κ = 0.56 is "moderate" on the Landis–Koch scale and **below the 0.6 gate I set in the
implementation plan before seeing any results**. By my own pre-committed criterion, the
claim-level metrics are not yet trustworthy enough to quote as headline numbers.

The disagreements are systematic rather than random, which is diagnostic:

| `gpt-5` said | `gpt-4.1` said | n |
|---|---|---|
| UNSUPPORTED | PARTIALLY_SUPPORTED | 59 |
| UNSUPPORTED | INSUFFICIENT_EVIDENCE | 47 |
| PARTIALLY_SUPPORTED | SUPPORTED | 30 |
| INSUFFICIENT_EVIDENCE | SUPPORTED | 27 |

Every large disagreement runs the same direction: **`gpt-5` is systematically stricter.**
It is not that the two judges disagree about *which* claims are problematic — the binary
κ of 0.67 says they largely agree on that — but about *how much credit* partial evidence
deserves. Which is exactly the judgement call §3.1 and §3.3 say is being made badly.

This substitutes for, but does not replace, a human gold set: it bounds judge *variance*,
not judge *accuracy*. Two models can agree and both be wrong.

### 3.3 Abstract-only evidence inflates the lower bound

I hand-adjudicated a random sample of 12 verdicts against their evidence:

| Adjudication | Count |
|---|---|
| Agree with judge | 7 |
| Editorial claim, technically `UNSUPPORTED` but not a hallucination | 3 |
| Judge error — should be `INSUFFICIENT_EVIDENCE`, not `UNSUPPORTED` | 2 |

The judge errors are the same shape. Example: *"For CBIS-DDSM digitized film
mammograms, four-model averaging achieved specificity of 80.1%"* cited to `[12]`, which
is precisely the end-to-end mammography paper that reports that experiment. The figure
lives in the results table, not the abstract. The judge was instructed to return
`INSUFFICIENT_EVIDENCE` in exactly this case and returned `UNSUPPORTED` instead.

Since **50 of 51 references were judged on abstracts only**, this failure mode is
systematic, and it pushes the *lenient* bound upward — the bound that was supposed to be
conservative. On the sampled rate, roughly 2/12 of `UNSUPPORTED` verdicts are
misclassified this way.

### 3.4 Sentence-level citation inheritance inflates the denominator

Every atomic claim inherits **all** citations from its source sentence. A sentence with
4 claims and 2 citations produces 8 judge jobs, and several pair a claim with a citation
that was never meant for it. 700 claims became 924 judge jobs this way. Correct
attribution requires claim-level citation attachment, which is a harder extraction
problem and is not solved here.

### What I would state instead

> On one report, SciSpace Agent fabricated no references and made no material citation
> metadata errors. It has a confirmed citation-misattribution problem, it cites papers
> its own extraction step never processed, it leaves 27% of check-worthy claims uncited,
> and it claims to have evaluated all 357 retrieved studies when it extracted data from
> 90. Claim-level grounding is measurably weak — support for specific numeric claims is
> 32.5% on abstract-only evidence — but the precise hallucination rate is not
> established by this run. Swapping the judge model moves it 15 points (κ = 0.56,
> below our own 0.6 ship gate), so it needs the corrections in §3 plus a human-labelled
> gold set before it should be quoted as a single figure.

---

## 4. What is missing

**A human gold set is still the significant gap.** The cross-model run in §3.2 gives a
measured error bar on judge *variance* (κ = 0.56), which is real and pre-committed
against — but it does not establish judge *accuracy*. Two models can agree and both be
wrong. The design calls for a 40-claim hand-labelled gold set, and that is not done. The sampler is built (`tools/make_gold_template.py`, stratified, with the
judge's answers written to a separate file so labelling is not anchored) and
`halleval validate` will compute κ, per-label precision/recall, and a confusion matrix
the moment labels exist. My 12-verdict adjudication in §3.2 is a stand-in, not a
substitute: it is one annotator, one sample, and I am also the pipeline's author.

**One report is n=1.** P02 (microbiota-gut-brain) and P03 (wearables) are configured in
`data/00_prompts/prompt_suite.yaml` and will run unchanged once collected. Every number
above describes one report in one domain.

**Hop attribution is built but not run.** `s2b_link_table.py` reconstructs
`claim → table cell → source abstract`, which would separate extraction errors from
generation errors and make each finding routable to a specific prompt. The two-pass
judge is specified in the design and is the highest-value next increment.

**Full-text verification is disabled.** An audit found 8 of 10 successful fetches were
junk — PDF binary, JS redirect stubs, page chrome — so claims were being judged against
`%PDF-1.4` headers. Rejecting that was the right call, but it means everything is
abstract-limited (§3.2). Real extraction needs GROBID or trafilatura.

---

## 5. Process note

The first complete run reported **50.5% – 83.8%**. I audited samples before reporting
it and found three bugs in my own pipeline: PDF binary being judged as evidence, HTML
page chrome being judged as evidence, and a topical screen firing on generic discussion
claims. Fixing them moved the number, and re-auditing found the further problems in §3.

A hallucination eval is itself a measurement instrument, and an uncalibrated instrument
reporting a scary number is worse than no instrument — it sends engineers chasing
failures that do not exist. The deterministic findings in §1 are stated with confidence
precisely because they were verified by hand; the judge-derived numbers in §3 are hedged
for the same reason.

---

## Runs

| Run | Judge | Claims | Judged | Fabricated refs | Hallucination |
|---|---|---|---|---|---|
| `001-P01` | `gpt-5` | 700 | 743 | 0.0% | 60.6% – 80.2% |
| `002-P01` | `gpt-4.1` | 700 | 743 | 0.0% | 45.4% – 66.4% |

Both frozen under `runs/` with full provenance — git SHA, per-stage model, input file
hash, thresholds. Browse them, drill into any claim, and see the judge-reliability
comparison at **http://localhost:8787** (`python3 tools/serve_dashboard.py`).

Note that the deterministic findings in §1 are **identical across both runs**, which is
the point of separating them: no judge, no variance.

## Reproducing

```bash
cp .env.example .env          # add OPENAI_API_KEY
python -m pytest tests/ -q    # 84 tests
PYTHONPATH=src python3 -m halleval.cli run --report-id P01 --all
open reports/scorecard_P01.md
```

Full per-claim audit trail — every claim, its citation, the evidence, the verdict, and
the judge's reasoning — is in `reports/scorecard_P01.md`. Every number above traces to
a claim in that file.
