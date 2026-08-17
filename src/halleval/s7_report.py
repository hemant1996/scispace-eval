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
        f"# Citation-Grounding Scorecard — {sc.report_id}", "",
        f"{sc.n_references} references · {sc.n_claims} atomic claims "
        f"({sc.n_check_worthy} check-worthy) · scored per **{sc.scoring_unit}**", "",

        "## How to read this", "",
        "The headline is deliberately split in three. Collapsing them into one",
        "\"hallucination rate\" conflates *the source says otherwise* with *we could not",
        "confirm this from a 1,400-character abstract*, and those differ by more than an",
        "order of magnitude.", "",

        "## Tier 1 — Fabrication signals", "",
        "Positive evidence that the report states something untrue. This is what",
        "\"hallucination\" usually means.", "",
        "| Metric | Value | Judge error? |", "|---|---|---|",
        f"| Fabricated references | {_pct(sc.fabricated_reference_rate)} | no |",
        f"| Reference metadata errors | {_pct(sc.reference_metadata_error_rate)} | no |",
        f"| Contradicted claims | {_pct(sc.contradiction_rate)} | yes |",
        f"| Numeric distortion | {_pct(sc.numeric_distortion_rate)} | yes |",
        f"| **Direct contradiction (combined)** | **{_pct(sc.direct_contradiction_rate)}** | yes |",
        "",

        "## Tier 2 — Citation integrity", "",
        "The cited paper is real, but it is the wrong paper, or there is no paper at all.",
        "The claim may still be true; the *sourcing* is not.", "",
        "| Metric | Value | Judge error? |", "|---|---|---|",
        f"| Citation misattribution | {_pct(sc.misattribution_rate)} | yes |",
        f"| Uncited assertions | {_pct(sc.uncited_assertion_rate)} | no |",
        f"| Citation precision (ALCE) | {_pct(sc.citation_precision)} | yes |",
        f"| Citation recall (ALCE) | {_pct(sc.citation_recall)} | yes |",
        "",

        "## Tier 3 — Verification coverage", "",
        f"**Unverified citation rate: {_pct(sc.unverified_citation_rate_lenient)} – "
        f"{_pct(sc.unverified_citation_rate_strict)}**", "",
        "**This is not a fabrication measure.** It is the share of cited claims we could",
        "not confirm from the evidence available — overwhelmingly abstracts. A claim whose",
        "supporting number sits in the paper's results table, not its abstract, lands here",
        "despite being correct and correctly cited. Read it as a ceiling on what remains",
        "unchecked, not a count of errors.", "",
        f"Verified: {_pct(sc.verified_rate)} of cited claims.", "",
        f"For contrast, scoring per (claim × citation) pair instead of per claim gives "
        f"{_pct(sc.unverified_rate_row_level)} — the same data, a unit that counts one "
        f"assertion once per citation.", "",
    ]

    if sc.claim_outcome_counts:
        L += ["## Claim outcomes", "", "| Outcome | Count |", "|---|---|"]
        L += [f"| {k} | {v} |" for k, v in sorted(sc.claim_outcome_counts.items(),
                                                  key=lambda kv: -kv[1])]
        L += [""]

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
