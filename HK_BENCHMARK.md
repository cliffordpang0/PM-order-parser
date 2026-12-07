# APAC / Hong Kong cash-equity security-master benchmark

> Public export: reported results describe local synthetic development runs. Raw responses, run directories, downloaded reference data and machine records are excluded. Local evidence paths below are not bundled repository files.

This is a separate HK-only subset in the APAC project. The original 100-case
APAC benchmark, labels and historical results remain unchanged.

## Dataset and authorised run

- Source files: `data/apac/hk_cash_equities_v1/`.
- 200 explicitly authored English synthetic messages; ten categories, 20 each.
- Categories: plain, slang, execution, units, multi, amend, cancel, ambiguity,
  non_orders, invalid_adversarial.
- Each category has 14 development and six held-out messages (140/60 overall).
- First suite: four installed models, two context conditions, schema-constrained
  generation only, 1,120 development request attempts. No held-out inference.
- The held-out messages are distinct, but related policy patterns/templates can
  appear across splits. This is not an independently labelled desk sample.

## Controlled comparison

Both conditions use the same message, mock active orders, policy, schema,
temperature, seed, token/context limits and expected answer. Baseline receives a
fixed manually supplied HK alias table. Security lookup replaces that table with
the exact candidates retrieved from the frozen local HK database. Spelling
suggestions are advisory and not supplied as accepted aliases. This compares two
context pipelines; it does not isolate an underlying model change.

Cases are paired within each model; baseline/lookup request order alternates by
case and model index. Models run sequentially. Model load duration and first-call
latency are retained; timing includes possible machine contention. No comparative
latency claim should be based on one cold call.

Raw outputs are evaluated against identical gold labels before any security gate.
The same reference gate is applied to both conditions afterwards. A rejection
never becomes a correct interpretation. Exact match, raw false actionable,
unnecessary clarification, NEW-instrument accuracy, lookup recall, gate rejection
and post-gate false actionable are separate measures. Lookup preparation latency
is measured once per case and is reported separately from model latency.

Raw false actionable counts a decodable JSON response claiming `status: PARSED`
when the expected status is non-actionable, even if Pydantic later rejects that
response. Post-gate false actionable requires a schema-valid, non-truncated
PARSED response that also passes the shared identifier gate. Neither measure is
evidence of an executed order; this project has no order-routing connection.

## Traceability and operation

`python build_hk_dataset.py` authors the fixtures without model inference.
`python hk_benchmark.py --prepare` validates and freezes their manifest.
`python hk_benchmark.py` starts a new full development suite.
`python hk_benchmark.py --resume runs/hk-security-master/SUITE` resumes a stopped
suite, preserving every saved attempt (including failures) rather than silently
retrying or replacing them. Resume rejects changed source or installed models.

Local outputs are under `runs/hk-security-master/SUITE/`:

- `manifest.json`: fixture, policy, schema, code and source-database hashes.
- `reference.sqlite3`: exact database used throughout the suite.
- `system-prompt.txt`: exact system prompt, without expected answers.
- `baseline-inputs.json`, `security_lookup-inputs.json`: actual development inputs.
- `lookups.json`: matched candidates, reasons, metadata and preparation timing.
- Each model/condition folder: `config.json`, `responses.json`, `report.json`.
- `progress.json`: saved counts, status and completed paired comparisons.

Each actual response is saved immediately; provisional reports refresh every ten
paired cases. Partial totals retain unattempted cases as failures and are marked
incomplete. Completed pairs show case-level wins and regressions, and per-category
scores. Closing the web page does not stop the background worker. The computer
and Ollama must remain running. The suite shares the existing inference lock;
interactive extraction is reserved while it runs.

Open the localhost workbench and select **Benchmark with Security Master** to
inspect progress. Results refresh every five seconds. Source data and run logs
remain local and are ignored by Git; no new GitHub upload is part of this run.
