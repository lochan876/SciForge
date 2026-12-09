# SciForge — API and Data Contracts

## 1. Purpose

This document defines the shared data structures, API endpoints, validation requirements and communication standards used throughout SciForge.

All three development divisions must follow these contracts.

The purpose is to ensure that independently developed modules can communicate without incompatible data formats or duplicated definitions.

**Important:** These are the initial agreed design contracts. They must be implemented and validated using shared Pydantic models. Any changes must be coordinated and documented.

---

## 2. Contract Design Principles

1. Use structured JSON for API communication.
2. Use Pydantic models for backend validation.
3. Use unique identifiers for papers, experiments and reproduction attempts.
4. Use consistent field names and data types.
5. Represent unavailable information explicitly using null or documented status values.
6. Preserve the source of extracted research information.
7. Distinguish extracted facts from assumptions and inferences.
8. Version contracts when making breaking changes.
9. Avoid passing large datasets or files directly through JSON responses.
10. Keep experiment specifications and execution results independently traceable.

## 3. Shared Data Models

All shared models should eventually be maintained in:

`backend/app/schemas/`

Suggested organization:

- paper.py
- methodology.py
- dataset.py
- experiment.py
- execution.py
- evaluation.py
- report.py
- common.py

The following definitions describe the initial contract. Exact implementation details may be refined during development, but changes must be coordinated across divisions.

---

## 4. Common Models

### 4.1 Source Evidence

Used to trace extracted information to the original research paper.

| Field | Type | Description |
|---|---|---|
| evidence_id | string | Unique evidence identifier |
| paper_id | string | Associated paper |
| page_number | integer or null | Source page |
| section | string or null | Source section |
| quoted_text | string or null | Short supporting excerpt |
| extracted_value | string | Extracted information |
| extraction_method | string | How the information was obtained |

Evidence references should be retained for important methodology and experiment parameters.

### 4.2 Uncertainty Information

| Field | Type | Description |
|---|---|---|
| field_name | string | Field with uncertainty |
| status | string | known, missing, ambiguous or inferred |
| explanation | string | Reason for uncertainty |
| evidence_ids | array of strings | Supporting evidence references |

Do not silently replace missing information with guessed values.

### 4.3 API Error

| Field | Type | Description |
|---|---|---|
| error_code | string | Machine-readable error identifier |
| message | string | Human-readable explanation |
| details | object or null | Additional error information |
| request_id | string or null | Associated request identifier |

---

## 5. Paper Metadata Contract

**Owner:** Division 1

Used to represent an uploaded research paper.

| Field | Type | Description |
|---|---|---|
| paper_id | string | Unique paper identifier |
| title | string | Research paper title |
| authors | array of strings | Authors |
| abstract | string or null | Abstract |
| publication_year | integer or null | Publication year |
| source_file | string | Stored file reference |
| file_hash | string | File integrity fingerprint |
| processing_status | string | Processing state |
| created_at | datetime | Upload timestamp |

Example:

```json
{
  "paper_id": "paper_001",
  "title": "Example Research Paper",
  "authors": ["Author A", "Author B"],
  "abstract": "Example abstract.",
  "publication_year": 2024,
  "source_file": "papers/paper_001.pdf",
  "file_hash": "example_hash",
  "processing_status": "completed",
  "created_at": "2026-12-07T12:00:00Z"
}
```

---

## 6. Extracted Methodology Contract

**Owner:** Division 1

Represents information extracted from the paper.

| Field | Type | Description |
|---|---|---|
| methodology_id | string | Unique methodology identifier |
| paper_id | string | Source paper |
| research_objective | string or null | Research objective |
| problem_type | string or null | Research problem category |
| dataset_names | array of strings | Identified datasets |
| model_architecture | string or null | Model or algorithm |
| preprocessing | object or null | Extracted preprocessing details |
| training_method | object or null | Training procedure |
| hyperparameters | object | Extracted parameters |
| evaluation_metrics | array of strings | Identified metrics |
| evidence | array of SourceEvidence | Supporting evidence |
| uncertainties | array of UncertaintyInfo | Missing or ambiguous details |

The exact nested structure of preprocessing and training information must be defined through shared Pydantic models as implementation progresses.

---

## 7. Dataset Metadata Contract

**Owner:** Division 2

Used to describe datasets required for an experiment.

| Field | Type | Description |
|---|---|---|
| dataset_id | string | Unique dataset identifier |
| name | string | Dataset name |
| source | string or null | Download or source reference |
| version | string or null | Dataset version |
| format | string | File or data format |
| task_type | string or null | Associated task |
| feature_columns | array of strings | Input features |
| target_columns | array of strings | Target variables |
| sample_count | integer or null | Number of samples |
| file_location | string or null | Local storage reference |
| fingerprint | string or null | Dataset integrity identifier |
| preprocessing_status | string | Preprocessing state |

Dataset metadata must distinguish original data from processed data.

Large datasets must be stored as files or managed artifacts rather than embedded in API responses.

---

## 8. Experiment Specification Contract

**Owner:** Division 1

**Consumer:** Division 2

This is the most important cross-division contract.

