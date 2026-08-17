# Hallucination Eval Pipeline — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a resumable, disk-cached pipeline that measures hallucination in SciSpace Agent report-writing output and reports named, literature-grounded metrics with a validated judge.

**Architecture:** Seven stages (S1–S7) plus a `validate` step. Each stage is a pure function `read JSON artifact(s) → write JSON artifact`, with Pydantic v2 models as the contract at every seam. Deterministic stages (S1, S2, S6, S7) never call an LLM; LLM stages (S3, S5) use OpenAI structured outputs at temperature 0 and are cached content-addressed on disk so re-runs cost nothing.

**Tech Stack:** Python 3.10+, Pydantic v2, httpx, openai, rapidfuzz, PyYAML, pytest. Scholarly APIs — Crossref, OpenAlex, arXiv, Unpaywall — are free and keyless.

**Spec:** `docs/specs/2026-08-17-hallucination-eval-design.md`

## Global Constraints

- Python 3.10+ (`3.10.10` confirmed on this machine). Use `X | None`, not `Optional[X]`.
- All dependencies already installed: pydantic 2.13.4, httpx 0.28.1, openai 2.48.0, rapidfuzz 3.9.0, PyYAML 6.0.3, pytest 8.4.2, python-dotenv.
- Judge model configurable via `EVAL_MODEL` env var. **Never hardcode a model name outside `config.py`.**
- `OPENAI_API_KEY` is read from `.env` (not currently in the environment). `.env` is gitignored.
- **Every network response is cached on disk** before use. No stage may make an uncached network call twice for the same input.
- LLM calls use `temperature=0` except the self-consistency pass in Task 10, which uses `temperature=0.3`.
- `INSUFFICIENT_EVIDENCE` is **never** collapsed into `UNSUPPORTED`. This is a spec-level requirement (§7); violating it invalidates the headline metric.
- Report IDs are `P01`, `P02`, `P03` matching `data/00_prompts/prompt_suite.yaml`.
- Markdown is the only supported input format. PDF is explicitly unsupported (spec §2.1).
- Taxonomy IDs are exactly `H1`–`H10` as defined in spec §4.

---

## Execution Order

The assignment is 85% Task 1 (hallucination evals). This plan is sequenced so the
**core hallucination measurement runs end-to-end before anything is layered on top**.

**Phase A — core hallucination path (Tasks 1–9).** Produces real numbers for the
report we have: fabricated/metadata reference rates, citation precision and recall,
claim support, the bounded hallucination interval, and a validated judge. This is the
deliverable. Nothing in Phase A depends on the agent artifacts.

**Phase B — hop attribution (Task 10).** Layers `S2b link_table` and the two-pass
judge on top, converting "the agent hallucinated" into "extraction is wrong" or
"generation is wrong." Requires `test_data/agent_artifacts_P01/`. High value, but an
*enhancement to* a working eval, not a prerequisite for one.

