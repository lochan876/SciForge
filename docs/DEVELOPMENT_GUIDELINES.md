# SciForge — Development Guidelines

## 1. Purpose

This document defines the development standards, Git workflow, testing procedures and collaboration rules for SciForge.

All team members must follow these guidelines to ensure consistent development and smooth integration across the three divisions.

The project prioritizes:

- Accuracy and reliability.
- Reproducibility.
- Modular development.
- Code quality.
- Parallel collaboration.
- Maintainability.
- Transparent documentation.

---

## 2. Mandatory Project Documentation

Before implementing any module, every team member must understand the following documents:

| Document | Purpose |
|---|---|
| PROJECT_GUIDE.md | Overall project objectives, features and requirements |
| SYSTEM_ARCHITECTURE.md | System architecture and component interactions |
| MODULE_RESPONSIBILITIES.md | Division responsibilities and module ownership |
| API_CONTRACTS.md | Shared schemas and API interfaces |
| DEVELOPMENT_GUIDELINES.md | Development and collaboration standards |

These documents are the common technical reference for all divisions.

If any implementation decision conflicts with these documents, the conflict must be discussed and resolved before proceeding.

## 3. Repository Structure

All development must happen inside the official SciForge repository.

```text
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
|
|-- frontend/
|
|-- data/
|-- experiments/
|-- papers/
|-- configs/
|
|-- docs/
|
|-- README.md
|-- .gitignore
```

Do not create alternative project roots or duplicate backend directories.

All source code must remain within the repository.

## 4. Git and GitHub Workflow

### 4.1 Main Branch

The `main` branch must always contain the stable, integrated version of SciForge.

Team members must not directly push unfinished implementation work to `main`.

### 4.2 Feature Branches

Each division must work using separate Git branches.

Suggested branch names:

| Division | Branch |
|---|---|
| Division 1 | feature/paper-intelligence |
| Division 2 | feature/experiment-execution |
| Division 3 | feature/evaluation-frontend |

Additional branches may be created for individual features when necessary.

Examples:

- feature/pdf-extraction
- feature/methodology-extraction
- feature/dataset-manager
- feature/execution-engine
- feature/result-evaluation
- feature/dashboard

### 4.3 Commit Messages

Use clear and descriptive commit messages.

Suggested format:

```text
<type>: <short description>
```

Examples:

```text
feat: implement PDF text extraction
feat: add dataset validation
fix: correct experiment configuration validation
test: add execution engine unit tests
docs: update API contract documentation
refactor: simplify methodology extraction
```

Recommended commit types:

- feat
- fix
- test
- docs
- refactor
- chore

### 4.4 Pull Requests

All integration into `main` must happen through pull requests.

Each pull request should include:

1. Purpose of the changes.
2. Modules modified.
3. Functionality implemented.
4. Tests performed.
5. Known limitations.
6. Screenshots or sample outputs when useful.

Pull requests must be reviewed before merging.

---

## 5. Coding Standards

### Python

1. Use Python consistently across backend modules.
2. Follow PEP 8 conventions.
3. Use descriptive variable and function names.
4. Use type hints wherever practical.
5. Prefer small, focused functions.
6. Avoid unnecessary duplication.
7. Handle exceptions explicitly.
8. Use structured logging instead of scattered print statements.
9. Document important functions and classes.
10. Avoid hardcoded environment-specific paths.

### Frontend

1. Use React with TypeScript.
2. Keep components modular.
3. Separate interface components from business logic.
4. Use consistent naming conventions.
5. Handle loading, success and error states.
6. Validate user inputs.
7. Keep API communication in a clearly organized service layer.

### General

- Write maintainable code.
- Avoid unnecessary dependencies.
- Keep configuration separate from implementation.
- Do not commit secrets or credentials.
- Do not commit virtual environments.
- Do not commit large datasets or generated experiment artifacts.
- Update documentation when functionality or interfaces change.

---

## 6. Module Development Standards

Every module must have:

1. A clearly defined responsibility.
2. Documented input and output formats.
3. A defined interface with dependent modules.
4. Appropriate validation.
5. Error handling.
6. Unit tests.
7. Documentation.
8. At least one representative sample input and output.

Modules must not depend on another module's private internal implementation.

Use shared schemas and documented interfaces for communication.

## 7. Testing Strategy

Testing must happen throughout development, not only after integration.

### 7.1 Unit Testing

Each division must test its individual functions and components.

Backend testing should use pytest.

Examples:

- PDF text extraction tests.
- Methodology extraction tests.
- Experiment specification validation tests.
- Dataset loading tests.
- Preprocessing tests.
- Resource estimation tests.
- Execution tests.
- Evaluation metric tests.
- Report generation tests.

### 7.2 Integration Testing

Integration testing must verify communication between divisions.

Required integration checks:

1. Division 1 produces a valid experiment specification.
2. Division 2 accepts the specification.
3. Division 2 produces a valid execution result.
4. Division 3 accepts and evaluates the execution result.
5. Reports correctly reflect the evaluation.

### 7.3 End-to-End Testing

The complete application must be tested using selected research papers.

