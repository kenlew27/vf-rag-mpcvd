"""Controlled retrieval ablation over a leaf-chunk corpus and JSONL question bank.

Evaluates six configurations (BM25-only, dense voyage-4, hybrid RRF 0.7/0.3 K=60,
and Voyage rerank-2 controls over each candidate pool) with document-clustered
bootstrap 95% CIs and paired Wilcoxon signed-rank tests. Prints aggregate metrics
only (no chunk text or query strings).

Note: The proprietary MPCVD literature corpus and internal question bank are not
redistributed in this repository; see evaluation/retrieval_ablation_summary.json
for the recorded aggregate outputs.
"""

from __future__ import annotations

import argparse
import json
import math
import pathlib
import re
import time
from typing import Any

import numpy as np
from rank_bm25 import BM25Okapi
from scipy import stats

RRF_K = 60
W_SEM = 0.7
W_KW = 0.3
TOKEN_RE = re.compile(r"[a-z0-9]+")
METADATA_FIELDS = ("keywords", "title", "section_path", "section_title", "embedding_input")


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(str(text).lower())


def searchable_text(text: str, meta: dict[str, Any]) -> str:
    parts = [text]
    for key in METADATA_FIELDS:
        val = meta.get(key)
        if isinstance(val, (list, tuple)):
            parts.extend(str(x) for x in val)
        elif val is not None:
            parts.append(str(val))
    return "\n".join(parts)


def rrf_fuse(d_idx: list[int], b_idx: list[int], cids: list[str], limit: int = 100) -> list[int]:
    scores: dict[int, float] = {}
    for rank, idx in enumerate(d_idx, 1):
        scores[idx] = scores.get(idx, 0.0) + W_SEM / (RRF_K + rank)
    for rank, idx in enumerate(b_idx, 1):
        scores[idx] = scores.get(idx, 0.0) + W_KW / (RRF_K + rank)
    return [i for i, _ in sorted(scores.items(), key=lambda x: (-x[1], cids[x[0]]))[:limit]]


def score_one(ret: list[str], gold: set[str], k: int) -> tuple[float, float, float, float]:
    top = ret[:k]
    hits = sum(1 for c in top if c in gold)
    dcg = sum(1.0 / math.log2(i + 2) for i, c in enumerate(top) if c in gold)
    idcg = sum(1.0 / math.log2(i + 2) for i in range(min(len(gold), k)))
    mrr = next((1.0 / (i + 1) for i, c in enumerate(top) if c in gold), 0.0)
    return hits / len(gold), (dcg / idcg if idcg else 0.0), (1.0 if hits else 0.0), mrr


