# SciForge Execution Engine (Phase B)

Division 2 — Experiment Reproduction & Execution.

Phase B delivers the **foundation**: an execution lifecycle, dataset requirement
resolution against the Phase A Dataset Manager, a workspace with path
containment, a runner protocol with one deterministic mock backend, typed errors
mapped onto `APIError`, structured logging, runtime measurement, a bounded
development-only record store and a best-effort result snapshot.

> **Phase B executes no generated code.** There is no subprocess runner, no
> container, no sandbox and no model training. A completed mock execution proves
> the orchestration plumbing works. It does **not** demonstrate training,
> scientific reproduction, or that a dataset is ready to train on.

---

## 1. Structure

```
backend/app/execution_engine/
├── __init__.py         Public surface
├── README.md           This document
├── vocabulary.py       Closed vocabularies; the six shared states, verbatim
├── errors.py           ExecutionEngineError hierarchy + APIError mapping
├── settings.py         ExecutionSettings, execution-id pattern
├── lifecycle.py        Transition table, timestamps, invariants
├── context.py          ExecutionContext, CancelToken, RunnerOutcome
├── workspace.py        Atomic creation, layout, state-dependent cleanup
├── guard.py            Containment, id validation, artifact metadata
├── requirements.py     Provisional dataset requirement parsing/resolution
├── dataset_gate.py     Inspection gate with three independent verdicts
├── orchestration.py    ExperimentExecutor — the pipeline
├── observability.py    Logging, environment allow-list, RwmTimer
├── records.py          Bounded in-memory store, atomic result snapshot
└── runners/
    ├── __init__.py     Runner registry (mock only)
    ├── base.py         ExecutionRunner protocol
    └── mock.py         DeterministicMockRunner
```

## 2. Setup and running tests

```bash
# from the repository root
python -m pytest backend/tests -k execution_engine -q
python -m pytest backend/tests -q
```

Tests must be collected from the repository root. There is no `conftest.py` and
no `backend/__init__.py`; the packages resolve from the root.

## 3. Usage

```python
from backend.app.execution_engine import ExecutionSettings, ExperimentExecutor

executor = ExperimentExecutor(dataset_manager, ExecutionSettings())
result = executor.execute(spec, execution_id="run-0001")

assert result.status in {"completed", "failed", "cancelled"}
```

`execute()` never raises for an expected failure: every outcome is a terminal
`ExecutionResult`. Internally unexpected errors become
`failed` + `EXECUTION_INTERNAL_ERROR`.

## 4. Lifecycle

```
queued ──► preparing ──► running ──► completed
  │            │            │
  │            │            ├──► failed
  │            │            └──► cancelled
  │            ├──► failed
  │            └──► cancelled
  └──► cancelled
```

The six states are the shared schema's own vocabulary. Phase B adds none.

| From | Allowed |
|---|---|
| `queued` | `preparing`, `cancelled`, `failed` |
| `preparing` | `running`, `cancelled`, `failed` |
| `running` | `completed`, `failed`, `cancelled` |
| terminal | *(none — absorbing)* |

**Ordering.** Workspace creation, requirement resolution, dataset gating, context
construction and `runner.prepare()` all happen in `preparing`. The lifecycle moves
to `running` **only** after preparation succeeds, so a preparation failure yields
`failed` from `preparing` and `runtime_seconds` stays `None`.

**Timestamps.** `started_at` is written on entering `preparing` and never moves.
`completed_at` is written on entering any terminal state. A validation failure
that never leaves `queued` legitimately has `started_at = None`.

## 5. Runner outcomes

Four runner statuses map onto three shared states. The mapping is total.

| Runner status | `ExecutionResult.status` | `error` |
|---|---|---|
| `succeeded` | `completed` | `None` |
| `failed` | `failed` | `RUNNER_EXECUTION_FAILED` (or typed) |
| `cancelled` | `cancelled` | `None` |
| `timed_out` | `failed` | `EXECUTION_TIMEOUT` |

