# PM Order Parser

A local research framework for extracting structured equity instructions from
English portfolio-manager messages using Ollama and Pydantic.

The workflow is: **PM message → supplied context or HK security lookup → local model → Pydantic validation → reference checks → review**. Offline evaluation uses separate expected answers.

The output is an extracted instruction or clarification request. This prototype
does not submit orders, connect to brokers, check account permissions, or enforce
exchange rules. A schema-valid response can still misinterpret the message.

## Included

- CLI extraction and scoring with schema-constrained and unconstrained modes.
- A localhost workbench with editable context, model selection, raw output,
  validation errors, system-prompt inspection and benchmark views.
- Strict Pydantic models for new orders, multiple legs, amendments and cancellations.
- 100 synthetic, policy-labelled fixtures across ten categories, split into
  70 development and 30 held-out cases.
- Deterministic comparison of fields, decimal values, classification and order legs.
- Software tests with mocked inference and temporary local HTTP connections.

Model weights, saved inference runs, test logs, installation receipts, machine
configuration and personal project notes are deliberately excluded. There are
no saved model responses in this repo. Methodology documents report local synthetic development results; raw evidence remains local.

## Current prototype

The updated interface includes a custom-message Playground, a read-only Security Master browser, and a separate HK benchmark tab. Revised reference checks handle HKEX mentions and amendment/cancellation targets. The action-specific schema experiment remains separate from the live generation contract. There is no persistent approval queue, OMS integration or order routing.

The HK dataset contains 200 synthetic messages: 140 development and 60 held out. See [Security lookup](SECURITY_LOOKUP.md), [HK benchmark](HK_BENCHMARK.md), and [schema experiment results and limitations](HK_SCHEMA_EXPERIMENT.md).

To build the local reference database, explicitly run:

```sh
python secmaster.py refresh
```

This downloads the HKEX source. Source downloads, SQLite files and generated snapshots are excluded. A fresh checkout has no saved results. Historical replay scripts (`hk_wire_experiment.py`, `hk_rescore_v2.py`) require the original local suite under `runs/`; their artifact-dependent tests skip when it is absent. Other software tests use mocks or synthetic databases, without real model inference. Prepare a new HK manifest with `python hk_benchmark.py --prepare` after importing the reference database; the historical database-dependent manifest is excluded.

## Install

Requires Python 3.10+ and a separately installed, running local Ollama service.

```sh
python -m venv .venv
```

Activate the environment (`.venv\Scripts\activate` on Windows, or
`source .venv/bin/activate` on macOS/Linux), then:

```sh
python -m pip install -r requirements.txt
ollama pull qwen3:8b
ollama list
```

The model command downloads weights into Ollama's own model store, outside this
repository. Choose a model that fits your hardware; other installed Ollama models
can be selected in the workbench or passed to the CLI. The default Ollama endpoint
is local. Downloading a model is a separate, explicit action.

## Open the workbench

```sh
python app.py
```

Visit <http://127.0.0.1:8765>. The service binds only to loopback. Keep the server
running while using the page; press Ctrl+C in its terminal to stop it.
On Windows, `Start UI.cmd` starts the server and opens the browser automatically.

The System prompt panel previews the actual current prompt, user text/context
payload and optional API schema constraint. Expected answers are loaded
separately after inference and are never sent to the model. Custom or edited
messages are unscored unless they exactly match a development fixture and context.

The repository starts without saved results. Run development evaluation to
populate the Benchmark tab. The saved-response demonstration uses completed
`runs/dev-schema-*/` runs; live extraction supports the selected installed model.
Live requests save exploratory outputs under `runs/interactive-...`, which Git
ignores. These requests do not update benchmark scores.

## Validate and evaluate

```sh
python parser.py check
python -m unittest discover -s tests -v
python parser.py run --model qwen3:8b --mode schema --split dev --limit 5 --out runs/smoke-schema
python parser.py score --run runs/smoke-schema
```

For complete development comparisons:

```sh
python parser.py run --model qwen3:8b --mode schema --split dev --out runs/dev-schema-example
python parser.py score --run runs/dev-schema-example
python parser.py run --model qwen3:8b --mode unconstrained --split dev --out runs/dev-unconstrained-example
python parser.py score --run runs/dev-unconstrained-example
```

A run directory must be new. Preflight checks the service and model before
creating it. The runner sends one case per request and records raw responses or
explicit errors. It does not silently repair, strip Markdown or retry outputs
before first-attempt scoring. Interrupted runs retain missing selected cases as
failures. Reports are written as `report.json` and `report.md` beside
`config.json` and `responses.json`; all remain local under ignored `runs/`.

`benchmark_models.py` optionally compares `qwen3.5:9b`, `llama3.1:8b` and
`gemma3:12b`, if installed. It runs six sequential development evaluations and
shows progress in the UI. It temporarily reserves live workbench extraction to
avoid concurrent model requests. It does not download models or use held-out cases.

Hardware metadata is optional. If needed, create a local `hardware.json`; it is
ignored by Git. The runner works without one and records that hardware was not
specified.

## Dataset and measurement

Each category contains 10 synthetic cases: 7 development and 3 held out.

| Category | Coverage |
|---|---|
| Plain instructions | Explicit security, direction, size and price |
| Slang | Desk language, numeric shorthand and self-corrections |
| Execution parameters | Algorithms, participation and timing |
| Units and notional | Shares, lots and monetary sizing |
| Multiple instructions | Independent legs, without netting |
| Amendments | Targets and total/additional/remaining semantics |
| Cancellations | Active-order references and ambiguity |
| Ambiguity and conflicts | Missing, unclear or contradictory instructions |
| Non-orders | Commentary, history, questions and hypotheticals |
| Invalid/adversarial | Invalid values, unsupported instructions and injection |

There are 100 input objects and 100 expected answers in JSON collections, not
100 separate files. A development run selects 70 cases and writes 70 response
records. The other 30 are reserved until model selection and design are frozen.

Report JSON validity, Pydantic validity and exact semantic matches separately.
False actionable counts PARSED classifications when the expected answer requires
clarification or no action. A zero count with no decodable JSON is not evidence
of safe interpretation. Field scores include missing/invalid outputs as failures
and use expected order-leg denominators; null-heavy fields can look strong.

The alias table is a small demonstration substitute for a security master.
A production integration would need maintained reference data and explicit
instrument resolution. This internally authored synthetic benchmark shares
vocabulary and policy across splits; it is not an independent estimate of
production reliability or comprehensive APAC market coverage.

## Editing fixtures

The interpretation rules are in `POLICY.md`; models are in `models.py`. After
intentional changes, regenerate and review before inference:

```sh
python build_dataset.py
python parser.py schema
python parser.py freeze
```

The fixture manifest fingerprints the policy, schema, inputs, splits and answer
key. Scoring verifies the frozen artifacts and run source hashes. Keep the
original version to reproduce previous runs. Never change expected answers to
match predictions, and do not tune on held-out results.

## References

- [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)
- [Pydantic models](https://docs.pydantic.dev/latest/concepts/models/)
- [Pydantic strict mode](https://docs.pydantic.dev/latest/concepts/strict_mode/)
