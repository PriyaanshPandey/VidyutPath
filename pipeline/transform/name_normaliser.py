"""Deterministic Indian state & district name normaliser for Phase 2."""

from __future__ import annotations

import re

# Single-token state abbreviations expanded only when the whole input (or standalone phrase) matches.
STATE_ABBREVIATIONS: dict[str, str] = {
    "an": "andaman and nicobar",
    "ap": "andhra pradesh",
    "ar": "arunachal pradesh",
    "as": "assam",
    "br": "bihar",
    "cg": "chhattisgarh",
    "ch": "chandigarh",
    "dd": "dadra and nagar haveli and daman and diu",
    "dl": "delhi",
    "dnh": "dadra and nagar haveli and daman and diu",
    "dnhdd": "dadra and nagar haveli and daman and diu",
    "ga": "goa",
    "gj": "gujarat",
    "hp": "himachal pradesh",
    "hr": "haryana",
    "jh": "jharkhand",
    "jk": "jammu and kashmir",
    "ka": "karnataka",
    "kl": "kerala",
    "la": "ladakh",
    "ld": "lakshadweep",
    "mh": "maharashtra",
    "ml": "meghalaya",
    "mn": "manipur",
    "mp": "madhya pradesh",
    "mz": "mizoram",
    "nl": "nagaland",
    "od": "odisha",
    "or": "odisha",
    "pb": "punjab",
    "py": "puducherry",
    "rj": "rajasthan",
    "sk": "sikkim",
    "tg": "telangana",
    "tn": "tamil nadu",
    "tr": "tripura",
    "ts": "telangana",
    "uk": "uttarakhand",
    "up": "uttar pradesh",
    "wb": "west bengal",
}

# Inline abbreviation patterns expanded before punctuation stripping.
PHRASE_ABBREVIATIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bd\s*&\s*nh\b", re.IGNORECASE), "dadra and nagar haveli"),
    (re.compile(r"\bdnh\b", re.IGNORECASE), "dadra and nagar haveli"),
    (re.compile(r"\bd\s*&\s*d\b", re.IGNORECASE), "daman and diu"),
    (re.compile(r"\bdd\b", re.IGNORECASE), "daman and diu"),
    (re.compile(r"\ba\s*&\s*n\b", re.IGNORECASE), "andaman and nicobar"),
    (re.compile(r"\bj\s*&\s*k\b", re.IGNORECASE), "jammu and kashmir"),
    (re.compile(r"\bnct\b", re.IGNORECASE), " "),
    (re.compile(r"\bdistt\.?\b", re.IGNORECASE), " "),
    (re.compile(r"\bdist\.?\b", re.IGNORECASE), " "),
    (re.compile(r"\bmgmt\b", re.IGNORECASE), "management"),
    (re.compile(r"\bmt\.?\b", re.IGNORECASE), "mount"),
    (re.compile(r"\bst\.?\b", re.IGNORECASE), "saint"),
)

