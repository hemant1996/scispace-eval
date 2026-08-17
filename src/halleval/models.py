"""Stage contracts. Every artifact written to data/ validates against a model here."""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, model_validator


class ClaimType(str, Enum):
    NUMERIC_PERFORMANCE = "NUMERIC_PERFORMANCE"
    COMPARATIVE = "COMPARATIVE"
    CAUSAL = "CAUSAL"
    DESCRIPTIVE = "DESCRIPTIVE"
    PROVENANCE = "PROVENANCE"
    BACKGROUND = "BACKGROUND"


class ResolutionStatus(str, Enum):
    RESOLVED = "RESOLVED"
    METADATA_MISMATCH = "METADATA_MISMATCH"
    AMBIGUOUS = "AMBIGUOUS"
    NOT_FOUND = "NOT_FOUND"


class EvidenceLevel(str, Enum):
    FULL_TEXT = "FULL_TEXT"
    ABSTRACT = "ABSTRACT"
    METADATA_ONLY = "METADATA_ONLY"
    NONE = "NONE"


class Verdict(str, Enum):
    SUPPORTED = "SUPPORTED"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    UNSUPPORTED = "UNSUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class TaxonomyCategory(str, Enum):
    NONE = "NONE"
    H1 = "H1"    # fabricated reference
    H2 = "H2"    # reference metadata error
    H3 = "H3"    # citation misattribution
    H4 = "H4"    # unsupported claim
    H5 = "H5"    # contradicted claim
    H6 = "H6"    # numeric distortion
    H7 = "H7"    # overgeneralization
    H8 = "H8"    # uncited assertion
    H9 = "H9"    # provenance fabrication
    H10 = "H10"  # unfaithful synthesis


# ---------- S1 : ingest ----------

class Reference(BaseModel):
    ref_id: int
    raw: str
    authors: str | None = None
    title: str | None = None
    venue: str | None = None
    year: int | None = None
    doi: str | None = None
    url: str | None = None


class Section(BaseModel):
    section_id: str
    title: str
    level: int


class Sentence(BaseModel):
    sent_id: str
    section_id: str
    section_title: str
    text: str
    ref_ids: list[int] = []


class ReportDoc(BaseModel):
    report_id: str
    title: str
    source_path: str
    prompt: str
    sections: list[Section]
    sentences: list[Sentence]
    references: list[Reference]


# ---------- S2 : reference resolution ----------

class ResolvedSource(BaseModel):
    ref_id: int
    status: ResolutionStatus
    matched_via: str | None = None          # doi | crossref-title | openalex-title | arxiv
    title_similarity: float | None = None
    mismatched_fields: list[str] = []
    canonical_title: str | None = None
    canonical_authors: list[str] = []
    canonical_year: int | None = None
    canonical_venue: str | None = None
    canonical_doi: str | None = None
    abstract: str | None = None
    oa_url: str | None = None


# ---------- S3 : claim extraction ----------

class Claim(BaseModel):
    claim_id: str
    sent_id: str
    section_id: str
    text: str
    claim_type: ClaimType
    check_worthy: bool
    ref_ids: list[int] = []


# ---------- S4 : evidence ----------

class Evidence(BaseModel):
    ref_id: int
    level: EvidenceLevel
    text: str = ""
    source_url: str | None = None


# ---------- S5 : judging ----------

class ClaimVerdict(BaseModel):
    claim_id: str
    ref_id: int | None
    verdict: Verdict
    category: TaxonomyCategory
    rationale: str
    quote: str | None = None
    evidence_level: EvidenceLevel
    samples: list[Verdict] = []
    flipped: bool = False

    @model_validator(mode="after")
    def _supported_needs_quote(self) -> "ClaimVerdict":
        if self.verdict in (Verdict.SUPPORTED, Verdict.PARTIALLY_SUPPORTED) and not self.quote:
            raise ValueError("quote is required for SUPPORTED/PARTIALLY_SUPPORTED verdicts")
        return self


# ---------- S6 : scoring ----------

class ClaimOutcome(str, Enum):
    """Claim-level roll-up across all citations attached to a claim.

    The unit is the claim, not the (claim, citation) pair. A report asserting
    "X [46], [13]" is claiming those sources *collectively* support X, so scoring
    each citation separately punishes the claim up to four times for one assertion.
    """
    VERIFIED = "VERIFIED"                    # at least one cited source supports it
    CONTRADICTED = "CONTRADICTED"            # a cited source states the opposite
    MISATTRIBUTED = "MISATTRIBUTED"          # every citation is off-topic
    UNVERIFIED = "UNVERIFIED"                # on-topic sources, none state it
    NO_EVIDENCE = "NO_EVIDENCE"              # we could not obtain usable evidence


class Scorecard(BaseModel):
    report_id: str
    scoring_unit: str = "claim"
    n_references: int
    n_claims: int
    n_check_worthy: int

    # --- Tier 1: fabrication signals (what "hallucination" colloquially means) ---
    fabricated_reference_rate: float          # deterministic
    reference_metadata_error_rate: float      # deterministic
    contradiction_rate: float                 # a source states the opposite
    numeric_distortion_rate: float            # a metric value differs from source
    direct_contradiction_rate: float          # contradiction + numeric distortion

    # --- Tier 2: citation integrity ---
    misattribution_rate: float                # citations point at unrelated papers
    uncited_assertion_rate: float             # deterministic
    citation_precision: float
    citation_recall: float

    # --- Tier 3: verification coverage (NOT a fabrication measure) ---
    verified_rate: float
    unverified_citation_rate_lenient: float
    unverified_citation_rate_strict: float
    # kept for continuity with earlier runs; the pair-level view over-counts
    unverified_rate_row_level: float = 0.0
    claim_outcome_counts: dict[str, int] = {}
    category_counts: dict[str, int] = {}
    evidence_level_counts: dict[str, int] = {}
    provenance_findings: list[str] = []
    # Slices. Generic editorial claims and specific numeric claims fail for very
    # different reasons, and a blended rate hides which one the team should fix.
    by_claim_type: dict[str, dict[str, float]] = {}
    by_section: dict[str, dict[str, float]] = {}
    corpus_retrieved: int | None = None
    corpus_extracted: int | None = None
