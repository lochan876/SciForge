# SciForge — Module Responsibilities and Team Division

## 1. Purpose

This document defines the responsibilities, ownership, deliverables and integration requirements for the three development divisions of SciForge.

The objective is to allow all three divisions to work in parallel while maintaining compatibility and consistency across the platform.

Each division is responsible for implementing, testing and documenting its assigned modules.

No division should independently redefine shared data structures or interfaces.

---

## 2. Team Structure

SciForge development is divided into three functional divisions.

| Division | Name | Primary responsibility |
|---|---|---|
| Division 1 | Paper Intelligence and Experiment Generation | Understand research papers and generate experiment specifications |
| Division 2 | Experiment Reproduction and Execution | Prepare datasets, implement and execute experiments |
| Division 3 | Evaluation, Reporting and Interface | Evaluate results, analyze discrepancies and present outputs |

### Dependency flow

Division 1 → Division 2 → Division 3

All three divisions depend on shared infrastructure, schemas and API contracts.

---

# 3. Division 1 — Paper Intelligence and Experiment Generation

## Objective

Develop the system responsible for understanding research papers and converting their methodologies into structured, reproducible experiment specifications.

## Assigned modules

| Module | Folder |
|---|---|
| Paper Analyzer | backend/app/paper_analyzer/ |
| Methodology Extraction | backend/app/methodology/ |
| Experiment Generator | backend/app/experiment_generator/ |

## Responsibilities

### A. Paper Analyzer

1. Accept uploaded research papers in PDF format.
2. Extract text and document structure.
3. Identify title, authors, abstract and relevant sections.
4. Identify research objectives and problem statements.
5. Extract references to datasets, models and evaluation metrics.
6. Preserve page and section references for extracted information.
7. Identify missing or unreadable information.

### B. Methodology Extraction

1. Identify the experimental methodology.
2. Extract model architecture and configuration.
3. Identify dataset names and characteristics.
4. Extract preprocessing procedures.
5. Extract training procedures and hyperparameters.
6. Identify evaluation metrics and validation strategies.
7. Separate explicitly reported information from inferred information.
8. Record uncertainty and missing details.

### C. Experiment Generator

1. Convert extracted methodology into structured experiment specifications.
2. Generate dataset requirements.
3. Generate model configuration.
4. Generate preprocessing instructions.
5. Generate training and evaluation configuration.
6. Validate specification completeness.
7. Allow users to customize supported experiment parameters.
8. Preserve evidence references and assumptions.

## Expected input

- Uploaded research paper.
- User-selected experiment requirements, if applicable.

## Expected output

A validated experiment specification containing:

- Paper metadata.
- Research objective.
- Experiment type.
- Dataset requirements.
- Model architecture.
- Preprocessing instructions.
- Hyperparameters.
- Training configuration.
- Evaluation metrics.
- Evidence references.
- Missing information.
- Assumptions and confidence indicators.

## Deliverables

1. Working PDF processing module.
2. Paper information extraction.
3. Methodology extraction pipeline.
4. Structured experiment specification generator.
5. Experiment specification validation.
6. Unit tests.
7. Sample outputs from selected research papers.
8. Module documentation.

## Acceptance criteria

- Extracted information must be traceable to the source paper.
- Missing information must not be silently invented.
- Generated specifications must follow the shared schema.
- Validation must identify incomplete or inconsistent specifications.
- Extraction and generation must be tested using multiple research papers.

---

# 4. Division 2 — Experiment Reproduction and Execution

## Objective

Develop the system responsible for converting experiment specifications into executable implementations and carrying out controlled research reproduction attempts.

This division owns the execution pipeline and is expected to have the highest implementation complexity.

## Assigned modules

| Module | Folder |
|---|---|
| Dataset Manager | backend/app/dataset_manager/ |
| Code Generator | backend/app/code_generator/ |
| Resource Estimator | backend/app/resource_estimator/ |
| Execution Engine | backend/app/execution_engine/ |
| Experiment Manager | backend/app/experiment_manager/ |

## Responsibilities

### A. Dataset Manager

1. Identify required datasets from experiment specifications.
2. Support approved public dataset sources.
3. Load supported dataset formats.
4. Validate dataset structure and availability.
5. Perform specified preprocessing.
6. Handle missing values and data transformations according to the methodology.
7. Create reproducible train, validation and test splits.
8. Record dataset versions, fingerprints and preprocessing metadata.
9. Store processed datasets separately from raw datasets.

