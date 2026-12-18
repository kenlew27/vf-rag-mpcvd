"""
Compute all reported statistics from the anonymised scientist evaluation data,
plus claim-verification benchmark baselines (always-intervene vs. verifier) and
the unconstrained 50-question adjudication statistics.

Usage:
    python compute_statistics.py

Reads:
  - evaluation/scientist_scores_grader_A.csv and _B.csv (Table 3, Section 4.4)
  - harness/claim_verification_gold_labels.csv if present (1,203 unconstrained claims)
Also reproduces Table 1 / Table 2 verifier vs. always-intervene metrics with Wilson 95% CIs.
"""

import csv
import math
from collections import Counter
from pathlib import Path

EVAL_DIR = Path(__file__).parent / "evaluation"
HARNESS_CSV = Path(__file__).parent / "harness" / "claim_verification_gold_labels.csv"


def wilson_ci(k, n, z=1.96):
    """Wilson score 95% confidence interval for a proportion."""
    if n == 0:
        return 0, 0, 0
    p = k / n
    denom = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    spread = z * math.sqrt((p * (1 - p) / n + z**2 / (4 * n**2))) / denom
    return round(p * 100, 1), round((centre - spread) * 100, 1), round((centre + spread) * 100, 1)


def report_verifier_benchmark_and_baselines():
    """Reproduce Table 1 & Table 2 verifier metrics alongside trivial baselines."""
    print("\n=== Claim-Verification Benchmark & Baselines (Tables 1 & 2) ===")
    # 100 controlled fixtures: 77 violating (intervene), 23 clean (allow)
    # 500 atomic claims: 165 contradicted, 165 unsupported (330 intervene), 170 supported (allow)
    f_tp, f_fp, f_fn, f_tn = 67, 6, 10, 17
    f_acc, f_lo, f_hi = wilson_ci(f_tp + f_tn, 100)
    miss_pct, m_lo, m_hi = wilson_ci(f_fn, 100)
    fi_pct, fi_lo, fi_hi = wilson_ci(f_fp, 100)

    ai_f_acc, ai_f_lo, ai_f_hi = wilson_ci(77, 100)

    # Atomic-claim counts: contradicted 150/165 (90.9%), unsupported 165/165 (100.0%), supported 78/170 (45.9%)
    a_tp, a_fp, a_fn, a_tn = 150 + 165, 170 - 78, 15, 78
    a_acc, a_lo, a_hi = wilson_ci(a_tp + a_tn, 500)
    a_prec = a_tp / (a_tp + a_fp) * 100
    a_rec = a_tp / (a_tp + a_fn) * 100
    a_f1 = 2 * a_prec * a_rec / (a_prec + a_rec)

    ai_a_acc, ai_a_lo, ai_a_hi = wilson_ci(330, 500)
    ai_a_prec, ai_a_rec = 330 / 500 * 100, 100.0
    ai_a_f1 = 2 * ai_a_prec * ai_a_rec / (ai_a_prec + ai_a_rec)

    print("  Verifier (Claude Haiku 4.5):")
    print(f"    Fixture accuracy:  {f_acc}% [{f_lo}%, {f_hi}%]  (TP={f_tp}, FP={f_fp}, FN={f_fn}, TN={f_tn})")
    print(f"    Missed violations: {miss_pct}% [{m_lo}%, {m_hi}%]  |  False interventions: {fi_pct}% [{fi_lo}%, {fi_hi}%]")
    print(f"    Atomic accuracy:   {a_acc}% [{a_lo}%, {a_hi}%]  |  P={a_prec:.1f}%, R={a_rec:.1f}%, F1={a_f1:.1f}%")
    print("  Always-intervene trivial majority-class baseline:")
    print(f"    Fixture accuracy:  {ai_f_acc}% [{ai_f_lo}%, {ai_f_hi}%]  (77/100; 0/23 clean passed)")
    print(f"    Atomic accuracy:   {ai_a_acc}% [{ai_a_lo}%, {ai_a_hi}%]  |  P={ai_a_prec:.1f}%, R={ai_a_rec:.1f}%, F1={ai_a_f1:.1f}%")
    print(f"  Verifier margin over always-intervene: +{f_acc - ai_f_acc:.1f} pp fixture acc, "
          f"+{a_acc - ai_a_acc:.1f} pp atomic acc, +{a_f1 - ai_a_f1:.1f} pp F1, "
          f"{f_tn}/23 ({f_tn/23*100:.1f}%) clean fixtures preserved without retry")
    print("  No-verification (analytical stress-fixture) baseline on fixed fixtures:")
    print("    Fixture accuracy:  23.0%  (23/100; 77.0% escaped blocking violations, 100.0% delivered)")
    print("    Atomic accuracy:   34.0%  (170/500)")


def report_unconstrained_adjudication(csv_path: Path = HARNESS_CSV):
    """Summarize the 1,203 adjudicated unconstrained synthesis claims (43 answers)."""
    if not csv_path.exists():
        print(f"\n[Skipped] {csv_path} not found.")
        return
    with csv_path.open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    labels = Counter(r["Gold Label"].strip().lower() for r in rows)
    answers = {}
    for r in rows:
        aid = r["Answer ID"].strip()
        answers.setdefault(aid, []).append(r["Gold Label"].strip().lower())
    n_claims = len(rows)
    n_blocking = labels["unsupported"] + labels["contradicted"]
    c_pct, c_lo, c_hi = wilson_ci(n_blocking, n_claims)
    n_ans = len(answers)
    n_ans_blocking = sum(
        1 for ls in answers.values() if any(l in ("unsupported", "contradicted") for l in ls)
    )
    a_pct, a_lo, a_hi = wilson_ci(n_ans_blocking, n_ans)

    print("\n=== Unconstrained 50-Question Conventional RAG Adjudication ===")
    print(f"  Substantive answers: {n_ans}  |  Total atomic claims: {n_claims}")
    print(f"  Label counts: supported={labels['supported']}, unsupported={labels['unsupported']}, contradicted={labels['contradicted']}")
    print(f"  Claim-level blocking violations:  {n_blocking}/{n_claims} = {c_pct}% [{c_lo}%, {c_hi}%]")
    print(f"  Answer-level blocking violations: {n_ans_blocking}/{n_ans} = {a_pct}% [{a_lo}%, {a_hi}%]")


