# SpanTap

## Local Python 3.11

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m spantap demo
PYTHONPATH=src python3 -m spantap bench --count 1000
PYTHONPATH=src python3 -m spantap fuzz --runs 9
```

## Inference incident workflow

SpanTap indexes inference traces and issues tap work orders. Run from the project directory.

```sh
export PYTHONPATH=src
python3 -m spantap ingest cold examples/normal.jsonseq --chunk 1
python3 -m spantap report cold
python3 -m spantap dispatch cold delayed origin 1 100 120 elapsed
python3 -m spantap check-return delayed origin 1 108 12
python3 -m spantap submit delayed origin 1 108 12
python3 -m spantap diagnosis delayed
python3 -m spantap serve
```

Use `--state DIRECTORY` before the subcommand for a separate incident store. `GET /routes` shows paths. Each incident has one tap reservation.

## Worker migration incidents

A cross-worker `migrate` event names `destination`, `destination_epoch` and a
`transfer` token. A migration is only proven when the destination worker's
`accept` uses the same token, batch and span under the named generation *and*
happens after the handoff, and the destination `done` follows that accept with
the same token. An origin `done` carrying the token is treated as a stale local
close and can never supply the post-migration completion time.

```sh
# Positive and negative captures are the same byte length and event count;
# only the accept token differs, so the proof must come out differently.
python3 -m spantap ingest hand examples/handover.jsonseq --chunk 1
python3 -m spantap handover hand
python3 -m spantap handover hand --batch prefill --span decode
python3 -m spantap handover-scope hand target 2
python3 -m spantap span hand prefill decode

python3 -m spantap ingest wrong examples/wrong-transfer.jsonseq
python3 -m spantap handover wrong   # status unverified, run_ms/done_at unknown, raw ranges retained
```

Proofs carry a `verified`/`unverified` status, explicit `conflicts`, and raw
byte `source` ranges per leg (origin queue/start/handoff and target
accept/done). Conflicting, missing or cross-generation links leave the measured
dimensions as `null` instead of splicing records from different workers.

### Orders and return identity

The origin leg of a migrated span only accepts an `eviction` order (the
preemption reason explaining why the span moved); the target leg only accepts
an `elapsed` order (the actual post-handoff run time). Each incident still
holds exactly one tap reservation in window `[low, high)`.

```sh
# Target elapsed order: delivers the target worker's actual run time.
python3 -m spantap dispatch hand issue-target target 2 100 120 elapsed
# Origin eviction order: lets the on-call engineer explain the preemption.
python3 -m spantap dispatch hand issue-origin origin 1 100 120 eviction

# A return from another worker generation or outside [100,120) is rejected.
python3 -m spantap submit issue-target origin 1 110 13            # rejected
python3 -m spantap returns issue-target                           # audited attempts
python3 -m spantap submit issue-target target 2 115 13            # valid return
python3 -m spantap order issue-target
python3 -m spantap diagnosis issue-target
```

Identity and binding:

- `order reference` (shown by `dispatch`, `order` and `check-return`) binds the
  incident to the trace checksum, tap reservation, worker and generation.
  Migration orders additionally carry `transfer`, `migration_leg` and
  `migration_status`.
- `return_reference` (shown by `check-return` and `diagnosis`) binds one
  observation payload to that order.
- Rejected returns never close the order and never consume the single valid
  return eligibility; they are listed by `returns` (and `GET /returns`).
- A valid return completes the order exactly once. Re-delivering the identical
  payload returns the same receipt; a different payload is rejected, so the
  original diagnosis always stays queryable, including after a service restart
  or a same-name snapshot re-import (the order remains pinned to its original
  checksum via `evidence` and `match-proof`).

## HTTP surface

`GET /migration?case=NAME` lists handover proofs; `GET /returns?incident=NAME`
lists rejected return attempts. A rejected `POST /return` answers `422` with
the audit `attempt` number and leaves the reservation usable.

## Optional Docker Compose

Launch the API with `docker compose up --build`.
