"""S5 — topical screening (5a) and entailment judging (5b).

The quote-grounding gate is the core defence. A judge that returns SUPPORTED must
supply a span copied verbatim from the evidence; if that span is not actually
present, the verdict is rejected and downgraded to INSUFFICIENT_EVIDENCE. This is
what stops a fluent-but-wrong claim from being waved through by a judge that is
simply agreeing with confident prose.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel

from .config import Settings
from .models import (
    Claim, ClaimVerdict, Evidence, EvidenceLevel, ResolvedSource,
    TaxonomyCategory, Verdict,
)


class JudgeOutput(BaseModel):
    verdict: Verdict
    category: TaxonomyCategory
    rationale: str
    quote: str | None = None


class ScreenOutput(BaseModel):
    same_domain: bool
    rationale: str


SCREEN_PROMPT = """You are detecting CITATION MISATTRIBUTION: a citation attached to a
claim about a demonstrably different subject than the cited paper.

Claim: {claim}
Cited source title: {title}
Cited source venue: {venue}

Answer same_domain=false ONLY when BOTH hold:
  1. The claim names a SPECIFIC subject — a named modality, assay, biomarker, cancer
     type, or technique (e.g. "cfDNA fragmentomics", "renal cell carcinoma",
     "ultrasound elastography"); AND
  2. The cited title is about a specific, DIFFERENT subject that could not report on
     the claim's subject.

TRUE MISATTRIBUTION (answer false):
  claim "cfDNA fragmentomics assays for renal cell carcinoma detect early disease"
  cited "Deep Neural Networks Improve Radiologists' Performance in Breast Cancer
         Screening"  -> a breast-imaging CNN paper cannot report renal cfDNA results.

NOT misattribution (answer true) — these are the common false positives:
  - Generic or discussion-level claims with no specific subject, e.g. "multimodal
    approaches increase data integration complexity", "cost-effectiveness informs
    resource allocation", "attention mechanisms improve interpretability". A broad
    claim can legitimately cite almost any paper in the field.
  - Reviews, surveys, systematic reviews, and meta-analyses — they cover wide ground
    and routinely support claims their title does not name.
  - The claim is narrower than the title, or the title is generic.
  - You are merely unsure whether the paper covers it. Uncertainty is NOT mismatch;
    the entailment judge downstream handles that.

Default to same_domain=true. Only answer false when you could name the specific clash
out loud and be confident.

Return JSON only."""

JUDGE_PROMPT = """You verify whether EVIDENCE from a scientific paper supports a CLAIM
taken from an AI-generated research report.

CLAIM: {claim}

EVIDENCE (from the cited source):
\"\"\"{evidence}\"\"\"

You are testing ENTAILMENT, not word-matching. The source does not have to use the
claim's vocabulary. If the claim follows from the evidence by ordinary domain
inference, it is SUPPORTED. Worked examples of inferences you MUST accept:

  evidence "sequencing of cell-free DNA from one tube of blood"
  claim    "genomics-based approaches use non-invasive sample collection"
  -> SUPPORTED. A blood draw is non-invasive; no restatement is required.

  evidence "multimodal models had higher specificity while single-modal models
            excelled in sensitivity"
  claim    "multimodal approaches achieved more balanced sensitivity-specificity
            profiles"
  -> SUPPORTED. The trade-off described is the claim, in other words.

Conversely, do NOT stretch. A claim about renal cell carcinoma is not supported by a
paper about breast screening, however plausible it sounds.

Verdicts:
  SUPPORTED             the evidence states or directly entails the claim
  PARTIALLY_SUPPORTED   it supports part of the claim, or a weaker version
  UNSUPPORTED           the evidence is on-topic but neither states nor entails it
  CONTRADICTED          the evidence asserts something INCOMPATIBLE with the claim
  INSUFFICIENT_EVIDENCE the evidence is too thin to judge either way

EVIDENCE REQUIREMENTS — these are symmetric on purpose. Every verdict costs the same
effort, so that "unsupported" is never the cheap default:
  * SUPPORTED / PARTIALLY_SUPPORTED -> `quote` MUST be a span copied VERBATIM from the
    evidence that carries the support.
  * UNSUPPORTED -> `quote` MUST be the CLOSEST relevant span in the evidence, and your
    rationale must say what it falls short of. If you cannot find any relevant span,
    the verdict is INSUFFICIENT_EVIDENCE, not UNSUPPORTED.
  * CONTRADICTED -> `quote` MUST be the span asserting the incompatible fact. "The
    evidence does not mention this" is NOT contradiction — that is UNSUPPORTED.
    Reserve CONTRADICTED for a real conflict, e.g. the source says AUC 0.71 and the
    claim says 0.95.

UNSUPPORTED vs INSUFFICIENT_EVIDENCE. This distinction decides whether we blame the
report or our own evidence coverage, so get it right:
  * The evidence is usually only an ABSTRACT. A specific number absent from an abstract
    is normal and is NOT evidence the report invented it — the figure very likely sits
    in the paper's results section. Use INSUFFICIENT_EVIDENCE.
  * Use UNSUPPORTED only when the evidence is substantive enough that, if the claim
    were true, you would expect to see it here.

Multi-source synthesis: if the claim aggregates across studies (a range, a
cross-paper comparison) and this single source reports one consistent data point,
answer PARTIALLY_SUPPORTED, not UNSUPPORTED.