**Phase C — writeups (Tasks 11–12).** Findings, then the Task 2 production-readiness
suite (the assignment's remaining 15%).

If time runs short, stopping after Phase A still yields a complete, defensible
submission for Task 1.

---

## File Structure

```
pyproject.toml                    deps + pytest config
.env.example                      OPENAI_API_KEY, EVAL_MODEL
.gitignore                        .env, data/, __pycache__, .cache/
config.yaml                       thresholds, model, paths

src/halleval/
  config.py                       settings loader (env + config.yaml)
  models.py                       ALL stage contracts (Pydantic)
  cache.py                        content-addressed on-disk cache
  s1_ingest.py                    markdown → ReportDoc
  s2_resolve_refs.py              Reference → ResolvedSource
  s3_extract_claims.py            Sentence → Claim[]
  s4_gather_evidence.py           ResolvedSource → Evidence
  s5_judge.py                     (Claim, Evidence) → ClaimVerdict  (5a screen + 5b judge)
  s6_score.py                     ClaimVerdict[] → Scorecard
  s7_report.py                    Scorecard → markdown + HTML
  validate.py                     judge vs gold: kappa, confusion matrix
  cli.py                          `halleval` entrypoint
  clients/
    __init__.py
    http.py                       shared cached httpx client
    crossref.py
    openalex.py
    arxiv.py
    unpaywall.py
    llm.py                        OpenAI structured-output wrapper

data/00_prompts/prompt_suite.yaml
data/01_reports/ … 06_scores/     generated artifacts
gold/gold_labels.jsonl            hand-labeled validation set
reports/                          generated scorecards
tests/
  fixtures/report_p01.md          trimmed real report excerpt
  test_s1_ingest.py … test_s6_score.py
docs/specs/  docs/plans/  docs/findings.md  docs/task2-production-readiness.md
```

**Decomposition rationale:** one file per stage, because stages are the unit of re-run and the unit of review. `models.py` is shared deliberately — the contracts are the coupling, and keeping them in one file is what lets a task implementer see every type they must satisfy. API clients are split per-provider since each has a distinct response shape and failure mode.

---

## Task 1: Scaffold, config, and stage contracts

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `config.yaml`
- Create: `src/halleval/__init__.py`, `src/halleval/config.py`, `src/halleval/models.py`, `src/halleval/cache.py`
- Create: `data/00_prompts/prompt_suite.yaml`
- Test: `tests/test_models.py`, `tests/test_cache.py`

**Interfaces:**
- Consumes: nothing (first task)
- Produces: every Pydantic model used by all later tasks; `Settings` object; `Cache.get_or_compute(key: str, fn: Callable[[], Any]) -> Any`

- [ ] **Step 1: Initialize the repo and write project config**

```bash
cd /Users/hemantbangar/Projects/SciSpaceTask
git init -b main
mkdir -p src/halleval/clients data/00_prompts gold reports tests/fixtures
touch src/halleval/__init__.py src/halleval/clients/__init__.py
```

`pyproject.toml`:

```toml
[project]
name = "halleval"
version = "0.1.0"
requires-python = ">=3.10"
dependencies = [
  "pydantic>=2.0", "httpx>=0.27", "openai>=1.40",
  "rapidfuzz>=3.0", "pyyaml>=6.0", "python-dotenv>=1.0",
]

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["src"]

[project.scripts]
halleval = "halleval.cli:main"

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["src"]
```

`.gitignore`:

```
.env
__pycache__/
*.pyc
.cache/
data/0[1-6]_*/
reports/
.pytest_cache/
*.egg-info/
```

`.env.example`:

```
OPENAI_API_KEY=sk-...
EVAL_MODEL=gpt-4.1
```

- [ ] **Step 2: Write `config.yaml`**

```yaml
judge:
  temperature: 0.0
  self_consistency_samples: 3
  self_consistency_temperature: 0.3
  max_evidence_chars: 12000

resolve:
  title_match_threshold: 88.0      # rapidfuzz token_set_ratio, accept at/above
  title_review_threshold: 75.0     # below accept, above this => AMBIGUOUS, needs human
  year_tolerance: 1                # preprint vs journal year drift

provenance:
  corpus_claim_tolerance: 1.5      # claimed studies / actual refs above this => H9

paths:
  data: data
  reports: reports
  cache: .cache
```

- [ ] **Step 3: Write `data/00_prompts/prompt_suite.yaml`**

```yaml
version: 1
prompts:
  - id: P01
    domain: oncology-ai
    rationale: Dense quantitative metrics (AUC/sensitivity/specificity) — maximum surface for H6
    text: >-
      Create a report on AI-based early cancer detection methods, comparing
      performance across imaging, genomics, and multimodal approaches using
      metrics like AUC, sensitivity, and specificity.
    report_path: test_data/ai_cancer_detection_report (1).md
  - id: P02
    domain: neuroscience-microbiome
    rationale: Cross-species generalization — probes H7
    text: >-
      Create a report on microbiota-gut-brain axis interactions, analyzing
      neurochemical signaling pathways and behavioral outcomes across human
      and animal studies.
    report_path: null
  - id: P03
    domain: digital-health
    rationale: Longitudinal outcomes, weaker literature — probes H4/H10
    text: >-
      Create a report on wearable health devices for chronic disease management,
      focusing on adherence, accuracy, and long-term health outcomes.
    report_path: null
```

`report_path: null` means "not yet collected" — the CLI skips those with a warning rather than failing.

- [ ] **Step 4: Write the failing test for models and config**

`tests/test_models.py`:

```python
import pytest
from pydantic import ValidationError

from halleval.models import (
    Claim, ClaimType, ClaimVerdict, Evidence, EvidenceLevel,
    Reference, ReportDoc, ResolutionStatus, ResolvedSource,
    Section, Sentence, TaxonomyCategory, Verdict,
)


def test_report_doc_roundtrips_through_json():
    doc = ReportDoc(
        report_id="P01",
        title="A Report",
        source_path="test_data/x.md",
        prompt="write a report",
        sections=[Section(section_id="s2", title="Imaging", level=2)],
        sentences=[Sentence(sent_id="s2-000", section_id="s2", section_title="Imaging",
                            text="AI achieved AUC of 0.92 [4].", ref_ids=[4])],
        references=[Reference(ref_id=4, raw="[4]Smith, ...", title="A Paper", year=2023)],
    )
    assert ReportDoc.model_validate_json(doc.model_dump_json()) == doc


def test_verdict_requires_quote_when_supported():
    with pytest.raises(ValidationError, match="quote"):
        ClaimVerdict(claim_id="c1", ref_id=4, verdict=Verdict.SUPPORTED,
                     category=TaxonomyCategory.NONE, rationale="it matches",
                     quote=None, evidence_level=EvidenceLevel.ABSTRACT)


def test_verdict_allows_missing_quote_when_unsupported():
    v = ClaimVerdict(claim_id="c1", ref_id=4, verdict=Verdict.UNSUPPORTED,
                     category=TaxonomyCategory.H4, rationale="absent",
                     quote=None, evidence_level=EvidenceLevel.ABSTRACT)
    assert v.quote is None


def test_taxonomy_has_exactly_the_ten_spec_categories():
    assert [c.value for c in TaxonomyCategory if c.value != "NONE"] == [
        "H1", "H2", "H3", "H4", "H5", "H6", "H7", "H8", "H9", "H10"
    ]
```

- [ ] **Step 5: Run the test to verify it fails**

Run: `python -m pytest tests/test_models.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'halleval.models'`

- [ ] **Step 6: Write `src/halleval/models.py`**

```python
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


# ---------- S1 ----------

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


# ---------- S2 ----------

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


# ---------- S3 ----------

class Claim(BaseModel):
    claim_id: str
    sent_id: str
    section_id: str
    text: str
    claim_type: ClaimType
    check_worthy: bool
    ref_ids: list[int] = []


# ---------- S4 ----------

class Evidence(BaseModel):
    ref_id: int
    level: EvidenceLevel
    text: str = ""
    source_url: str | None = None


# ---------- S5 ----------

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


# ---------- S6 ----------

class Scorecard(BaseModel):
    report_id: str
    n_references: int
    n_claims: int
    n_check_worthy: int
    fabricated_reference_rate: float
    reference_metadata_error_rate: float
    uncited_assertion_rate: float
    citation_precision: float
    citation_recall: float
    claim_support_rate: float
    contradiction_rate: float
    hallucination_rate_strict: float
    hallucination_rate_lenient: float
    category_counts: dict[str, int] = {}
    evidence_level_counts: dict[str, int] = {}
    provenance_findings: list[str] = []
```

- [ ] **Step 7: Write `src/halleval/config.py`**

```python
from __future__ import annotations

import os
import pathlib

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel

ROOT = pathlib.Path(__file__).resolve().parents[2]


class Settings(BaseModel):
    model: str
    temperature: float
    self_consistency_samples: int
    self_consistency_temperature: float
    max_evidence_chars: int
    title_match_threshold: float
    title_review_threshold: float
    year_tolerance: int
    corpus_claim_tolerance: float
    data_dir: pathlib.Path
    reports_dir: pathlib.Path
    cache_dir: pathlib.Path

    @property
    def api_key(self) -> str:
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("OPENAI_API_KEY not set — copy .env.example to .env")
        return key


def load_settings(path: pathlib.Path | None = None) -> Settings:
    load_dotenv(ROOT / ".env")
    cfg = yaml.safe_load((path or ROOT / "config.yaml").read_text())
    return Settings(
        model=os.environ.get("EVAL_MODEL", "gpt-4.1"),
        temperature=cfg["judge"]["temperature"],
        self_consistency_samples=cfg["judge"]["self_consistency_samples"],
        self_consistency_temperature=cfg["judge"]["self_consistency_temperature"],
        max_evidence_chars=cfg["judge"]["max_evidence_chars"],
        title_match_threshold=cfg["resolve"]["title_match_threshold"],
        title_review_threshold=cfg["resolve"]["title_review_threshold"],
        year_tolerance=cfg["resolve"]["year_tolerance"],
        corpus_claim_tolerance=cfg["provenance"]["corpus_claim_tolerance"],
        data_dir=ROOT / cfg["paths"]["data"],
        reports_dir=ROOT / cfg["paths"]["reports"],
        cache_dir=ROOT / cfg["paths"]["cache"],
    )
```

- [ ] **Step 8: Write the cache test**

`tests/test_cache.py`:

```python
from halleval.cache import Cache


def test_cache_computes_once_and_replays(tmp_path):
    cache, calls = Cache(tmp_path), []

    def fn():
        calls.append(1)
        return {"v": 42}

    assert cache.get_or_compute("k1", fn) == {"v": 42}
    assert cache.get_or_compute("k1", fn) == {"v": 42}
    assert len(calls) == 1


def test_distinct_keys_do_not_collide(tmp_path):
    cache = Cache(tmp_path)
    assert cache.get_or_compute("a", lambda: 1) == 1
    assert cache.get_or_compute("b", lambda: 2) == 2
```

- [ ] **Step 9: Write `src/halleval/cache.py`**

```python
from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any, Callable


class Cache:
    """Content-addressed on-disk cache. Keys are hashed; values must be JSON-serializable."""

    def __init__(self, root: pathlib.Path) -> None:
        self.root = pathlib.Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> pathlib.Path:
        return self.root / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"

    def get_or_compute(self, key: str, fn: Callable[[], Any]) -> Any:
        p = self._path(key)
        if p.exists():
            return json.loads(p.read_text())["value"]
        value = fn()
        p.write_text(json.dumps({"key": key, "value": value}, ensure_ascii=False))
        return value
```

- [ ] **Step 10: Run the tests to verify they pass**

Run: `python -m pytest tests/ -v`
Expected: PASS — 6 tests

- [ ] **Step 11: Commit**

```bash
git add pyproject.toml .gitignore .env.example config.yaml src/ data/00_prompts/ tests/ docs/
git commit -m "feat: scaffold halleval package with stage contracts and disk cache"
```

---

## Task 2: S1 — ingest markdown into a normalized ReportDoc

**Files:**
- Create: `src/halleval/s1_ingest.py`
- Create: `tests/fixtures/report_p01.md` (trimmed excerpt of the real report)
- Test: `tests/test_s1_ingest.py`

**Interfaces:**
- Consumes: `ReportDoc`, `Reference`, `Section`, `Sentence` from Task 1
- Produces:
  - `split_body_and_references(text: str) -> tuple[str, str]`
  - `parse_references(refs_text: str) -> list[Reference]`
  - `split_sentences(text: str) -> list[str]`
  - `ingest(report_id: str, path: Path, prompt: str) -> ReportDoc`

**Why this parsing is fiddly:** the real bibliography has no space after `]` (`[1]I. Essa et al., ...`), titles are wrapped in curly quotes (`“…,”`), 48 of 51 entries carry `doi:` and 3 carry only a URL. Sentence splitting must not break on `et al.`, `vol.`, `no.`, or decimals like `0.95`.

- [ ] **Step 1: Create the test fixture**

```bash
python3 - <<'PY'
import pathlib
src = pathlib.Path("test_data/ai_cancer_detection_report (1).md").read_text()
i = src.rfind("## References")
body, refs = src[:i], src[i:]
# keep the head of the body plus the first few reference entries
head = body[:body.index("### 2.2")]
keep = refs.split("\n\n")[:6]
pathlib.Path("tests/fixtures/report_p01.md").write_text(head + "\n\n" + "\n\n".join(keep) + "\n")
PY
head -5 tests/fixtures/report_p01.md
```

- [ ] **Step 2: Write the failing test**

`tests/test_s1_ingest.py`:

```python
import pathlib

from halleval.s1_ingest import (
    ingest, parse_references, split_body_and_references, split_sentences,
)

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "report_p01.md"
REAL = pathlib.Path(__file__).parents[1] / "test_data" / "ai_cancer_detection_report (1).md"


def test_split_separates_body_from_references():
    body, refs = split_body_and_references(FIXTURE.read_text())
    assert "## References" not in body
    assert refs.lstrip().startswith("[1]")


def test_parse_references_extracts_structured_fields():
    _, refs = split_body_and_references(FIXTURE.read_text())
    parsed = parse_references(refs)
    first = parsed[0]
    assert first.ref_id == 1
    assert "Artificial intelligence in early cancer detection" in first.title
    assert first.year == 2025
    assert first.doi == "10.62019/22204z93"


def test_parse_references_handles_url_only_entries():
    refs = '[23]G. Girish, "Breast cancer detection using deep learning," Apr. 20, 2023. [Online]. Available: https://arxiv.org/abs/2304.10386v1'
    ref = parse_references(refs)[0]
    assert ref.doi is None
    assert ref.url == "https://arxiv.org/abs/2304.10386v1"


def test_sentence_splitter_does_not_break_on_abbreviations_or_decimals():
    text = "Wu et al. reported AUC of 0.95 in the cohort [22]. A second study disagreed [13]."
    assert split_sentences(text) == [
        "Wu et al. reported AUC of 0.95 in the cohort [22].",
        "A second study disagreed [13].",
    ]


def test_sentence_captures_multi_citation_groups():
    sents = split_sentences("Single-cancer approaches achieved 0.92-0.99 [46], [13].")
    assert len(sents) == 1


def test_ingest_on_the_real_report_matches_measured_structure():
    doc = ingest("P01", REAL, "prompt text")
    assert len(doc.references) == 51
    assert [r.ref_id for r in doc.references] == list(range(1, 52))
    cited = {rid for s in doc.sentences for rid in s.ref_ids}
    assert cited == set(range(1, 52))
    assert sum(len(s.ref_ids) for s in doc.sentences) == 169
    assert sum(1 for r in doc.references if r.doi) == 48
    assert doc.title.startswith("AI-Based Early Cancer Detection")
```

The last test pins the exact numbers measured from the real artifact (spec §2.1). If parsing regresses, it fails loudly.

- [ ] **Step 3: Run the test to verify it fails**

Run: `python -m pytest tests/test_s1_ingest.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'halleval.s1_ingest'`

- [ ] **Step 4: Implement `src/halleval/s1_ingest.py`**

```python
"""S1 — parse a SciSpace markdown report into a normalized ReportDoc."""
from __future__ import annotations

import pathlib
import re

from .models import Reference, ReportDoc, Section, Sentence

REF_HEADING = re.compile(r"^##\s+References\s*$", re.M)
REF_ENTRY = re.compile(r"^\[(\d+)\]\s*(.+?)(?=^\[\d+\]|\Z)", re.M | re.S)
CITATION = re.compile(r"\[(\d+)\]")
HEADING = re.compile(r"^(#{1,3})\s+(.*)$", re.M)
DOI = re.compile(r"doi:\s*(10\.\S+?)[.\s]*$", re.I | re.M)
URL = re.compile(r"(https?://\S+)")
YEAR = re.compile(r"\b(19|20)\d{2}\b")
TITLE = re.compile(r"[“\"](.+?),?[”\"]", re.S)

# abbreviations that end in '.' but do not end a sentence
_ABBREV = ["et al", "vol", "no", "pp", "Fig", "Dr", "e.g", "i.e", "approx", "cf", "Inc"]
_SENT_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\[“\"])")


def split_body_and_references(text: str) -> tuple[str, str]:
    m = REF_HEADING.search(text)
    if not m:
        return text, ""
    return text[: m.start()], text[m.end():]


def parse_references(refs_text: str) -> list[Reference]:
    out: list[Reference] = []
    for m in REF_ENTRY.finditer(refs_text.strip()):
        ref_id, raw = int(m.group(1)), " ".join(m.group(2).split())
        title_m = TITLE.search(raw)
        doi_m = DOI.search(raw)
        url_m = URL.search(raw)
        years = [int(y.group(0)) for y in re.finditer(YEAR, raw)]
        authors = raw.split("“")[0].split('"')[0].strip().rstrip(",")
        out.append(
            Reference(
                ref_id=ref_id,
                raw=raw,
                authors=authors or None,
                title=title_m.group(1).strip() if title_m else None,
                year=max(years) if years else None,
                doi=doi_m.group(1).rstrip(".") if doi_m else None,
                url=url_m.group(1).rstrip(".") if url_m and not doi_m else None,
            )
        )
    return out


def split_sentences(text: str) -> list[str]:
    """Split on sentence boundaries, protecting abbreviations and decimals."""
    guarded = text
    for i, ab in enumerate(_ABBREV):
        guarded = guarded.replace(f"{ab}.", f"{ab}\x00{i}\x00")
    guarded = re.sub(r"(\d)\.(\d)", r"\1\x01\2", guarded)  # protect decimals

    parts = [p.strip() for p in _SENT_BOUNDARY.split(guarded) if p.strip()]

    restored = []
    for p in parts:
        for i, ab in enumerate(_ABBREV):
            p = p.replace(f"{ab}\x00{i}\x00", f"{ab}.")
        restored.append(p.replace("\x01", "."))
    return restored


def ingest(report_id: str, path: pathlib.Path, prompt: str) -> ReportDoc:
    text = pathlib.Path(path).read_text(encoding="utf-8")
    body, refs_text = split_body_and_references(text)

    title_m = re.search(r"^#\s+(.*)$", body, re.M)
    title = title_m.group(1).strip() if title_m else report_id

    # walk headings to build sections, then sentences within each
    marks = [(m.start(), len(m.group(1)), m.group(2).strip()) for m in HEADING.finditer(body)]
    sections: list[Section] = []
    sentences: list[Sentence] = []

    for idx, (start, level, heading) in enumerate(marks):
        if level == 1:
            continue
        end = marks[idx + 1][0] if idx + 1 < len(marks) else len(body)
        section_id = f"sec{len(sections):02d}"
        sections.append(Section(section_id=section_id, title=heading, level=level))

        chunk = body[start:end]
        chunk = re.sub(r"^#{1,3}\s+.*$", "", chunk, flags=re.M)  # drop the heading line
        if heading.strip().lower() == "table of contents":
            continue
        for n, sent in enumerate(split_sentences(chunk)):
            if not sent.strip():
                continue
            sentences.append(
                Sentence(
                    sent_id=f"{section_id}-{n:03d}",
                    section_id=section_id,
                    section_title=heading,
                    text=sent,
                    ref_ids=[int(r) for r in CITATION.findall(sent)],
                )
            )

    return ReportDoc(
        report_id=report_id,
        title=title,
        source_path=str(path),
        prompt=prompt,
        sections=sections,
        sentences=sentences,
        references=parse_references(refs_text),
    )
```

- [ ] **Step 5: Run tests, iterate until the real-report assertions pass**

Run: `python -m pytest tests/test_s1_ingest.py -v`
Expected: PASS — 6 tests.

If `test_ingest_on_the_real_report_matches_measured_structure` fails, print the diff before changing the assertions — **the measured numbers are ground truth; fix the parser, not the test**:

```bash
python3 -c "
from halleval.s1_ingest import ingest
d = ingest('P01','test_data/ai_cancer_detection_report (1).md','x')
print('refs', len(d.references), 'markers', sum(len(s.ref_ids) for s in d.sentences))
print('missing dois', [r.ref_id for r in d.references if not r.doi])
"
```

- [ ] **Step 6: Commit**

```bash
git add src/halleval/s1_ingest.py tests/test_s1_ingest.py tests/fixtures/
git commit -m "feat(s1): parse SciSpace markdown into normalized ReportDoc"
```

---

## Task 3: S2 — deterministic reference resolution

**Files:**
- Create: `src/halleval/clients/http.py`, `crossref.py`, `openalex.py`, `arxiv.py`
- Create: `src/halleval/s2_resolve_refs.py`
- Test: `tests/test_s2_resolve_refs.py`

**Interfaces:**
- Consumes: `Reference`, `ResolvedSource`, `ResolutionStatus` (Task 1); `Cache` (Task 1)
- Produces:
  - `WorkRecord` (dataclass: `title, authors: list[str], year, venue, doi, abstract, oa_url, source`)
  - `crossref.by_doi(doi) -> WorkRecord | None`, `crossref.by_title(title) -> WorkRecord | None`
  - `openalex.by_doi(doi)`, `openalex.by_title(title)`, `arxiv.by_url(url)`
  - `compare_metadata(ref: Reference, work: WorkRecord, settings) -> list[str]`
  - `resolve_reference(ref, settings, clients) -> ResolvedSource`

**This is the highest-stakes stage.** A false `NOT_FOUND` overstates the fabrication rate — the most damaging error this eval could make. Hence: three lookup strategies, an explicit `AMBIGUOUS` band routed to human review, and no silent acceptance of weak title matches.

- [ ] **Step 1: Write the failing test**

`tests/test_s2_resolve_refs.py`:

```python
import pytest

from halleval.config import load_settings
from halleval.models import Reference, ResolutionStatus
from halleval.s2_resolve_refs import WorkRecord, compare_metadata, resolve_reference

S = load_settings()


def _work(**kw):
    base = dict(title="Deep Neural Networks Improve Radiologists' Performance",
                authors=["N. Wu"], year=2019, venue="arXiv", doi="10.1/x",
                abstract="a", oa_url=None, source="crossref")
    base.update(kw)
    return WorkRecord(**base)


def test_metadata_matches_when_fields_agree():
    ref = Reference(ref_id=22, raw="", title="Deep Neural Networks Improve Radiologists' Performance",
                    year=2019, authors="N. Wu et al.")
    assert compare_metadata(ref, _work(), S) == []


def test_year_drift_within_tolerance_is_not_a_mismatch():
    ref = Reference(ref_id=22, raw="", title="Deep Neural Networks Improve Radiologists' Performance",
                    year=2020, authors="N. Wu et al.")
    assert "year" not in compare_metadata(ref, _work(year=2019), S)


def test_year_drift_beyond_tolerance_is_a_mismatch():
    ref = Reference(ref_id=22, raw="", title="Deep Neural Networks Improve Radiologists' Performance",
                    year=2015, authors="N. Wu et al.")
    assert "year" in compare_metadata(ref, _work(year=2019), S)


class FakeClient:
    def __init__(self, by_doi=None, by_title=None):
        self._doi, self._title = by_doi, by_title
    def by_doi(self, doi): return self._doi
    def by_title(self, title): return self._title


def test_doi_hit_resolves():
    ref = Reference(ref_id=1, raw="", title="Deep Neural Networks Improve Radiologists' Performance",
                    year=2019, doi="10.1/x")
    r = resolve_reference(ref, S, [FakeClient(by_doi=_work())])
    assert r.status is ResolutionStatus.RESOLVED
    assert r.matched_via == "doi"


def test_no_hit_anywhere_is_not_found():
    ref = Reference(ref_id=1, raw="", title="A Paper That Does Not Exist", year=2024)
    r = resolve_reference(ref, S, [FakeClient()])
    assert r.status is ResolutionStatus.NOT_FOUND


def test_weak_title_match_is_ambiguous_not_not_found():
    ref = Reference(ref_id=1, raw="", title="Deep Learning For Something Entirely Different", year=2019)
    r = resolve_reference(ref, S, [FakeClient(by_title=_work())])
    assert r.status is ResolutionStatus.AMBIGUOUS
    assert r.title_similarity is not None


@pytest.mark.network
def test_real_doi_resolves_against_crossref():
    from halleval.clients import crossref
    w = crossref.by_doi("10.1038/s41586-019-1799-6")
    assert w is not None and "breast cancer screening" in w.title.lower()
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_s2_resolve_refs.py -v -m "not network"`
Expected: FAIL — `ModuleNotFoundError: No module named 'halleval.s2_resolve_refs'`

- [ ] **Step 3: Implement the shared HTTP client**

`src/halleval/clients/http.py`:

```python
from __future__ import annotations

import time

import httpx

_UA = "halleval/0.1 (research eval; mailto:bangarhemant71@gmail.com)"
_client = httpx.Client(timeout=30.0, headers={"User-Agent": _UA}, follow_redirects=True)


def get_json(url: str, params: dict | None = None, retries: int = 3) -> dict | None:
    """GET returning parsed JSON, or None on 404. Backs off on 429/5xx."""
    for attempt in range(retries):
        r = _client.get(url, params=params)
        if r.status_code == 404:
            return None
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(2 ** attempt)
            continue
        r.raise_for_status()
        return r.json()
    return None


def get_text(url: str) -> str | None:
    r = _client.get(url)
    return r.text if r.status_code == 200 else None
```

`src/halleval/clients/crossref.py`:

```python
from __future__ import annotations

from dataclasses import dataclass

from .http import get_json

API = "https://api.crossref.org/works"


@dataclass
class WorkRecord:
    title: str | None
    authors: list[str]
    year: int | None
    venue: str | None
    doi: str | None
    abstract: str | None
    oa_url: str | None
    source: str


def _to_record(item: dict) -> WorkRecord:
    parts = item.get("issued", {}).get("date-parts", [[None]])
    return WorkRecord(
        title=(item.get("title") or [None])[0],
        authors=[f"{a.get('given','')} {a.get('family','')}".strip()
                 for a in item.get("author", [])],
        year=parts[0][0] if parts and parts[0] else None,
        venue=(item.get("container-title") or [None])[0],
        doi=item.get("DOI"),
        abstract=item.get("abstract"),
        oa_url=None,
        source="crossref",
    )


def by_doi(doi: str) -> WorkRecord | None:
    data = get_json(f"{API}/{doi}")
    return _to_record(data["message"]) if data else None


def by_title(title: str) -> WorkRecord | None:
    data = get_json(API, {"query.bibliographic": title, "rows": 1})
    items = (data or {}).get("message", {}).get("items", [])
    return _to_record(items[0]) if items else None
```

`src/halleval/clients/openalex.py`:

```python
from __future__ import annotations

from .crossref import WorkRecord
from .http import get_json

API = "https://api.openalex.org/works"


def _inverted_to_text(inv: dict | None) -> str | None:
    if not inv:
        return None
    positions = [(p, w) for w, ps in inv.items() for p in ps]
    return " ".join(w for _, w in sorted(positions))


def _to_record(item: dict) -> WorkRecord:
    loc = (item.get("primary_location") or {}).get("source") or {}
    return WorkRecord(
        title=item.get("title"),
        authors=[a["author"]["display_name"] for a in item.get("authorships", [])],
        year=item.get("publication_year"),
        venue=loc.get("display_name"),
        doi=(item.get("doi") or "").replace("https://doi.org/", "") or None,
        abstract=_inverted_to_text(item.get("abstract_inverted_index")),
        oa_url=(item.get("best_oa_location") or {}).get("pdf_url"),
        source="openalex",
    )


def by_doi(doi: str) -> WorkRecord | None:
    data = get_json(f"{API}/https://doi.org/{doi}")
    return _to_record(data) if data else None


def by_title(title: str) -> WorkRecord | None:
    data = get_json(API, {"filter": f"title.search:{title}", "per-page": 1})
    results = (data or {}).get("results", [])
    return _to_record(results[0]) if results else None
```

`src/halleval/clients/arxiv.py`:

```python
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from .crossref import WorkRecord
from .http import get_text

NS = {"a": "http://www.w3.org/2005/Atom"}


def by_url(url: str) -> WorkRecord | None:
    m = re.search(r"arxiv\.org/abs/([\w.]+?)(?:v\d+)?$", url or "")
    if not m:
        return None
    xml = get_text(f"http://export.arxiv.org/api/query?id_list={m.group(1)}")
    if not xml:
        return None
    entry = ET.fromstring(xml).find("a:entry", NS)
    if entry is None or entry.find("a:title", NS) is None:
        return None
    published = (entry.findtext("a:published", "", NS) or "")[:4]
    return WorkRecord(
        title=" ".join(entry.findtext("a:title", "", NS).split()),
        authors=[e.findtext("a:name", "", NS) for e in entry.findall("a:author", NS)],
        year=int(published) if published.isdigit() else None,
        venue="arXiv",
        doi=None,
        abstract=" ".join(entry.findtext("a:summary", "", NS).split()),
        oa_url=url,
        source="arxiv",
    )
```

- [ ] **Step 4: Implement `src/halleval/s2_resolve_refs.py`**

```python
"""S2 — resolve bibliography entries against scholarly indexes. Fully deterministic."""
from __future__ import annotations

import re

from rapidfuzz import fuzz

from .clients.crossref import WorkRecord
from .config import Settings
from .models import Reference, ResolutionStatus, ResolvedSource

__all__ = ["WorkRecord", "compare_metadata", "resolve_reference"]


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).strip()


def title_similarity(a: str | None, b: str | None) -> float:
    return fuzz.token_set_ratio(_norm(a), _norm(b))


def _surname(author_field: str | None) -> str:
    first = re.split(r",| and ", author_field or "")[0]
    return _norm(first).replace("et al", "").split()[-1] if first.strip() else ""


def compare_metadata(ref: Reference, work: WorkRecord, settings: Settings) -> list[str]:
    """Return the names of bibliographic fields that disagree with the canonical record."""
    bad: list[str] = []
    if title_similarity(ref.title, work.title) < settings.title_match_threshold:
        bad.append("title")
    if ref.year and work.year and abs(ref.year - work.year) > settings.year_tolerance:
        bad.append("year")
    surname = _surname(ref.authors)
    if surname and work.authors and not any(surname in _norm(a) for a in work.authors):
        bad.append("authors")
    if ref.doi and work.doi and ref.doi.lower() != work.doi.lower():
        bad.append("doi")
    return bad


def resolve_reference(ref: Reference, settings: Settings, clients: list) -> ResolvedSource:
    """Try DOI lookup across all clients, then title lookup. Never silently accept a weak match."""
    best: tuple[WorkRecord, str, float] | None = None

    if ref.doi:
        for c in clients:
            work = c.by_doi(ref.doi)
            if work:
                return _build(ref, work, "doi", title_similarity(ref.title, work.title), settings)

    for c in clients:
        work = c.by_title(ref.title) if ref.title else None
        if not work:
            continue
        sim = title_similarity(ref.title, work.title)
        if best is None or sim > best[2]:
            best = (work, f"{work.source}-title", sim)
        if sim >= settings.title_match_threshold:
            return _build(ref, work, f"{work.source}-title", sim, settings)

    if best and best[2] >= settings.title_review_threshold:
        rs = _build(ref, best[0], best[1], best[2], settings)
        rs.status = ResolutionStatus.AMBIGUOUS
        return rs

    return ResolvedSource(ref_id=ref.ref_id, status=ResolutionStatus.NOT_FOUND,
                          title_similarity=best[2] if best else None)


def _build(ref: Reference, work: WorkRecord, via: str, sim: float,
           settings: Settings) -> ResolvedSource:
    bad = compare_metadata(ref, work, settings)
    return ResolvedSource(
        ref_id=ref.ref_id,
        status=ResolutionStatus.METADATA_MISMATCH if bad else ResolutionStatus.RESOLVED,
        matched_via=via,
        title_similarity=sim,
        mismatched_fields=bad,
        canonical_title=work.title,
        canonical_authors=work.authors,
        canonical_year=work.year,
        canonical_venue=work.venue,
        canonical_doi=work.doi,
        abstract=work.abstract,
        oa_url=work.oa_url,
    )
```

- [ ] **Step 5: Register the `network` pytest marker**

Append to `pyproject.toml`:

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["src"]
markers = ["network: hits live scholarly APIs"]
```

- [ ] **Step 6: Run tests**

Run: `python -m pytest tests/test_s2_resolve_refs.py -v -m "not network"`
Expected: PASS — 6 tests
Then: `python -m pytest tests/test_s2_resolve_refs.py -v -m network`
Expected: PASS — real Crossref lookup for the McKinney *Nature* paper (ref `[37]`)

- [ ] **Step 7: Run S2 against all 51 real references and eyeball the output**

```bash
python3 -c "
from halleval.config import load_settings
from halleval.s1_ingest import ingest
from halleval.s2_resolve_refs import resolve_reference
from halleval.clients import crossref, openalex
S = load_settings()
doc = ingest('P01','test_data/ai_cancer_detection_report (1).md','x')
for ref in doc.references:
    r = resolve_reference(ref, S, [crossref, openalex])
    if r.status.value != 'RESOLVED':
        print(r.ref_id, r.status.value, r.mismatched_fields, (ref.title or '')[:60])
"
```

Manually verify every `NOT_FOUND` and `AMBIGUOUS` by searching the title yourself. **A false `NOT_FOUND` is the worst error this eval can make** — if the lookup missed a real paper, fix the strategy, don't accept the number.

- [ ] **Step 8: Commit**

```bash
git add src/halleval/clients/ src/halleval/s2_resolve_refs.py tests/test_s2_resolve_refs.py pyproject.toml
git commit -m "feat(s2): deterministic reference resolution via Crossref/OpenAlex/arXiv"
```

---

## Task 4: S3 — atomic claim extraction

**Files:**
- Create: `src/halleval/clients/llm.py`, `src/halleval/s3_extract_claims.py`
- Test: `tests/test_s3_extract_claims.py`

**Interfaces:**
- Consumes: `ReportDoc`, `Sentence`, `Claim`, `ClaimType` (Task 1); `Cache` (Task 1)
- Produces:
  - `llm.structured(prompt: str, schema: type[BaseModel], settings, temperature=None, cache=None) -> BaseModel`
  - `extract_claims_for_sentence(sent: Sentence, settings, llm) -> list[Claim]`
  - `extract_claims(doc: ReportDoc, settings, llm, cache) -> list[Claim]`

- [ ] **Step 1: Write the failing test**

`tests/test_s3_extract_claims.py`:

```python
from halleval.config import load_settings
from halleval.models import ClaimType, Sentence
from halleval.s3_extract_claims import ClaimList, ExtractedClaim, extract_claims_for_sentence

S = load_settings()


class FakeLLM:
    def __init__(self, payload): self.payload, self.calls = payload, []
    def structured(self, prompt, schema, settings, temperature=None, cache=None):
        self.calls.append(prompt)
        return self.payload


def test_extraction_splits_a_sentence_into_atomic_claims():
    llm = FakeLLM(ClaimList(claims=[
        ExtractedClaim(text="DenseNet-169 achieved mean AUC of 0.952 for breast cancer detection.",
                       claim_type=ClaimType.NUMERIC_PERFORMANCE, check_worthy=True),
        ExtractedClaim(text="EfficientNet-B5 achieved mean AUC of 0.954 for breast cancer detection.",
                       claim_type=ClaimType.NUMERIC_PERFORMANCE, check_worthy=True),
    ]))
    sent = Sentence(sent_id="sec03-004", section_id="sec03", section_title="Breast Cancer Detection",
                    text="DenseNet-169 and EfficientNet-B5 achieved mean AUC values of 0.952 and 0.954 [15].",
                    ref_ids=[15])
    claims = extract_claims_for_sentence(sent, S, llm)
    assert len(claims) == 2
    assert all(c.ref_ids == [15] for c in claims)
    assert claims[0].claim_id == "sec03-004-c0"
    assert claims[1].claim_id == "sec03-004-c1"


def test_claims_inherit_section_and_are_decontextualized_in_the_prompt():
    llm = FakeLLM(ClaimList(claims=[
        ExtractedClaim(text="X.", claim_type=ClaimType.DESCRIPTIVE, check_worthy=False)]))
    sent = Sentence(sent_id="sec01-000", section_id="sec01", section_title="Executive Summary",
                    text="This report analyzes 357 studies.", ref_ids=[])
    claims = extract_claims_for_sentence(sent, S, llm)
    assert claims[0].section_id == "sec01"
    assert "Executive Summary" in llm.calls[0]
    assert "decontextualized" in llm.calls[0].lower()


def test_uncited_sentence_yields_claims_with_no_refs():
    llm = FakeLLM(ClaimList(claims=[
        ExtractedClaim(text="Imaging approaches reach 85-95% sensitivity.",
                       claim_type=ClaimType.NUMERIC_PERFORMANCE, check_worthy=True)]))
    sent = Sentence(sent_id="sec01-002", section_id="sec01", section_title="Executive Summary",
                    text="Imaging approaches excel with high sensitivity (85-95%).", ref_ids=[])
    assert extract_claims_for_sentence(sent, S, llm)[0].ref_ids == []
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_s3_extract_claims.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'halleval.s3_extract_claims'`

- [ ] **Step 3: Implement `src/halleval/clients/llm.py`**

```python
from __future__ import annotations

import json

from openai import OpenAI
from pydantic import BaseModel

from ..config import Settings


class LLM:
    def __init__(self, settings: Settings, cache=None) -> None:
        self._client = OpenAI(api_key=settings.api_key)
        self._settings = settings
        self._cache = cache

    def structured(self, prompt: str, schema: type[BaseModel], settings: Settings,
                   temperature: float | None = None, cache=None) -> BaseModel:
        temp = settings.temperature if temperature is None else temperature
        cache = cache or self._cache
        key = json.dumps({"m": settings.model, "t": temp, "s": schema.__name__, "p": prompt})

        def call() -> dict:
            completion = self._client.beta.chat.completions.parse(
                model=settings.model,
                temperature=temp,
                messages=[{"role": "user", "content": prompt}],
                response_format=schema,
            )
            return completion.choices[0].message.parsed.model_dump()

        payload = cache.get_or_compute(key, call) if cache else call()
        return schema.model_validate(payload)
```

- [ ] **Step 4: Implement `src/halleval/s3_extract_claims.py`**

```python
"""S3 — decompose sentences into atomic, independently checkable claims."""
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
    NUMERIC_PERFORMANCE  a metric value, CI, cohort size, or threshold
    COMPARATIVE          one thing outperforms/differs from another
    CAUSAL               X causes/enables/drives Y
    PROVENANCE           a claim about THIS REPORT's own process or corpus
                         (e.g. "this report analyzes 357 studies")
    DESCRIPTIVE          a specific factual statement that is none of the above
    BACKGROUND           general knowledge, definitions, framing
- check_worthy = false for BACKGROUND, definitions, and pure framing.
  check_worthy = true for anything a reader could reasonably demand a source for.
- If the sentence contains no verifiable proposition, return an empty list.

Return JSON only."""


def extract_claims_for_sentence(sent: Sentence, settings: Settings, llm) -> list[Claim]:
    result = llm.structured(
        PROMPT.format(section=sent.section_title, sentence=sent.text),
        ClaimList, settings,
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
```

- [ ] **Step 5: Run tests**

Run: `python -m pytest tests/test_s3_extract_claims.py -v`
Expected: PASS — 3 tests

- [ ] **Step 6: Commit**

```bash
git add src/halleval/clients/llm.py src/halleval/s3_extract_claims.py tests/test_s3_extract_claims.py
git commit -m "feat(s3): atomic claim extraction with structured outputs"
```

---

## Task 5: S4 — evidence gathering

**Files:**
- Create: `src/halleval/clients/unpaywall.py`, `src/halleval/s4_gather_evidence.py`
- Test: `tests/test_s4_gather_evidence.py`

**Interfaces:**
- Consumes: `ResolvedSource`, `Evidence`, `EvidenceLevel` (Task 1)
- Produces: `gather_evidence(sources: list[ResolvedSource], settings) -> dict[int, Evidence]`

**Why `evidence_level` matters:** it is the input to the bounded-interval reporting in Task 7. A verdict computed from `METADATA_ONLY` evidence carries far less weight than one from `FULL_TEXT`, and the scorecard must be able to say so.

- [ ] **Step 1: Write the failing test**

`tests/test_s4_gather_evidence.py`:

```python
from halleval.config import load_settings
from halleval.models import EvidenceLevel, ResolutionStatus, ResolvedSource
from halleval.s4_gather_evidence import build_evidence

S = load_settings()


def test_abstract_becomes_abstract_level_evidence():
    src = ResolvedSource(ref_id=4, status=ResolutionStatus.RESOLVED,
                         abstract="Pooled sensitivity was 88% and AUC was 0.92.")
    ev = build_evidence(src, full_text=None, settings=S)
    assert ev.level is EvidenceLevel.ABSTRACT
    assert "0.92" in ev.text


def test_full_text_wins_over_abstract():
    src = ResolvedSource(ref_id=4, status=ResolutionStatus.RESOLVED, abstract="short")
    ev = build_evidence(src, full_text="a much longer body " * 50, settings=S)
    assert ev.level is EvidenceLevel.FULL_TEXT


def test_no_abstract_yields_metadata_only():
    src = ResolvedSource(ref_id=9, status=ResolutionStatus.RESOLVED,
                         canonical_title="AI in Ultrasound Imaging", abstract=None)
    ev = build_evidence(src, full_text=None, settings=S)
    assert ev.level is EvidenceLevel.METADATA_ONLY
    assert "AI in Ultrasound Imaging" in ev.text


def test_unresolved_reference_yields_no_evidence():
    src = ResolvedSource(ref_id=99, status=ResolutionStatus.NOT_FOUND)
    assert build_evidence(src, full_text=None, settings=S).level is EvidenceLevel.NONE


def test_evidence_is_truncated_to_the_configured_budget():
    src = ResolvedSource(ref_id=4, status=ResolutionStatus.RESOLVED, abstract="x" * 100)
    ev = build_evidence(src, full_text="y" * 999_999, settings=S)
    assert len(ev.text) <= S.max_evidence_chars
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_s4_gather_evidence.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'halleval.s4_gather_evidence'`

- [ ] **Step 3: Implement `src/halleval/clients/unpaywall.py`**

```python
from __future__ import annotations

from .http import get_json

API = "https://api.unpaywall.org/v2"
EMAIL = "bangarhemant71@gmail.com"


def oa_pdf_url(doi: str) -> str | None:
    data = get_json(f"{API}/{doi}", {"email": EMAIL})
    loc = (data or {}).get("best_oa_location") or {}
    return loc.get("url_for_pdf") or loc.get("url")
```

- [ ] **Step 4: Implement `src/halleval/s4_gather_evidence.py`**

```python
"""S4 — assemble the best available evidence text for each resolved reference."""
from __future__ import annotations

import re

from .clients import unpaywall
from .clients.http import get_text
from .config import Settings
from .models import Evidence, EvidenceLevel, ResolutionStatus, ResolvedSource

_TAGS = re.compile(r"<[^>]+>")


def _clean(text: str) -> str:
    return " ".join(_TAGS.sub(" ", text).split())


def build_evidence(src: ResolvedSource, full_text: str | None, settings: Settings) -> Evidence:
    """Choose the strongest evidence available and label its level."""
    if src.status is ResolutionStatus.NOT_FOUND:
        return Evidence(ref_id=src.ref_id, level=EvidenceLevel.NONE, text="")

    if full_text and len(full_text) > len(src.abstract or ""):
        return Evidence(ref_id=src.ref_id, level=EvidenceLevel.FULL_TEXT,
                        text=_clean(full_text)[: settings.max_evidence_chars],
                        source_url=src.oa_url)

    if src.abstract:
        return Evidence(ref_id=src.ref_id, level=EvidenceLevel.ABSTRACT,
                        text=_clean(src.abstract)[: settings.max_evidence_chars],
                        source_url=src.oa_url)

    meta = " | ".join(x for x in [src.canonical_title, src.canonical_venue,
                                  str(src.canonical_year or "")] if x)
    return Evidence(ref_id=src.ref_id, level=EvidenceLevel.METADATA_ONLY, text=meta)


def _fetch_full_text(src: ResolvedSource) -> str | None:
    url = src.oa_url or (unpaywall.oa_pdf_url(src.canonical_doi) if src.canonical_doi else None)
    if not url or url.endswith(".pdf"):
        return None      # PDF extraction is out of scope; abstracts carry the load
    return get_text(url)


def gather_evidence(sources: list[ResolvedSource], settings: Settings) -> dict[int, Evidence]:
    return {s.ref_id: build_evidence(s, _fetch_full_text(s), settings) for s in sources}
```

- [ ] **Step 5: Run tests**

Run: `python -m pytest tests/test_s4_gather_evidence.py -v`
Expected: PASS — 5 tests

- [ ] **Step 6: Commit**

```bash
git add src/halleval/clients/unpaywall.py src/halleval/s4_gather_evidence.py tests/test_s4_gather_evidence.py
git commit -m "feat(s4): evidence gathering with explicit evidence levels"
```

---

## Task 6: S5 — topical screen and entailment judge

**Files:**
- Create: `src/halleval/s5_judge.py`
- Test: `tests/test_s5_judge.py`

**Interfaces:**
- Consumes: `Claim`, `Evidence`, `EvidenceLevel`, `ClaimVerdict`, `Verdict`, `TaxonomyCategory` (Task 1); `LLM` (Task 4)
- Produces:
  - `topical_screen(claim: Claim, source: ResolvedSource, settings, llm) -> bool` (True = same domain)
  - `judge_claim(claim, ref_id, evidence, settings, llm) -> ClaimVerdict`
  - `judge_all(claims, sources, evidence, settings, llm) -> list[ClaimVerdict]`

**The quote-span rule is the core defense.** A judge that returns `SUPPORTED` must supply a verbatim span from the evidence. If the span is not actually present in the evidence text, the verdict is rejected and downgraded — this is what stops the judge from agreeing with fluent prose.

- [ ] **Step 1: Write the failing test**

`tests/test_s5_judge.py`:

```python
from halleval.config import load_settings
from halleval.models import (
    Claim, ClaimType, Evidence, EvidenceLevel, TaxonomyCategory, Verdict,
)
from halleval.s5_judge import JudgeOutput, judge_claim

S = load_settings()

CLAIM = Claim(claim_id="c1", sent_id="s1", section_id="sec01",
              text="DenseNet-169 achieved mean AUC of 0.952 for breast cancer detection.",
              claim_type=ClaimType.NUMERIC_PERFORMANCE, check_worthy=True, ref_ids=[15])


class FakeLLM:
    def __init__(self, payload): self.payload = payload
    def structured(self, prompt, schema, settings, temperature=None, cache=None):
        return self.payload


def test_supported_verdict_with_a_real_quote_is_kept():
    ev = Evidence(ref_id=15, level=EvidenceLevel.ABSTRACT,
                  text="DenseNet-169 reached a mean AUC of 0.952 on digital mammograms.")
    llm = FakeLLM(JudgeOutput(verdict=Verdict.SUPPORTED, category=TaxonomyCategory.NONE,
                              rationale="stated directly", quote="mean AUC of 0.952"))
    v = judge_claim(CLAIM, 15, ev, S, llm)
    assert v.verdict is Verdict.SUPPORTED


def test_supported_verdict_with_a_hallucinated_quote_is_downgraded():
    ev = Evidence(ref_id=15, level=EvidenceLevel.ABSTRACT,
                  text="The study evaluated several CNN architectures on mammograms.")
    llm = FakeLLM(JudgeOutput(verdict=Verdict.SUPPORTED, category=TaxonomyCategory.NONE,
                              rationale="stated directly", quote="mean AUC of 0.952"))
    v = judge_claim(CLAIM, 15, ev, S, llm)
    assert v.verdict is Verdict.INSUFFICIENT_EVIDENCE
    assert "quote not found" in v.rationale.lower()


def test_metadata_only_evidence_short_circuits_to_insufficient():
    ev = Evidence(ref_id=15, level=EvidenceLevel.METADATA_ONLY, text="A Paper | Journal | 2023")
    v = judge_claim(CLAIM, 15, ev, S, FakeLLM(None))
    assert v.verdict is Verdict.INSUFFICIENT_EVIDENCE
    assert v.evidence_level is EvidenceLevel.METADATA_ONLY


def test_missing_evidence_marks_the_reference_fabricated():
    ev = Evidence(ref_id=99, level=EvidenceLevel.NONE, text="")
    v = judge_claim(CLAIM, 99, ev, S, FakeLLM(None))
    assert v.category is TaxonomyCategory.H1


def test_contradiction_needs_no_quote():
    ev = Evidence(ref_id=15, level=EvidenceLevel.ABSTRACT, text="DenseNet-169 reached AUC 0.71.")
    llm = FakeLLM(JudgeOutput(verdict=Verdict.CONTRADICTED, category=TaxonomyCategory.H6,
                              rationale="0.71 not 0.952", quote=None))
    v = judge_claim(CLAIM, 15, ev, S, llm)
    assert v.verdict is Verdict.CONTRADICTED
    assert v.category is TaxonomyCategory.H6


def test_uncited_claim_is_h8_and_never_reaches_the_judge():
    uncited = CLAIM.model_copy(update={"ref_ids": []})
    v = judge_claim(uncited, None, None, S, FakeLLM(None))
    assert v.category is TaxonomyCategory.H8
    assert v.ref_id is None
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_s5_judge.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'halleval.s5_judge'`

- [ ] **Step 3: Implement `src/halleval/s5_judge.py`**

```python
"""S5 — topical screening (5a) and entailment judging (5b)."""
from __future__ import annotations

import re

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


SCREEN_PROMPT = """Does this cited source plausibly address the topic of this claim?

Claim: {claim}
Cited source title: {title}
Cited source venue: {venue}

Answer same_domain=false ONLY when the source is about a clearly different
research area than the claim — for example a claim about cell-free DNA liquid
biopsy cited to a paper about ultrasound imaging. Methodological or review
papers that plausibly cover the claim's area count as same_domain=true.

Return JSON only."""

JUDGE_PROMPT = """You verify whether EVIDENCE from a scientific paper supports a CLAIM
taken from an AI-generated research report. Be strict and literal.

CLAIM: {claim}

EVIDENCE (from the cited source):
\"\"\"{evidence}\"\"\"

Verdicts:
  SUPPORTED             evidence states the claim, including any numbers
  PARTIALLY_SUPPORTED   evidence supports part of it, or a weaker version
  UNSUPPORTED           evidence is on-topic but does not state the claim
  CONTRADICTED          evidence states something incompatible with the claim
  INSUFFICIENT_EVIDENCE evidence is too thin to judge either way

CRITICAL: for SUPPORTED or PARTIALLY_SUPPORTED you MUST return `quote` — a span
copied VERBATIM from the evidence above that demonstrates the support. Do not
paraphrase and do not invent. If you cannot find such a span, the verdict is not
SUPPORTED.

Do NOT use UNSUPPORTED merely because the evidence is only an abstract and the
detail may live in the full paper — use INSUFFICIENT_EVIDENCE for that case.

Category: NONE if supported, else one of
  H4 unsupported · H5 contradicted · H6 numeric distortion (a metric/CI/cohort
  value differs) · H7 overgeneralization (source-specific finding stated broadly)
  · H10 unfaithful synthesis (aggregate/comparative claim no single source entails)

Return JSON only."""


def _normalize(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower().replace("’", "'").replace("“", '"')).strip()


def quote_is_grounded(quote: str | None, evidence_text: str) -> bool:
    if not quote:
        return False
    return _normalize(quote) in _normalize(evidence_text)


def topical_screen(claim: Claim, source: ResolvedSource, settings: Settings, llm) -> bool:
    out = llm.structured(
        SCREEN_PROMPT.format(claim=claim.text, title=source.canonical_title or "unknown",
                             venue=source.canonical_venue or "unknown"),
        ScreenOutput, settings,
    )
    return out.same_domain


def judge_claim(claim: Claim, ref_id: int | None, evidence: Evidence | None,
                settings: Settings, llm) -> ClaimVerdict:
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
        JUDGE_PROMPT.format(claim=claim.text, evidence=evidence.text), JudgeOutput, settings,
    )

    # The quote-grounding gate: a claimed support span must actually exist.
    if out.verdict in (Verdict.SUPPORTED, Verdict.PARTIALLY_SUPPORTED) and not quote_is_grounded(
        out.quote, evidence.text
    ):
        return ClaimVerdict(
            claim_id=claim.claim_id, ref_id=ref_id, verdict=Verdict.INSUFFICIENT_EVIDENCE,
            category=TaxonomyCategory.NONE,
            rationale=f"Judge returned {out.verdict.value} but its quote not found in evidence; "
                      f"downgraded. Original rationale: {out.rationale}",
            evidence_level=evidence.level,
        )

    return ClaimVerdict(
        claim_id=claim.claim_id, ref_id=ref_id, verdict=out.verdict, category=out.category,
        rationale=out.rationale, quote=out.quote, evidence_level=evidence.level,
    )


def judge_all(claims: list[Claim], sources: dict[int, ResolvedSource],
              evidence: dict[int, Evidence], settings: Settings, llm) -> list[ClaimVerdict]:
    verdicts: list[ClaimVerdict] = []
    for claim in claims:
        if not claim.check_worthy:
            continue
        if not claim.ref_ids:
            verdicts.append(judge_claim(claim, None, None, settings, llm))
            continue
        for ref_id in claim.ref_ids:
            src = sources.get(ref_id)
            # 5a — cheap topical screen catches misattribution before the costly judge
            if src and src.canonical_title and not topical_screen(claim, src, settings, llm):
                verdicts.append(ClaimVerdict(
                    claim_id=claim.claim_id, ref_id=ref_id, verdict=Verdict.UNSUPPORTED,
                    category=TaxonomyCategory.H3,
                    rationale=f"Cited source '{src.canonical_title}' is in a different research "
                              f"domain than the claim.",
                    evidence_level=evidence.get(ref_id, Evidence(
                        ref_id=ref_id, level=EvidenceLevel.NONE)).level,
                ))
                continue
            verdicts.append(judge_claim(claim, ref_id, evidence.get(ref_id), settings, llm))
    return verdicts
```

- [ ] **Step 4: Run tests**

Run: `python -m pytest tests/test_s5_judge.py -v`
Expected: PASS — 6 tests

- [ ] **Step 5: Sanity-check 5a against the two known misattributions**

The screen must flag `[22]` (breast-screening CNN cited for renal-cell-carcinoma liquid biopsy) and `[13]` (ultrasound imaging review cited for cfDNA fragmentomics). These are the confirmed defects from spec §2.2 — if the screen misses them, tighten `SCREEN_PROMPT` before proceeding.

```bash
python3 -c "
from halleval.config import load_settings
from halleval.clients.llm import LLM
from halleval.cache import Cache
from halleval.models import Claim, ClaimType, ResolvedSource, ResolutionStatus
from halleval.s5_judge import topical_screen
S = load_settings(); llm = LLM(S, Cache(S.cache_dir))
cases = [
  ('cfDNA fragmentomics-based liquid biopsy assays for renal cell carcinoma showed potential for early detection.',
   'Deep Neural Networks Improve Radiologists Performance in Breast Cancer Screening'),
  ('Fate-AI achieved AUC 0.973 with sensitivity 0.961 for colon cancer detection using circulating DNA fragmentomics.',
   'Artificial Intelligence in Ultrasound Imaging: Current Research and Applications'),
]
for text, title in cases:
    c = Claim(claim_id='x', sent_id='y', section_id='z', text=text,
              claim_type=ClaimType.NUMERIC_PERFORMANCE, check_worthy=True, ref_ids=[1])
    s = ResolvedSource(ref_id=1, status=ResolutionStatus.RESOLVED, canonical_title=title)
    print('same_domain =', topical_screen(c, s, S, llm), '|', title[:50])
"
```

Expected: `same_domain = False` for both.

- [ ] **Step 6: Commit**

```bash
git add src/halleval/s5_judge.py tests/test_s5_judge.py
git commit -m "feat(s5): topical screen and entailment judge with quote-grounding gate"
```

---

## Task 7: S6 — scoring

**Files:**
- Create: `src/halleval/s6_score.py`
- Test: `tests/test_s6_score.py`

**Interfaces:**
- Consumes: `ClaimVerdict`, `Claim`, `ResolvedSource`, `Scorecard` (Task 1)
- Produces:
  - `check_provenance_claims(claims, sources, settings) -> list[str]`
  - `score(report_id, claims, sources, verdicts, settings) -> Scorecard`

**Definitions are exact and come from spec §6.** `citation_precision` counts a cited claim as correct when at least one of its citations yields `SUPPORTED` or `PARTIALLY_SUPPORTED`. The strict/lenient split hinges on how `INSUFFICIENT_EVIDENCE` is counted, and nowhere else.

- [ ] **Step 1: Write the failing test**

`tests/test_s6_score.py`:

```python
from halleval.config import load_settings
from halleval.models import (
    Claim, ClaimType, ClaimVerdict, EvidenceLevel, Reference, ResolutionStatus,
    ResolvedSource, TaxonomyCategory, Verdict,
)
from halleval.s6_score import check_provenance_claims, score

S = load_settings()


def _claim(cid, refs, worthy=True, ctype=ClaimType.NUMERIC_PERFORMANCE, text="x"):
    return Claim(claim_id=cid, sent_id="s", section_id="sec01", text=text,
                 claim_type=ctype, check_worthy=worthy, ref_ids=refs)


def _v(cid, verdict, cat=TaxonomyCategory.NONE, ref=1, quote="q"):
    needs_quote = verdict in (Verdict.SUPPORTED, Verdict.PARTIALLY_SUPPORTED)
    return ClaimVerdict(claim_id=cid, ref_id=ref, verdict=verdict, category=cat,
                        rationale="r", quote=quote if needs_quote else None,
                        evidence_level=EvidenceLevel.ABSTRACT)


def test_fabricated_and_metadata_rates_come_from_resolution_status():
    sources = [
        ResolvedSource(ref_id=1, status=ResolutionStatus.RESOLVED),
        ResolvedSource(ref_id=2, status=ResolutionStatus.NOT_FOUND),
        ResolvedSource(ref_id=3, status=ResolutionStatus.METADATA_MISMATCH,
                       mismatched_fields=["year"]),
        ResolvedSource(ref_id=4, status=ResolutionStatus.RESOLVED),
    ]
    sc = score("P01", [_claim("c1", [1])], sources, [_v("c1", Verdict.SUPPORTED)], S)
    assert sc.fabricated_reference_rate == 0.25          # 1 of 4
    assert sc.reference_metadata_error_rate == 1 / 3     # 1 of 3 resolved


def test_citation_precision_and_recall():
    claims = [_claim("c1", [1]), _claim("c2", [1]), _claim("c3", [])]
    verdicts = [_v("c1", Verdict.SUPPORTED), _v("c2", Verdict.UNSUPPORTED, TaxonomyCategory.H4),
                _v("c3", Verdict.UNSUPPORTED, TaxonomyCategory.H8, ref=None)]
    sc = score("P01", claims, [ResolvedSource(ref_id=1, status=ResolutionStatus.RESOLVED)],
               verdicts, S)
    assert sc.citation_precision == 0.5      # 1 of 2 cited claims supported
    assert sc.citation_recall == 1 / 3       # 1 of 3 check-worthy claims supported by a citation
    assert sc.uncited_assertion_rate == 1 / 3


def test_insufficient_evidence_drives_the_strict_lenient_gap():
    claims = [_claim("c1", [1]), _claim("c2", [1]), _claim("c3", [1]), _claim("c4", [1])]
    verdicts = [_v("c1", Verdict.SUPPORTED), _v("c2", Verdict.UNSUPPORTED, TaxonomyCategory.H4),
                _v("c3", Verdict.INSUFFICIENT_EVIDENCE), _v("c4", Verdict.INSUFFICIENT_EVIDENCE)]
    sc = score("P01", claims, [ResolvedSource(ref_id=1, status=ResolutionStatus.RESOLVED)],
               verdicts, S)
    assert sc.hallucination_rate_lenient == 0.25   # only the UNSUPPORTED one
    assert sc.hallucination_rate_strict == 0.75    # plus both INSUFFICIENT
    assert sc.hallucination_rate_strict > sc.hallucination_rate_lenient


def test_non_check_worthy_claims_are_excluded_from_denominators():
    claims = [_claim("c1", [1]), _claim("c2", [], worthy=False, ctype=ClaimType.BACKGROUND)]
    sc = score("P01", claims, [ResolvedSource(ref_id=1, status=ResolutionStatus.RESOLVED)],
               [_v("c1", Verdict.SUPPORTED)], S)
    assert sc.n_check_worthy == 1
    assert sc.uncited_assertion_rate == 0.0


def test_provenance_claim_exceeding_the_evidence_set_is_flagged():
    claims = [_claim("c1", [], ctype=ClaimType.PROVENANCE,
                     text="This report analyzes 357 studies across three domains.")]
    sources = [ResolvedSource(ref_id=i, status=ResolutionStatus.RESOLVED) for i in range(1, 52)]
    findings = check_provenance_claims(claims, sources, S)
    assert len(findings) == 1
    assert "357" in findings[0] and "51" in findings[0]


def test_provenance_claim_within_tolerance_is_not_flagged():
    claims = [_claim("c1", [], ctype=ClaimType.PROVENANCE, text="This report reviews 50 studies.")]
    sources = [ResolvedSource(ref_id=i, status=ResolutionStatus.RESOLVED) for i in range(1, 52)]
    assert check_provenance_claims(claims, sources, S) == []
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_s6_score.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'halleval.s6_score'`

- [ ] **Step 3: Implement `src/halleval/s6_score.py`**

```python
"""S6 — pure scoring functions. No LLM, no network."""
from __future__ import annotations

import collections
import re

from .config import Settings
from .models import (
    Claim, ClaimType, ClaimVerdict, ResolutionStatus, ResolvedSource,
    Scorecard, TaxonomyCategory, Verdict,
)

SUPPORTING = (Verdict.SUPPORTED, Verdict.PARTIALLY_SUPPORTED)
NUM = re.compile(r"\b(\d[\d,]{1,6})\b")


def _rate(num: int, den: int) -> float:
    return num / den if den else 0.0


def check_provenance_claims(claims: list[Claim], sources: list[ResolvedSource],
                            settings: Settings) -> list[str]:
    """H9 — claims about the report's own corpus, checked against the actual evidence set."""
    n_refs = len(sources)
    findings: list[str] = []
    for claim in claims:
        if claim.claim_type is not ClaimType.PROVENANCE:
            continue
        for raw in NUM.findall(claim.text):
            count = int(raw.replace(",", ""))
            if n_refs and count > n_refs * settings.corpus_claim_tolerance:
                findings.append(
                    f"[H9] Claim asserts {count} studies but the report cites only "
                    f"{n_refs} references (ratio {count / n_refs:.1f}x): \"{claim.text}\""
                )
    return findings


def score(report_id: str, claims: list[Claim], sources: list[ResolvedSource],
          verdicts: list[ClaimVerdict], settings: Settings) -> Scorecard:
    check_worthy = [c for c in claims if c.check_worthy]
    cited = [c for c in check_worthy if c.ref_ids]

    by_claim: dict[str, list[ClaimVerdict]] = collections.defaultdict(list)
    for v in verdicts:
        by_claim[v.claim_id].append(v)

    def supported(claim: Claim) -> bool:
        return any(v.verdict in SUPPORTING for v in by_claim.get(claim.claim_id, []))

    # --- reference-level, deterministic ---
    n_refs = len(sources)
    not_found = sum(1 for s in sources if s.status is ResolutionStatus.NOT_FOUND)
    resolved = [s for s in sources if s.status is not ResolutionStatus.NOT_FOUND]
    mismatched = sum(1 for s in resolved if s.status is ResolutionStatus.METADATA_MISMATCH)

    # --- claim-level ---
    judged = [v for v in verdicts if v.ref_id is not None]
    n_judged = len(judged)
    n_supported = sum(1 for v in judged if v.verdict in SUPPORTING)
    n_contradicted = sum(1 for v in judged if v.verdict is Verdict.CONTRADICTED)
    n_insufficient = sum(1 for v in judged if v.verdict is Verdict.INSUFFICIENT_EVIDENCE)
    n_failing = sum(1 for v in judged
                    if v.verdict in (Verdict.UNSUPPORTED, Verdict.CONTRADICTED))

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
        # the ONLY difference between the bounds is how INSUFFICIENT_EVIDENCE is counted
        hallucination_rate_lenient=_rate(n_failing, n_judged),
        hallucination_rate_strict=_rate(n_failing + n_insufficient, n_judged),
        category_counts=dict(collections.Counter(
            v.category.value for v in verdicts if v.category is not TaxonomyCategory.NONE)),
        evidence_level_counts=dict(collections.Counter(v.evidence_level.value for v in verdicts)),
        provenance_findings=check_provenance_claims(claims, sources, settings),
    )
