"""Anti-hardcoding gate (TESTING.md, P00_scaffold.md, AGENT_RULES §2).

Scans production code under `evplan/` (excluding `config/` and `synth/`) for
forbidden literal patterns: Indian state/UT names, hardcoded weight vectors,
and large INR cost/demand numeric constants.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

EVPLAN_ROOT = Path(__file__).resolve().parents[2] / "evplan"
EXEMPT_DIRS = {"config", "synth"}

FORBIDDEN_STATES = [
    "andhra pradesh",
    "arunachal pradesh",
    "assam",
    "bihar",
    "chhattisgarh",
    "goa",
    "gujarat",
    "haryana",
    "himachal pradesh",
    "jharkhand",
    "karnataka",
    "kerala",
    "madhya pradesh",
    "maharashtra",
    "manipur",
    "meghalaya",
    "mizoram",
    "nagaland",
    "odisha",
    "punjab",
    "rajasthan",
    "sikkim",
    "tamil nadu",
    "telangana",
    "tripura",
    "uttar pradesh",
    "uttarakhand",
    "west bengal",
]

STATE_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(s) for s in FORBIDDEN_STATES) + r")\b",
    re.IGNORECASE,
)


def _iter_production_py_files() -> list[Path]:
    files: list[Path] = []
    for path in EVPLAN_ROOT.rglob("*.py"):
        rel_parts = set(path.relative_to(EVPLAN_ROOT).parts[:-1])
        if rel_parts & EXEMPT_DIRS:
            continue
        files.append(path)
    return sorted(files)


def test_no_hardcoded_state_names_in_evplan() -> None:
    violations: list[str] = []
    for py_file in _iter_production_py_files():
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                # Ignore module/function docstrings
                match = STATE_PATTERN.search(node.value)
                if match:
                    violations.append(f"{py_file}:{node.lineno} literal '{match.group(0)}'")
    assert not violations, f"Hardcoded state names found in evplan/: {violations}"


def test_no_hardcoded_weight_vectors_or_inr_constants() -> None:
    violations: list[str] = []
    for py_file in _iter_production_py_files():
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, (ast.List, ast.Tuple)) and len(node.elts) >= 3:
                nums = [
                    el.value
                    for el in node.elts
                    if isinstance(el, ast.Constant)
                    and isinstance(el.value, float)
                    and 0.0 < el.value < 1.0
                ]
                if len(nums) == len(node.elts) and abs(sum(nums) - 1.0) < 1e-3:
                    violations.append(f"{py_file}:{node.lineno} weight-like vector {nums}")
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, (int, float))
                and not isinstance(node.value, bool)
                and node.value >= 10000
                and py_file.name not in {"exceptions.py", "runner.py"}
            ):
                violations.append(f"{py_file}:{node.lineno} large numeric literal {node.value}")
    assert not violations, f"Hardcoded weights/constants found in evplan/: {violations}"