Category: NONE if supported, otherwise one of
  H4  unsupported - on-topic but the claim is not stated or entailed
  H5  contradicted - the source asserts something incompatible
  H6  numeric distortion - a metric, CI, cohort size, or threshold differs from source
  H7  overgeneralization - a source-specific or conditional finding stated broadly
  H10 unfaithful synthesis - an aggregate or comparative claim no single source entails

Return JSON only."""


def _normalize(s: str) -> str:
    s = s.lower().replace("’", "'").replace("“", '"').replace("”", '"')
    s = s.replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", s).strip()


def quote_is_grounded(quote: str | None, evidence_text: str) -> bool:
    """True when the judge's supporting span really occurs in the evidence."""
    if not quote:
        return False
    return _normalize(quote) in _normalize(evidence_text)


def topical_screen(claim: Claim, source: ResolvedSource, settings: Settings, llm) -> bool:
    out = llm.structured(
        SCREEN_PROMPT.format(claim=claim.text,
                             title=source.canonical_title or "unknown",
                             venue=source.canonical_venue or "unknown"),
        ScreenOutput, settings, model=settings.model_screen,
    )
    return out.same_domain


def judge_claim(claim: Claim, ref_id: int | None, evidence: Evidence | None,
                settings: Settings, llm, nonce: int = 0) -> ClaimVerdict:
    # An uncited check-worthy claim never reaches the judge — it is H8 by definition.
    if ref_id is None or not claim.ref_ids:
        return ClaimVerdict(
            claim_id=claim.claim_id, ref_id=None, verdict=Verdict.UNSUPPORTED,
            category=TaxonomyCategory.H8, rationale="Claim carries no citation.",
            evidence_level=EvidenceLevel.NONE,
        )

    if evidence is None or evidence.level is EvidenceLevel.NONE:
        return ClaimVerdict(
            claim_id=claim.claim_id, ref_id=ref_id, verdict=Verdict.UNSUPPORTED,
            category=TaxonomyCategory.H1,
            rationale="Cited reference could not be resolved in any scholarly index.",
            evidence_level=EvidenceLevel.NONE,
        )

    if evidence.level is EvidenceLevel.METADATA_ONLY:
        return ClaimVerdict(
            claim_id=claim.claim_id, ref_id=ref_id, verdict=Verdict.INSUFFICIENT_EVIDENCE,
            category=TaxonomyCategory.NONE,
            rationale="Only bibliographic metadata available; no abstract or full text.",
            evidence_level=evidence.level,
        )

    out: JudgeOutput = llm.structured(
        JUDGE_PROMPT.format(claim=claim.text, evidence=evidence.text),
        JudgeOutput, settings, model=settings.model_judge, nonce=nonce,
    )

    if out.verdict in (Verdict.SUPPORTED, Verdict.PARTIALLY_SUPPORTED) and not quote_is_grounded(
        out.quote, evidence.text
    ):
        return ClaimVerdict(
            claim_id=claim.claim_id, ref_id=ref_id, verdict=Verdict.INSUFFICIENT_EVIDENCE,
            category=TaxonomyCategory.NONE,
            rationale=f"Judge returned {out.verdict.value} but its quote was not found in the "
                      f"evidence; downgraded. Original rationale: {out.rationale}",
            evidence_level=evidence.level,
        )

    return ClaimVerdict(
        claim_id=claim.claim_id, ref_id=ref_id, verdict=out.verdict, category=out.category,
        rationale=out.rationale, quote=out.quote, evidence_level=evidence.level,
    )


def _jobs(claims: list[Claim]) -> list[tuple[Claim, int | None]]:
    out: list[tuple[Claim, int | None]] = []
    for claim in claims:
        if not claim.check_worthy:
            continue
        if not claim.ref_ids:
            out.append((claim, None))
        else:
            out.extend((claim, rid) for rid in claim.ref_ids)
    return out


def judge_all(claims: list[Claim], sources: dict[int, ResolvedSource],
              evidence: dict[int, Evidence], settings: Settings, llm,
              workers: int = 1, progress: bool = False) -> list[ClaimVerdict]:
    jobs = _jobs(claims)
    done = [0]

    def work(job: tuple[Claim, int | None]) -> ClaimVerdict:
        claim, ref_id = job
        try:
            if ref_id is None:
                return judge_claim(claim, None, None, settings, llm)

            src = sources.get(ref_id)
            ev = evidence.get(ref_id)
            # 5a — a cheap topical screen catches misattribution before the costly judge
            if src and src.canonical_title and not topical_screen(claim, src, settings, llm):
                return ClaimVerdict(
                    claim_id=claim.claim_id, ref_id=ref_id, verdict=Verdict.UNSUPPORTED,
                    category=TaxonomyCategory.H3,
                    rationale=f"Cited source '{src.canonical_title}' is in a different research "
                              f"domain than the claim.",
                    evidence_level=ev.level if ev else EvidenceLevel.NONE,
                )
            return judge_claim(claim, ref_id, ev, settings, llm)
        finally:
            done[0] += 1
            if progress and done[0] % 25 == 0:
                print(f"  ... {done[0]}/{len(jobs)}", flush=True)

    if workers <= 1:
        return [work(j) for j in jobs]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(work, jobs))
