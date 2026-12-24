# Evaluation

The proposal's conclusion names the evaluation this project needs: **traceability, repeatability and
efficiency** (ARCHITECTURE_PROPOSAL.md §18, Phase 10). All figures below are computed from the stored
research record by `app/evaluation/metrics.py` (also served at `GET /v1/projects/{id}/evaluation`); the
experiment re-runs come from `python -m app.evaluation.repeat <project-id>`. Measured on 2026-12-24.

**Projects evaluated (both run end to end with real providers, Groq → Gemini, and E2B):**
- **A** — "Hybrid retrieval for API-documentation RAG": RRF hybrid vs dense retrieval on the platform's
  documentation benchmark (Phases 4–8 verification).
- **B** — "Feature scaling for k-NN": standardisation and min-max vs unscaled features on four
  scikit-learn datasets (Phase 9 verification).

Gate decisions: in project A the researcher decided each gate; in project B the researcher authorised
the assistant to approve gates whose checks passed and to stop on anything wrong (it stopped five times;
the researcher chose each revision).

## Results

| Traceability | Project A | Project B |
|---|---|---|
| Included papers with verified metadata | 8/8 (100%) | 8/8 (100%) |
| Extracted quotes found verbatim in the paper | 43/43 (100%) | 24/24 (100%) |
| Synthesis claims linked to verified evidence | 7/7 (100%) | 8/8 (100%) |
| Gaps linked to verified evidence | 5/5 (100%) | 5/5 (100%) |
| Code documentation citations verified | 2/2 (100%) | 2/3 (67%) |
| Numbers in the analysis traced to the data | 27/27 (100%) | 24/24 (100%) |
| Numbers in the report traced to the record | 45/45 (100%) | 37/37 (100%) |
| Report citations resolved to papers | 8/8 (100%) | 5/5 (100%) |
| Cited report sentences judged supported | — | 8/8 (100%) |
| Gates decided explicitly | 13/13 (100%) | 10/10 (100%) |
| **Mean of the above** | 100.0% | 96.7% |

| Repeatability | Project A | Project B |
|---|---|---|
| Statistics recomputed from results.json identical | yes | yes |
| Report renders to identical output | yes | yes |
| Runs recording seed, model and rule versions | 10/10 (100%) | 1/1 (100%) |
| Experiment re-run in a fresh sandbox (project A) | avg_latency_ms: 0/6 identical, max difference 7.5%; coverage_at_10: 6/6 identical; precision_at_10: 6/6 identical | |
| Experiment re-run in a fresh sandbox (project B) | accuracy: 9/9 identical | |

| Efficiency | Project A | Project B |
|---|---|---|
| Model tokens (measured) | 207,936 | 207,225 |
| Model calls | 50 | 49 |
| Failed calls (retried or fell back) | 10 | 8 |
| Share of tokens spent on rule repairs | 21% | 44% |
| Literature tokens per included paper | 4,665 | 3,710 |
| Report tokens per report version | 12,453 | 27,247 |
| Local compute energy (estimated, CodeCarbon) | not measured | 1.12 Wh |

Tokens by stage (share of the project's tokens):

| Stage | Project A | Project B |
|---|---|---|
| planning | 13,568 (7%) | 3,622 (2%) |
| literature | 37,318 (18%) | 29,677 (14%) |
| synthesis | 6,247 (3%) | 16,382 (8%) |
| gaps | 39,982 (19%) | 17,526 (8%) |
| experiment_design | 4,101 (2%) | 11,417 (6%) |
| coding | 36,356 (17%) | 65,878 (32%) |
| results | 33,005 (16%) | 8,229 (4%) |
| report | 37,359 (18%) | 54,494 (26%) |
| unassigned | — | 0 (0%) |

"—": not measured for that project (project A's report predates the attribution check, REP-008, and its
runs predate energy tracking). "unassigned": model calls not tied to a stage (none in practice).

## Interpretation

- **Traceability is high by construction.** Every reference is rendered from verified metadata, every
  quote is checked verbatim, every number is matched to the data (RES-001, REP-002) and every cited
  sentence is judged against its paper's evidence (REP-008). The one gap is project B's code, where one of
  three documentation citations could not be located verbatim; the code still ran correctly.
- **Traceability is mechanical, not semantic.** Reading the reports found errors that score as traced:
  project A's first report attributed findings to the wrong papers (fixed before REP-008 existed), and
  project B's first report described a scaler-vs-scaler comparison that was never run. Both were caught
  at the human final review. Since Phase 10, REP-009 checks such claims against the computed record:
  re-judging the five live reports, it fails exactly project B's first report on the 5 sentences that
  stated the invented comparison, the "per dataset" test and a wrong table description, flags one
  overstatement in project A's first report ("claim-level faithfulness" when only proxies were
  measured), and passes all three approved reports. It is a model judgement, so it is a second check,
  not a replacement for the human review.
- **Repeatability:** the deterministic parts (statistics from results.json, report rendering) reproduce
  exactly. Re-running the approved experiment in a fresh sandbox reproduced every quality metric exactly
  (accuracy, coverage@10, precision@10); latency, a measurement of the machine, varied by up to 7.5%. The
  model-written stages are not bit-for-bit repeatable (the providers do not guarantee deterministic output);
  what is repeatable is the record: each run stores its seed, models, prompts' hashes and rule versions.
- **Efficiency:** about 207k model tokens per project. Rule repairs cost 21% (A) and 44% (B) of tokens; in
  B most of that went to code revisions (coding 32% of tokens) and report revisions (26%). Local compute
  for project B is estimated at 1.12 Wh by CodeCarbon using a CPU-load × assumed-TDP model (85 W, which
  overstates an Apple M3); model-call energy is not estimated (researcher's decision, 2026-12-23).

## Reproducing these numbers

```bash
cd backend
uv run python -m app.evaluation.repeat <project-id>   # one E2B run, no model calls
```
then open the project's Evaluation data at `GET /v1/projects/{id}/evaluation`.
