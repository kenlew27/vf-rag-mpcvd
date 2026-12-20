# Verification-First RAG for MPCVD Diamond Growth

**Code and evaluation materials** for the Digital Discovery paper:

> *Verification-first retrieval-augmented generation for trustworthy decision support in MPCVD diamond growth*

## Repository Structure

```
.
+-- agent/                      # Pipeline source code
|   +-- graph.py                # State-graph agent (LangGraph)
|   +-- state.py                # Pipeline state schema
|   +-- schemas.py              # Data contracts (EvidencePacket, FinalAnswer, etc.)
|   +-- request_plan.py         # Intent classification
|   +-- supervisor_routing.py   # Source routing
|   +-- database_query_planner.py  # Structured-data query planning
|   +-- document_query_planner.py  # Literature retrieval planning
|   +-- verifier_feedback.py    # Feedback-guided retry
|   +-- verifier_terminal.py    # Terminal safe synthesis
|   +-- _utils.py               # Shared internal utilities
|   +-- prompts/                # Prompt templates (Markdown)
|   +-- guidance/               # Database schema guides and safety rules
|   +-- nodes/                  # Graph node implementations
|   |   +-- plan_request.py     # Intent classification node
|   |   +-- supervisor.py       # Source routing node
|   |   +-- retrieve_bigquery.py   # Structured retrieval
|   |   +-- retrieve_document.py   # Literature retrieval
|   |   +-- synthesize_answer.py   # Synthesis node
|   |   +-- verify_answer.py       # Verification node
|   |   +-- compose_verified_answer.py  # Graded delivery
|   +-- synthesis/              # Multi-step evidence synthesis pipeline
+-- tools/                      # Infrastructure stubs (see Note below)
+-- storage/                    # Storage layer stubs (see Note below)
+-- app/                        # FastAPI application layer
+-- harness/                    # Evaluation harness
|   +-- cvd_diamond_question_set.json              # 50 evaluation questions
|   +-- claim_verification_gold_labels.csv         # 1,203 adjudicated unconstrained claims (43 answers)
|   +-- build_verifier_v3_stress_balanced.py       # Development stress-fixture template (requires non-public helper; see ESI S2)
|   +-- build_cvd_synthesis_actual_verifier_corpus.py  # Corpus builder template (requires non-public local audit JSONL)
|   +-- run_retrieval_ablation.py                  # Controlled 6-config retrieval ablation script (aggregate output only)
|   +-- score_actual_claims_verifier.py            # Aggregate scorer for natural-prevalence verifier shard CSVs
+-- sample_data/                # Publication-safe synthetic sample & curation pipeline
|   +-- sample_experiment_records_raw.csv          # 16 synthetic MPCVD reactor-run records
|   +-- sample_literature_chunks_raw.json          # 10 synthetic literature/internal chunks
|   +-- curate_sample_data.py                      # Executable curation pipeline + JSON audit
+-- evaluation/                 # Anonymised co-author scientist scores & aggregate evaluation summaries
|   +-- scientist_scores_grader_A.csv
|   +-- scientist_scores_grader_B.csv
|   +-- retrieval_ablation_summary.json            # Aggregate 6-row production-corpus retrieval ablation (ESI Table S5)
|   +-- actual_claims_1203_summary.json            # Aggregate 1,202-claim natural-prevalence verifier eval (ESI Tables S6-S7)
+-- figures/                    # Publication figures (600 DPI TIFF, B&W/greyscale)
|   +-- figure_1.tiff           # Six-stage pipeline architecture
|   +-- figure_2.tiff           # Verification and retry loop
|   +-- figure_3.tiff           # Stage-decomposed evaluation chart
|   +-- figure_4.tiff           # System ablation chart (verifier + retry)
|   +-- figure_5.tiff           # Atomic-claim accuracy by gold label
|   +-- figure_6.tiff           # Score distribution (scientist evaluation)
|   +-- figure_7.tiff           # Worked end-to-end MPCVD example
+-- compute_statistics.py       # Reproduce Table 3, baselines (Tables 1-2), and 1,203-claim stats
+-- run_sample_pipeline.py      # End-to-end sample pipeline over curated synthetic data
+-- demo_reasoning.py           # Deterministic contract smoke test (no API keys required)
+-- requirements.txt            # Python dependency constraints
+-- requirements-lock.txt       # Pinned Python 3.12 dependency versions
+-- .env.example                # Required environment variables
+-- CITATION.cff                # Software citation metadata
+-- .zenodo.json                # Zenodo archive metadata
+-- LICENSE                     # MIT License
+-- README.md                   # This file
```

`tools/embedder/embedder.py` wraps the live Voyage AI API (`voyage-4`, lazy-initialised
when `VOYAGE_API_KEY` is provided so offline unit tests need no credentials). The
remaining `tools/` and `storage/` modules provide the public interface for the
production cloud infrastructure (LanceDB, BigQuery, GCS, cross-encoder reranker)
so that all imports resolve and the full pipeline can be read end-to-end.
The two `harness/build_*.py` scripts are included as reference templates and
require non-public internal audit inputs.

