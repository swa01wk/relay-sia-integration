"""Speech key terms for the SIA agents, generated from SIA's master data (E3, E5).

Speech recognition mishears names it has never seen: mall names, cities, sales categories, unit
types and Cenomi's own words. This writes one phrase per line, English and Arabic files, from
``backend/app/data/master_data.json`` so the lists follow the seed. The bridge reads one with
``SIA_BRIDGE_KEYTERMS_FILE`` and gives it to Relay as its agents' key terms.

    python scripts/keyterms.py vendor/send-inquiry-agent/backend/app/data/master_data.json stack/keyterms
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

MAX_TERMS = 100  # Relay's cap per agent
MAX_CHARS = 50
FIXED = {
    "en": ["Cenomi", "Tenant Central", "leasing inquiry", "CR number", "VAT certificate", "Company Profile", "Brand Profile"],
    "ar": ["سينومي", "تيننت سنترال", "استفسار تأجير", "السجل التجاري"],
}


def _clean(terms: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for term in terms:
        term = " ".join(str(term).replace("·", " ").split())
        if term and len(term) <= MAX_CHARS and term.lower() not in seen:
            seen.add(term.lower())
            out.append(term)
    return out[:MAX_TERMS]


def build(master: dict, language: str) -> list[str]:
    ar = language == "ar"
    terms = list(FIXED[language])
    for mall in master.get("malls", []):
        terms.append(mall.get("name_ar" if ar else "name", ""))
        if ar:
            terms.extend(mall.get("aliases", []))
    for key in ("cities", "unit_types", "sales_categories", "sales_category_groups"):
        terms.extend(item.get("label_ar" if ar else "label", "") for item in master.get(key, []))
    return _clean(terms)


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    master = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    for language in ("en", "ar"):
        terms = build(master, language)
        (out / f"sia-{language}.txt").write_text("\n".join(terms) + "\n", encoding="utf-8")
        print(f"{language}: {len(terms)} terms")


if __name__ == "__main__":
    main()
