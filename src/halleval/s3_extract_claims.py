"""S3 — decompose sentences into atomic, independently checkable claims.

FActScore-style decomposition: a long-form report is not verifiable as a unit,
so it is broken into propositions each of which can be checked against a source.
"""
from __future__ import annotations

from pydantic import BaseModel

from .config import Settings
from .models import Claim, ClaimType, ReportDoc, Sentence


class ExtractedClaim(BaseModel):
    text: str
    claim_type: ClaimType
    check_worthy: bool


class ClaimList(BaseModel):
    claims: list[ExtractedClaim]


PROMPT = """You decompose scientific report sentences into atomic claims for a factuality eval.

Section: {section}
Sentence: {sentence}

Rules:
- One atomic claim = ONE verifiable proposition. Split conjunctions and lists.
  "A and B achieved AUC 0.95 and 0.96" becomes TWO claims.
- Write each claim decontextualized: it must stand alone without the surrounding
  text. Resolve pronouns and elisions using the section title for context.
- Strip citation markers like [15] from the claim text.
- claim_type:
    NUMERIC_PERFORMANCE  a metric value, confidence interval, cohort size, or threshold
    COMPARATIVE          one thing outperforms or differs from another
    CAUSAL               X causes, enables, or drives Y
    PROVENANCE           a claim about THIS REPORT's own process or corpus
                         (e.g. "this report analyzes 357 studies", "all studies were evaluated")
    DESCRIPTIVE          a specific factual statement that is none of the above
    BACKGROUND           general knowledge, definitions, framing
- check_worthy = false for BACKGROUND, definitions, and pure framing.
  check_worthy = true for anything a reader could reasonably demand a source for.
- If the sentence contains no verifiable proposition, return an empty list.

Return JSON only."""


def extract_claims_for_sentence(sent: Sentence, settings: Settings, llm) -> list[Claim]:
    result = llm.structured(
        PROMPT.format(section=sent.section_title, sentence=sent.text),
        ClaimList, settings, model=settings.model_extract,
    )
    return [
        Claim(
            claim_id=f"{sent.sent_id}-c{i}",
            sent_id=sent.sent_id,
            section_id=sent.section_id,
            text=c.text,
            claim_type=c.claim_type,
            check_worthy=c.check_worthy,
            ref_ids=list(sent.ref_ids),
        )
        for i, c in enumerate(result.claims)
    ]


def extract_claims(doc: ReportDoc, settings: Settings, llm) -> list[Claim]:
    out: list[Claim] = []
    for sent in doc.sentences:
        if len(sent.text.split()) < 4:
            continue
        out.extend(extract_claims_for_sentence(sent, settings, llm))
    return out
