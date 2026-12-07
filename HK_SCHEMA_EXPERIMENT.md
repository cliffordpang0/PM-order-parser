# Qwen3.5 HK order extraction experiment

> Public export: reported results describe local synthetic development runs. Raw responses, run directories, downloaded reference data and machine records are excluded. Local evidence paths below are not bundled repository files.

On 5 December 2026 HKT, a single-call action-specific generation schema produced **89 exact matches on 140 development messages**, up from 74 with the original schema. Twenty cases improved and five regressed. After the same revised reference check, the new schema produced 75 fully correct actionable instructions and six actionable instructions on messages requiring clarification. The corresponding baseline counts were 56 and four. The live workbench continues using its original generation contract.

| Development measure | Saved supplied-alias baseline | Action-specific schema |
|---|---:|---:|
| Exact canonical match | 74/140 (52.9%) | 89/140 (63.6%) |
| Valid JSON | 140/140 | 140/140 |
| Valid action-specific wire output | Inapplicable | 138/140 |
| Passed canonical Pydantic validation | 104/140 | 126/140 |
| Output claimed PARSED on gold non-actionable messages, before validation | 17/49 | 21/49 |
| Reference-check acceptance coverage | 76/140 (54.3%) | 89/140 (63.6%) |
| Fully correct among accepted | 56/76 (73.7%) | 75/89 (84.3%) |
| Accepted with wrong terms on a gold actionable message | 16 | 8 |
| Accepted on a gold non-actionable message | 4/49 | 6/49 |
| Actionable instruction rejected by the reference check | 4 | 8 |
| Valid non-actionable output, no identifier check applicable | 24 | 29 |
| Invalid output or failed request | 36 | 14 |
| Failed or truncated requests | 0 | 0 |
| Local request latency, p50 / p95 | 2.768 / 4.705 s | 2.764 / 4.427 s |
| Estimated time through reference checking, p50 / p95 | 2.794 / 4.752 s | 2.791 / 4.458 s |

The six counts for correct accepted, wrong terms accepted, false actionable accepted, reference rejected, valid non-actionable, and invalid/failed partition the 140 messages. An exact match can also be a correct non-actionable answer. Rejection never earns an exact match. Each case has equal weight and all legs and trade terms must match under the frozen scorer.

Amendments improved from 0/14 to 8/14 exact, and execution instructions improved from 6/14 to 10/14. Ambiguity fell from 3/14 to 0/14. In three regressions the model returned NO_ACTION when the gold label required clarification. Both contracts scored 0/14 on the invalid/adversarial category. The new contract produced two JSON objects with out-of-range participation caps. Twelve more passed the wire contract and failed the canonical runtime checks. Six outputs passed the revised reference check despite a gold clarification requirement, including an unspecified side and an untrusted instruction.

## Controls and timing

The treatment changes Ollama's structured output format and its matching schema description in the system prompt. Each status has its own branch. PARSED needs at least one NEW, AMEND or CANCEL leg. NEW omits amendment-only fields, AMEND names a target and changes, and CANCEL contains only its action and target ID. The adapter fills inapplicable fields with null or empty arrays and runs the original runtime validators. The source policy, user messages and supplied alias and active-order context match the saved baseline. The model received only the message and context as user data. The answer key was used for offline scoring.

Both arms used the same local Qwen3.5 9B model digest, temperature 0, seed 42, 4,096-token generation cap, 8,192-token context, reasoning disabled and 120-second timeout. Five development smoke requests preceded a full, separately recorded 140-message pass. Smoke results are excluded. The wire contract was identical for both passes. The comparator uses saved model outputs from the original suite. The earlier suite interleaved two conditions and the new run followed its own smoke pass, so load, cache and system conditions can affect timing.

Request latency measures the local HTTP call. The full experiment also recorded time through adaptation for each request, with p50 2.764 s and p95 4.427 s. Historical baseline records contain request timings only. The estimated reference-checked timings combine the saved client timings with freshly measured offline lookup and validation stages for the same cases. These estimates refer to the HK checked pipeline. Each arm received the original supplied-alias context for inference.

## Historical rescore and reference fixes

The offline evaluator wrote eight new reports for the 1,120 saved responses and one report for the new development run. In the original Qwen3.5 lookup arm, four completions hit the length limit. The versioned report counts four request failures in the overall result, development split and category totals. The raw exact score remains 56/140. Its original gate accepted 68 instructions, with 42 fully correct, 23 containing wrong terms and three actionable on a gold non-actionable message. The revised gate yields the same partition for this saved arm. The versioned reports retain corresponding original gate counts for all eight original conditions.

The live HK lookup distinguishes a standalone HKEX share mention from an HKEX prefix before a stock code, including when both appear in one message. For AMEND and CANCEL it checks the explicitly described target against working-order IDs, instrument and side in the relevant message clause. Ambiguous, conflicting and unrecognised descriptions require review. NO_ACTION and NEEDS_CLARIFICATION results show a neutral identifier check. The original frozen files, lookup evidence and reports remain available for reproduction.

The messages and labels were authored internally. The original lookup retrieved all 83 expected NEW legs across ten curated counters in a snapshot containing 2,783 counters. Broader evaluation needs independently reviewed instructions with unfamiliar aliases, additional counters, hard negatives and multi-order target ambiguity. The 60 held-out messages were excluded from inference and result selection.

## Reproduction and evidence

Run `python hk_wire_experiment.py --smoke` for five local calls or `python hk_wire_experiment.py` for a new 140-case development run. Each invocation writes to a new suite and exclusively reserves the model. Run `python hk_rescore_v2.py --wire-suite 20261205-000208-721479-full` to reproduce the comparison offline. Replay timing overhead may vary. Use `python secmaster_v2.py "Buy 100 shares HKEX and sell 200 shares HKEX 00700."` to inspect the current lookup.

| Local evidence | Workspace path |
|---|---|
| Original inputs, manifest and eight model-condition runs | `runs/hk-security-master/20261130-000252/` |
| Five smoke responses | `runs/hk-wire-v2/20261205-000022-377146-smoke/` |
| Exact request payloads, raw responses, adapter outcomes, schema and manifest | `runs/hk-wire-v2/20261205-000208-721479-full/` |
| Nine versioned reports, paired case IDs, lookup evidence, hashes and summary | `runs/hk-rescore-v2/2026-12-04T16-08-08.117244_00-00/` |
