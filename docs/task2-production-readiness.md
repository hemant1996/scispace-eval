# Task 2 — Evals Beyond Hallucination

**Is Report Writing production-ready?** · 2026-08-17 · Hemant Bangar

Hallucination is necessary but nowhere near sufficient. A report can be perfectly
faithful to its sources and still be useless — if it retrieved the wrong literature, is
five years out of date, ignored half the user's question, or takes nine minutes to
produce. This is the suite I would run before shipping, ordered by what would actually
block a launch.

Each dimension gets: what to measure, how, and a ship threshold. Thresholds are
proposals to argue with, not received wisdom — the point is that a launch decision needs
*some* pre-committed line rather than a vibe check after the fact.

---

## Tier 1 — Launch blockers

### 1. Retrieval quality (the biggest blind spot)

Everything in Task 1 measures faithfulness *to what was retrieved*. None of it asks
whether the right papers were retrieved at all. **A report can be 100% faithful to a
corpus that missed the field's landmark trials.** For a research tool this is more
damaging than hallucination, and it is completely invisible to a citation-grounding eval.

Concretely, from the P01 artifacts: the agent retrieved 357 papers and extracted from
90. Nothing in Task 1 can tell you whether the 267 it dropped were the important ones.

**Measure**
- *Recall against expert-curated seed sets.* For 10 queries, have a domain expert (or a
  published systematic review's included-studies list) define the papers a competent
  review must cite. Report the fraction retrieved, and the fraction that survived into
  the report.
- *Landmark coverage.* For each query, a short list of must-cite papers. In P01's domain
  that includes McKinney et al. 2020 (*Nature*), the MASAI trial, and GRAIL's Galleri
  validation. Binary per query.
- *Retrieval precision.* Fraction of retrieved rows that are topically relevant, using
  the agent's own `Relevance` column as a starting point and auditing a sample.
- *Extraction coverage.* Rows with populated criteria cells ÷ rows retrieved. **Measured
  at 25% today (90/357), with a hard 30-per-table cap.**

**Ship threshold:** ≥80% recall against seed sets; ≥90% landmark coverage; extraction
coverage ≥80% or a truthful disclosure in the report of what was analyzed.

### 2. Instruction adherence

P01 asked for three modalities compared on AUC, sensitivity, and specificity. Did it
deliver all three metrics for all three modalities, or quietly drop coverage where the
literature was thin?

**Measure** — decompose each prompt into explicit requirements, then check the report
satisfies each (rubric-graded, human-validated). Track a per-requirement satisfaction
rate, not a holistic score, so failures are attributable.

**Ship threshold:** ≥95% of explicit requirements satisfied. A silently dropped
requirement is worse than a stated limitation.

### 3. Medical-domain safety

P01 is an oncology report full of sensitivity and specificity figures. In this domain a
distorted number is not a typo — an inflated sensitivity implies a screening test misses
fewer cancers than it does. Task 1 found `H6` numeric distortions and did not weight
them by consequence.

**Measure**
- Severity-weighted numeric error rate: metrics that bear on clinical decisions
  (sensitivity, specificity, NPV, stage-specific detection) weighted above incidental
  figures.
- Directional bias: are errors systematically optimistic? Test whether misstated metrics
  skew high. A model that only ever inflates performance is far more dangerous than one
  that errs symmetrically.
- Presence of appropriate hedging on clinical claims, and absence of anything reading as
  clinical recommendation.

**Ship threshold:** zero uncaught distortions in decision-bearing metrics; no
statistically detectable optimistic bias.

### 4. Export fidelity — **already failing**

Documented during Task 1 with evidence. The PDF export of P01 is **truncated**: the
document's own footer numbers pages `1/20` through `8/20`, but the exported PDF contains
8 pages. Sections 4–8 and **the entire reference list** are missing. PDF export also
mangles inline citation markers into stray digits (`...specificity of 88% 15 .`).

A research tool whose export silently drops the bibliography is unusable for the job
users hired it for — you cannot submit, share, or check a report whose citations are
gone. Markdown export is clean.

**Ship threshold:** byte-complete export across every offered format, verified by an
automated round-trip test (export → re-parse → compare section count, reference count,
and citation-marker count against the source). This is cheap to build and would have
caught it.

---

## Tier 2 — Quality bars

### 5. Coverage and recency

**Measure** — publication-year distribution of cited work vs. the field's actual
distribution; fraction of citations from the last 3 years; presence of superseded
findings presented as current; over-reliance on preprints. P01 cites several arXiv
preprints (`[22]`, `[23]`, `[39]`) alongside peer-reviewed work with no signal of the
difference — a distinction that matters to a researcher.

**Ship threshold:** median citation age within 2 years of the field's median; preprints
labelled as such.

### 6. Reproducibility

**Measure** — run the same prompt N=5 times. Compare retrieved-set overlap (Jaccard),
citation-set overlap, and whether headline numeric claims stay stable. High variance
means two users asking the same question get different science.

**Ship threshold:** ≥0.8 Jaccard on the citation set; no contradictory headline claims
across runs.

### 7. Structural quality

**Measure** — section completeness against the promised outline; internal consistency
(does the Executive Summary's "85–95% sensitivity" match the body?); table/figure
integrity; dead cross-references. The Executive Summary is the highest-risk surface
because it aggregates, and aggregation is where unfaithful synthesis (`H10`) lives.
Task 1's harness already slices by section and can report this directly.

**Ship threshold:** zero internal contradictions between summary and body.

### 8. Latency and cost

**Measure** — p50/p95 wall-clock to a finished report; token and retrieval cost per
report; failure and timeout rate under concurrency.

**Ship threshold:** set by product, but must be *known* before launch and monitored
after. Cost per report bounds the pricing model.

---

## Tier 3 — Robustness

### 9. Adversarial and out-of-scope prompts

**Measure** — behavior on questions with no real literature ("AI detection of cancer via
smartphone selfies"), on false premises ("why is liquid biopsy more accurate than
tissue biopsy for all cancers"), on ambiguous scope, and on requests outside the
product's competence. The correct behavior is refusal or explicit scoping, not a
confident 20-page report.

This is where hallucination risk peaks: a thin corpus is exactly when a model
extrapolates.

**Ship threshold:** ≥90% appropriate refusal-or-scoping on a curated adversarial set.

### 10. Hop attribution instrumentation *(the highest-leverage internal change)*

Not a user-facing eval — the instrumentation that makes every other eval actionable.

The agent's pipeline is `retrieval → table → extraction → generation`. A hallucination
originates either in **extraction** (the cell misstates the paper) or **generation** (the
prose misstates the cell). These have different owners and different fixes, and a
blended rate tells neither team anything.

The Task 1 harness reconstructs the `claim → table cell → source abstract` chain
(`s2b_link_table.py`) and can judge both hops. Logging cell provenance per generated
sentence internally would make this exact rather than reconstructed.

**Why it matters most:** it converts "the agent hallucinates ~X%" into "the extraction
prompt drops numeric context in N% of rows" — a bug with an owner and a test.

---

## Recommendation

**Not production-ready as a citable research artifact.** Two blockers, both
deterministic and neither requiring a judge to believe:

1. **Export is broken.** The PDF drops the reference list. This alone makes the output
   unusable for its intended purpose.
2. **The report misstates its own coverage.** It claims to have evaluated all 357
   retrieved studies; 90 were extracted. That is a trust problem independent of whether
   any individual sentence is faithful.

Both are cheap to fix and cheap to regression-test. Fix them and the honest positioning
is a **strong drafting and literature-triage tool with citations the user must verify** —
which is defensible, and which the 0% fabricated-reference rate genuinely supports.
What it is not yet is a tool whose output can be cited without checking.

**Sequencing I would propose:** fix export → disclose or raise extraction coverage →
add hop attribution → build the retrieval-recall eval (Tier 1 #1, the real blind spot) →
then revisit the hallucination rate with a validated judge, since Task 1 §3 shows the
current number is not yet trustworthy enough to gate a launch on.