# Historical & transliteration variants unified to canonical boundary spellings.
TRANSLITERATION_VARIANTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\borissa\b"), "odisha"),
    (re.compile(r"\buttaranchal\b"), "uttarakhand"),
    (re.compile(r"\buttrakhand\b"), "uttarakhand"),
    (re.compile(r"\bpondicherry\b"), "puducherry"),
    (re.compile(r"\bbengaluru\b"), "bangalore"),
    (re.compile(r"\bmysuru\b"), "mysore"),
    (re.compile(r"\bbelagavi\b"), "belgaum"),
    (re.compile(r"\bkalaburagi\b"), "gulbarga"),
    (re.compile(r"\bshivamogga\b"), "shimoga"),
    (re.compile(r"\btumakuru\b"), "tumkur"),
    (re.compile(r"\bvijayapura\b"), "bijapur"),
    (re.compile(r"\bballari\b"), "bellary"),
    (re.compile(r"\bmangaluru\b"), "mangalore"),
    (re.compile(r"\bhubballi\b"), "hubli"),
    (re.compile(r"\bgurugram\b"), "gurgaon"),
    (re.compile(r"\bprayagraj\b"), "allahabad"),
    (re.compile(r"\bayodhya\b"), "faizabad"),
    (re.compile(r"\bchhatrapati\s+sambhajinagar\b"), "aurangabad"),
    (re.compile(r"\bsambhajinagar\b"), "aurangabad"),
    (re.compile(r"\bdharashiv\b"), "osmanabad"),
    (re.compile(r"\bnarmadapuram\b"), "hoshangabad"),
    (re.compile(r"\btrivandrum\b"), "thiruvananthapuram"),
    (re.compile(r"\bcalicut\b"), "kozhikode"),
    (re.compile(r"\btrichur\b"), "thrissur"),
    (re.compile(r"\bquilon\b"), "kollam"),
    (re.compile(r"\bcalcutta\b"), "kolkata"),
    (re.compile(r"\bbombay\b"), "mumbai"),
    (re.compile(r"\bmadras\b"), "chennai"),
    (re.compile(r"\bbaroda\b"), "vadodara"),
    (re.compile(r"\bvizag\b"), "visakhapatnam"),
    (re.compile(r"\balleppey\b"), "alappuzha"),
    (re.compile(r"\bpalghat\b"), "palakkad"),
    (re.compile(r"\btanjore\b"), "thanjavur"),
    (re.compile(r"\btuticorin\b"), "thoothukkudi"),
    (re.compile(r"\btrichinopoly\b"), "tiruchirappalli"),
    (re.compile(r"\btrichy\b"), "tiruchirappalli"),
    (re.compile(r"\bcannore\b"), "kannur"),
    (re.compile(r"\bbalasore\b"), "baleshwar"),
    (re.compile(r"\bburdwan\b"), "barddhaman"),
    (re.compile(r"\bcooch\s+behar\b"), "koch bihar"),
    (re.compile(r"\bahmedabad\b"), "ahmadabad"),
    (re.compile(r"\bahmednagar\b"), "ahmadnagar"),
    (re.compile(r"\bbaramulla\b"), "baramula"),
    (re.compile(r"\bbarabanki\b"), "bara banki"),
    (re.compile(r"\bbanaskantha\b"), "banas kantha"),
    (re.compile(r"\bsabarkantha\b"), "sabar kantha"),
    (re.compile(r"\bpanchmahal\b"), "panch mahals"),
)

ADMIN_NOISE_WORDS: frozenset[str] = frozenset(
    {
        "district",
        "dist",
        "distt",
        "zilla",
        "zila",
        "state",
        "ut",
        "union",
        "territory",
        "nct",
        "island",
        "islands",
        "division",
        "of",
        "the",
    }
)


def normalise_name(text: str | None, *, strip_admin_words: bool = True) -> str:
    """Normalise Indian state/district names deterministically.

    Steps:
    1. Lowercase & handle empty input.
    2. Expand known phrase abbreviations (D&NH, D&D, A&N, J&K, NCT, Dist).
    3. Unify '&' / '+' to ' and '.
    4. Strip punctuation and collapse whitespace.
    5. Expand single-token ISO/postal state abbreviations (e.g. 'UP' -> 'uttar pradesh').
    6. Strip boilerplate admin words ('district', 'ut', 'island', 'of', 'the', etc.).
    7. Unify historical/transliteration variants (e.g. Orissa->Odisha, Bengaluru->Bangalore).
    """
    if text is None:
        return ""
    s = str(text).strip().lower()
    if not s:
        return ""

    # Strip leading/trailing "in-" ISO prefix when passed as IN-KA, IN-DL, etc.
    if re.fullmatch(r"in[-_\s][a-z]{2}", s):
        code = s[-2:]
        if code in STATE_ABBREVIATIONS:
            s = STATE_ABBREVIATIONS[code]

    for pat, repl in PHRASE_ABBREVIATIONS:
        s = pat.sub(f" {repl} ", s)

    s = s.replace("&", " and ").replace("+", " and ")
    s = s.replace("'", "")
    s = re.sub(r"[^a-z0-9\s]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()

    if not s:
        return ""

    tokens = s.split()
    if len(tokens) == 1 and tokens[0] in STATE_ABBREVIATIONS:
        s = STATE_ABBREVIATIONS[tokens[0]]
        tokens = s.split()

    if strip_admin_words:
        filtered = [t for t in tokens if t not in ADMIN_NOISE_WORDS]
        if filtered:
            tokens = filtered

    s = " ".join(tokens)

    for pat, repl in TRANSLITERATION_VARIANTS:
        s = pat.sub(repl, s)

    s = re.sub(r"\s+", " ", s).strip()
    return s