The test must cover:

- Paper upload.
- Paper analysis.
- Methodology extraction.
- Experiment generation.
- Dataset preparation.
- Implementation and execution.
- Evaluation.
- Result comparison.
- Discrepancy analysis.
- Report generation.

### 7.4 Testing Rules

- Do not merge code with failing relevant tests.
- Test both successful and failure cases.
- Use sample data for development.
- Avoid depending on large datasets for every unit test.
- Record known limitations.
- Do not report tests as passed unless they were actually executed.

---

## 8. Parallel Development Rules

All three divisions should work in parallel wherever possible.

### Division 1

Can independently develop:

- PDF extraction.
- Paper analysis.
- Methodology extraction.
- Experiment specification generation.

Must coordinate with Division 2 on experiment specification fields.

### Division 2

Can independently develop:

- Dataset loading.
- Dataset preprocessing.
- Implementation templates.
- Resource estimation.
- Execution infrastructure.
- Experiment tracking.

Must coordinate with Division 1 on experiment specifications and Division 3 on execution results.

### Division 3

Can independently develop:

- Evaluation functions.
- Comparison logic.
- Report generation.
- Frontend components.
- Dashboard visualizations.

Can use agreed sample execution results while Division 2 is developing its actual execution pipeline.

### Shared work

The following require coordination:

- Shared schemas.
- API contracts.
- Core configuration.
- API integration.
- Database structure.
- Cross-division testing.

Do not wait for an entire division to finish before beginning integration.

Use sample inputs and outputs to develop dependent modules early.

---

## 9. Shared Interface Change Rules

Changes to shared interfaces can affect multiple divisions.

Therefore:

1. Propose the change before implementing it.
2. Identify all affected modules.
3. Discuss the change with affected divisions.
4. Update API_CONTRACTS.md.
5. Update shared Pydantic models.
6. Update sample payloads and tests.
7. Communicate the change to all team members.

Avoid introducing breaking changes without coordination.

---

## 10. Accuracy and Reproducibility Standards

SciForge is a research reproduction platform. Therefore, accuracy must take priority over convenience.

All divisions must follow these requirements:

1. Preserve the original research methodology wherever feasible.
2. Do not silently modify datasets or preprocessing.
3. Record deviations from published methods.
4. Record software and execution environment details.
5. Preserve random seeds where applicable.
6. Record dataset versions and fingerprints.
7. Distinguish paper-reported parameters from inferred parameters.
8. Clearly report unavailable information.
9. Validate metric definitions before comparison.
10. Never claim successful reproduction solely because execution completed.

All reported conclusions must be supported by available experimental evidence.

---

## 11. Dependencies and Environment Management

Use the project's Python virtual environment.

Install backend dependencies through the backend requirements file.

Do not independently add conflicting dependency versions.

Before introducing a new dependency:

1. Check whether an existing dependency can perform the task.
2. Confirm compatibility with the project environment.
3. Document the reason for adding it.
4. Coordinate changes if the dependency affects other divisions.

Keep dependency files updated and ensure the project can be installed consistently.

---

## 12. Documentation Requirements

Every division must document:

- Module purpose.
- Responsibilities.
- Input formats.
- Output formats.
- Dependencies.
- Important functions and classes.
- Configuration requirements.
- Testing procedures.
- Known limitations.

Update the main project documentation when major architectural or workflow changes occur.

---

## 13. Definition of Module Completion

A module is considered complete only when:

- Required functionality is implemented.
- Shared interfaces are followed.
- Input validation is implemented.
- Error handling is present.
- Relevant unit tests pass.
- Documentation is available.
- Sample inputs and outputs are provided.
- Changes are committed to the appropriate branch.
- The module is ready for integration.

A folder containing initial files or placeholder functions does not count as an implemented module.

---

## 14. Integration and Release Process

The integration process follows these stages:

### Stage 1: Independent Development

Each division implements its assigned modules.

### Stage 2: Module Testing

Each division verifies its own implementation.

### Stage 3: Contract Verification

All divisions verify compatibility with shared schemas and API contracts.

### Stage 4: Integration

Changes are reviewed and merged through pull requests.

### Stage 5: Integration Testing

Cross-division communication and workflows are tested.

### Stage 6: End-to-End Validation

Selected research papers are used to validate the complete SciForge workflow.

### Stage 7: Initial Release

The initial release is prepared only after critical functionality is integrated, tested and documented.

---

## 15. Team Communication

Each division should maintain a clear record of:

- Completed tasks.
- Current tasks.
- Pending tasks.
- Blockers.
- Interface changes.
- Testing status.

Technical decisions affecting multiple divisions must be communicated to the entire team.

The shared project documentation is the authoritative reference. Chat discussions alone should not be treated as permanent technical specifications.

---

## 16. Final Development Principle

SciForge must be developed as one integrated platform, not as three disconnected projects.

Each division owns its modules, but all divisions share responsibility for the correctness, compatibility and reliability of the final system.

**The primary objective is to build a functioning, evidence-driven research reproduction platform with verifiable results—not merely a collection of working modules.**