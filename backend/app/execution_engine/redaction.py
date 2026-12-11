"""Path-free, bounded reason codes for result metadata (corrections B-2/T-3).

Nothing that reaches ``ExecutionResult`` may carry an absolute filesystem path,
a home directory, a raw ``str(exc)`` or a ``repr(exc)``. Exception text routinely
embeds one — ``FileNotFoundError`` renders its absolute filename, ``OSError``
renders its path, and a ``PermissionError`` reveals both the path and the
account. Result metadata is persisted to ``result.json`` and later stored by the
Experiment Manager, so a leaked path is durable.

This module converts an exception into a **small, closed vocabulary of stable
reason codes**. Anything unrecognised collapses to :data:`GENERIC_REASON`.

The codes are deliberately *not* part of any shared schema: they are an internal
Execution Engine detail (decision D-3), so they can only be read through the
``<code>:<reason>`` deviation strings and the ``APIError.details`` payloads this
engine produces.
"""

from __future__ import annotations

from typing import Mapping

#: Reason used when the exception type carries no more specific meaning.
GENERIC_REASON = "cleanup_error"

#: Bounded map from exception type name to a stable, path-free reason code.
#: Anything absent resolves to :data:`GENERIC_REASON`, so a new exception type
#: can never introduce free-form text into a result by accident.
_REASONS: Mapping[str, str] = {
    "NotADirectoryError": "not_a_directory",
    "IsADirectoryError": "is_a_directory",
    "PermissionError": "permission_denied",
    "FileNotFoundError": "not_found",
    "FileExistsError": "already_exists",
    "OSError": "os_error",
    "TimeoutError": "timeout",
    "ValueError": "invalid_value",
    "TypeError": "invalid_type",
    "KeyError": "missing_key",
    "AttributeError": "missing_attribute",
}

#: Characters allowed in a reason code. Keeps the value greppable and stops a
#: caller from smuggling separators or paths into a deviation string.
_SAFE_REASON = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


def reason_code(exc: BaseException | None) -> str:
    """Return a bounded, path-free reason code for ``exc``.

    Never raises, never returns ``None``, and never inspects ``str(exc)`` — the
    exception *type* is the only input, which is what makes the result stable
    across platforms and safe to persist.

    Args:
        exc: The exception to classify, or ``None``.

    Returns:
        A short ``snake_case`` reason such as ``"permission_denied"``.
    """

    if exc is None:
        return GENERIC_REASON

    name = type(exc).__name__
    reason = _REASONS.get(name)
    if reason is not None:
        return reason

    # Subclasses of the mapped types (e.g. a platform-specific OSError) are still
    # classified by their nearest known base, without ever reading their text.
    for base in type(exc).__mro__[1:]:
        if base is BaseException:
            break
        reason = _REASONS.get(base.__name__)
        if reason is not None:
            return reason

    return GENERIC_REASON


def safe_reason(value: str) -> str:
    """Coerce an already-constructed reason into the safe vocabulary.

    Used where a reason is passed through from internal state rather than from a
    live exception. Anything that is not a plain lowercase identifier falls back
    to :data:`GENERIC_REASON` instead of being embedded verbatim.
    """

    text = value.strip().lower()
    if text and set(text) <= _SAFE_REASON:
        return text
    return GENERIC_REASON


__all__ = ["GENERIC_REASON", "reason_code", "safe_reason"]