## Released Materials

| Material | Description |
|:---------|:------------|
| Pipeline source code | Complete 6-stage architecture: intent classification, structured retrieval with deterministic guardrails, literature retrieval with reciprocal-rank fusion, evidence-grounded synthesis, proposition-level claim verification, and feedback-guided retry |
| CVD diamond question set | 50 questions across 3 complexity buckets (B1: database lookup, B2: database + literature, R: research hypothesis) |
| Adjudicated unconstrained claims | 1,203 adjudicated atomic claims across 43 unconstrained synthesis answers (`1,070` supported, `132` unsupported, `1` contradicted) in `harness/claim_verification_gold_labels.csv` |
| Synthetic sample & curation pipeline | 16 raw synthetic MPCVD records, 10 raw chunks, executable `sample_data/curate_sample_data.py` with JSON audit, and `run_sample_pipeline.py` exercising `agent/` contracts |
| Scientist evaluation scores | 100 anonymised ratings from 2 co-author domain scientists scoring independently of one another on groundedness, correctness, and scientific rigor (5-point Likert scales) |
| Scoring scripts | Reproduce Table 3 Wilson CIs, means/SDs, inter-rater agreement, bucket breakdowns, Tables 1–2 always-intervene baselines, and unconstrained 1,203-claim statistics |
| Publication figures | All 7 paper figures at 600 DPI TIFF (B&W/greyscale) with SHA-256 integrity hashes |
| Aggregate evaluation summaries (`v1.1.3`) | `evaluation/retrieval_ablation_summary.json` (6-row production-corpus retrieval ablation, ESI Table S5), `evaluation/actual_claims_1203_summary.json` (first-pass 1,202-claim verifier eval, ESI Tables S6–S7), and `evaluation/safe_vanilla_1203_summary.json` (model-controlled vanilla-judge and closed-corpus SAFE-adapted baselines, ESI Table S8), paired with `harness/run_retrieval_ablation.py` and `harness/score_actual_claims_verifier.py` (no proprietary text or raw per-claim outputs included) |

## Not Included (Proprietary)

The structured experimental database (BigQuery table of MPCVD reactor runs) contains proprietary growth recipes, reactor configurations, and process parameters from an active industrial research programme and is not publicly available due to commercial sensitivity.

## Quick Start (for reviewers)

Everything below runs offline with no API keys or cloud access.

```bash
# 1. Set up environment (exact pinned versions in requirements-lock.txt)
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-lock.txt

# 2. Run the deterministic contract smoke test (no API keys needed)
python demo_reasoning.py
#    → builds an EvidencePacket, synthesises an answer, runs citation
#      checks, extracts claims, and formats a verifier payload

# 3. Run the synthetic data curation pipeline + end-to-end sample pipeline
python sample_data/curate_sample_data.py
python run_sample_pipeline.py
#    → cleans sample records/chunks with JSON audit, then runs real agent/
#      contracts (verify_answer, feedback, retry, terminal synthesis)

# 4. Run the test suite (122 unit tests)
python -m pytest agent/ app/ -q

# 5. Reproduce all paper statistics (Tables 1-3 & unconstrained 1,203 claims)
python compute_statistics.py
#    → Wilson CIs, means/SDs, inter-rater agreement, bucket breakdowns, baselines
```

`demo_reasoning.py` exercises the core data contracts end-to-end without
calling any LLM or database. It is the fastest way to verify that the
deterministic layers (evidence packaging, citation checking, claim
extraction, verifier payload construction) work as described in the paper.

## Domain Portability

The architecture is designed to be domain-portable. Adapting it to a different
materials system requires substituting three domain assets:

1. **Database schema:** a structured table of experimental records
2. **Document corpus:** internal reports and/or literature PDFs
3. **Verification action policy:** domain-specific rules for blocking violations

No changes to pipeline code are required.

## Dependencies

- Python 3.12+
- Anthropic API (Claude Sonnet 4.6, Claude Haiku 4.5)
- Voyage AI API (voyage-4 embeddings)
- LanceDB (vector store)
- LangGraph (agent orchestration)
- Google BigQuery (structured data; requires own database)

## Models Used

| Component | Model | Provider |
|:----------|:------|:---------|
| Intent classification | Claude Sonnet 4.6 (claude-sonnet-4-6) | Anthropic |
| Evidence synthesis | Claude Sonnet 4.6 (claude-sonnet-4-6) | Anthropic |
| Claim verification | Claude Haiku 4.5 (claude-haiku-4-5-20251001) | Anthropic |
| Dense embeddings | voyage-4 | Voyage AI |
| Reranker | bge-reranker-base | BAAI |

All commercial model queries were executed in September 2026.

## License

MIT License. See [LICENSE](LICENSE).

## Citation

If you use this code or data, please cite using the metadata in [CITATION.cff](CITATION.cff).
Citation details will be updated upon acceptance.