It describes exactly what the reproduction engine is expected to implement and execute.

| Field | Type | Description |
|---|---|---|
| experiment_id | string | Unique experiment identifier |
| schema_version | string | Contract version |
| paper_id | string | Source paper |
| methodology_id | string | Extracted methodology |
| experiment_name | string | Experiment name |
| objective | string | Experiment objective |
| task_type | string | Experiment category |
| dataset_requirements | array | Required datasets |
| model_configuration | object | Model architecture and settings |
| preprocessing_configuration | object | Data preparation steps |
| training_configuration | object | Training parameters |
| evaluation_configuration | object | Metrics and evaluation procedure |
| random_seed | integer or null | Random seed, if specified |
| resource_constraints | object or null | Resource requirements |
| evidence | array of SourceEvidence | Methodology evidence |
| uncertainties | array of UncertaintyInfo | Unresolved details |
| assumptions | array of strings | Explicit assumptions |
| validation_status | string | Validation state |

### Important rules

1. The specification must preserve the methodology reported in the paper.
2. Missing parameters must be marked explicitly.
3. Assumptions must be recorded.
4. User modifications must be distinguishable from paper-reported settings.
5. The reproduction engine must validate the specification before execution.
6. Every experiment must have a stable identifier.
7. Changes to a specification must be versioned.

### Experiment validation states

- draft
- needs_review
- validated
- rejected

A specification with unresolved critical information should not be automatically marked validated.

---

## 9. Execution Result Contract

**Owner:** Division 2

**Consumer:** Division 3

Represents the outcome of one reproduction attempt.

| Field | Type | Description |
|---|---|---|
| execution_id | string | Unique execution identifier |
| experiment_id | string | Associated experiment |
| attempt_number | integer | Reproduction attempt number |
| status | string | Execution state |
| started_at | datetime or null | Start timestamp |
| completed_at | datetime or null | Completion timestamp |
| dataset_metadata | array | Dataset information |
| implementation_details | object | Implementation information |
| environment | object | Software and hardware details |
| execution_configuration | object | Actual execution settings |
| metrics | object or null | Evaluation outputs |
| runtime_seconds | number or null | Execution duration |
| resource_usage | object or null | Resource information |
| artifacts | array | Generated artifact references |
| logs_reference | string or null | Stored logs reference |
| deviations | array of strings | Differences from the specification |
| error | API Error or null | Error information |

### Execution states

- queued
- preparing
- running
- completed
- failed
- cancelled

A completed execution means the execution process finished successfully. It does not automatically mean the research was successfully reproduced.

---

## 10. Evaluation Result Contract

**Owner:** Division 3

Used to compare reproduced results against published findings.

| Field | Type | Description |
|---|---|---|
| evaluation_id | string | Unique evaluation identifier |
| experiment_id | string | Associated experiment |
| execution_id | string | Associated reproduction attempt |
| metric_name | string | Evaluation metric |
| reproduced_value | number or null | Reproduced metric |
| published_value | number or null | Published metric |
| absolute_difference | number or null | Absolute difference |
| relative_difference | number or null | Relative difference, where valid |
| comparison_status | string | Comparison state |
| evaluation_notes | string or null | Explanation |

### Comparison rules

1. Compare only compatible metrics.
2. Verify that metric definitions and evaluation conditions match.
3. Preserve the original metric values.
4. Do not calculate relative differences when the calculation is undefined or misleading.
5. Mark unavailable published values explicitly.
6. Record any differences in evaluation methodology.

A numerical match alone does not establish methodological fidelity.

---

## 11. Reproducibility Report Contract

**Owner:** Division 3

Represents the final report for an experiment or reproduction attempt.

| Field | Type | Description |
|---|---|---|
| report_id | string | Unique report identifier |
| experiment_id | string | Associated experiment |
| execution_ids | array of strings | Included reproduction attempts |
| paper_id | string | Source paper |
| methodology_summary | string | Summary of the methodology |
| implementation_summary | string | Implemented approach |
| evaluation_results | array | Metric comparisons |
| discrepancy_analysis | object | Identified discrepancies |
| deviations | array of strings | Methodological deviations |
| limitations | array of strings | Known limitations |
| reproduction_assessment | string | Evidence-based assessment |
| generated_at | datetime | Report creation timestamp |

### Reproduction assessment

Use descriptive states rather than an unsupported binary success/failure label.

Suggested states:

- not_assessed
- incomplete
- completed_with_deviations
- results_consistent
- results_inconsistent

The final assessment must consider methodological fidelity, data availability, execution completeness and result comparability.

---

# 12. API Endpoint Contracts

**Owner:** Shared API integration

All endpoints should be prefixed with:

`/api/v1`

## 12.1 Paper Management

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /papers/upload | Upload research paper |
| GET | /papers | List uploaded papers |
| GET | /papers/{paper_id} | Retrieve paper metadata |
| GET | /papers/{paper_id}/analysis | Retrieve extracted information |
| POST | /papers/{paper_id}/analyze | Start or request paper analysis |

