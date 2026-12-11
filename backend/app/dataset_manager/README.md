# SciForge Dataset Manager (Phase A)

Division 2 module for dataset discovery, validation and inspection.

**Phase A scope:** registry lookup, safe path handling, bounded inspection and
projection onto the shared `DatasetMetadata` schema.

**Not implemented yet (later phases):** preprocessing, imputation, scaling,
train/validation/test splitting, dataset preparation/persistence, provenance
history, content fingerprinting, JSON/JSONL/Parquet/NetCDF/GRIB adapters, the
remaining 12 dataset definitions and the FastAPI endpoints.

---

## 1. Structure

```
backend/app/dataset_manager/
├── vocabulary.py        Closed internal vocabularies (format, status, roles, domains)
├── errors.py            Exception hierarchy, error codes, ValidationIssue model
├── paths.py             Dataset-id validation, containment, raw-data write guard
├── settings.py          Configurable raw/processed/metadata roots and limits
├── fingerprint.py       Streaming SHA-256 of raw files
├── inspect.py           Bounded inspection (sampled vs exact)
├── service.py           DatasetManager facade: lookup + inspect + projection
├── registry/
│   ├── models.py        Validated DatasetDefinition models
│   ├── loader.py        YAML loading, validation, verification warnings
│   ├── registry.py      Lookup by id / domain
│   └── definitions/     energy/ weather/ water/ pollution/*.yaml
└── formats/
    ├── base.py          FormatAdapter interface + adapter factory registry
    └── delimited.py     CSV, TSV, delimited TXT
```

## 2. Setup and running tests

Dependencies are declared in `backend/requirements.txt` (`pandas`, `PyYAML` were
added for this module).

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r backend/requirements.txt

# tests are collected from the repository root
python -m pytest backend/tests -q
```

Tests must be run from the repository root: `backend/__init__.py` does not exist,
so the `backend.app...` import path relies on the repository root being on
`sys.path`. No `conftest.py` exists yet (deliberately deferred).

## 3. Supported formats

| Format | Adapter | Status |
|---|---|---|
| `csv` | `DelimitedTextAdapter` | Implemented |
| `tsv` | `DelimitedTextAdapter` | Implemented |
| `txt` (character-delimited) | `DelimitedTextAdapter` | Implemented |
| `json`, `jsonl` | — | Nameable in definitions, not loadable (later phase) |
| `parquet` | — | Nameable, not loadable |
| `netcdf`, `grib` | — | Nameable, not loadable |

**Fixed-width files are not supported by the delimited adapter.** They require a
separate adapter; declaring a fixed-width dataset as `txt` will parse incorrectly.

A new format is supported by implementing `FormatAdapter`
(`formats/base.py`) and calling `register_adapter(MyAdapter)`. No other layer
changes.

**There is no delimiter sniffing.** Every parsing option must be declared in the
definition; an undeclared delimiter raises `DatasetParsingError`. Guessing parsing
settings silently is not permitted.

Comment and blank-line filtering is performed lazily: a file with a large commented
preamble is never materialised in memory, and every read path is bounded by
`settings.max_inspection_file_bytes`.

## 4. Usage

```python
from backend.app.dataset_manager import (
    DatasetManager,
    InspectionMode,
    DatasetManagerSettings,
)

manager = DatasetManager.from_definitions_directory(
    "backend/app/dataset_manager/registry/definitions",
    DatasetManagerSettings(),          # roots default to <repo>/data/...
)

# catalogue
for definition in manager.list_datasets(domain="water"):
    print(definition.dataset_id, definition.format.value)

# bounded inspection of a file placed at data/raw/<dataset_id>/<layout.pattern>
result = manager.inspect("jena_climate", mode=InspectionMode.FULL, fingerprint=True)
print(result.row_count, result.row_count_status.value)
print(result.time.min_value, result.time.max_value)

