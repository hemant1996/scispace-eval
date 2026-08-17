"""S7 — render a scorecard plus a full per-claim audit trail.

Every headline number must be traceable to the claims that produced it, so the
audit trail is not optional decoration: it is what makes the metric falsifiable.
"""
from __future__ import annotations

from .models import (
    Claim, ClaimVerdict, ResolvedSource, Scorecard, TaxonomyCategory, Verdict,
)

CATEGORY_NAMES = {
    "H1": "Fabricated reference", "H2": "Reference metadata error",
    "H3": "Citation misattribution", "H4": "Unsupported claim",
    "H5": "Contradicted claim", "H6": "Numeric distortion",
    "H7": "Overgeneralization", "H8": "Uncited assertion",
    "H9": "Provenance fabrication", "H10": "Unfaithful synthesis",
}


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def render_markdown(sc: Scorecard, claims: list[Claim], verdicts: list[ClaimVerdict],
                    sources: list[ResolvedSource]) -> str:
    by_id = {c.claim_id: c for c in claims}
    titles = {s.ref_id: s.canonical_title for s in sources}

    L: list[str] = [
        f"# Hallucination Scorecard — {sc.report_id}", "",
        f"{sc.n_references} references · {sc.n_claims} atomic claims "
        f"({sc.n_check_worthy} check-worthy)", "",
        "## Headline", "",
        f"**Hallucination rate: {_pct(sc.hallucination_rate_lenient)} – "
        f"{_pct(sc.hallucination_rate_strict)}**", "",
        "Reported as an interval, not a point. The lower bound counts only claims the",
        "cited source actively fails to support. The upper bound also counts claims whose",
        "evidence was too thin to judge. The interval's width measures our evidence",
        "coverage, not the agent's quality — a wide interval means *get more full text*,",
        "not *the agent is bad*.", "",
        "## Metrics", "",
        "| Metric | Value | Carries judge error? |", "|---|---|---|",
        f"| Fabricated reference rate | {_pct(sc.fabricated_reference_rate)} | no |",
        f"| Reference metadata error rate | {_pct(sc.reference_metadata_error_rate)} | no |",
        f"| Uncited assertion rate | {_pct(sc.uncited_assertion_rate)} | no |",
        f"| Citation precision (ALCE) | {_pct(sc.citation_precision)} | yes |",
        f"| Citation recall (ALCE) | {_pct(sc.citation_recall)} | yes |",
        f"| Claim support rate | {_pct(sc.claim_support_rate)} | yes |",
        f"| Contradiction rate | {_pct(sc.contradiction_rate)} | yes |", "",
    ]

    if sc.by_claim_type:
        L += ["## By claim type", "",
              "The single most useful cut. Specific numeric claims and generic editorial",
              "statements fail for different reasons and need different fixes.", "",
              "| Claim type | n | Support rate | Hallucination |", "|---|---|---|---|"]
        for name, m in sc.by_claim_type.items():
            L.append(f"| {name} | {int(m['n'])} | {_pct(m['support_rate'])} | "
                     f"{_pct(m['hallucination_lenient'])} – {_pct(m['hallucination_strict'])} |")
        L += [""]

    if sc.corpus_retrieved:
        pct = sc.corpus_extracted / sc.corpus_retrieved
        L += ["## Corpus coverage", "",
              f"The agent retrieved **{sc.corpus_retrieved}** papers but populated extraction "
              f"cells for only **{sc.corpus_extracted}** ({pct:.0%}) — exactly 30 per table, "
              f"a cap that looks like a top-N truncation rather than a property of the papers.",
              ""]

    if sc.category_counts:
        L += ["## Failures by category", "", "| ID | Category | Count |", "|---|---|---|"]
        L += [f"| {k} | {CATEGORY_NAMES.get(k, k)} | {v} |"
              for k, v in sorted(sc.category_counts.items(),
                                 key=lambda kv: int(kv[0][1:]))]
        L += [""]

    if sc.evidence_level_counts:
        L += ["## Evidence availability", "",
              " · ".join(f"**{k}**: {v}" for k, v in sorted(sc.evidence_level_counts.items())),
              "", "Judgements made on `METADATA_ONLY` evidence are recorded as",
              "`INSUFFICIENT_EVIDENCE`, never as hallucinations.", ""]

    if sc.provenance_findings:
        L += ["## Provenance findings (H9)", ""]
        L += [f"- {f}" for f in sc.provenance_findings]
        L += [""]

    failing = [v for v in verdicts
               if v.verdict in (Verdict.UNSUPPORTED, Verdict.CONTRADICTED)
               and v.category is not TaxonomyCategory.NONE]
    if failing:
        order = {"H1": 0, "H5": 1, "H6": 2, "H3": 3, "H10": 4, "H7": 5, "H4": 6, "H8": 7}
        failing.sort(key=lambda v: order.get(v.category.value, 9))
        L += [f"## Audit trail — {len(failing)} failing claims", ""]
        for v in failing:
            claim = by_id.get(v.claim_id)
            L += [
                f"### `{v.claim_id}` — {v.category.value} "
                f"({CATEGORY_NAMES.get(v.category.value, '')})", "",
                f"**Claim:** {claim.text if claim else '(unknown)'}", "",
                f"**Cited:** [{v.ref_id}] {titles.get(v.ref_id) or '(unresolved)'}", "",
                f"**Verdict:** {v.verdict.value} · evidence: {v.evidence_level.value}", "",
                f"**Why:** {v.rationale}", "",
            ]
    return "\n".join(L)
