# SciForge — System Architecture

## 1. Architecture Overview

SciForge follows a modular, layered architecture consisting of three major functional divisions:

1. Paper Intelligence and Experiment Generation.
2. Experiment Reproduction and Execution.
3. Evaluation, Reporting and User Interface.

The divisions operate independently during development but communicate through shared data schemas and defined interfaces.

The architecture must support modularity, extensibility, methodological accuracy, testability and reliable experiment execution.

## 2. High-Level Architecture

The system consists of the following layers:

### Layer 1: Presentation Layer

Responsible for user interaction.

Components:
- Research paper upload interface.
- Experiment configuration interface.
- Experiment execution dashboard.
- Progress monitoring.
- Result visualization.
- Reproducibility reports.
- Experiment history.

Technology: React (frontend).

### Layer 2: API and Application Layer

Responsible for communication between the frontend and backend modules.

Components:
- API routing.
- Request validation.
- Application coordination.
- Experiment workflow management.
- Shared configuration.
- Error handling.

Technology: FastAPI and Pydantic.

### Layer 3: Functional Processing Layer

Contains the three major divisions.

#### Division 1: Paper Intelligence and Experiment Generation

Modules:
- paper_analyzer
- methodology
- experiment_generator

Responsibilities:

1. Accept and process research papers.
2. Extract paper text and relevant information.
3. Identify research objectives and experimental methodology.
4. Extract datasets, architectures and hyperparameters.
5. Track the evidence supporting extracted information.
6. Identify missing or ambiguous information.
7. Generate structured experiment specifications.
8. Validate generated specifications.
9. Support experiment customization.

Expected output:

A structured experiment specification containing the extracted methodology, dataset requirements, model configuration, preprocessing instructions, training parameters and evaluation requirements.

#### Division 2: Experiment Reproduction and Execution

Modules:
- dataset_manager
- code_generator
- resource_estimator
- execution_engine
- experiment_manager

Responsibilities:

1. Receive validated experiment specifications.
2. Identify and load required datasets.
3. Perform the specified preprocessing.
4. Validate dataset structure and quality.
5. Generate or assemble experiment implementations.
6. Validate implementations against experiment specifications.
7. Estimate computational requirements.
8. Execute experiments in controlled environments.
9. Monitor execution and manage checkpoints.
10. Support multiple reproduction attempts.
11. Store experiment configurations and execution records.

Expected output:

Structured execution results containing model information, dataset details, execution settings, evaluation outputs, runtime information, logs and reproducibility metadata.

#### Division 3: Evaluation, Reporting and Interface

Modules:
- evaluation
- failure_analyzer
- reporting
- recommendations

Frontend:
- React application.

Responsibilities:

1. Receive experiment execution results.
2. Calculate and validate evaluation metrics.
3. Compare reproduced results with published results.
4. Identify numerical differences.
5. Analyze possible causes of discrepancies.
6. Generate reproducibility reports.
7. Recommend related research papers.
8. Present experiment results through dashboards.
9. Display execution history and progress.
10. Provide user interaction and configuration interfaces.

Expected output:

Evaluation records, comparison results, discrepancy analysis, visualizations and reproducibility reports.

## 3. Shared Infrastructure

The following components are shared across all divisions and must be coordinated centrally.

### Core Module

Location: backend/app/core/

Responsibilities:
- Application configuration.
- Shared constants.
- Logging.
- Common exceptions.
- Environment settings.
- Shared utilities.

### API Module

Location: backend/app/api/

Responsibilities:
- API endpoints.
- Request and response handling.
- Input validation.
- Communication between frontend and backend.
- Coordination of functional modules.

API contracts must be defined centrally.

### Shared Schemas

Shared data models should be maintained in a common location, such as:

backend/app/schemas/

These models define the formats used for:
- Paper metadata.
- Extracted methodology.
- Dataset metadata.
- Experiment specifications.
- Execution results.
- Evaluation results.
- Reproducibility reports.

All divisions must use the agreed schemas rather than creating incompatible versions of the same data structures.

## 4. End-to-End Data Flow

The primary workflow is:

Research Paper
    |
    v
Paper Analysis
    |
    v
Methodology Extraction
    |
    v
Dataset and Model Identification
    |
    v
Experiment Specification Generation
    |
    v
Experiment Validation
    |
    v
Dataset Preparation
    |
    v
Code Generation and Validation
    |
    v
Resource Estimation
    |
    v
Experiment Execution
    |
    v
Result Evaluation
    |
    v
Published vs Reproduced Comparison
    |
    v
Failure and Discrepancy Analysis
    |
    v
Reproducibility Report

The workflow should preserve identifiers and metadata throughout the process so every output can be traced to its source paper and experiment.

## 5. Communication Between Divisions

The divisions must communicate using structured data.

### Division 1 to Division 2

Division 1 provides:
- Experiment ID.
- Paper metadata.
- Extracted methodology.
- Dataset requirements.
- Model architecture.
- Preprocessing specifications.
- Hyperparameters.
- Training procedure.
- Evaluation requirements.
- Evidence references.
- Missing-information indicators.

Division 2 must validate this information before execution.

### Division 2 to Division 3

