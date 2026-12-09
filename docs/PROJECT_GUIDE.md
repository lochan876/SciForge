# SciForge — Project Guide

## 1. Project Overview

**SciForge** is an AI-powered research experiment generation and reproduction platform designed to automate and simplify the process of reproducing scientific research experiments.

The platform analyzes scientific research papers, extracts their methodologies, identifies datasets, architectures and experimental parameters, generates structured experiment specifications, and assists in implementing and executing the experiments.

It subsequently evaluates reproduced results against the findings reported in the original papers, analyzes discrepancies and generates reproducibility reports.

SciForge aims to improve the accessibility, accuracy, transparency and reliability of scientific research reproduction.

## 2. Primary Objective

The primary objective is to develop an integrated platform that transforms a research paper's experimental methodology into an executable and verifiable experiment.

The platform should:

- Understand experimental procedures described in research papers.
- Extract and organize relevant research information.
- Generate structured experiment specifications.
- Assist with experiment implementation.
- Execute experiments using appropriate datasets and computational resources.
- Evaluate and compare reproduced results.
- Identify discrepancies and potential causes of failure.
- Generate detailed reproducibility reports.

## 3. Project Scope

SciForge is not intended to train a new foundation AI model.

Instead, it will use existing AI models and conventional programming techniques to automate research understanding, experiment generation, implementation assistance, execution and verification.

The platform will support the implementation and training of models described in research papers, depending on the supported methodologies and available computational resources.

The initial implementation will focus on selected research domains and validated experiment types. Additional domains and methodologies can be incorporated through modular extensions.

## 4. Core Features

### A. Paper Intelligence

1. **Research Paper Upload**
   - Accept research papers in PDF format.
   - Extract text and relevant document content.

2. **Paper Understanding**
   - Identify research objectives, problems and proposed approaches.
   - Understand the overall experimental context.

3. **Methodology Extraction**
   - Extract experimental procedures, architectures, hyperparameters, preprocessing steps and evaluation methods.
   - Preserve references to the original paper sections wherever possible.

4. **Dataset Identification**
   - Identify datasets used in the research.
   - Extract dataset characteristics, sources and preprocessing requirements.

### B. Experiment Generation and Reproduction

5. **Experiment Generation**
   - Convert extracted methodologies into structured experiment specifications.
   - Identify missing or ambiguous experimental information.

6. **Code Generation**
   - Generate or assemble implementation code based on the experiment specification.
   - Validate generated implementations against the extracted methodology.

7. **Model Training and Execution**
   - Execute experiments using appropriate ML/DL implementations.
   - Support available CPU-based and GPU-based execution environments.

8. **Resource Estimation**
   - Estimate computational requirements, including RAM, processing capacity, storage and expected execution time.
   - Identify potential resource limitations before execution.

9. **Experiment Customization**
   - Allow users to modify supported experimental parameters.
   - Clearly distinguish modified experiments from faithful reproductions.

10. **Multiple Reproduction Attempts**
    - Support repeated experiments.
    - Maintain separate records for different attempts.

11. **Experiment Monitoring and History**
    - Track execution progress.
    - Store experiment configurations, results and execution history.

### C. Evaluation and Reporting

12. **Result Evaluation**
    - Evaluate reproduced experiments using appropriate metrics.
    - Apply the evaluation methodology reported in the original paper.

13. **Result Comparison**
    - Compare reproduced results against published results.
    - Report numerical differences and relevant evaluation conditions.

14. **Failure and Discrepancy Analysis**
    - Identify possible reasons for differences between published and reproduced results.
    - Examine implementation, data, preprocessing, parameter and execution discrepancies.

15. **Reproducibility Reports**
    - Generate structured reports containing methodology, configurations, execution details, results, comparisons and limitations.

16. **Related Paper Recommendations**
    - Recommend relevant research papers based on the uploaded paper and its research context.

## 5. Accuracy and Reproducibility Requirements

Accuracy and methodological fidelity are primary design requirements.

All divisions must follow these principles:

- Do not invent missing experimental parameters.
- Distinguish explicitly reported information from inferred information.
- Preserve the original methodology whenever possible.
- Record deviations from the original methodology.
- Maintain traceability between extracted information and its source in the paper.
- Validate datasets, preprocessing procedures, architectures and evaluation metrics.
- Record random seeds and relevant execution settings.
- Distinguish exact reproduction from approximate or modified reproduction.
- Report limitations and uncertainty transparently.
- Never claim successful reproduction solely because an experiment executed successfully.

Differences caused by hardware, software versions, random initialization and stochastic training must be considered when comparing results.

## 6. Experiment Generation vs Research Reproduction

These are two distinct stages.

**Experiment Generation:**

Converts the research paper into a structured plan describing what needs to be implemented and how the experiment should be conducted.

**Research Reproduction:**

Implements the plan, prepares the required data, executes the experiment, evaluates the results and compares them against the original publication.

Experiment generation must precede reproduction, but the two stages must remain independently verifiable.

## 7. Initial Development Strategy

The initial version will focus on a selected set of research domains, datasets and supported ML/DL methodologies.

The implementation should prioritize:

- Free and accessible datasets.
- CPU-compatible workflows wherever feasible.
- Minimal dependence on paid services.
- Reusable experiment templates.
- Modular architecture.
- Reliable validation and testing.
- Efficient resource utilization.

The architecture must allow additional domains, datasets, model architectures and evaluation methods to be integrated later.

## 8. Expected End-to-End Workflow

1. User uploads a research paper.
2. SciForge extracts and analyzes its content.
3. The platform identifies the methodology, datasets, architectures and experimental parameters.
4. A structured experiment specification is generated.
5. The user reviews and customizes the specification if necessary.
6. SciForge checks dataset availability and computational feasibility.
7. Implementation code is generated or assembled and validated.
8. The experiment is executed.
9. Results are evaluated using the appropriate metrics.
10. Reproduced results are compared with published findings.
11. Discrepancies and potential failure causes are analyzed.
12. A reproducibility report is generated.
13. Experiment details and results are stored for future reference.

## 9. Architectural Principles

The system must follow:

- Modular development.
- Separation of responsibilities.
- Clearly defined interfaces between modules.
- Reusable and testable components.
- Structured data exchange.
- Secure and isolated experiment execution.
- Centralized experiment tracking.
- Traceability and reproducibility.
- Extensibility for future research domains.

## 10. Development Expectations

All contributors must:

- Follow the common SciForge architecture.
- Work within their assigned module responsibilities.
- Follow shared API contracts and data schemas.
- Avoid modifying another division's modules without coordination.
- Write testable and documented code.
- Use Git branches and pull requests.
- Validate functionality before integration.
- Document dependencies and configuration changes.

## 11. Definition of Success

The initial SciForge implementation should demonstrate a complete, verifiable workflow for supported research papers and experiment types.

A successful reproduction must provide evidence of:

- Correct interpretation of the research methodology.
- Appropriate dataset preparation.
- Methodologically consistent implementation.
- Successful experiment execution.
- Valid evaluation.
- Transparent comparison with published findings.
- Documented discrepancies and limitations.

SciForge should prioritize trustworthy and verifiable results over unsupported claims of complete automation.

---

**Project principle:**

SciForge is designed to make scientific experimentation more reproducible, transparent and accessible through structured research understanding, automated experiment generation, execution and verification.