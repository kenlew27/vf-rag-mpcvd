"""Aggregate scorer for natural-prevalence single-claim verifier evaluations.

Reads verifier result CSV shard(s) and the corresponding manifest CSV (containing
'Fixture ID', 'Answer ID', and 'Lenient Label') and outputs strictly aggregate
claim-level, lenient-label, parcel-count, and answer-level metrics with Wilson
95% confidence intervals (no claim or evidence text is emitted).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import pathlib
from collections import Counter, defaultdict


def wilson(k: int, n: int, z: float = 1.959964) -> list[float]:
    if n == 0:
        return [0.0, 0.0]
    p = k / n
    den = 1.0 + z * z / n
    c = (p + z * z / (2.0 * n)) / den
    h = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n) / den
    return [round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)]


def main() -> None:
    parser = argparse.ArgumentParser(description="Score verifier result CSVs (aggregate metrics only).")
    parser.add_argument("--results-csv", type=pathlib.Path, nargs="+", required=True)
    parser.add_argument("--manifest-csv", type=pathlib.Path, required=True)
    parser.add_argument("--output", type=pathlib.Path, required=True)
    args = parser.parse_args()

    by_fid: dict[str, dict[str, str]] = {}
    for path in args.results_csv:
        with path.open(encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh):
                fid = (row.get("Fixture ID") or "").strip()
                if fid:
                    by_fid[fid] = row

    manifest: dict[str, dict[str, str]] = {}
    with args.manifest_csv.open(encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh):
            fid = (row.get("Fixture ID") or "").strip()
            if fid:
                manifest[fid] = row

    cm: dict[str, Counter[str]] = defaultdict(Counter)
    lenient_cm: dict[str, Counter[str]] = defaultdict(Counter)
    epc_stats: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    ans: dict[str, list[tuple[bool, bool]]] = defaultdict(list)
    tp = fp = fn = tn = errs = 0

    for fid, r in by_fid.items():
        gs = (r.get("Gold Status") or "").strip().lower()
        ss = (r.get("System Status") or "").strip().lower()
        if ss not in ("supported", "unsupported", "contradicted"):
            errs += 1
            continue
        ga = (r.get("Gold Action") or ("allow" if gs == "supported" else "intervene")).strip().lower()
        sa = (r.get("System Action") or ("allow" if ss == "supported" else "intervene")).strip().lower()
        mr = manifest.get(fid, {})
        ll = (mr.get("Lenient Label") or "").strip().lower()
        cm[gs][ss] += 1
        if ll:
            lenient_cm[ll][ss] += 1
        g_int = ga != "allow"
        s_int = sa != "allow"
        if g_int and s_int:
            tp += 1
            idx = 0
        elif (not g_int) and s_int:
            fp += 1
            idx = 1
        elif g_int and (not s_int):
            fn += 1
            idx = 2
        else:
            tn += 1
            idx = 3
        epc = int(r.get("Evidence Parcel Count") or 0)
        bucket = "1_parcel" if epc <= 1 else ("2_to_3_parcels" if epc <= 3 else ("4_to_6_parcels" if epc <= 6 else "7_plus_parcels"))
        epc_stats[bucket][idx] += 1
        aid = (mr.get("Answer ID") or "").strip()
        if aid:
            ans[aid].append((g_int, s_int))

    n = tp + fp + fn + tn
    status_ok = sum(cm[k][k] for k in ("supported", "unsupported", "contradicted"))
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2.0 * prec * rec / (prec + rec) if (prec + rec) else 0.0

    pre_v = caught_any = caught_all = zero_leak = clean_ok = clean_fp = 0
    for items in ans.values():
        has_v = any(g for g, _ in items)
        any_s = any(s for _, s in items)
        any_m = any(g and not s for g, s in items)
        any_c = any(g and s for g, s in items)
        if has_v:
            pre_v += 1
            if not any_s:
                zero_leak += 1
            if any_c:
                caught_any += 1
            if not any_m:
                caught_all += 1
        elif any_s:
            clean_fp += 1
        else:
            clean_ok += 1

    ltp = lfp = lfn = ltn = 0
    for ll, ctr in lenient_cm.items():
        gi = ll != "supported"
        for ss, cnt in ctr.items():
            si = ss != "supported"
            if gi and si:
                ltp += cnt
            elif (not gi) and si:
                lfp += cnt
            elif gi and (not si):
                lfn += cnt
            else:
                ltn += cnt

    report = {
        "n_claims": n,
        "errors": errs,
        "strict_confusion_matrix": {k: dict(v) for k, v in cm.items()},
        "strict_claim_level": {
            "status_accuracy": round(status_ok / n, 4) if n else 0.0,
            "status_accuracy_ci95": wilson(status_ok, n),
            "action_accuracy": round((tp + tn) / n, 4) if n else 0.0,
            "action_accuracy_ci95": wilson(tp + tn, n),
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "tn": tn,
            "precision": round(prec, 4),
            "precision_ci95": wilson(tp, tp + fp),
            "recall": round(rec, 4),
            "recall_ci95": wilson(tp, tp + fn),
            "f1": round(f1, 4),
            "false_intervention_rate": round(fp / (fp + tn), 4) if (fp + tn) else 0.0,
            "false_intervention_rate_ci95": wilson(fp, fp + tn),
        },
        "lenient_claim_level": {
            "confusion_matrix": {k: dict(v) for k, v in lenient_cm.items()},
            "action_accuracy": round((ltp + ltn) / (ltp + lfp + lfn + ltn), 4) if (ltp + lfp + lfn + ltn) else 0.0,
            "tp": ltp,
            "fp": lfp,
            "fn": lfn,
            "tn": ltn,
            "precision": round(ltp / (ltp + lfp), 4) if (ltp + lfp) else 0.0,
            "recall": round(ltp / (ltp + lfn), 4) if (ltp + lfn) else 0.0,
            "false_intervention_rate": round(lfp / (lfp + ltn), 4) if (lfp + ltn) else 0.0,
        },
        "evidence_parcel_count_strict": {
            b: {
                "n": sum(v),
                "action_acc": round((v[0] + v[3]) / sum(v), 4) if sum(v) else 0.0,
                "tp": v[0],
                "fp": v[1],
                "fn": v[2],
                "tn": v[3],
                "fpr": round(v[1] / (v[1] + v[3]), 4) if (v[1] + v[3]) else 0.0,
                "recall": round(v[0] / (v[0] + v[2]), 4) if (v[0] + v[2]) else 0.0,
            }
            for b, v in sorted(epc_stats.items())
        },
        "answer_level_strict": {
            "n_answers": len(ans),
            "pre_verifier_flawed": pre_v,
            "flawed_zero_intervention_leak": zero_leak,
            "flawed_caught_at_least_one_true_violation": caught_any,
            "flawed_caught_all_violations": caught_all,
            "clean_answers": len(ans) - pre_v,
            "clean_passed_zero_false_alarms": clean_ok,
            "clean_with_false_intervention": clean_fp,
        },
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote aggregate report to {args.output}")


if __name__ == "__main__":
    main()
