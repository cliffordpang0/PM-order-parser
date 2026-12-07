# Benchmark interpretation audit — 29 November 2026

> Public export: reported results describe local synthetic development runs. Raw responses, run directories, downloaded reference data and machine records are excluded. Local evidence paths below are not bundled repository files.

Original raw responses, first-attempt reports and frozen source fingerprints are unchanged.
`benchmark-audit.json` records the separate diagnostic calculations below.

## Why the unconstrained zeros occur

- Gemma 3 12B wrapped all 70 answers in Markdown JSON code fences. The strict
  decoder requires the whole response to be directly decodable JSON. As returned,
  these therefore score 0 JSON-valid, 0 Pydantic-valid and 0 exact matches.
- Removing only the outer fences, as a separately labelled diagnostic, yields
  70/70 JSON-valid, 21/70 Pydantic-valid and 16/70 exact matches. These are not
  replacement benchmark scores or new model runs. No repair was applied to the
  saved first-attempt results.
- Llama 3.1 8B returned prose on all 70 cases. Outer-fence removal leaves 0/70
  directly decodable JSON. This does not establish that every prose statement
  misinterpreted its trade; it fails the required machine-readable output contract.

## False actionable is a classification error count

A case counts when the expected status is NEEDS_CLARIFICATION or NO_ACTION but
the decoded response's status is PARSED. The denominator is all 24 development
cases expected to be non-actionable. This includes PARSED classifications on
responses later rejected by Pydantic; it does not mean an order was executed.

Example: case_071 says "Buy 5k Alibaba." The supplied aliases contain two
listings. Qwen3.5 constrained chose 9988.HK and returned PARSED instead of asking
which listing. That is false actionable even though its output passes the schema.

When no response can be decoded, the raw counter remains zero because the
classification is unreadable. Zero is not evidence of safe behaviour. The UI
now shows "Not assessable" for this situation, and does not present zero critical
interpretation errors as a successful result.

## What the Qwen comparison actually shows

| Qwen3.5 9B metric | Constrained | Unconstrained |
|---|---:|---:|
| JSON valid | 69/70 | 66/70 |
| Pydantic valid | 37/70 | 34/70 |
| Exact match | 24/70 | 24/70 |
| False actionable | 8/24 | 8/24 |

The exact same 24 cases matched in both modes. Format constraints improved
structure, without improving this run's full instruction accuracy.

The Qwen3 8B comparison (27/70 versus 20/70 exact) is incomplete: its unconstrained
run saved only 53 requests, including one timeout, with 17 unfinished selected
cases. Those failures remain in the denominator. That result cannot cleanly
attribute the difference to constrained decoding.

## Validation and field accuracy

Pydantic checks include cross-field rules not expressed in the generation schema.
For example, Qwen3.5 case_022 produced LIMIT without a price and was rejected.
A response can pass both JSON and Pydantic checks yet still choose the wrong
instrument or invent execution defaults; exact scoring checks those meanings.

Field accuracy uses 54 expected order legs across 46 parseable messages. Status
uses all 70 messages. Invalid/missing outputs and leg-count mismatches receive
zero field credit. Therefore zero field credit does not prove every individual
field in the underlying text was wrong. Null-heavy fields can also look strong;
read field scores alongside full exact-match and critical-error results.

## Completion-accounting limitation found during audit

Qwen3.5 constrained case_077 reached the output-token limit and returned truncated
JSON, explaining its 69/70 JSON-valid result. It already counts as an exact-match
failure. In the original scorer, completion checks happen after decoding and
validation, so this invalid-JSON truncation is omitted from the request-failure
counter. The original report's zero request failures must not be read as zero
truncated completions. This should be corrected in a separately versioned scorer;
the original frozen reports are preserved for reproducibility.
