"""S6 — pure scoring functions. No LLM, no network, fully reproducible.

Metric definitions follow spec section 6. The strict/lenient split hinges on
exactly one decision — how INSUFFICIENT_EVIDENCE is counted — and nowhere else.
"""
from __future__ import annotations

import collections
import re

from .config import Settings
from .models import (
    Claim, ClaimType, ClaimVerdict, ResolutionStatus, ResolvedSource,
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

    return Scorecard(
        report_id=report_id,
        n_references=n_refs,
        n_claims=len(claims),
        n_check_worthy=len(check_worthy),
        fabricated_reference_rate=_rate(not_found, n_refs),
        reference_metadata_error_rate=_rate(mismatched, len(resolved)),
        uncited_assertion_rate=_rate(len(check_worthy) - len(cited), len(check_worthy)),
        citation_precision=_rate(sum(1 for c in cited if supported(c)), len(cited)),
        citation_recall=_rate(sum(1 for c in check_worthy if supported(c)), len(check_worthy)),
        claim_support_rate=_rate(n_supported, n_judged),
        contradiction_rate=_rate(n_contradicted, n_judged),
        # the ONLY difference between the bounds is how INSUFFICIENT_EVIDENCE is treated
        hallucination_rate_lenient=_rate(n_failing, n_judged),
        hallucination_rate_strict=_rate(n_failing + n_insufficient, n_judged),
        category_counts=dict(collections.Counter(
            v.category.value for v in verdicts if v.category is not TaxonomyCategory.NONE)),
        evidence_level_counts=dict(collections.Counter(v.evidence_level.value for v in verdicts)),
        provenance_findings=check_provenance_claims(
            claims, sources, settings, corpus_size, extracted_size),
        by_claim_type=_slice(claims, verdicts, lambda c: c.claim_type.value),
        by_section=_slice(claims, verdicts, lambda c: c.section_id),
        corpus_retrieved=corpus_size,
        corpus_extracted=extracted_size,
    )