# projection onto the shared schema
metadata = manager.to_metadata(manager.get_definition("jena_climate"), result)
```

`manager.inspect(...)` raises:

| Exception | When |
|---|---|
| `DatasetNotFoundError` | dataset id not registered |
| `UnsupportedFormatError` | format has no adapter in this phase |
| `DatasetFileNotFoundError` | no file matches the declared layout |
| `PathTraversalError` | a path resolves outside the raw root |
| `DatasetParsingError` / `EmptyDatasetError` / `DatasetEncodingError` | unreadable file |

Non-fatal findings are returned as `ValidationIssue` objects inside the result
(`InspectionResult.issues`) and inside `DatasetRegistry.check_all()`.

## 5. Semantics that callers must rely on

### 5.1 Sampled vs exact

`InspectionMode.SAMPLED` reads at most `settings.inspection_sample_rows` rows.
`InspectionMode.FULL` streams the whole file once in chunks for exact real counts.
Both enum members and their string values (`"sampled"`, `"full"`) are accepted;
anything else raises `ValueError` rather than silently degrading.

Every statistic carries its provenance:

| Statistic | Field | Values |
|---|---|---|
| Row count | `InspectionResult.row_count_status` | `exact` / `estimated` / `unknown` |
| Column stats | `ColumnProfile.statistics_status` | `sampled` / `exact` |
| Column dtype | `ColumnProfile.dtype_status` | always `sampled` (head-only inference) |
| Time stats | `TimeProfile.statistics_status` | `sampled` / `exact` |
| Duplicates | `TimeProfile.duplicate_detection` | `exact` / `windowed` / `sampled` / `unavailable` |
| Missing values | `MissingValueSummary.statistics_status` | `sampled` / `exact` |

**An estimated row count is never written to `DatasetMetadata.sample_count`.**
That field is populated only from an `exact` count produced by a full inspection.

`FULL` mode guarantees exact row count, exact time statistics and exact
missing-value counts. Duplicate timestamps are counted two ways in the same pass,
both in constant memory: adjacent equality (exact for any input, and a run of
length *N* always contributes *N*−1) and a reference-counted window of
`settings.duplicate_window` preceding rows for repeats further apart. The result
is labelled `exact` only when the whole file was verified monotonically
non-decreasing, because then every duplicate must be adjacent; otherwise the
bounded count is reported as `windowed`. It never builds an unbounded set of
timestamps.

### 5.2 Feature/target roles

Roles come **only** from the definition. Phase A never infers them from data.

* `feature_columns == []` means **unresolved**, never "verified empty".
* Each list is projected independently, so a confirmed target is preserved even
  when feature roles are still open.
* Authoritative per-list state: `DatasetDefinition.feature_role_status` and
  `DatasetDefinition.target_role_status`; the aggregate view is
  `role_resolution_status`.

### 5.3 Artifact identity

* `DatasetMetadata.file_location` identifies the **specific artifact** being
  described: a file inside the raw-data root, always recorded **relative** to that
  root. A path outside the root raises `PathTraversalError` instead of leaking an
  absolute location.
* `DatasetMetadata.preprocessing_status` is a value of the closed
  `PreprocessingStatus` vocabulary.
* `DatasetMetadata.source` carries a **source URL only**. The provider name is
  never substituted for it; when no URL is verified the field is `None` and a
  `SOURCE_URL_MISSING` warning is reported.

### 5.5 Warnings travel with the data

`DatasetManager.inspect()` merges definition-level findings (unverified licence,
missing source URL, pending verification, unimplemented format) into
`InspectionResult.issues`. Consumers never need to query the registry separately,
and duplicates are collapsed by `(code, severity, field, column)`.

### 5.4 Closed vocabularies

`format` and `preprocessing_status` are plain strings in the shared schema. The
Dataset Manager validates them against `vocabulary.py` and passes the string
values through. The shared schema is **not** modified.

| Enum | Members |
|---|---|
| `DatasetFormat` | csv, tsv, txt, json, jsonl, parquet, netcdf, grib |
| `PreprocessingStatus` | raw, inspected, validated, prepared, preparation_failed |
| `RoleResolutionStatus` | resolved, partial, unresolved |
| `ColumnRole` | timestamp, target, feature, entity, unresolved, ignore |
| `DatasetDomain` | energy, weather_climate, water, pollution |
| `InspectionMode` | sampled, full |
| `RowCountStatus` | exact, estimated, unknown |
| `StatisticsStatus` | sampled, exact |
| `DuplicateDetectionStatus` | exact, windowed, sampled, unavailable |
| `VerificationStatus` | verified, pending |

`PreprocessingStatus.PREPARED` / `PREPARATION_FAILED` and
`RoleResolutionStatus.PARTIAL` are reserved for later phases and are not emitted.

## 6. Adding a dataset

Adding a dataset requires **only a YAML file in `registry/definitions/`** — no code,
provided the format already has an adapter.

```yaml
model_version: "1.0"
dataset_id: my_dataset
display_name: "My Dataset"
domain: water
task_types: [time_series_forecasting]
source:
  provider: "Provider name"
  url: null              # mark unverified rather than inventing a URL
  licence: null          # unknown licence => warning, not a validation failure
  acquisition: manual