def cluster_ci(arr: list[float], doc_groups: list[str], seed: int = 42, B: int = 10000) -> tuple[float, float]:
    uniq_docs = sorted(set(doc_groups))
    doc_to_idx = {d: [i for i, g in enumerate(doc_groups) if g == d] for d in uniq_docs}
    rng = np.random.default_rng(seed)
    a = np.asarray(arr, dtype=float)
    means = [
        a[[qi for d in rng.integers(0, len(uniq_docs), size=len(uniq_docs)) for qi in doc_to_idx[uniq_docs[d]]]].mean()
        for _ in range(B)
    ]
    return float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run 6-configuration retrieval ablation (aggregate output only).")
    parser.add_argument("--chunks-json", type=pathlib.Path, required=True, help="JSON list of {chunk_id, text, metadata}.")
    parser.add_argument("--questions-jsonl", type=pathlib.Path, required=True, help="JSONL with {question, source_chunk_ids, source_doc_id}.")
    parser.add_argument("--output", type=pathlib.Path, required=True, help="Output aggregate JSON summary path.")
    parser.add_argument("--embed-model", default="voyage-4")
    parser.add_argument("--rerank-model", default="rerank-2")
    args = parser.parse_args()

    import voyageai

    records = json.loads(args.chunks_json.read_text(encoding="utf-8"))
    cids = [r["chunk_id"] for r in records]
    texts = [r.get("text") or "" for r in records]
    metas = [dict(r.get("metadata") or {}) for r in records]
    qs = [json.loads(line) for line in args.questions_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    q_texts = [q["question"] for q in qs]
    gold_sets = [set(q["source_chunk_ids"]) for q in qs]
    doc_groups = [q.get("source_doc_id", str(i)) for i, q in enumerate(qs)]

    bm25 = BM25Okapi([tokenize(searchable_text(texts[i], metas[i])) for i in range(len(cids))])
    vc = voyageai.Client()

    def embed_all(inputs: list[str], input_type: str) -> np.ndarray:
        vecs = []
        for i in range(0, len(inputs), 64):
            vecs.extend(vc.embed(inputs[i:i + 64], model=args.embed_model, input_type=input_type).embeddings)
        mat = np.asarray(vecs, dtype=np.float32)
        mat /= np.maximum(np.linalg.norm(mat, axis=1, keepdims=True), 1e-12)
        return mat

    doc_inputs = [str(metas[i].get("embedding_input") or texts[i] or " ")[:16000] for i in range(len(cids))]
    mat = embed_all(doc_inputs, "document")
    qmat = embed_all(q_texts, "query")

    def rerank_union(qtxt: str, union_idx: list[int]) -> dict[int, float]:
        docs = [(texts[i] or " ")[:2500] for i in union_idx]
        scores: dict[int, float] = {}
        for start in range(0, len(union_idx), 100):
            sub_idx = union_idx[start:start + 100]
            sub_docs = docs[start:start + 100]
            for attempt in range(6):
                try:
                    rr = vc.rerank(qtxt, sub_docs, model=args.rerank_model)
                    for r in rr.results:
                        scores[sub_idx[r.index]] = float(r.relevance_score)
                    break
                except Exception as exc:
                    if any(tok in str(exc).lower() for tok in ("rate", "429", "tokens")):
                        time.sleep(15 * (attempt + 1))
                    else:
                        raise
            time.sleep(0.8)
        return scores

    methods = ["bm25_repo", "dense_voyage4", "hybrid_rrf", "bm25_rerank2", "dense_rerank2", "hybrid_rrf_rerank2"]
    rankings: dict[str, list[list[str]]] = {m: [] for m in methods}
    for qi, qtxt in enumerate(q_texts):
        b_top = np.argsort(-bm25.get_scores(tokenize(qtxt)))[:100].tolist()
        d_top = np.argsort(-(mat @ qmat[qi]))[:100].tolist()
        h_top = rrf_fuse(d_top, b_top, cids, limit=100)
        union = list(dict.fromkeys(b_top + d_top + h_top))
        rr_sc = rerank_union(qtxt, union)

        def sort_rr(pool: list[int]) -> list[str]:
            return [cids[i] for i in sorted(pool, key=lambda idx: (-rr_sc.get(idx, -1e9), cids[idx]))[:30]]

        rankings["bm25_repo"].append([cids[i] for i in b_top[:30]])
        rankings["dense_voyage4"].append([cids[i] for i in d_top[:30]])
        rankings["hybrid_rrf"].append([cids[i] for i in h_top[:30]])
        rankings["bm25_rerank2"].append(sort_rr(b_top))
        rankings["dense_rerank2"].append(sort_rr(d_top))
        rankings["hybrid_rrf_rerank2"].append(sort_rr(h_top))

    per_q: dict[str, dict[str, list[float]]] = {
        m: {k: [] for k in ("rec5", "ndcg5", "hit5", "rec30", "ndcg30", "mrr30")} for m in methods
    }
    summary: dict[str, Any] = {"n": len(qs), "n_chunks": len(cids), "n_docs": len(set(doc_groups)), "methods": {}, "paired_tests": {}}
    for m in methods:
        for qi, g in enumerate(gold_sets):
            r5, n5, h5, _ = score_one(rankings[m][qi], g, 5)
            r30, n30, _, mrr30 = score_one(rankings[m][qi], g, 30)
            for k, v in (("rec5", r5), ("ndcg5", n5), ("hit5", h5), ("rec30", r30), ("ndcg30", n30), ("mrr30", mrr30)):
                per_q[m][k].append(v)
        d: dict[str, Any] = {}
        for k in ("rec5", "ndcg5", "hit5", "rec30", "ndcg30", "mrr30"):
            arr = per_q[m][k]
            lo, hi = cluster_ci(arr, doc_groups) if k in ("rec5", "ndcg5") else (0.0, 0.0)
            d[k] = {"mean": round(float(np.mean(arr)), 4), "doc_ci95": [round(lo, 4), round(hi, 4)]}
        summary["methods"][m] = d

    for a, b in [
        ("hybrid_rrf", "bm25_repo"),
        ("hybrid_rrf", "dense_voyage4"),
        ("hybrid_rrf_rerank2", "hybrid_rrf"),
        ("hybrid_rrf_rerank2", "dense_rerank2"),
        ("hybrid_rrf_rerank2", "bm25_rerank2"),
    ]:
        res = {}
        for k in ("rec5", "ndcg5"):
            diff = np.asarray(per_q[a][k]) - np.asarray(per_q[b][k])
            p = float(stats.wilcoxon(diff).pvalue) if np.any(diff != 0) else 1.0
            res[k] = {"delta": round(float(diff.mean()), 4), "wilcoxon_p": round(p, 6)}
        summary["paired_tests"][f"{a}_vs_{b}"] = res

    args.output.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote aggregate summary to {args.output}")


if __name__ == "__main__":
    main()
