"""Runtime configuration and constants for the additive `ux_service` package."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROLE_PUBLIC = "PUBLIC"
ROLE_STATE = "STATE_OFFICER"
ROLE_CENTRAL = "CENTRAL_OFFICER"

WORKFLOW_STATUSES: tuple[str, ...] = (
    "DRAFT",
    "SUBMITTED",
    "RETURNED",
    "ALLOCATED",
    "PLAN_CONFIRMED",
    "IN_EXECUTION",
    "COMPLETED",
)

SITE_STATUSES: tuple[str, ...] = (
    "Planned",
    "Site verified",
    "Under installation",
    "Completed",
    "Cannot build",
)

OVERRIDE_REASONS: tuple[str, ...] = (
    "land",
    "grid",
    "permission",
    "safety",
    "other",
)


@dataclass(frozen=True)
class UXSettings:
    """Configuration values loaded from environment with safe local defaults."""

    root_dir: Path
    db_path: Path
    jwt_secret: str
    cookie_name: str
    idle_timeout_sec: int
    demo_mode: bool
    secure_cookie: bool
    financial_year: str


STATE_NAME_TO_ISO: dict[str, str] = {
    "andaman and nicobar islands": "AN",
    "andaman & nicobar": "AN",
    "andhra pradesh": "AP",
    "arunachal pradesh": "AR",
    "assam": "AS",
    "bihar": "BR",
    "chandigarh": "CH",
    "chhattisgarh": "CG",
    "dadra and nagar haveli and daman and diu": "DN",
    "dadra & nagar haveli": "DN",
    "daman & diu": "DD",
    "delhi": "DL",
    "nct of delhi": "DL",
    "goa": "GA",
    "gujarat": "GJ",
    "haryana": "HR",
    "himachal pradesh": "HP",
    "jammu and kashmir": "JK",
    "jammu & kashmir": "JK",
    "jharkhand": "JH",
    "karnataka": "KA",
    "kerala": "KL",
    "ladakh": "LA",
    "lakshadweep": "LD",
    "madhya pradesh": "MP",
    "maharashtra": "MH",
    "manipur": "MN",
    "meghalaya": "ML",
    "mizoram": "MZ",
    "nagaland": "NL",
    "odisha": "OD",
    "orissa": "OD",
    "puducherry": "PY",
    "punjab": "PB",
    "rajasthan": "RJ",
    "sikkim": "SK",
    "tamil nadu": "TN",
    "telangana": "TS",
    "tripura": "TR",
    "uttar pradesh": "UP",
    "uttarakhand": "UK",
    "uttaranchal": "UK",
    "west bengal": "WB",
}


def state_iso_code(state_name: str, fallback_code: str = "") -> str:
    """Resolve clean 2-letter ISO/RTO code for any Indian State/UT name."""
    norm = " ".join(str(state_name or "").strip().lower().split())
    if norm in STATE_NAME_TO_ISO:
        return STATE_NAME_TO_ISO[norm]
    words = [w for w in norm.replace("&", " ").split() if w not in {"and", "of", "the"}]
    if len(words) >= 2:
        return f"{words[0][0]}{words[1][0]}".upper()
    if norm:
        return norm[:2].upper()
    return fallback_code[:2].upper() or "IN"


def load_ux_settings(*, root_dir: Path | None = None) -> UXSettings:
    """Load additive UX service settings from environment variables."""
    resolved_root = root_dir or Path(__file__).resolve().parents[1]
    raw_db = os.getenv("UX_DB_PATH", str(resolved_root / "data" / "ux_workflow.sqlite"))
    db_path = Path(raw_db)
    if not db_path.is_absolute():
        db_path = resolved_root / db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)

    return UXSettings(
        root_dir=resolved_root,
        db_path=db_path,
        jwt_secret=os.getenv("UX_JWT_SECRET", "vidyutpath-ux-dev-secret-change-in-prod-2026"),
        cookie_name=os.getenv("UX_COOKIE_NAME", "vidyut_session"),
        idle_timeout_sec=int(os.getenv("UX_IDLE_TIMEOUT_SEC", "1800")),
        demo_mode=os.getenv("UX_DEMO_MODE", "true").lower() in {"1", "true", "yes"},
        secure_cookie=os.getenv("UX_SECURE_COOKIE", "false").lower() in {"1", "true", "yes"},
        financial_year=os.getenv("UX_FINANCIAL_YEAR", "2026-27"),
    )
