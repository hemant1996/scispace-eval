"""S6 — pure scoring functions. No LLM, no network, fully reproducible.

Two deliberate choices here, both learned from misreading our own first results.

**The unit is the claim, not the (claim, citation) pair.** A sentence citing four
papers produces four judgements per claim, but the report is asserting that those
four *collectively* support it. Scoring per pair punished one assertion up to four
times and inflated the headline by 13 points.

**"Unverified" is not "fabricated".** A claim we cannot confirm from a 1,400-character
abstract is overwhelmingly a limit on our evidence, not proof the agent invented
something. Only CONTRADICTED and numeric distortion are positive evidence that the
report says something its source denies — and those run ~3%, not ~50%. The metric
names now carry that distinction so the numbers cannot be read as the same thing.
"""
from __future__ import annotations

import collections
import re

from .config import Settings
from .models import (
    Claim, ClaimOutcome, ClaimType, ClaimVerdict, ResolutionStatus, ResolvedSource,
    Scorecard, TaxonomyCategory, Verdict,
)

SUPPORTING = (Verdict.SUPPORTED, Verdict.PARTIALLY_SUPPORTED)
FAILING = (Verdict.UNSUPPORTED, Verdict.CONTRADICTED)
NUM = re.compile(r"\b(\d[\d,]{1,6})\b")


def _rate(num: int, den: int) -> float:
    return num / den if den else 0.0


def check_provenance_claims(claims: list[Claim], sources: list[ResolvedSource],
                            settings: Settings,
                            corpus_size: int | None = None,
                            extracted_size: int | None = None) -> list[str]:
    """H9 — claims the report makes about its own process.

    `corpus_size` is the agent's actual retrieved corpus when the artifacts are
    available; it falls back to the citation count otherwise. The distinction
    matters: judged against the bibliography alone, a truthful "357 studies"
    reads as fabrication.
    """
    baseline = corpus_size if corpus_size is not None else len(sources)
    findings: list[str] = []

    for claim in claims:
        if claim.claim_type is not ClaimType.PROVENANCE:
            continue

        for raw in NUM.findall(claim.text):
            count = int(raw.replace(",", ""))
            if baseline and count > baseline * settings.corpus_claim_tolerance:
                findings.append(
                    f"[H9] Claim asserts {count} studies but the evidence set holds only "
                    f"{baseline} ({count / baseline:.1f}x): \"{claim.text}\""
                )

        # "all studies were evaluated" is false when extraction covered a subset
        if (extracted_size is not None and corpus_size
                and extracted_size < corpus_size
                and re.search(r"\ball (?:studies|papers)\b", claim.text, re.I)):
            findings.append(
                f"[H9] Claim asserts all studies were processed, but only {extracted_size} of "
                f"{corpus_size} rows ({extracted_size / corpus_size:.0%}) have extracted data: "
                f"\"{claim.text}\""
            )
    return findings


def _slice(claims: list[Claim], verdicts: list[ClaimVerdict],
           key) -> dict[str, dict[str, float]]:
    """Per-group support and hallucination rates, so blended numbers can be unpacked."""
    by_claim = {c.claim_id: c for c in claims}
    groups: dict[str, list[ClaimVerdict]] = collections.defaultdict(list)
    for v in verdicts:
        claim = by_claim.get(v.claim_id)
        if claim is None or v.ref_id is None:
            continue
        groups[key(claim)].append(v)

    out: dict[str, dict[str, float]] = {}
    for name, vs in groups.items():
        n = len(vs)
        supported = sum(1 for v in vs if v.verdict in SUPPORTING)
        failing = sum(1 for v in vs if v.verdict in FAILING)
        insufficient = sum(1 for v in vs if v.verdict is Verdict.INSUFFICIENT_EVIDENCE)
        out[name] = {
            "n": float(n),
            "support_rate": _rate(supported, n),
            "hallucination_lenient": _rate(failing, n),
            "hallucination_strict": _rate(failing + insufficient, n),
        }
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["n"]))


def roll_up(verdicts: list[ClaimVerdict]) -> ClaimOutcome:
    """Collapse every citation attached to one claim into a single outcome."""
    vs = [v.verdict for v in verdicts]
    if any(v in SUPPORTING for v in vs):
        return ClaimOutcome.VERIFIED
    if Verdict.CONTRADICTED in vs:
        return ClaimOutcome.CONTRADICTED
    if verdicts and all(v.category is TaxonomyCategory.H3 for v in verdicts):
        return ClaimOutcome.MISATTRIBUTED
    if vs and all(v is Verdict.INSUFFICIENT_EVIDENCE for v in vs):
        return ClaimOutcome.NO_EVIDENCE
    return ClaimOutcome.UNVERIFIED


