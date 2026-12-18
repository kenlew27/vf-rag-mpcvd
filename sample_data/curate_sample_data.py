"""Curate the synthetic MPCVD sample records and literature chunks.

Usage: python sample_data/curate_sample_data.py
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW_RECORDS = HERE / "sample_experiment_records_raw.csv"
RAW_CHUNKS = HERE / "sample_literature_chunks_raw.json"
CURATED_RECORDS = HERE / "curated_experiment_records.csv"
CURATED_CHUNKS = HERE / "curated_literature_chunks.json"
AUDIT_OUT = HERE / "curation_audit.json"

BOILERPLATE_RE = re.compile(
    r"(copyright\s+\d{4}|all rights reserved|^page\s+\d+\s+of\s+\d+)",
    flags=re.IGNORECASE,
)
MIN_CHUNK_CHARS = 60
ENTITY_COLS = frozenset(
    {"process_id", "sample_id", "reactor", "project", "holder_id", "recipe_family"}
)


def _nfkc(val: str) -> str:
    return unicodedata.normalize("NFKC", val).strip()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def curate_records() -> dict:
    with RAW_RECORDS.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        raw_rows = list(reader)

    if "missing_fields_flag" not in fieldnames:
        fieldnames.append("missing_fields_flag")

    seen: set[str] = set()
    kept: list[dict[str, str]] = []
    dups = invalid = nfkc_hits = unit_fixes = missing_flags = 0

    for row in raw_rows:
        norm: dict[str, str] = {}
        for k, v in row.items():
            raw_v = (v or "").strip()
            # NFKC on identifier columns only so U+00B5 in unit strings is preserved.
            if k in ENTITY_COLS:
                nv = _nfkc(raw_v)
                nfkc_hits += int(nv != raw_v)
            else:
                nv = raw_v
            norm[k] = nv

        if norm.get("growth_rate_unit", "").lower() == "um/hr":
            norm["growth_rate_unit"] = "µm/hr"
            unit_fixes += 1

        digest = _sha256(json.dumps(norm, sort_keys=True, ensure_ascii=False))
        if digest in seen:
            dups += 1
            continue
        seen.add(digest)

        try:
            gr = float(norm["growth_rate_µm_hr"])
            pr = float(norm["growth_mean_pressure_torr"])
        except ValueError:
            invalid += 1
            continue
        if gr <= 0 or pr <= 0:
            invalid += 1
            continue

        missing = [
            k for k, v in norm.items()
            if k != "raman_fwhm_cm1" and (v == "" or v.upper() == "NULL")
        ]
        norm["missing_fields_flag"] = ";".join(sorted(missing)) if missing else "none"
        missing_flags += int(bool(missing))
        kept.append(norm)

    with CURATED_RECORDS.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(kept)

    removed = dups + invalid
    return {
        "input_rows": len(raw_rows),
        "removed_duplicates": dups,
        "removed_invalid_physical_range": invalid,
        "total_removed": removed,
        "removed_pct": round(removed / len(raw_rows) * 100, 1) if raw_rows else 0.0,
        "retained_rows": len(kept),
        "nfkc_normalized_entities": nfkc_hits,
        "unit_standardized_rows": unit_fixes,
        "missing_flagged_rows": missing_flags,
    }


def curate_chunks() -> dict:
    raw_chunks = json.loads(RAW_CHUNKS.read_text(encoding="utf-8"))
    seen: dict[str, str] = {}
    kept: list[dict] = []
    boilerplate = same_dup = cross_conflict = 0

    for chunk in raw_chunks:
        text = _nfkc(chunk.get("text", ""))
        scope = _nfkc(chunk.get("document_scope", "external")).lower()
        if len(text) < MIN_CHUNK_CHARS or BOILERPLATE_RE.search(text):
            boilerplate += 1
            continue

        digest = _sha256(re.sub(r"\s+", " ", text).lower())
        if digest in seen:
            if seen[digest] == scope:
                same_dup += 1
            else:
                cross_conflict += 1
            continue

        seen[digest] = scope
        kept.append({**chunk, "text": text, "document_scope": scope, "content_sha256": digest})

    CURATED_CHUNKS.write_text(json.dumps(kept, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    removed = boilerplate + same_dup + cross_conflict
    return {
        "input_chunks": len(raw_chunks),
        "removed_boilerplate_or_short": boilerplate,
        "removed_same_scope_duplicates": same_dup,
        "removed_cross_scope_conflicts": cross_conflict,
        "total_removed": removed,
        "removed_pct": round(removed / len(raw_chunks) * 100, 1) if raw_chunks else 0.0,
        "retained_chunks": len(kept),
    }


def main() -> None:
    audit = {"structured_records": curate_records(), "literature_chunks": curate_chunks()}
    AUDIT_OUT.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")

    r, c = audit["structured_records"], audit["literature_chunks"]
    print(f"Records: {r['input_rows']} -> {r['retained_rows']} "
          f"(removed {r['total_removed']}, {r['removed_pct']}%; "
          f"nfkc={r['nfkc_normalized_entities']}, units={r['unit_standardized_rows']}, missing={r['missing_flagged_rows']})")
    print(f"Chunks:  {c['input_chunks']} -> {c['retained_chunks']} "
          f"(removed {c['total_removed']}, {c['removed_pct']}%; "
          f"boilerplate={c['removed_boilerplate_or_short']}, dup={c['removed_same_scope_duplicates']}, xscope={c['removed_cross_scope_conflicts']})")
    print(f"Audit written to {AUDIT_OUT}")


if __name__ == "__main__":
    main()