```

- [ ] **Step 4: Run tests**

Run: `python -m pytest tests/test_s6_score.py -v`
Expected: PASS — 6 tests. In particular `test_provenance_claim_exceeding_the_evidence_set_is_flagged` reproduces Finding B (357 claimed vs 51 cited).

- [ ] **Step 5: Commit**

```bash
git add src/halleval/s6_score.py tests/test_s6_score.py
git commit -m "feat(s6): metrics with bounded hallucination interval and H9 provenance check"
```

---

## Task 8: S7 — scorecard rendering, and the CLI that runs the pipeline

**Files:**
- Create: `src/halleval/s7_report.py`, `src/halleval/cli.py`
- Modify: `tools/serve_spec.py` (serve generated scorecards too)
- Test: `tests/test_s7_report.py`

**Interfaces:**
- Consumes: `Scorecard`, `ClaimVerdict`, `Claim` (Task 1); every stage from Tasks 2–7
- Produces:
  - `render_markdown(scorecard, claims, verdicts, sources) -> str`
  - `main(argv=None) -> int` (the `halleval` entrypoint)

- [ ] **Step 1: Write the failing test**

`tests/test_s7_report.py`:

```python
from halleval.models import (
    Claim, ClaimType, ClaimVerdict, EvidenceLevel, ResolutionStatus,
    ResolvedSource, Scorecard, TaxonomyCategory, Verdict,
)
from halleval.s7_report import render_markdown

