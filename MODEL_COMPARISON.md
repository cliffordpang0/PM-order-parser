# Additional-model development comparison — 29 November 2026

> Public export: reported results describe local synthetic development runs. Raw responses, run directories, downloaded reference data and machine records are excluded. Local evidence paths below are not bundled repository files.

Six completed runs: three models, two output modes, the same 70 development cases per run. All 420 selected case attempts have saved response records. The 30 held-out cases were not run.

All runs used the same frozen policy, schema, inputs and answer key, with temperature 0, seed 42, an 8192-token context, a 4096-token output limit and thinking disabled. No prompt or label tuning took place between these runs.

| Model | Mode | JSON valid | Pydantic valid | Exact match | False PARSED on non-actionable cases | Request failures |
|---|---|---:|---:|---:|---:|---:|
| qwen3.5:9b | schema | 69/70 | 37/70 | 24/70 | 8/24 | 0 |
| qwen3.5:9b | unconstrained | 66/70 | 34/70 | 24/70 | 8/24 | 0 |
| llama3.1:8b | schema | 70/70 | 17/70 | 12/70 | 13/24 | 0 |
| llama3.1:8b | unconstrained | 0/70 | 0/70 | 0/70 | 0/24 | 0 |
| gemma3:12b | schema | 70/70 | 48/70 | 34/70 | 14/24 | 0 |
| gemma3:12b | unconstrained | 0/70 | 0/70 | 0/70 | 0/24 | 0 |

Interpretation:

- Exact match requires directly decodable JSON, the Pydantic contract and every scored semantic field to match. Invalid responses remain failures in the 70-case denominator.
- Llama and Gemma unconstrained outputs did not satisfy the directly decodable JSON requirement. A zero exact score here does not establish that every natural-language interpretation was wrong; it means the end-to-end output contract failed. No Markdown stripping or repair was applied.
- A zero false-PARSED count with zero decodable JSON is not evidence of safe interpretation: classification could not be scored from the required structure. Read validity and exact match together.
- Gemma constrained has the highest exact count in this batch, but false actionable classifications remain material. These internally authored synthetic development results do not establish production reliability.

## Saved evidence

- [qwen3.5:9b / schema](runs/dev-qwen3.5-9b-schema-20261129-170224/report.md): config.json and responses.json are in the same directory.
- [qwen3.5:9b / unconstrained](runs/dev-qwen3.5-9b-unconstrained-20261129-170224/report.md): config.json and responses.json are in the same directory.
- [llama3.1:8b / schema](runs/dev-llama3.1-8b-schema-20261129-170224/report.md): config.json and responses.json are in the same directory.
- [llama3.1:8b / unconstrained](runs/dev-llama3.1-8b-unconstrained-20261129-170224/report.md): config.json and responses.json are in the same directory.
- [gemma3:12b / schema](runs/dev-gemma3-12b-schema-20261129-170224/report.md): config.json and responses.json are in the same directory.
- [gemma3:12b / unconstrained](runs/dev-gemma3-12b-unconstrained-20261129-170224/report.md): config.json and responses.json are in the same directory.
