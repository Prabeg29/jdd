# job-discovery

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