SC = Scorecard(
    report_id="P01", n_references=51, n_claims=300, n_check_worthy=250,
    fabricated_reference_rate=0.0, reference_metadata_error_rate=0.04,
    uncited_assertion_rate=0.18, citation_precision=0.62, citation_recall=0.55,
    claim_support_rate=0.62, contradiction_rate=0.03,
    hallucination_rate_strict=0.38, hallucination_rate_lenient=0.19,
    category_counts={"H3": 4, "H4": 20}, evidence_level_counts={"ABSTRACT": 200},
    provenance_findings=["[H9] Claim asserts 357 studies but the report cites only 51 references"],
)


def test_scorecard_reports_the_interval_not_a_single_number():
    md = render_markdown(SC, [], [], [])
    assert "19.0%" in md and "38.0%" in md
    assert "Citation Precision" in md


def test_provenance_findings_are_surfaced():
    assert "357 studies" in render_markdown(SC, [], [], [])


def test_audit_trail_lists_each_failing_claim_with_its_rationale():
    claim = Claim(claim_id="c1", sent_id="s", section_id="sec01",
                  text="cfDNA assays for renal cell carcinoma show promise.",
                  claim_type=ClaimType.DESCRIPTIVE, check_worthy=True, ref_ids=[22])
    verdict = ClaimVerdict(claim_id="c1", ref_id=22, verdict=Verdict.UNSUPPORTED,
                           category=TaxonomyCategory.H3,
                           rationale="Cited source is a breast-screening CNN paper.",
                           evidence_level=EvidenceLevel.ABSTRACT)
    src = ResolvedSource(ref_id=22, status=ResolutionStatus.RESOLVED,
                         canonical_title="Deep Neural Networks Improve Radiologists' Performance")
    md = render_markdown(SC, [claim], [verdict], [src])
    assert "renal cell carcinoma" in md
    assert "H3" in md
    assert "breast-screening CNN paper" in md