## 12.2 Methodology and Experiment Generation

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /papers/{paper_id}/methodology | Retrieve extracted methodology |
| POST | /papers/{paper_id}/methodology/extract | Start methodology extraction |
| POST | /experiments/generate | Generate experiment specification |
| GET | /experiments/{experiment_id} | Retrieve experiment |
| PUT | /experiments/{experiment_id} | Update supported experiment settings |
| POST | /experiments/{experiment_id}/validate | Validate specification |

## 12.3 Dataset Management

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /datasets | List available datasets |
| GET | /datasets/{dataset_id} | Retrieve dataset metadata |
| POST | /datasets/validate | Validate dataset |
| POST | /datasets/prepare | Start dataset preparation |

## 12.4 Execution Management

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /experiments/{experiment_id}/execute | Start reproduction attempt |
| GET | /executions/{execution_id} | Retrieve execution status and details |
| POST | /executions/{execution_id}/cancel | Request cancellation |
| GET | /experiments/{experiment_id}/executions | Retrieve execution history |

## 12.5 Evaluation and Reporting

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /executions/{execution_id}/evaluate | Start evaluation |
| GET | /evaluations/{evaluation_id} | Retrieve evaluation |
| POST | /experiments/{experiment_id}/compare | Compare reproduction results |
| POST | /experiments/{experiment_id}/reports | Generate reproducibility report |
| GET | /reports/{report_id} | Retrieve report |
| GET | /recommendations/{paper_id} | Retrieve related paper recommendations |

## 12.6 System

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /health | Health check |
| GET | /version | Application version |

These endpoints are the initial API proposal. Endpoint ownership and asynchronous behavior must be agreed upon during integration.

---

# 13. API Response Standards

### Successful response

Responses should return the requested resource or operation status using an appropriate HTTP status code.

Example:

```json
{
  "execution_id": "exec_001",
  "experiment_id": "exp_001",
  "status": "queued"
}
```

### Error response

Example:

```json
{
  "error_code": "INVALID_EXPERIMENT_SPEC",
  "message": "The experiment specification is missing required information.",
  "details": {
    "missing_fields": ["dataset_requirements"]
  },
  "request_id": "req_001"
}
```

### HTTP status conventions

| Status | Meaning |
|---|---|
| 200 | Successful request |
| 201 | Resource created |
| 202 | Operation accepted for asynchronous processing |
| 400 | Invalid request |
| 404 | Resource not found |
| 409 | Conflicting operation or state |
| 422 | Validation failure |
| 500 | Internal server error |
| 503 | Service temporarily unavailable |

---

# 14. Asynchronous Processing

Paper analysis, dataset preparation, experiment execution and report generation may take significant time.

These operations should not block the API request until completion.

Recommended workflow:

1. Client submits an operation.
2. Backend validates the request.
3. Backend creates an operation or job identifier.
4. Backend returns an accepted response.
5. Worker processes the operation.
6. Client retrieves status using the corresponding identifier.
7. Client retrieves the completed result.

The initial implementation may use a simple background worker or job-processing mechanism suitable for the project environment.

The architecture should allow a more scalable queue system later.

---

# 15. Validation and Data Integrity

All divisions must enforce appropriate validation.

### Paper data
- Validate file type and size.
- Preserve file integrity information.
- Reject unreadable or unsupported documents with clear errors.

### Experiment specifications
- Validate required fields.
- Validate parameter types and ranges.
- Identify unresolved critical information.
- Record assumptions and user modifications.

### Dataset data
- Validate file availability.
- Validate expected columns and data types.
- Check compatibility with the experiment specification.
- Record preprocessing operations.

### Execution data
- Validate execution configuration.
- Enforce resource limits.
- Record environment details.
- Preserve logs and failure information.

### Evaluation data
- Validate metric definitions.
- Check comparison compatibility.
- Preserve original values.
- Avoid unsupported conclusions.

---

# 16. Contract Ownership

| Contract | Responsible division |
|---|---|
| PaperMetadata | Division 1 |
| SourceEvidence | Division 1 |
| ExtractedMethodology | Division 1 |
| ExperimentSpec | Division 1, with Division 2 agreement |
| DatasetMetadata | Division 2 |
| ExecutionResult | Division 2, with Division 3 agreement |
| EvaluationResult | Division 3 |
| ReproducibilityReport | Division 3 |
| Common errors and identifiers | Shared integration |

All shared models should be implemented centrally and reviewed by affected divisions.

No division should create a competing version of a shared contract.

---

# 17. Versioning and Change Management

1. All API endpoints must use a version prefix.
2. Shared schemas must contain a schema version where needed.
3. Breaking changes require agreement from affected divisions.
4. Changes must be documented.
5. Sample payloads must be updated alongside schema changes.
6. Existing experiment records must remain interpretable.
7. API changes must be tested before integration.

---

# 18. Definition of Completion

The API and data contract implementation is complete when:

- Shared Pydantic models exist.
- Required fields and optional fields are defined.
- Validation rules are implemented.
- Sample request and response payloads are tested.
- API endpoints follow documented conventions.
- All three divisions use the same models.
- Integration tests verify communication between modules.
- Contract changes are documented.

**Core principle:** Every piece of information moving between divisions must have a documented structure, a clear owner and a defined meaning.