### B. Code Generator

1. Convert experiment specifications into implementation configurations.
2. Select suitable implementation templates and model adapters.
3. Generate or assemble experiment code where required.
4. Configure dataset loading and preprocessing.
5. Configure model architecture and training parameters.
6. Configure evaluation procedures.
7. Validate generated implementations against experiment specifications.
8. Record implementation versions and deviations.

Generated code must not be treated as correct merely because it executes successfully.

### C. Resource Estimator

1. Estimate CPU and RAM requirements.
2. Estimate storage requirements.
3. Estimate approximate execution time where sufficient information exists.
4. Identify experiments that exceed available resources.
5. Recommend feasible execution configurations.
6. Clearly communicate uncertainty in estimates.

### D. Execution Engine

1. Execute validated experiment implementations.
2. Support CPU-based execution initially.
3. Support optional GPU execution when available.
4. Monitor experiment progress.
5. Capture logs and errors.
6. Record runtime and resource usage.
7. Support checkpoints where applicable.
8. Support controlled termination.
9. Execute experiments in isolated environments.
10. Store execution artifacts and results.

### E. Experiment Manager

1. Create and manage experiment records.
2. Maintain multiple reproduction attempts.
3. Track experiment status.
4. Store experiment configurations.
5. Maintain execution history.
6. Associate logs and artifacts with their attempts.
7. Support restarting eligible experiments.
8. Preserve experiment provenance.

## Expected input

- Validated experiment specification from Division 1.
- Dataset requirements.
- Execution configuration.
- Available system resources.

## Expected output

A structured execution result containing:

- Experiment ID.
- Reproduction attempt ID.
- Dataset information.
- Preprocessing information.
- Implementation details.
- Model configuration.
- Training configuration.
- Execution status.
- Evaluation outputs.
- Runtime information.
- Resource usage.
- Logs and errors.
- Generated artifacts.
- Deviations from the original methodology.

## Deliverables

1. Dataset loading and validation pipeline.
2. Dataset preprocessing pipeline.
3. Experiment implementation and code-generation pipeline.
4. Resource estimation module.
5. Controlled execution engine.
6. Experiment history and attempt management.
7. Structured execution results.
8. Unit and integration tests.
9. Documentation and sample execution records.

## Acceptance criteria

- Supported datasets must load and pass validation.
- Preprocessing must follow the experiment specification.
- Implementations must be checked against the specified methodology.
- Execution must be isolated and resource-controlled.
- Failed experiments must retain useful error information.
- Multiple attempts must remain independently traceable.
- Execution results must follow the shared schema.

---

# 5. Division 3 — Evaluation, Reporting and Interface

## Objective

Develop the system responsible for evaluating reproduction results, comparing them with published findings, identifying discrepancies and presenting the results through a usable interface.

## Assigned modules

| Module | Folder |
|---|---|
| Evaluation | backend/app/evaluation/ |
| Failure Analyzer | backend/app/failure_analyzer/ |
| Reporting | backend/app/reporting/ |
| Recommendations | backend/app/recommendations/ |
| Frontend | frontend/ |

API integration will be coordinated with the shared API layer.

## Responsibilities

### A. Evaluation

1. Receive structured execution results.
2. Calculate supported evaluation metrics.
3. Validate metric calculations.
4. Compare reproduced metrics with published results.
5. Calculate numerical differences where appropriate.
6. Support multiple reproduction attempts.
7. Record evaluation configurations.
8. Distinguish unavailable published metrics from actual numerical differences.

### B. Failure Analyzer

1. Identify differences between published and reproduced results.
2. Examine available execution logs and metadata.
3. Identify possible sources of discrepancy.
4. Examine dataset and preprocessing differences.
5. Examine model configuration and hyperparameter differences.
6. Examine execution and environment differences.
7. Categorize potential causes.
8. Distinguish confirmed causes from hypotheses.

### C. Reporting

1. Generate structured reproducibility reports.
2. Include paper and experiment information.
3. Include methodology and implementation details.
4. Present published and reproduced results.
5. Include metric comparisons.
6. Include execution metadata.
7. Include deviations and limitations.
8. Include discrepancy analysis.
9. Provide clear reproduction status.

### D. Recommendations

1. Identify related research papers.
2. Recommend relevant papers based on research topics and methodologies.
3. Provide references and reasons for recommendations.
4. Avoid presenting unsupported relevance claims.

### E. Frontend