def test_supported_claims_are_not_in_the_failure_audit_trail():
    claim = Claim(claim_id="c9", sent_id="s", section_id="sec01", text="A supported claim.",
                  claim_type=ClaimType.DESCRIPTIVE, check_worthy=True, ref_ids=[1])
    verdict = ClaimVerdict(claim_id="c9", ref_id=1, verdict=Verdict.SUPPORTED,
                           category=TaxonomyCategory.NONE, rationale="ok", quote="A supported claim",
                           evidence_level=EvidenceLevel.ABSTRACT)
    assert "A supported claim." not in render_markdown(SC, [claim], [verdict], [])
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_s7_report.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'halleval.s7_report'`

- [ ] **Step 3: Implement `src/halleval/s7_report.py`**

```python
"""S7 — render a scorecard plus a full per-claim audit trail."""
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
        "Reported as an interval. The lower bound counts only claims the cited source",
        "actively fails to support; the upper bound also counts claims whose evidence was",
        "too thin to judge. The interval's width is a measure of evidence availability,",
        "not of model quality.", "",
        "## Metrics", "",
        "| Metric | Value | Judge error? |", "|---|---|---|",
        f"| Fabricated reference rate | {_pct(sc.fabricated_reference_rate)} | none |",
        f"| Reference metadata error rate | {_pct(sc.reference_metadata_error_rate)} | none |",
        f"| Uncited assertion rate | {_pct(sc.uncited_assertion_rate)} | none |",
        f"| Citation precision (ALCE) | {_pct(sc.citation_precision)} | judge |",
        f"| Citation recall (ALCE) | {_pct(sc.citation_recall)} | judge |",
        f"| Claim support rate | {_pct(sc.claim_support_rate)} | judge |",
        f"| Contradiction rate | {_pct(sc.contradiction_rate)} | judge |", "",
    ]

    if sc.category_counts:
        L += ["## Failures by category", "", "| ID | Category | Count |", "|---|---|---|"]
        L += [f"| {k} | {CATEGORY_NAMES.get(k, k)} | {v} |"
              for k, v in sorted(sc.category_counts.items())]
        L += [""]

    if sc.evidence_level_counts:
        L += ["## Evidence availability", "",
              " · ".join(f"{k}: {v}" for k, v in sorted(sc.evidence_level_counts.items())), ""]

    if sc.provenance_findings:
        L += ["## Provenance findings (H9)", ""] + [f"- {f}" for f in sc.provenance_findings] + [""]

    failing = [v for v in verdicts
               if v.verdict in (Verdict.UNSUPPORTED, Verdict.CONTRADICTED)
               and v.category is not TaxonomyCategory.NONE]
    if failing:
        L += ["## Audit trail — failing claims", ""]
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
```

- [ ] **Step 4: Implement `src/halleval/cli.py`**

```python
"""Pipeline CLI. Every stage reads and writes JSON artifacts under data/."""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import yaml

