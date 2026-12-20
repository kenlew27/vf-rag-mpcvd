"""Run the 6-stage pipeline over the curated synthetic MPCVD sample.

Uses a deterministic mock verifier client by default; pass --live with
ANTHROPIC_API_KEY set to call Claude Haiku 4.5 directly.

Usage: python run_sample_pipeline.py [--live]
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sqlite3
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from agent.nodes.verify_answer import VERIFIER_BATCH_SIZE, verify_answer
from agent.request_plan import KnowledgeSource, RequestPlan, RequestStatus, RequestTask
from agent.schemas import (
    ClaimVerificationStatus,
    ConfidenceLabel,
    EvidenceIdMinter,
    EvidenceItem,
    EvidencePacket,
    FinalAnswer,
    LLMClaimCheck,
    LLMPropositionCheck,
    LLMVerifierResponse,
    Provenance,
    SourceType,
    SynthesisOutput,
)
from agent.state import AgentState, UserQuery
from agent.verifier_feedback import build_revision_feedback
from agent.verifier_terminal import build_terminal_synthesis

SAMPLE_DIR = Path(__file__).resolve().parent / "sample_data"
CURATED_RECORDS = SAMPLE_DIR / "curated_experiment_records.csv"
CURATED_CHUNKS = SAMPLE_DIR / "curated_literature_chunks.json"

ALLOWED_COLUMNS = {
    "process_id", "sample_id", "reactor", "project", "holder_id",
    "recipe_family", "growth_temp_C", "growth_mean_pressure_torr",
    "growth_std_pressure_torr", "growth_mean_power_pct", "ch4_pct_range",
    "n2_doping_band", "growth_duration_hours", "grown_thickness_mm",
    "growth_rate_µm_hr", "growth_rate_unit", "morphology",
    "birefringence_grade", "raman_fwhm_cm1", "missing_fields_flag",
}
REAL_COLS = {
    "growth_mean_pressure_torr", "growth_std_pressure_torr",
    "growth_duration_hours", "grown_thickness_mm", "growth_rate_µm_hr",
}
RRF_K, W_SEMANTIC, W_KEYWORD = 60, 0.7, 0.3
TOKEN_RE = re.compile(r"[a-z0-9]+")

RETRIEVER_CHECK_QUERIES = (
    ("180 to 300 Torr high-pressure window in 2.45 GHz reactors", "LIT-001"),
    ("800 and 950 C coupled 75 to 200 ppm nitrogen morphology", "LIT-002"),
    ("120 nm step heights on 3.5 x 3.5 mm2 substrate", "LIT-003"),
    ("recessed pocket holder geometry edge twinning thick growth", "LIT-004"),
    ("915 MHz microwave CVD discharge volume versus 2.45 GHz", "LIT-005"),
)


def load_sqlite(csv_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        cols = list(reader.fieldnames or [])
        defs = ", ".join(f'"{c}" {"REAL" if c in REAL_COLS else "TEXT"}' for c in cols)
        conn.execute(f"CREATE TABLE experiment_records ({defs})")
        qcols = ", ".join(f'"{c}"' for c in cols)
        marks = ", ".join("?" for _ in cols)
        for row in reader:
            vals = [None if row[c] in ("", "NULL") else row[c] for c in cols]
            conn.execute(f"INSERT INTO experiment_records ({qcols}) VALUES ({marks})", vals)
    return conn


def query_records(conn: sqlite3.Connection, cols: list[str], holder_id: str, limit: int = 50) -> tuple[list[dict], str]:
    bad = set(cols) - ALLOWED_COLUMNS
    if bad:
        raise ValueError(f"Disallowed column(s): {sorted(bad)}")
    lim = max(1, min(int(limit), 200))
    proj = ", ".join(f'"{c}"' for c in cols)
    sql = f'SELECT {proj} FROM experiment_records WHERE "holder_id" = ? LIMIT ?'
    rows = [dict(r) for r in conn.execute(sql, (holder_id, lim)).fetchall()]
    return rows, ("complete" if len(rows) < lim else "partial")


def score_chunks(chunks: list[dict], query: str) -> list[dict]:
    q_toks = TOKEN_RE.findall(query.lower())
    docs = [TOKEN_RE.findall((c["text"] + " " + c.get("title", "")).lower()) for c in chunks]
    n_docs = len(chunks)
    avgdl = sum(len(d) for d in docs) / max(1, n_docs)

    df = Counter(t for d in docs for t in set(d))
    bm25 = []
    for d in docs:
        tf = Counter(d)
        s = sum(
            math.log((n_docs - df[t] + 0.5) / (df[t] + 0.5) + 1.0)
            * (tf[t] * 2.5)
            / (tf[t] + 1.5 * (0.25 + 0.75 * len(d) / max(1.0, avgdl)))
            for t in set(q_toks)
            if tf[t]
        )
        bm25.append(s)
    bm25_ranks = {i: r for r, i in enumerate(sorted(range(n_docs), key=bm25.__getitem__, reverse=True), 1)}

    q_tf = Counter(q_toks)
    q_norm = math.sqrt(sum(v * v for v in q_tf.values())) or 1.0
    cos = []
    for d in docs:
        d_tf = Counter(d)
        d_norm = math.sqrt(sum(v * v for v in d_tf.values())) or 1.0
        cos.append(sum(q_tf[t] * d_tf[t] for t in q_tf) / (q_norm * d_norm))
    cos_ranks = {i: r for r, i in enumerate(sorted(range(n_docs), key=cos.__getitem__, reverse=True), 1)}

    return [
        {
            **c,
            "rrf_score": round(W_SEMANTIC / (RRF_K + cos_ranks[i]) + W_KEYWORD / (RRF_K + bm25_ranks[i]), 5),
            "tf_cosine": round(cos[i], 4),
            "bm25": round(bm25[i], 4),
        }
        for i, c in enumerate(chunks)
    ]


class _MockVerifierClient:
    class _Messages:
        def parse(self, *, messages, **kwargs):
            checks = []
            for entry in json.loads(messages[0]["content"]):
                txt = entry["claim_text"]
                eids = [p["evidence_id"] for p in entry["evidence"]]
                if "99.0" in txt and any(e.startswith("EV-S-") for e in eids):
                    status, prop = ClaimVerificationStatus.CONTRADICTED, "Recorded growth rate contradicts 99.0 µm/hr."
                elif ("6 ppm" in txt or ">8 mm" in txt or "five-fold" in txt) and any(e.startswith("EV-L-") for e in eids):
                    status, prop = ClaimVerificationStatus.UNSUPPORTED, "Cited excerpt omits 6 ppm N2 and >8 mm expansion."
                else:
                    status, prop = ClaimVerificationStatus.SUPPORTED, txt
                checks.append(
                    LLMClaimCheck(
                        claim_id=entry["claim_id"],
                        propositions=[LLMPropositionCheck(proposition=prop, status=status, evidence_ids=eids[:1])],
                    )
                )
            return SimpleNamespace(parsed_output=LLMVerifierResponse(checks=checks), content=[])

    def __init__(self) -> None:
        self.messages = self._Messages()


def build_packet(query: str, db_rows: list[dict], lit_hits: list[dict]) -> EvidencePacket:
    minter = EvidenceIdMinter()
    items = [
        EvidenceItem(
            evidence_id=minter.mint(SourceType.STRUCTURED),
            source_type=SourceType.STRUCTURED,
            source_label=f"{r['process_id']} ({r['holder_id']})",
            content="\n".join(f"{k}: {v}" for k, v in r.items()),
            provenance=Provenance(origin_agent="table_agent", source_ref="sqlite_sample", page_or_row=r["process_id"]),
        )
        for r in db_rows
    ]
    for h in lit_hits:
        st = SourceType.DOCUMENT if h.get("document_scope") == "internal" else SourceType.LITERATURE
        items.append(
            EvidenceItem(
                evidence_id=minter.mint(st),
                source_type=st,
                source_label=h["source_label"],
                content=h["text"],
                provenance=Provenance(origin_agent="doc_agent", source_ref=h["chunk_id"], reranker_score=h["rrf_score"]),
            )
        )
    return EvidencePacket(
        run_id="sample-run-001",
        query_raw=query,
        tasks=[RequestTask.COMPARE],
        knowledge_sources=[KnowledgeSource.STRUCTURED_DATA, KnowledgeSource.EXTERNAL_LITERATURE],
        request_status=RequestStatus.READY,
        items=items,
        lanes_attempted=["structured", "external"],
    )


def check_retrievers(chunks: list[dict]) -> None:
    print("\nRetriever comparison (6 curated chunks, 5 synthetic queries; TF-cosine dense proxy):")
    for label, key in (("Dense proxy", "tf_cosine"), ("BM25", "bm25"), ("Hybrid RRF", "rrf_score")):
        h1 = h3 = 0
        for q, gold in RETRIEVER_CHECK_QUERIES:
            ids = [r["chunk_id"] for r in sorted(score_chunks(chunks, q), key=lambda x: x[key], reverse=True)]
            h1 += int(ids[0] == gold)
            h3 += int(gold in ids[:3])
        n = len(RETRIEVER_CHECK_QUERIES)
        print(f"  {label:12s}  Hit@1={h1}/{n}  Hit@3={h3}/{n}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the 6-stage pipeline on the synthetic MPCVD sample.")
    parser.add_argument("--live", action="store_true", help="Call Claude Haiku 4.5 if ANTHROPIC_API_KEY is set.")
    args = parser.parse_args()

    if not CURATED_RECORDS.exists() or not CURATED_CHUNKS.exists():
        from sample_data.curate_sample_data import main as curate_main
        curate_main()

    query = "For holder HOLDER_A at 900 C, report recorded growth rate and compare against published step-height findings."
    conn = load_sqlite(CURATED_RECORDS)
    rows, completeness = query_records(
        conn,
        ["process_id", "holder_id", "growth_temp_C", "growth_mean_pressure_torr",
         "growth_rate_µm_hr", "growth_rate_unit", "morphology"],
        holder_id="HOLDER_A",
    )
    chunks = json.loads(CURATED_CHUNKS.read_text(encoding="utf-8"))
    lit_hits = sorted(
        [c for c in score_chunks(chunks, "120 nm step heights 3.5 mm substrate nitrogen 900 C") if c["tf_cosine"] or c["bm25"]],
        key=lambda x: x["rrf_score"],
        reverse=True,
    )[:3]

    packet = build_packet(query, rows, lit_hits)
    print(f"SQL rows={len(rows)} ({completeness}) | Lit hits={len(lit_hits)} | Packet={len(packet.items)} items ({packet.packet_hash()[:24]}...)")

    client = None if (args.live and os.getenv("ANTHROPIC_API_KEY")) else _MockVerifierClient()
    plan = RequestPlan(
        status=RequestStatus.READY,
        tasks=[RequestTask.COMPARE],
        knowledge_sources=[KnowledgeSource.STRUCTURED_DATA, KnowledgeSource.EXTERNAL_LITERATURE],
    )
    draft = SynthesisOutput(
        answer=(
            "Published work reports 120 nm step heights on a 3.5 x 3.5 mm2 substrate [EV-L-001]. "
            "Under 6 ppm N2, growth achieves nearly five-fold area expansion above >8 mm [EV-L-001]. "
            "Database record SYN-PROC-001 at 900 C achieved 99.0 µm/hr [EV-S-001]."
        ),
        citations=["EV-L-001", "EV-S-001"],
        confidence=ConfidenceLabel.MEDIUM,
        confidence_basis=["Combined structured and literature sample evidence."],
    )
    state1 = AgentState(
        query=UserQuery(raw_text=query),
        request_plan=plan,
        evidence_packet=json.loads(packet.model_dump_json()),
        final_answer=FinalAnswer.from_synthesis(draft, packet, model="claude-sonnet-4-6", prompt_version="sample-v1"),
        synthesis_retry_count=0,
    )
    v1 = verify_answer(state1, client=client)["final_answer"].verification
    feedback = build_revision_feedback(v1)
    print(f"\nPass 1 (batch_size={VERIFIER_BATCH_SIZE}): {v1.status.value} ({len(feedback)} feedback items)")
    for a in v1.assessments:
        print(f"  [{a.claim_id}] {a.status.value:12s} {a.evidence_ids}")

    retry = SynthesisOutput(
        answer=(
            "Published work reports 120 nm step heights on a 3.5 x 3.5 mm2 substrate [EV-L-001]. "
            "Database record SYN-PROC-001 at 900 C recorded a growth rate of 28.0 µm/hr at 220.0 Torr [EV-S-001]."
        ),
        citations=["EV-L-001", "EV-S-001"],
        confidence=ConfidenceLabel.HIGH,
        confidence_basis=["Repaired claims match cited evidence parcels."],
    )
    state2 = state1.model_copy(update={
        "final_answer": FinalAnswer.from_synthesis(retry, packet, model="claude-sonnet-4-6", prompt_version="sample-v1"),
        "synthesis_retry_count": 1,
    })
    v2 = verify_answer(state2, client=client)["final_answer"].verification
    print(f"\nPass 2 (after retry): {v2.status.value} (delivered={v2.action.value == 'allow'})")
    for a in v2.assessments:
        print(f"  [{a.claim_id}] {a.status.value:12s} {a.evidence_ids}")

    partial = build_terminal_synthesis(v1.assessments, draft)
    abstain = build_terminal_synthesis([a for a in v1.assessments if a.status != ClaimVerificationStatus.SUPPORTED], draft)
    print(f"\nTerminal fallbacks: partial={partial.confidence.value} ({partial.citations}), abstention={abstain.confidence.value}")
    check_retrievers(chunks)


if __name__ == "__main__":
    main()