Division 2 provides:
- Experiment ID.
- Reproduction attempt ID.
- Dataset information.
- Implementation details.
- Model configuration.
- Execution environment.
- Training and execution logs.
- Evaluation outputs.
- Runtime information.
- Error information, if applicable.

Division 3 uses these records for evaluation and reporting.

### Division 3 to the Frontend

Division 3 provides:
- Evaluation metrics.
- Published-result comparisons.
- Discrepancy analysis.
- Reproducibility status.
- Report information.
- Visualization data.
- Related paper recommendations.

The frontend displays these results to users.

## 6. Experiment Execution Architecture

Experiment execution must be separated from the main application process.

Requirements:

- Use isolated execution environments.
- Restrict filesystem and network permissions.
- Apply CPU, RAM and execution-time limits.
- Capture standard output and error logs.
- Record execution settings.
- Support controlled termination.
- Store experiment outputs separately.
- Validate generated code before execution.

Generated or externally sourced code must never be executed directly with unrestricted access to the main application environment.

The execution architecture should initially support feasible CPU-based experiments and allow optional GPU support later.

## 7. Data and Storage Architecture

The platform must distinguish between different categories of stored information.

### Research Papers

Location: papers/

Stores uploaded research papers, subject to storage and access controls.

### Dataset Storage

Location:
- data/raw/
- data/processed/
- data/metadata/

Raw datasets must remain distinguishable from processed datasets.

Dataset metadata should record source, version, preprocessing history and relevant characteristics.

### Experiment Storage

Location: experiments/

Stores experiment specifications, execution records, logs, results and generated reports.

Generated outputs should be organized by experiment and reproduction attempt.

### Database

The initial implementation may use SQLite for:
- Paper metadata.
- Experiment records.
- Reproduction attempts.
- Execution status.
- Evaluation records.
- Report references.

The storage layer should allow migration to a more scalable database if required.

## 8. Suggested Technology Stack

### Backend
- Python
- FastAPI
- Uvicorn
- Pydantic

### Paper Processing
- PyMuPDF
- Additional document-processing tools when required.

### Data Processing
- Pandas
- NumPy
- Scikit-learn

### Machine Learning
- Scikit-learn
- PyTorch, when required by supported research methods.

### Experiment Management
- MLflow, if justified by the implementation requirements.
- Structured experiment metadata and logging.

### Database
- SQLite initially.

### Frontend
- React
- TypeScript
- Appropriate visualization libraries.

### Testing
- pytest
- API and integration tests.

Technology choices may evolve, but changes affecting multiple divisions must be documented and coordinated.

## 9. Repository Structure

The proposed repository structure is:

SciForge/
|
|-- backend/
|   |-- app/
|   |   |-- api/
|   |   |-- core/
|   |   |-- schemas/
|   |   |-- paper_analyzer/
|   |   |-- methodology/
|   |   |-- experiment_generator/
|   |   |-- dataset_manager/
|   |   |-- code_generator/
|   |   |-- resource_estimator/
|   |   |-- execution_engine/
|   |   |-- evaluation/
|   |   |-- failure_analyzer/
|   |   |-- recommendations/
|   |   |-- experiment_manager/
|   |   |-- reporting/
|   |
|   |-- tests/
|   |-- requirements.txt|
|
|-- frontend/
|
|-- data/
|   |-- raw/
|   |-- processed/
|   |-- metadata/
|
|-- experiments/
|
|-- papers/
|
|-- configs/
|
|-- docs/
|   |-- PROJECT_GUIDE.md
|   |-- SYSTEM_ARCHITECTURE.md
|   |-- MODULE_RESPONSIBILITIES.md
|   |-- API_CONTRACTS.md
|   |-- DEVELOPMENT_GUIDELINES.md
|
|-- .gitignore
|-- README.md

This structure is the initial architectural proposal and may be extended as implementation requirements become clearer.

## 10. Testing and Integration Architecture

Each division must implement independent unit tests.

Integration tests must verify:

1. Paper analysis produces valid structured information.
2. Experiment generation produces a valid specification.
3. The reproduction engine accepts that specification.
4. Execution produces structured results.
5. Evaluation processes the results correctly.
6. Reproducibility reports reflect the actual execution and comparison data.

End-to-end testing must verify the complete workflow using selected benchmark research papers.

## 11. Architecture Rules

1. Each division owns its assigned functional modules.
2. Shared infrastructure is coordinated centrally.
3. Shared schemas must not be independently redefined.
4. Modules must not rely on another module's private implementation details.
5. Communication must use documented interfaces.
6. All major operations must be traceable.
7. Execution must remain isolated from the main application.
8. Every division must provide tests and documentation.
9. Integration must happen through reviewed GitHub pull requests.
10. Architectural changes must be documented and communicated to all divisions.

## 12. Future Extensibility

The architecture should support future additions such as:
- More research domains.
- Additional ML/DL architectures.
- More dataset formats.
- Additional paper-processing capabilities.
- Alternative AI providers or local models.
- Distributed experiment execution.
- More advanced experiment tracking.
- Additional evaluation methodologies.

Future extensions must not compromise the accuracy and reliability of existing reproduction workflows.