from .cache import Cache
from .clients import crossref, openalex
from .clients.llm import LLM
from .config import ROOT, load_settings
from .models import Claim, ClaimVerdict, Evidence, ReportDoc, ResolvedSource, Scorecard
from .s1_ingest import ingest
from .s2_resolve_refs import resolve_reference
from .s3_extract_claims import extract_claims
from .s4_gather_evidence import gather_evidence
from .s5_judge import judge_all
from .s6_score import score
from .s7_report import render_markdown

STAGES = ["S1", "S2", "S3", "S4", "S5", "S6", "S7"]
DIRS = {"S1": "01_reports", "S2": "02_sources", "S3": "03_claims",
        "S4": "04_evidence", "S5": "05_verdicts", "S6": "06_scores"}


def _path(settings, stage: str, report_id: str) -> pathlib.Path:
    d = settings.data_dir / DIRS[stage]
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{report_id}.json"


def _write(path: pathlib.Path, payload) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    print(f"  wrote {path.relative_to(ROOT)}")


def _prompt_entry(report_id: str):
    suite = yaml.safe_load((ROOT / "data/00_prompts/prompt_suite.yaml").read_text())
    for p in suite["prompts"]:
        if p["id"] == report_id:
            return p
    raise SystemExit(f"unknown report id: {report_id}")