No other status is accepted: an invented value is a `RUNNER_PROTOCOL_VIOLATION`.

## 6. Runtime measurement

The orchestrator is the **sole** authority. `RunnerOutcome` has no duration field.
`time.monotonic()` is read immediately before and after `runner.run()`. The timeout
clock starts when the lifecycle enters `running`, so **preparation time is
excluded** from the runtime budget and from `runtime_seconds`.

A genuine zero-duration run reports `0.0`; an unmeasured run reports `None`.

## 7. Cancellation

Cooperative and boundary-checked — never pre-emptive.

| Moment | Result | Cleanup |
|---|---|---|
| Before workspace creation | `cancelled`, `started_at = None` | nothing to clean |
| During preparation | `cancelled` | whole workspace removed |
| During `runner.prepare()` | `cancelled` | whole workspace removed |
| During `runner.run()` | `cancelled`, `error = None` | outputs/logs/manifest kept, `tmp/` removed |
| After confirmed success | **discarded** | normal retention |

`prepare(context, cancel)` receives the token so preparation can abandon
cooperatively. A blocking call inside `prepare` **cannot** be pre-empted through
it; Phase B does not claim otherwise.

## 8. Workspace and artifacts

```
experiments/runs/<execution_id>/
├── manifest.json
├── inputs/
├── outputs/
├── logs/execution.log
├── tmp/                  (removed after every runtime outcome)
└── result.json           (best-effort atomic snapshot)
```

* **Atomic creation.** `os.mkdir` on the leaf; an existing directory raises
  `WORKSPACE_ALREADY_EXISTS`. Workspaces are **never reused or overwritten**.
* **Strict ids.** `^[a-z0-9][a-z0-9_.-]{2,63}$`, no separators, no traversal.
* **Artifact dictionary (frozen, five keys):**

  ```json
  {"name": "...", "relative_path": "outputs/x.csv",
   "size_bytes": 1024, "sha256": "<64 hex>", "media_type": "text/csv"}
  ```

  `relative_path` and `logs_reference` are **relative to the workspace root**.
  Absolute or escaping paths are **rejected, never rewritten**.

## 9. Cleanup policy

| Outcome | Cleanup |
|---|---|
| preparation failure / cancellation | remove the whole incomplete workspace |
| runtime failure / cancellation | retain outputs, logs, manifest; remove `tmp/` |
| completed | retain outputs, logs, manifest, `result.json` |

Cleanup failures produce a `cleanup:failed:<reason>` deviation and are logged.
They **never** replace the primary result.

`<reason>` is always a **bounded, path-free reason code** from
`redaction.reason_code()` — e.g. `not_a_directory`, `permission_denied`,
`os_error`, or the generic `cleanup_error`. Exception text is never persisted:
`str(OSError)` embeds the absolute path it failed on, and a result snapshot
outlives the process that produced it.

## 10. Dataset integration

The engine consumes Phase A through its public interface only:
`get_definition()`, `inspect(mode="full", fingerprint=True)`, `to_metadata()`.
Inspection always runs in FULL mode so `sample_count` is exact or absent.

Gate rule: **any ERROR-severity inspection issue blocks**; warnings and infos do
not, and are carried forward verbatim as deviations.

The gate works from `issues_have_errors()`, **never** from `statistics_status`.
That is deliberate: the known Phase A follow-up can leave a time profile labelled
`exact` when the time column is absent. Gating on issues keeps the engine correct
without modifying Phase A.

Three verdicts are kept separate:

| Verdict | Meaning |
|---|---|
| `gate_passed` | no ERROR-severity issue |
| `roles_resolved` | definition confirms feature **and** target roles |
| `orchestration_usable` | the mock pipeline may proceed |