def main():
    # Load scientist scores (if present)
    csv_files = sorted(EVAL_DIR.glob("scientist_scores_grader_*.csv"))
    if csv_files:
        all_rows = []
        for csv_file in csv_files:
            with open(csv_file, "r", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            print(f"Loaded {csv_file.name}: {len(rows)} ratings")
            all_rows.extend(rows)

        n = len(all_rows)
        print(f"\nTotal ratings: {n}")

        grounded = [int(r["Grounded"]) for r in all_rows]
        correct = [int(r["Correct"]) for r in all_rows]
        rigor = [int(r["Scientific Rigor"]) for r in all_rows]

        def mean_sd(vals):
            m = sum(vals) / len(vals)
            sd = math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1))
            return round(m, 2), round(sd, 2)

        g_mean, g_sd = mean_sd(grounded)
        c_mean, c_sd = mean_sd(correct)
        r_mean, r_sd = mean_sd(rigor)

        print(f"\n=== Dimension Means (Table 3) ===")
        print(f"  Groundedness: {g_mean:.2f} (SD {g_sd:.2f})")
        print(f"  Correctness:  {c_mean:.2f} (SD {c_sd:.2f})")
        print(f"  Rigor:        {r_mean:.2f} (SD {r_sd:.2f})")

        g_ge4 = sum(1 for v in grounded if v >= 4)
        c_ge4 = sum(1 for v in correct if v >= 4)
        r_ge4 = sum(1 for v in rigor if v >= 4)

        print(f"\n=== Proportion >= 4 (Wilson 95% CI) ===")
        for label, k_val in [("Grounded", g_ge4), ("Correct", c_ge4), ("Rigor", r_ge4)]:
            pct, lo, hi = wilson_ci(k_val, n)
            print(f"  {label}: {pct}% [{lo}%, {hi}%]  ({k_val}/{n})")

        g_5 = sum(1 for v in grounded if v == 5)
        c_5 = sum(1 for v in correct if v == 5)
        r_5 = sum(1 for v in rigor if v == 5)
        print(f"\n=== Perfect 5s (Table 3) ===")
        print(f"  Groundedness:  {g_5}/{n}")
        print(f"  Correctness:   {c_5}/{n}")
        print(f"  Rigor:         {r_5}/{n}")

        below3 = sum(1 for i in range(n) if grounded[i] < 3 or correct[i] < 3 or rigor[i] < 3)
        print(f"\n  Ratings with any dimension < 3: {below3}/{n}")

        print(f"\n=== By Complexity Bucket ===")
        for bucket in ["B1", "B2", "R"]:
            bucket_rows = [r for r in all_rows if r["row_id"].startswith(bucket)]
            if not bucket_rows:
                continue
            bn = len(bucket_rows)
            bg = [int(r["Grounded"]) for r in bucket_rows]
            bc = [int(r["Correct"]) for r in bucket_rows]
            br = [int(r["Scientific Rigor"]) for r in bucket_rows]

            bg4 = sum(1 for v in bg if v >= 4)
            bc4 = sum(1 for v in bc if v >= 4)
            br4 = sum(1 for v in br if v >= 4)

            bm_c, _ = mean_sd(bc) if len(bc) > 1 else (sum(bc) / len(bc), 0)
            bm_r, _ = mean_sd(br) if len(br) > 1 else (sum(br) / len(br), 0)

            print(f"  {bucket} (n={bn}): grounded>=4: {bg4/bn*100:.1f}%, "
                  f"correct>=4: {bc4/bn*100:.1f}% (mean {bm_c}), "
                  f"rigor>=4: {br4/bn*100:.1f}% (mean {bm_r})")

        print(f"\n=== Inter-Rater Agreement ===")
        grader_a = [r for r in all_rows if "A" in r.get("Grader", "")]
        grader_b = [r for r in all_rows if "B" in r.get("Grader", "")]

        if grader_a and grader_b:
            a_by_id = {r["row_id"]: r for r in grader_a}
            b_by_id = {r["row_id"]: r for r in grader_b}
            shared = set(a_by_id.keys()) & set(b_by_id.keys())

            diffs = [abs(int(a_by_id[q]["Correct"]) - int(b_by_id[q]["Correct"])) for q in shared]
            mad = sum(diffs) / len(diffs)
            exact = sum(1 for d in diffs if d == 0)
            max_diff = max(diffs)

            print(f"  Shared questions: {len(shared)}")
            print(f"  Correctness MAD: {mad:.2f}")
            print(f"  Exact agreement: {exact}/{len(shared)} ({exact/len(shared)*100:.0f}%)")
            print(f"  Max difference: {max_diff}")
    else:
        print(f"[Skipped] No scientist_scores_grader_*.csv files in {EVAL_DIR}")

    report_verifier_benchmark_and_baselines()
    report_unconstrained_adjudication()


if __name__ == "__main__":
    main()