layout: { kind: single_file, pattern: "my_file.csv" }
format: csv
parsing:
  delimiter: comma       # symbolic names: comma|tab|semicolon|pipe|whitespace
  encoding: utf-8
  has_header: true
  comment_prefix: null
  decimal_separator: "."
  missing_tokens: ["", "NA", "NaN", "null"]
time: null               # or { column: ..., format: ..., timezone: ..., frequency: ... }
columns:
  - { name: timestamp, role: timestamp, required: true }
verification:            # omit nothing: unknown fields are treated as pending
  source.licence: pending
notes:
  - "What still needs checking."
```

Rules enforced by the models:

* the filename must equal `<dataset_id>.yaml`;
* `dataset_id` must match `^[a-z0-9][a-z0-9_.-]{1,63}$`;
* `time.column` must exist in `columns` with role `timestamp`;
* duplicate column names, unknown keys, unknown domains and unknown
  `verification` paths are rejected;
* `layout.pattern` must be relative and must not contain `..`;
* `time.timezone`, when set, must be a valid IANA identifier (validated, never
  applied — no implicit timezone conversion);
* `parsing.quote_char` must be exactly one character and `parsing.comment_prefix`
  1-4 non-whitespace characters.

### Verification semantics

Any tracked field (`source.provider`, `source.url`, `source.licence`,
`source.acquired_version`, `layout`, `format`, `parsing`, `columns`, `time`) that is
not listed as `verified` is treated as **pending**. A pending state, a missing
licence and a missing URL produce warnings (`LICENCE_UNVERIFIED`,
`SOURCE_URL_MISSING`, `VERIFICATION_PENDING`), never a rejection. Missing datasets
metadata is therefore visible instead of silently fabricated.

### Data placement

```
data/raw/<dataset_id>/<layout.pattern>
```

Raw data is never written by this module. `paths.ensure_not_raw_data_root()` is the
application-level guard used before any prospective output path is accepted.

## 7. Shipped definitions

| Dataset | Domain | Format | Status of the definition |
|---|---|---|---|
| `opsd_time_series` | energy | csv | **Unverified** — URL, licence, version, layout, columns pending |
| `jena_climate` | weather_climate | csv | **Unverified** — delimiter, header spelling, licence pending |
| `usgs_daily_streamflow` | water | txt | **Unverified** — export variant, column names, timezone pending |
| `beijing_pm25` | pollution | csv | **Unverified** — no single time column; composite date fields only |

Every shipped definition currently declares **no feature or target column** — that
role depends on the paper being reproduced, and guessing it would be a
reproducibility defect. Each one emits `LICENCE_UNVERIFIED` plus `VERIFICATION_PENDING`.

`beijing_pm25` has `time: null` because its date is split across
`year`/`month`/`day`/`hour` columns; synthesising a timestamp is a preparation
operation and is deliberately out of Phase A scope.

## 8. Known limitations

1. **Comment-block headers.** Some NWIS exports place the column-name line inside
   the `#` preamble. Phase A cannot promote a comment line to a header; this needs
   an explicit preparation operation.
2. **Multi-file layouts.** A `glob` layout matching several files raises
   `LayoutAmbiguousError` with the match list. Phase A inspects one artifact; pass
   `relative_path` explicitly.
3. **Archives.** ZIP/GZIP distribution (OPSD, Beijing PM2.5, CAMELS) must be
   extracted manually before inspection.
4. **Row-count estimates** (sampled mode only) depend on average line width and
   are approximate for files with strongly varying row lengths. Full mode counts
   records with the same quoting rules as the parser.
5. **Time parsing** uses pandas with an explicit format when the definition
   provides one; unparseable values are counted, never dropped.
6. **No content fingerprint yet.** Only raw-bytes SHA-256 exists. A logical content
   fingerprint must be defined together with preparation run ids, which must also
   incorporate the source fingerprint, definition fingerprint and plan fingerprint.
7. **Raw-data protection is application-level.** It prevents Dataset Manager writes;
   it does not make the directory read-only for other processes.
8. **Duplicate detection is windowed** when ordering cannot be verified. The
   reported status and the accompanying issue both say so explicitly rather than
   presenting a windowed count as a global exact count.
9. **Time-zone gap detection is not implemented.** `TimeSpec.gap_tolerance` was
   removed rather than left as a declared but unenforced guarantee.
10. **`ExperimentSpec.dataset_requirements` is not frozen.** No interface with
    Division 1 is assumed in Phase A.
