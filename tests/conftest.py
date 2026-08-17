import pathlib

import pytest

ROOT = pathlib.Path(__file__).parents[1]
REAL = ROOT / "test_data" / "ai_cancer_detection_report (1).md"
ARTIFACTS = ROOT / "test_data" / "agent_artifacts_P01"

needs_report = pytest.mark.skipif(
    not REAL.exists(),
    reason="SciSpace report not present; see README 'Adding a report'",
)
needs_artifacts = pytest.mark.skipif(
    not ARTIFACTS.exists(),
    reason="agent artifacts not present; see README 'Adding a report'",
)
