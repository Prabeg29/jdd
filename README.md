# job-discovery

## Companies

The companies to track are one YAML file, kept only in the private S3 bucket. Change it with:

```sh
make edit-companies
```

It downloads the list, opens it in `$EDITOR`, validates it, uploads it only if it is valid, and
deletes the local copy. The next `sync_watchlist` run uses it, with no deploy.

```yaml
companies:
  - {name: Example Co, ats: greenhouse, board: exampleco}
  - {name: Demo Pty Ltd, ats: lever, board: demo, enabled: false}
```

| Field | Meaning |
|---|---|
| `name` | Identifies the company, ignoring case and punctuation. Must be unique |
| `ats` | `greenhouse`, `lever` or `ashby` |
| `board` | The company's name in its job board URL. Must be unique within an `ats` |
| `enabled` | Optional. `false` stops fetching the company and keeps its history |

Removing a company also keeps its history. Changing its `ats` or `board` makes the next fetch count
as its first, so those jobs are backlog.

## Screening rules

Screening drops jobs that clearly don't fit before any LLM cost. The rules are personal, so they
exist only in the private S3 bucket. Change them with:

```sh
make edit-screening
```

It downloads the rules, opens them in `$EDITOR`, validates them, uploads them only if they are
valid, and deletes the local copy. The next run uses them, with no deploy, and re-screens every
open job if the rules themselves changed. `examples/screening.example.yml` shows every section
with synthetic values.

Each rule returns pass, fail or unknown. One fail screens the job out; otherwise it is a candidate.
Only `title` is required, and a section you leave out is not checked.

| Section | Passes | Fails |
|---|---|---|
| `title` | an `allow` phrase matches as whole words | an `avoid` phrase matches, or no `allow` phrase does |
| `location` | any location is in `accept`, or is remote within `accept_remote` | every known location is outside them |
| `salary` | the top of the ATS's annual pay reaches `min_annual` | it is below |
| `blocked_companies` | the company is not listed | it is listed |
| `work_rights`, `experience` | never: always unknown, decided later from the posting text | never |

Case, punctuation and `title.abbreviations` don't matter when matching titles.

### Unknown values

`location` and `salary` take `unknown: keep` (the default: the job stays a candidate) or
`unknown: fail`. Salary is unknown when the ATS states none, or states it in another currency or
not per year. Location is unknown when it is missing, unrecognized, or too broad to tell, such as
"Australia" when only one city is accepted.

### Checks

`checks` lists titles you expect to pass or fail the title rule. `make edit-screening` refuses to
upload rules that break one. Changing only `checks` does not re-screen anything.

```yaml
checks:
  pass: [Senior Software Engineer]
  fail: [Machine Learning Engineer]
```

### Golden titles

`tests/fixtures/titles.yaml` tests the title rule itself, not your choices. It has the same `pass`
and `fail` lists, evaluated against `examples/screening.example.yml`. To cover a new case, add a
synthetic title there and run `make test`.

## Candidate profile

Your resume and preferences are one YAML file, kept only in the private S3 bucket. Change it with:

```sh
make edit-profile
```

It works like `make edit-screening` and needs no deploy. `examples/profile.example.yml` shows every
field with synthetic values. Unknown keys are rejected, and there are no fields for contact details.

| Section | Required | Optional |
|---|---|---|
| `resume` | `summary`, `experience` (at least one entry), `skills` | `education`, `certifications` |
| `preferences` | `target_roles` | `must_have`, `nice_to_have`, `dealbreakers`, `work_mode`, `company_stage`, `notes` |

Each `experience` entry needs `company`, `title` and `start` (`2020-01`). Leave out `end` for the
current job. Changing the content re-evaluates open jobs first seen in the last 7 days; changing
only comments, key order or layout does not.

## Evaluation

`evaluate` first stores the results of finished batches, then sends new candidates to Claude as one
batch at half price. Claude returns a verdict with quotes, and code turns it into a score from 0 to
100. A job is a match when it breaks no hard constraint and reaches `scoring.threshold`.

It needs a Claude API key in `ANTHROPIC__API_KEY`, or in the SSM parameter `/jdd/anthropic/api_key`
in Lambda.

The settings are in `config/pipeline.yaml`, so changing them needs a deploy:

| Setting | Meaning |
|---|---|
| `llm.model`, `llm.effort`, `llm.max_tokens` | What judges the jobs. Changing one re-evaluates recent jobs |
| `llm.monthly_budget_usd` | Nothing is sent that could take the calendar month past this |
| `llm.daily_cap`, `llm.backlog_cap` | Most evaluations per day, for normal jobs and for jobs from a company's first fetch |
| `llm.backlog_window_days` | Older backlog jobs are never evaluated |
| `llm.reevaluation_window_days` | How far back a new profile, prompt or model re-evaluates |
| `llm.max_attempts` | Tries for a request that expired or hit an API error |
| `llm.prices` | USD per million tokens at batch rates. Update them with the model |
| `scoring` | Weights, levels, penalties and threshold. Changing it re-scores stored verdicts for free |

Days and months follow `timezone`.

### Expected cost

Each evaluation is estimated at about $0.05 before it is sent, most of it a deliberately high
allowance of 3,000 output tokens. The default $12 budget therefore covers about 240 evaluations a
month, or 8 a day. The budget, not `daily_cap`, is the usual limit, and a full first-run backlog
of 150 jobs reserves more than half of it. The actual cost replaces the estimate once a result is
collected.