def score(report_id: str, claims: list[Claim], sources: list[ResolvedSource],
          verdicts: list[ClaimVerdict], settings: Settings,
          corpus_size: int | None = None,
          extracted_size: int | None = None) -> Scorecard:
    check_worthy = [c for c in claims if c.check_worthy]
    cited = [c for c in check_worthy if c.ref_ids]

    by_claim: dict[str, list[ClaimVerdict]] = collections.defaultdict(list)
    for v in verdicts:
        by_claim[v.claim_id].append(v)

    def supported(claim: Claim) -> bool:
        return any(v.verdict in SUPPORTING for v in by_claim.get(claim.claim_id, []))

    # --- reference level: deterministic, no judge error ---
    n_refs = len(sources)
    not_found = sum(1 for s in sources if s.status is ResolutionStatus.NOT_FOUND)
    resolved = [s for s in sources if s.status is not ResolutionStatus.NOT_FOUND]
    mismatched = sum(1 for s in resolved if s.status is ResolutionStatus.METADATA_MISMATCH)

    # --- claim level ---
    judged = [v for v in verdicts if v.ref_id is not None]
    n_judged = len(judged)
    n_supported = sum(1 for v in judged if v.verdict in SUPPORTING)
    n_contradicted = sum(1 for v in judged if v.verdict is Verdict.CONTRADICTED)
    n_insufficient = sum(1 for v in judged if v.verdict is Verdict.INSUFFICIENT_EVIDENCE)
    n_failing = sum(1 for v in judged if v.verdict in FAILING)

    outcomes = {c.claim_id: roll_up(by_claim[c.claim_id]) for c in cited}
    counts = collections.Counter(o.value for o in outcomes.values())
    n_cited = len(cited)

    # A claim is "distorted" if any of its citations shows a numeric mismatch.
    n_numeric = sum(1 for c in cited
                    if any(v.category is TaxonomyCategory.H6 for v in by_claim[c.claim_id]))
    n_contra = counts[ClaimOutcome.CONTRADICTED.value]
    n_misattr = counts[ClaimOutcome.MISATTRIBUTED.value]
    n_verified = counts[ClaimOutcome.VERIFIED.value]
    n_unverified = counts[ClaimOutcome.UNVERIFIED.value] + n_misattr
    n_no_evidence = counts[ClaimOutcome.NO_EVIDENCE.value]

    judged_rows = [v for v in verdicts if v.ref_id is not None]
    row_fail = sum(1 for v in judged_rows if v.verdict in FAILING)

    return Scorecard(
        report_id=report_id,
        scoring_unit="claim",
        n_references=n_refs,
        n_claims=len(claims),
        n_check_worthy=len(check_worthy),

        # Tier 1 — fabrication signals
        fabricated_reference_rate=_rate(not_found, n_refs),
        reference_metadata_error_rate=_rate(mismatched, len(resolved)),
        contradiction_rate=_rate(n_contra, n_cited),
        numeric_distortion_rate=_rate(n_numeric, n_cited),
        direct_contradiction_rate=_rate(n_contra + n_numeric, n_cited),

        # Tier 2 — citation integrity
        misattribution_rate=_rate(n_misattr, n_cited),
        uncited_assertion_rate=_rate(len(check_worthy) - n_cited, len(check_worthy)),
        citation_precision=_rate(n_verified, n_cited),
        citation_recall=_rate(n_verified, len(check_worthy)),

        # Tier 3 — verification coverage (NOT fabrication)
        verified_rate=_rate(n_verified, n_cited),
        unverified_citation_rate_lenient=_rate(n_unverified + n_contra, n_cited),
        unverified_citation_rate_strict=_rate(n_unverified + n_contra + n_no_evidence, n_cited),
        unverified_rate_row_level=_rate(row_fail, len(judged_rows)),
        claim_outcome_counts=dict(counts),

        by_claim_type=_slice(claims, verdicts, lambda c: c.claim_type.value),
        by_section=_slice(claims, verdicts, lambda c: c.section_id),
        corpus_retrieved=corpus_size,
        corpus_extracted=extracted_size,
    )