All four shipped definitions currently have zero feature and zero target columns,
so `roles_resolved` is `False` and `roles:<dataset>` appears in deviations.
`GateDecision.training_ready` is **always `False`** in Phase B.

## 11. Deviations

Greppable strings, stable once released:

```
dataset:<dataset_id>:<ISSUE_CODE>
roles:<dataset_id>
constraint:not_enforced:<name>
cleanup:failed:<reason>
snapshot:write_failed:<reason>
```

`<reason>` is a bounded reason code, never `str(exc)` or `repr(exc)`. No absolute
POSIX or Windows path may appear in a deviation, in `ExecutionResult`, or in the
`result.json` snapshot.

## 12. Persistence

`ExecutionRecordStore` is **development-only**: bounded (default 256), FIFO
eviction of terminal records only, never evicts in-flight records, single-process
and **non-durable**. It is **not** experiment history — that belongs to the
Experiment Manager in a later phase.

A refused write is **atomic**: when every slot is held by an in-flight record the
store raises `RecordStoreFullError` and its contents are bit-for-bit unchanged —
the rejected record is never retained and no live record is dropped. Replacing an
existing id reuses its slot, so it can never overflow the store.

`result.json` is written atomically (`tmp` + `os.replace`). A snapshot failure
adds a `snapshot:write_failed:<reason>` deviation and changes nothing else. **No
crash recovery is promised.**

## 13. Environment metadata

An explicit allow-list of computed values: Python version/implementation,
platform system/machine/release, byte order, engine version, runner id,
`execution_mode`, and the clock. `os.environ` is **never** read. Uncertain probes
are omitted, never guessed.

## 14. Security posture

Provided by Phase B (application-level, real):

* execution-id validation and atomic, non-reusable workspaces;
* containment on resolved paths, so symlink escapes are rejected;
* refusal to write inside `data/raw` (verified byte-for-byte in tests);
* artifact path validation relative to the workspace;
* a `logs_reference` that can never be absolute;
* an environment payload that cannot leak `os.environ`;
* static tests asserting no engine module imports `subprocess`,
  `multiprocessing`, `pty`, `docker`, `ctypes`, `asyncio` or `shlex`, and that
  none calls `eval`, `exec`, `compile` or `__import__`.

**Not provided, and not claimed:** process isolation, filesystem or network
sandboxing, CPU/RAM quotas, or any defence against untrusted code. A Python
subprocess is not a security sandbox. When real generated code must run, it
requires a dedicated isolated backend (container with read-only dataset mounts,
`--network none`, memory/CPU/pids limits, dropped capabilities) — Phase B builds
only the `ExecutionRunner` seam it will plug into.

## 15. Known limitations

1. **Mock only.** No real execution backend exists yet.
2. **`dataset_requirements` is provisional.** Division 1 must confirm the key set
   (`dataset_id`, `role`, `split`, `feature_columns`, `target_columns`,
   `required_columns`, `constraints`, `notes`). Unknown keys are rejected loudly
   while the contract is unsettled.
3. **Constraints are recorded, not enforced.** `min_rows` and friends appear as
   `constraint:not_enforced:<name>` and change nothing.
4. **Artifact shape is a convention.** `artifacts` is `list[dict[str, Any]]` in the
   shared schema; the five-key set is documented here, not enforced by Pydantic.
   Division 3 must agree before it is treated as a contract.
5. **No history.** The record store is a development convenience.
6. **Phase A EXACT follow-up deferred.** A missing time column can leave a time
   profile labelled `exact`. The engine is immune (it gates on issues) but the
   underlying artifact is still wrong; the correction is separately approved and
   scheduled.

## 16. Out of scope for Phase B

Code generation · subprocess/container runners · sandboxing · model training ·
resource estimation · experiment history or attempt management · checkpoints ·
evaluation · reporting · API routes · frontend · dataset downloads ·
preprocessing, imputation or splitting · new dataset definitions · shared schema
changes · Phase A corrections.