1. Build the main application interface.
2. Implement paper upload.
3. Display extracted paper information.
4. Display generated experiment specifications.
5. Allow supported experiment customization.
6. Display resource estimates.
7. Provide experiment execution controls.
8. Display execution progress.
9. Present experiment history.
10. Visualize evaluation results.
11. Display discrepancy analysis.
12. Provide reproducibility reports.
13. Display related paper recommendations.

## Expected input

- Experiment specifications.
- Structured execution results.
- Published results extracted from the research paper.
- Execution logs and metadata.

## Expected output

- Evaluation records.
- Published versus reproduced comparisons.
- Discrepancy analysis.
- Reproducibility reports.
- Dashboard visualizations.
- Related paper recommendations.

## Deliverables

1. Evaluation and metric comparison module.
2. Discrepancy analysis module.
3. Reproducibility report generator.
4. Related paper recommendation module.
5. Frontend application.
6. API integration.
7. Unit, integration and interface tests.
8. Documentation.

## Acceptance criteria

- Metrics must be calculated using clearly documented definitions.
- Comparisons must use compatible metrics and evaluation conditions.
- Missing published values must be handled explicitly.
- Discrepancy analysis must distinguish evidence from hypotheses.
- Reports must accurately reflect the actual experiment execution.
- Frontend components must display backend data without fabricating results.

---

# 6. Shared Responsibilities

The following components are shared and must be coordinated centrally.

| Component | Location | Responsibility |
|---|---|---|
| Core | backend/app/core/ | Configuration, logging and common utilities |
| API | backend/app/api/ | Backend endpoints and module communication |
| Schemas | backend/app/schemas/ | Shared data models |
| Tests | backend/tests/ | Cross-module and integration testing |
| Documentation | docs/ | Technical and development documentation |

One designated integration coordinator should approve changes to shared contracts and coordinate integration.

The coordinator does not need to implement every shared component personally.

---

# 7. Cross-Division Dependencies

| Dependency | Provider | Consumer |
|---|---|---|
| Extracted paper information | Division 1 | Division 1 |
| Experiment specification | Division 1 | Division 2 |
| Dataset metadata | Division 2 | Division 3 |
| Execution results | Division 2 | Division 3 |
| Published-result references | Division 1 | Division 3 |
| Evaluation results | Division 3 | Frontend |
| Reproducibility reports | Division 3 | Frontend |

Each division must provide sample outputs early so dependent divisions can develop without waiting for the entire implementation.

---

# 8. Parallel Development Strategy

All three divisions should begin development in parallel after agreeing on the shared schemas and interfaces.

### Phase 1 — Contract agreement

All divisions agree on:

- Experiment specification format.
- Dataset metadata format.
- Execution result format.
- Evaluation result format.
- API request and response formats.
- Error-handling conventions.

### Phase 2 — Independent module development

Division 1:
- Develops paper processing and experiment generation.

Division 2:
- Develops dataset handling, implementation and execution.

Division 3:
- Develops evaluation, reporting and frontend using sample execution results.

### Phase 3 — Module integration

1. Connect Division 1 output to Division 2 input.
2. Connect Division 2 output to Division 3 input.
3. Connect frontend to backend APIs.
4. Resolve schema and integration issues.

### Phase 4 — End-to-end validation

1. Select benchmark research papers.
2. Generate experiment specifications.
3. Execute reproduction attempts.
4. Evaluate results.
5. Generate reports.
6. Validate the complete workflow.

---

# 9. Development Rules

1. Each division must work only within its assigned modules unless changes are coordinated.
2. All divisions must follow the project guide and system architecture.
3. Shared schemas must be agreed upon before implementation.
4. Every module must include tests.
5. Every module must document its inputs, outputs and dependencies.
6. Use Git branches for independent development.
7. Integrate changes through pull requests.
8. Avoid directly modifying another division's implementation.
9. Communicate interface changes before implementing them.
10. Do not mark a module complete without testing it.
11. Do not claim research reproduction success solely because an experiment executed successfully.
12. Preserve evidence, configuration and execution metadata throughout the workflow.

---

# 10. Definition of Completion

A division is considered complete when:

- All assigned modules are implemented.
- Shared interfaces are followed.
- Unit tests pass.
- Required integration tests pass.
- Documentation is available.
- Sample inputs and outputs are provided.
- Known limitations are documented.
- The modules are ready for end-to-end integration.

The complete SciForge platform is considered ready for its initial release only after the three divisions have been integrated and the end-to-end workflow has been validated.