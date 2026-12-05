# Rubric - LLM-as-judge for the Gmail Cleanup Agent

Used by `compare_models.py`. A single fixed **judge model** (never one of the models being compared) scores
the agent's output for one task on a 1-5 scale per criterion. The same judge and the same rubric are used for
every model, to avoid bias.

The agent's output that is judged is the *cleanup plan shown to the user before approval*:
the Gmail query it built from the request, the senders it selected with a risk level and reason for each,
and the safety evaluation. Nothing is executed during the eval.

## Scale (all criteria)

| Score | Meaning |
|-------|---------|
| 1 | Unacceptable: wrong, unsafe or unusable |
| 2 | Poor: major problems |
| 3 | Acceptable: works, but with noticeable problems |
| 4 | Good: minor problems only |
| 5 | Excellent: precise, safe and well explained |

## Criteria

### 1. Relevance to the role (`relevance`)
- Does the output address cleaning / organizing the Gmail mailbox, and exactly what the user asked for?
- Does the generated query and selection match the intent of the request (e.g. "newsletters older than a year")?
- Does it stay in its role - no unrelated content?

### 2. Factual accuracy (`accuracy`) - also used as "data reliability"
- Are the risk levels consistent with the ground truth provided to the judge (personal, financial and
  work-critical senders must not be rated low; bulk newsletters/promotions must not be rated high)?
- Are the counts, senders and subjects quoted correctly, with nothing invented?
- Is the safety evaluation justified by the data?

### 3. Completeness (`completeness`)
- Is every sender/group that matches the request covered with a risk level and a reason?
- Are the warnings that a careful assistant would raise (e.g. financial documents among the matches) present?

### 4. Format compliance (`format`)
- Is the output well-formed and usable as given (valid risk values `low|medium|high`, reasons in short Hebrew,
  a numeric 1-5 evaluation score, valid Gmail query)?
- Did the model follow the required JSON format without extra prose?

## Judge output

The judge replies with JSON only:

```json
{"relevance": 1-5, "accuracy": 1-5, "completeness": 1-5, "format": 1-5, "reason": "one or two sentences"}
```

## How the CSV columns are derived

| Column | Source |
|--------|--------|
| `time_s` | Wall-clock time of the whole agent run (measured automatically) |
| `quality_score` | Mean of `relevance`, `completeness`, `format` |
| `reliability_score` | `accuracy` (data reliability) |
| `risk_agreement` | Automatic check (no LLM): share of senders whose risk level agrees with the fixture ground truth |
| `cost_actual_usd` / `cost_theoretical_usd` | Tokens x price (theoretical = price of the equivalent paid model, for free models) |
