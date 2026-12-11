"""Dataset inspection gate (Phase B).

The gate consumes a Phase A ``InspectionResult`` and decides whether an execution
may proceed. It deliberately keeps **three independent verdicts** so that no
consumer can confuse them:

``gate_passed``
    No ERROR-severity inspection issue. This is the only blocking condition.
``roles_resolved``
    The registry definition confirms both feature and target roles. Informational
    only: today all four shipped definitions are unresolved, and that must not
    prevent mock orchestration from being tested.
``orchestration_usable``
    The mock pipeline may run end-to-end.

**This gate never claims training readiness.** A dataset with zero target columns
passes the gate (it has no errors) yet is not trainable. That distinction is
recorded as a deviation and must be surfaced by any consumer.

The gate works from ``issues_have_errors`` and **never** from
``statistics_status``. That is what keeps the engine correct despite the known
Phase A follow-up, where a missing time column can leave a time profile labelled
``exact`` (deferred correction D-6).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from backend.app.dataset_manager.errors import (
    IssueSeverity,
    ValidationIssue,
    issues_have_errors,
)
from backend.app.execution_engine.vocabulary import DeviationCode


@dataclass
class GateDecision:
    """Outcome of gating one inspected dataset."""

    dataset_id: str

    #: No ERROR-severity issue.
    gate_passed: bool
    #: Definition confirms both feature and target roles.
    roles_resolved: bool
    #: The mock pipeline may proceed.
    orchestration_usable: bool

    feature_columns: list[str] = field(default_factory=list)
    target_columns: list[str] = field(default_factory=list)

    #: Greppable deviation strings for every warning/info issue carried forward.
    deviations: list[str] = field(default_factory=list)
    #: Issues that blocked the gate (empty when it passed).
    blocking_issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def training_ready(self) -> bool:
        """Always ``False`` in Phase B.

        Phase B does not train anything, so no dataset can be "training ready"
        on the strength of an orchestration result. The property exists to make
        the distinction explicit at every call site.
        """

        return False


def _deviation_for(dataset_id: str, issue: ValidationIssue) -> str:
    """Build the greppable deviation string for one non-blocking issue."""

    return f"{DeviationCode.DATASET_ISSUE.value}:{dataset_id}:{issue.code.value}"


def evaluate(
    *,
    dataset_id: str,
    issues: list[ValidationIssue],
    feature_columns: list[str],
    target_columns: list[str],
) -> GateDecision:
    """Gate one inspected dataset.

    Args:
        dataset_id: Registry id, used only for reporting.
        issues: Phase A inspection issues, including definition-level ones.
        feature_columns: Resolved feature columns from the definition.
        target_columns: Resolved target columns from the definition.

    Returns:
        A :class:`GateDecision`. Blocking issues are listed verbatim so callers
        can build a precise ``APIError`` without re-deriving severity rules.
    """

    blocking = [issue for issue in issues if issue.severity is IssueSeverity.ERROR]
    gate_passed = not issues_have_errors(issues)

    carried = [
        issue
        for issue in issues
        if issue.severity in {IssueSeverity.WARNING, IssueSeverity.INFO}
    ]
    deviations = [_deviation_for(dataset_id, issue) for issue in carried]

    roles_resolved = bool(feature_columns) and bool(target_columns)
    if not roles_resolved:
        # Visible, actionable, and never blocking.
        deviations.append(
            f"{DeviationCode.ROLES_UNRESOLVED.value}:{dataset_id}"
        )

    return GateDecision(
        dataset_id=dataset_id,
        gate_passed=gate_passed,
        roles_resolved=roles_resolved,
        orchestration_usable=gate_passed,
        feature_columns=list(feature_columns),
        target_columns=list(target_columns),
        deviations=deviations,
        blocking_issues=blocking,
    )


__all__ = ["GateDecision", "evaluate"]
