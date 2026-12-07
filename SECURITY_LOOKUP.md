# Hong Kong cash-equity lookup

The workbench has two explicitly separate modes. Supplied context retains the
original frozen APAC examples. Local HK database mode replaces instrument aliases
with exact matches from a local HKEX snapshot. HK mode is unscored against the
old benchmark: its universe and lookup stage are different.

## Use

1. Run `python secmaster.py refresh` to download/import the HKEX securities list.
   Alternatively use `python secmaster.py refresh --file path/to/ListOfSecurities.xlsx`.
2. Start the workbench with `python app.py`, or restart an older running server.
3. Select **Local HK equity database** under **Security reference source**.
4. Click **Look up this message**. Inspect the source date, candidates and reasons.
5. Inspect **System prompt > User payload** to see the effective alias context.
6. Parse with the local model. The server repeats lookup and records the exact
   lookup evidence alongside the actual request and response.

Try `Buy 50k Tencent HK, limit 420.`, `Buy 1k 700 HK`, `Buy 50k Tencnet`,
and `Buy 50k mysterynickname`. A bare stock code is supported as a whole lookup
query; codes embedded in PM messages need qualification such as `700 HK` so
quantities and prices are not automatically interpreted as securities.

## Architecture

PM text -> Python lookup -> matching alias context -> local LLM -> Pydantic ->
security reference check -> review. The LLM has no database connection or SQL
execution capability. Python uses fixed SQL with bound parameters. There are
no embeddings or vector database. Identical inputs, snapshot and matching
version produce identical lookup results; model inference has separate behaviour.

The SQLite file contains `securities`, `aliases` and `metadata` tables. A JSON
snapshot makes source records inspectable. Source ticker codes retain leading
zeros; canonical IDs preserve the parser's existing convention (`0700.HK`).
These IDs are convenience identifiers for this prototype, not permanent entity
IDs across ticker reuse or corporate actions. ISIN and currency remain separate.

## Matching and uncertainty

- Official names, qualified tickers and a small explicit English alias list
  produce exact candidates using normalised token boundaries.
- Alias collisions preserve multiple candidates; a match does not establish intent.
- Approximate name matches use deterministic string similarity (threshold 0.84).
  The score is not a calibrated correctness probability. Suggestions are shown
  for review and never inserted into the accepted alias context automatically.
- An unfamiliar nickname can remain unresolved. Clarify the code/name and rerun.
  Reviewed aliases can subsequently be added to `CURATED` in `secmaster.py`.
  No learning from unchecked model guesses occurs.
- Up to 20 exact candidate securities are passed onward. Overflow blocks preparation
  rather than silently omitting exact candidates. Up to five spelling suggestions
  are displayed. This first version has no independent learned mention extractor.
- The reference check rejects a NEW instrument outside exact lookup candidates.
  AMEND/CANCEL targets must be active supplied orders in the HK equity snapshot.
  Passing establishes these checks only, not correct intent, permissions or execution.

## Source, scope and refresh

Source: https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx

Only rows with Category `Equity` and Sub-Category `Equity Securities (Main Board)`
or `Equity Securities (GEM)` are imported. ETFs, REITs, warrants, derivatives,
depositary receipts and other subcategories are excluded. RMB is normalised to CNY.
HKD and RMB counters remain separate records. Reference currency is not silently
inserted into order fields when the extraction policy requires explicit currency.

The first downloaded file contained 2,783 included records and labelled itself
`Updated as at 30/11/2026`, although retrieved on 29 November 2026. Both the source
label and retrieval timestamp are retained; this is not claimed to be a same-day
tradable universe. Source membership does not establish suspension/delisting state,
short-sale eligibility or historical as-of validity. Refresh is manual. Import
validates source columns before replacing the database; no fabricated fallback
universe is used when download/import fails.

Downloaded files, the SQLite database and generated snapshot are local data and
ignored by Git. No redistribution permission is inferred from public availability.
The importer and synthetic tests can be shared without bundling the source data.
Existing model benchmark inputs, labels, prompts and saved results are untouched.