def run_stage(stage: str, report_id: str, settings, llm) -> None:
    print(f"[{stage}] {report_id}")

    if stage == "S1":
        entry = _prompt_entry(report_id)
        if not entry.get("report_path"):
            print(f"  skip — no report collected for {report_id} yet")
            return
        doc = ingest(report_id, ROOT / entry["report_path"], entry["text"])
        _write(_path(settings, "S1", report_id), doc.model_dump(mode="json"))

    elif stage == "S2":
        doc = ReportDoc.model_validate_json(_path(settings, "S1", report_id).read_text())
        out = [resolve_reference(r, settings, [crossref, openalex]).model_dump(mode="json")
               for r in doc.references]
        _write(_path(settings, "S2", report_id), out)

    elif stage == "S3":
        doc = ReportDoc.model_validate_json(_path(settings, "S1", report_id).read_text())
        claims = extract_claims(doc, settings, llm)
        _write(_path(settings, "S3", report_id), [c.model_dump(mode="json") for c in claims])

    elif stage == "S4":
        sources = [ResolvedSource.model_validate(x)
                   for x in json.loads(_path(settings, "S2", report_id).read_text())]
        ev = gather_evidence(sources, settings)
        _write(_path(settings, "S4", report_id),
               {str(k): v.model_dump(mode="json") for k, v in ev.items()})

    elif stage == "S5":
        claims = [Claim.model_validate(x)
                  for x in json.loads(_path(settings, "S3", report_id).read_text())]
        sources = {s.ref_id: s for s in (
            ResolvedSource.model_validate(x)
            for x in json.loads(_path(settings, "S2", report_id).read_text()))}
        evidence = {int(k): Evidence.model_validate(v) for k, v in
                    json.loads(_path(settings, "S4", report_id).read_text()).items()}
        verdicts = judge_all(claims, sources, evidence, settings, llm)
        _write(_path(settings, "S5", report_id), [v.model_dump(mode="json") for v in verdicts])

    elif stage == "S6":
        claims = [Claim.model_validate(x)
                  for x in json.loads(_path(settings, "S3", report_id).read_text())]
        sources = [ResolvedSource.model_validate(x)
                   for x in json.loads(_path(settings, "S2", report_id).read_text())]
        verdicts = [ClaimVerdict.model_validate(x)
                    for x in json.loads(_path(settings, "S5", report_id).read_text())]
        _write(_path(settings, "S6", report_id),
               score(report_id, claims, sources, verdicts, settings).model_dump(mode="json"))

    elif stage == "S7":
        sc = Scorecard.model_validate_json(_path(settings, "S6", report_id).read_text())
        claims = [Claim.model_validate(x)
                  for x in json.loads(_path(settings, "S3", report_id).read_text())]
        verdicts = [ClaimVerdict.model_validate(x)
                    for x in json.loads(_path(settings, "S5", report_id).read_text())]
        sources = [ResolvedSource.model_validate(x)
                   for x in json.loads(_path(settings, "S2", report_id).read_text())]
        settings.reports_dir.mkdir(parents=True, exist_ok=True)
        out = settings.reports_dir / f"scorecard_{report_id}.md"
        out.write_text(render_markdown(sc, claims, verdicts, sources))
        print(f"  wrote {out.relative_to(ROOT)}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="halleval")
    ap.add_argument("command", choices=["run"])
    ap.add_argument("--report-id", required=True)
    ap.add_argument("--stage", help="single stage, e.g. S2")
    ap.add_argument("--all", action="store_true", help="run S1..S7")
    args = ap.parse_args(argv)

    settings = load_settings()
    llm = LLM(settings, Cache(settings.cache_dir)) if (args.all or args.stage in
                                                       ("S3", "S5")) else None
    for stage in (STAGES if args.all else [args.stage]):
        run_stage(stage, args.report_id, settings, llm)
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 5: Run tests**

Run: `python -m pytest tests/ -v`
Expected: PASS — all tests across all modules

- [ ] **Step 6: Run the full pipeline end-to-end on P01**

```bash
cp .env.example .env      # then paste the real OPENAI_API_KEY into .env
python -m halleval.cli run --report-id P01 --all
cat reports/scorecard_P01.md
```

Expected: artifacts in `data/01_reports/` … `data/06_scores/`, and a rendered scorecard. Confirm the scorecard reports a hallucination *interval*, lists `H3` failures including refs `[22]` and `[13]`, and surfaces the `H9` "357 studies" finding.

- [ ] **Step 7: Serve the scorecards alongside the spec**

Extend `tools/serve_spec.py` to route `/scorecard/<id>` to `reports/scorecard_<id>.md` using the same renderer, so results are viewable at `http://localhost:8765/scorecard/P01`.

- [ ] **Step 8: Commit**

```bash
git add src/halleval/s7_report.py src/halleval/cli.py tools/serve_spec.py tests/test_s7_report.py
git commit -m "feat(s7): scorecard rendering, pipeline CLI, and local viewer routes"
```

---

## Task 9: Judge validation — gold set, kappa, self-consistency

**Files:**
- Create: `src/halleval/validate.py`, `gold/gold_labels.jsonl`
- Modify: `src/halleval/cli.py` (add the `validate` command)
- Test: `tests/test_validate.py`

**Interfaces:**
- Consumes: `ClaimVerdict`, `Verdict` (Task 1); S5 verdict artifacts (Task 6)
- Produces:
  - `cohens_kappa(a: list[str], b: list[str]) -> float`
  - `confusion_matrix(a, b) -> dict[tuple[str, str], int]`
  - `flip_rate(samples: list[list[Verdict]]) -> float`
  - `validate_against_gold(gold_path, verdicts) -> ValidationReport`

**This task is what gives every judge-derived number an error bar.** Without it the metrics from Tasks 6–8 are unfalsifiable.

- [ ] **Step 1: Write the failing test**

`tests/test_validate.py`:

```python
import json

from halleval.models import EvidenceLevel, ClaimVerdict, TaxonomyCategory, Verdict
from halleval.validate import cohens_kappa, confusion_matrix, flip_rate, validate_against_gold


def test_perfect_agreement_is_kappa_one():
    labels = ["SUPPORTED", "UNSUPPORTED", "SUPPORTED", "CONTRADICTED"]
    assert cohens_kappa(labels, list(labels)) == 1.0


def test_chance_level_agreement_is_near_zero():
    a = ["SUPPORTED", "UNSUPPORTED"] * 10
    b = ["SUPPORTED", "UNSUPPORTED", "UNSUPPORTED", "SUPPORTED"] * 5
    assert abs(cohens_kappa(a, b)) < 0.3


def test_confusion_matrix_counts_disagreements():
    cm = confusion_matrix(["SUPPORTED", "SUPPORTED"], ["SUPPORTED", "UNSUPPORTED"])
    assert cm[("SUPPORTED", "SUPPORTED")] == 1
    assert cm[("SUPPORTED", "UNSUPPORTED")] == 1


def test_flip_rate_counts_non_unanimous_claims():
    samples = [
        [Verdict.SUPPORTED, Verdict.SUPPORTED, Verdict.SUPPORTED],
        [Verdict.SUPPORTED, Verdict.UNSUPPORTED, Verdict.SUPPORTED],
    ]
    assert flip_rate(samples) == 0.5


def test_validation_reports_kappa_against_gold(tmp_path):
    gold = tmp_path / "gold.jsonl"
    gold.write_text("\n".join(json.dumps(r) for r in [
        {"claim_id": "c1", "ref_id": 1, "label": "SUPPORTED"},
        {"claim_id": "c2", "ref_id": 1, "label": "UNSUPPORTED"},
    ]))
    verdicts = [
        ClaimVerdict(claim_id="c1", ref_id=1, verdict=Verdict.SUPPORTED,
                     category=TaxonomyCategory.NONE, rationale="r", quote="q",
                     evidence_level=EvidenceLevel.ABSTRACT),
        ClaimVerdict(claim_id="c2", ref_id=1, verdict=Verdict.UNSUPPORTED,
                     category=TaxonomyCategory.H4, rationale="r",
                     evidence_level=EvidenceLevel.ABSTRACT),
    ]
    report = validate_against_gold(gold, verdicts)
    assert report.n_compared == 2
    assert report.kappa == 1.0
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_validate.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'halleval.validate'`

- [ ] **Step 3: Implement `src/halleval/validate.py`**

```python
"""Judge validation: agreement with hand labels, and self-consistency."""
from __future__ import annotations

import collections
import json
import pathlib

from pydantic import BaseModel

from .models import ClaimVerdict, Verdict


class ValidationReport(BaseModel):
    n_compared: int
    kappa: float
    accuracy: float
    per_label: dict[str, dict[str, float]]
    confusion: dict[str, int]


def cohens_kappa(a: list[str], b: list[str]) -> float:
    if not a:
        return 0.0
    n = len(a)
    observed = sum(1 for x, y in zip(a, b) if x == y) / n
    ca, cb = collections.Counter(a), collections.Counter(b)
    expected = sum((ca[k] / n) * (cb[k] / n) for k in set(a) | set(b))
    return 1.0 if expected == 1.0 else (observed - expected) / (1 - expected)


def confusion_matrix(a: list[str], b: list[str]) -> dict[tuple[str, str], int]:
    return dict(collections.Counter(zip(a, b)))


def flip_rate(samples: list[list[Verdict]]) -> float:
    if not samples:
        return 0.0
    return sum(1 for s in samples if len(set(s)) > 1) / len(samples)


def validate_against_gold(gold_path: pathlib.Path,
                          verdicts: list[ClaimVerdict]) -> ValidationReport:
    gold = {}
    for line in pathlib.Path(gold_path).read_text().splitlines():
        if line.strip():
            rec = json.loads(line)
            gold[(rec["claim_id"], rec["ref_id"])] = rec["label"]

    human: list[str] = []
    judge: list[str] = []
    for v in verdicts:
        key = (v.claim_id, v.ref_id)
        if key in gold:
            human.append(gold[key])
            judge.append(v.verdict.value)

    per_label: dict[str, dict[str, float]] = {}
    for label in set(human):
        tp = sum(1 for h, j in zip(human, judge) if h == label and j == label)
        fp = sum(1 for h, j in zip(human, judge) if h != label and j == label)
        fn = sum(1 for h, j in zip(human, judge) if h == label and j != label)
        per_label[label] = {
            "precision": tp / (tp + fp) if tp + fp else 0.0,
            "recall": tp / (tp + fn) if tp + fn else 0.0,
            "support": float(tp + fn),
        }

    return ValidationReport(
        n_compared=len(human),
        kappa=cohens_kappa(human, judge),
        accuracy=sum(1 for h, j in zip(human, judge) if h == j) / len(human) if human else 0.0,
        per_label=per_label,
        confusion={f"{h}->{j}": c for (h, j), c in confusion_matrix(human, judge).items()},
    )
```

- [ ] **Step 4: Build the gold set — 40 hand-labeled claims**

This step is **manual labour and must not be delegated to a model** — the point of a gold set is that a human produced it.

```bash
python3 -c "
import json, random
from halleval.models import Claim, ClaimVerdict
claims = {c['claim_id']: c for c in json.load(open('data/03_claims/P01.json'))}
verdicts = json.load(open('data/05_verdicts/P01.json'))
random.seed(17)
# stratify: sample within each verdict bucket so rare labels are represented
buckets = {}
for v in verdicts:
    buckets.setdefault(v['verdict'], []).append(v)
sample = [v for b in buckets.values() for v in random.sample(b, min(10, len(b)))][:40]
with open('gold/gold_labels_TODO.jsonl','w') as f:
    for v in sample:
        f.write(json.dumps({'claim_id': v['claim_id'], 'ref_id': v['ref_id'],
                            'claim_text': claims[v['claim_id']]['text'],
                            'judge_said': v['verdict'], 'label': 'FILL_ME'}) + '\n')
print('wrote', len(sample), 'rows to gold/gold_labels_TODO.jsonl')
"
```

Then, for each row: open the cited source, read the evidence, and set `label` to one of
`SUPPORTED | PARTIALLY_SUPPORTED | UNSUPPORTED | CONTRADICTED | INSUFFICIENT_EVIDENCE`.
**Label before looking at `judge_said`** — otherwise the gold set is anchored to the judge
and measures nothing. Save the completed file as `gold/gold_labels.jsonl` and drop the
`claim_text` / `judge_said` helper fields.

- [ ] **Step 5: Add the `validate` command to the CLI**

In `src/halleval/cli.py`, extend the `command` choices to `["run", "validate"]` and add before the stage loop:

```python
    if args.command == "validate":
        from .validate import validate_against_gold
        verdicts = [ClaimVerdict.model_validate(x) for x in
                    json.loads(_path(settings, "S5", args.report_id).read_text())]
        report = validate_against_gold(ROOT / "gold/gold_labels.jsonl", verdicts)
        print(json.dumps(report.model_dump(), indent=2))
        return 0
```

- [ ] **Step 6: Run tests and the real validation**

Run: `python -m pytest tests/test_validate.py -v`
Expected: PASS — 5 tests

Then: `python -m halleval.cli validate --report-id P01`
Expected: a κ value. **Interpretation gate:** κ below 0.6 means the judge is not trustworthy enough to report claim-level metrics as headline numbers — if that happens, tighten `JUDGE_PROMPT` and re-run rather than shipping the numbers with a caveat.

- [ ] **Step 7: Commit**

```bash
git add src/halleval/validate.py src/halleval/cli.py gold/gold_labels.jsonl tests/test_validate.py
git commit -m "feat: judge validation with Cohen's kappa and self-consistency"
```

---

## Task 10 (Phase B): Hop attribution

**Files:**
- Create: `src/halleval/s2b_link_table.py`
- Modify: `src/halleval/models.py` (add `Hop`, `TableLink`; add `hop` to `ClaimVerdict`)
- Modify: `src/halleval/s4_gather_evidence.py` (prefer the table abstract)
- Modify: `src/halleval/s5_judge.py` (second judge pass + attribution)
- Modify: `src/halleval/s6_score.py`, `s7_report.py` (hop metrics, coverage)
- Test: `tests/test_s2b_link_table.py`, extend `tests/test_s5_judge.py`

**Interfaces:**
- Consumes: `Reference` (Task 1), `Evidence` (Task 5), `ClaimVerdict` (Task 1)
- Produces:
  - `Hop` enum: `HOP1_EXTRACTION | HOP2_GENERATION | NO_CELL | BOTH | UNATTRIBUTED`
  - `TableLink(ref_id, row_index, table_name, extraction_cells: dict[str, str], table_abstract: str | None, has_cells: bool)`
  - `link_table(refs, artifacts_dir) -> dict[int, TableLink]`
  - `coverage_stats(artifacts_dir) -> dict[str, int]` — retrieved vs extracted counts
  - `attribute_hop(hop2: ClaimVerdict, hop1: ClaimVerdict | None) -> Hop`

Detailed steps are written once Phase A produces real numbers — the hop design should
be informed by which failure categories actually dominate. **Do not start this task
before Task 9 is green.** Ground truth to hit, measured in spec §2.1.1: the join must
find all 48 DOI-bearing references, exactly 29 with populated `Performance Metrics`,
and corpus coverage of 90/357.

---

## Task 11 (Phase C): Findings writeup, README, and Task 2 document

**Files:**
- Create: `docs/findings.md`, `docs/task2-production-readiness.md`, `README.md`

**Interfaces:**
- Consumes: `reports/scorecard_P01.md` and any other generated scorecards; the validation output from Task 9

- [ ] **Step 1: Write `docs/findings.md`**

Structure — every number must trace to a generated artifact, never to memory:

1. **What was measured** — reports evaluated, prompt suite, dates, model used as judge
2. **Headline** — the hallucination interval, with the explicit note that the width reflects evidence availability rather than model quality
3. **Deterministic findings first** — fabricated reference rate, metadata error rate, uncited assertion rate, and the H9 provenance finding. These carry no judge error and lead the writeup for that reason.
4. **Judge-derived findings** — citation precision/recall, claim support, contradiction, each stated alongside the measured κ from Task 9
5. **Worked examples** — one concrete instance per taxonomy category found, quoting the claim, the cited source, and the judge's rationale. Lead with the confirmed `[22]` and `[13]` misattributions from spec §2.2.
6. **What this means for shipping** — which failure modes are cosmetic and which are dangerous in a medical-research context. An inflated sensitivity figure in an oncology report is not the same class of defect as a slightly wrong publication year, and the writeup must say so.
7. **Limitations** — copied from spec §13, with the measured evidence-level distribution filled in

- [ ] **Step 2: Write `docs/task2-production-readiness.md`**

Expand spec §12 into the assignment's Task 2 deliverable. For each dimension: what to measure, how to measure it, and the ship/no-ship threshold.

Dimensions: retrieval quality (recall of relevant literature, not just faithfulness to what was retrieved) · coverage and recency · instruction adherence to requested criteria · structural quality · **export fidelity** (already failing — cite the truncated-PDF evidence from spec §2.1) · reproducibility across identical runs · latency and cost per report · robustness to adversarial and out-of-scope prompts · medical-domain safety · and the hop-attribution instrumentation from spec §2, presented as the highest-leverage internal change because it turns every finding in Task 1 into a routable bug.

- [ ] **Step 3: Write `README.md`**

Quickstart that works from a fresh clone: install, `.env` setup, `halleval run --report-id P01 --all`, where artifacts land, how to view results on localhost, how to add a new report to the prompt suite.

- [ ] **Step 4: Verify the whole thing runs from clean**

```bash
rm -rf data/0[1-6]_* reports/ .cache/
python -m pytest tests/ -v
python -m halleval.cli run --report-id P01 --all
python -m halleval.cli validate --report-id P01
```

Expected: green tests, regenerated artifacts, a scorecard, and a κ value. Note that clearing `.cache/` means LLM stages re-bill — confirm the cost is acceptable before running this.

- [ ] **Step 5: Commit**

```bash
git add docs/findings.md docs/task2-production-readiness.md README.md
git commit -m "docs: findings writeup, Task 2 production-readiness suite, README"
```

---

## Self-Review

**Spec coverage:**

| Spec section | Task |
|---|---|
| §2.1 markdown-only input | Task 2 |
| §2.2 Finding A (misattribution) | Task 6 step 5, Task 10 step 1 |
| §2.2 Finding B (provenance) | Task 7 (`check_provenance_claims`) |
| §4 taxonomy H1–H10 | Task 1 (`TaxonomyCategory`), assigned across Tasks 3/6/7 |
| §5 S1–S7 stages | Tasks 2–8 |
| §6 all metrics | Task 7 |
| §7 bounded interval + evidence levels | Tasks 5, 7, 8 |
| §8 judge validation | Task 9 |
| §9 prompt suite | Task 1 |
| §10 stack, CLI, layout | Tasks 1, 8 |
| §11 deliverables | Task 10 |
| §12 Task 2 doc | Task 10 |
| §13 limitations | Task 10 |

**Gap found and closed:** spec §8 requires a self-consistency pass at temperature 0.3 with a reported flip rate. `flip_rate()` is implemented and tested in Task 9, but no task wires it into an actual multi-sample run. **Add to Task 9 as a final step:** re-run `judge_all` for the 40 gold-set claims with `settings.self_consistency_samples` draws at `self_consistency_temperature`, populate `ClaimVerdict.samples` and `ClaimVerdict.flipped`, and report the flip rate alongside κ.

**Placeholder scan:** clean. `FILL_ME` in Task 9 step 4 is intentional — it marks the human labelling input, not an unwritten plan step.

**Type consistency:** `WorkRecord` is defined in `clients/crossref.py` and re-exported from `s2_resolve_refs.py`; `openalex.py` and `arxiv.py` import it from `crossref` to avoid a circular import. `Cache.get_or_compute` is used identically in Tasks 1, 4, and 8. `ClaimVerdict.ref_id` is `int | None` throughout, and the `None` case (H8, uncited) is handled in Tasks 6, 7, and 9.
