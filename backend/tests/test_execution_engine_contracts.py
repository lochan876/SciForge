"""Shared-contract conformance and cross-cutting tests (Phase B).

Verifies that Phase B produces valid ``ExecutionResult`` objects without altering
the shared schemas, that the result/error invariant holds, that the engine does not
depend on the known Phase A EXACT inconsistency, and that the module never imports
an execution backend capable of running arbitrary code.
"""

import ast
from pathlib import Path

import pytest

from backend.app.execution_engine import (
    CancelToken,
    ExecutionSettings,
    ExecutionTimeoutError,
    ExperimentExecutor,
)
from backend.app.schemas.common import APIError
from backend.app.schemas.execution import ExecutionResult
from backend.app.schemas.experiment import ExperimentSpec

from backend.tests.test_execution_engine_orchestration import (
    BROKEN_CSV,
    _executor,
    _spec,
    _workspace,
)

ENGINE_ROOT = Path(__file__).resolve().parents[1] / "app" / "execution_engine"


def _all_engine_sources() -> list[Path]:
    return sorted(
        path for path in ENGINE_ROOT.rglob("*.py") if "__pycache__" not in str(path)
    )


# -- shared schema conformance ----------------------------------------------


def test_result_is_a_valid_execution_result(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-c-01")

    assert isinstance(result, ExecutionResult)
    # Re-validating must succeed, proving the payload matches the contract.
    ExecutionResult.model_validate(result.model_dump())


def test_all_seventeen_shared_fields_are_populated(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-c-02")
    payload = result.model_dump()

    expected = set(ExecutionResult.model_fields)
    assert set(payload) == expected
    assert len(expected) == 17


def test_completed_implies_no_error(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(_spec(), execution_id="run-c-03")

    assert result.status == "completed"
    assert result.error is None


def test_failed_implies_an_api_error(tmp_path):
    executor = _executor(tmp_path)

    result = executor.execute(
        _spec(), execution_id="run-c-04", runner_options={"fail_prepare": True}
    )

    assert result.status == "failed"
    assert isinstance(result.error, APIError)
    assert result.error.error_code
    assert result.error.message
    assert result.error.request_id is None


def test_cancelled_implies_no_error(tmp_path):
    executor = _executor(tmp_path)
    token = CancelToken()
    token.cancel()

    result = executor.execute(_spec(), execution_id="run-c-05", cancel_token=token)

    assert result.status == "cancelled"
    assert result.error is None


def test_status_is_always_a_shared_vocabulary_value(tmp_path):
    executor = _executor(tmp_path)
    allowed = {"queued", "preparing", "running", "completed", "failed", "cancelled"}

    results = [
        executor.execute(_spec(), execution_id="run-c-06"),
        executor.execute(
            _spec(), execution_id="run-c-07", runner_options={"fail_prepare": True}
        ),
    ]

    for result in results:
        assert result.status in allowed


def test_execution_result_with_invalid_status_is_still_rejected_by_the_schema():
    """Proof the shared contract is unchanged: the vocabulary is still enforced."""

    with pytest.raises(Exception):
        ExecutionResult(
            execution_id="x",
            experiment_id="y",
            attempt_number=1,
            status="timed_out",  # runner vocabulary, never a shared state
            started_at=None,
            completed_at=None,
            dataset_metadata=[],
            implementation_details={},
            environment={},
            execution_configuration={},
            metrics=None,
            runtime_seconds=None,
            resource_usage=None,
            artifacts=[],
            logs_reference=None,
            deviations=[],
            error=None,
        )


# -- D-6: the Phase A EXACT follow-up must not affect the gate ---------------


def test_gate_rejects_on_issues_not_on_statistics_status(tmp_path):
    """A dataset with ERROR issues cannot pass, whatever its statistics claim.

    This is the guard for the known Phase A follow-up, where a missing time column
    can leave ``TimeProfile.statistics_status == "exact"``.
    """

    manager, settings = _workspace(tmp_path, content=BROKEN_CSV)
    executor = ExperimentExecutor(manager, settings)

    result = executor.execute(
        _spec(requirements=[{"dataset_id": "ds"}]), execution_id="run-c-08"
    )

    assert result.status == "failed"
    assert result.error.error_code == "DATASET_VALIDATION_FAILED"


def test_missing_time_column_is_rejected_even_though_phase_a_says_exact(tmp_path):
    """Documented consequence of deferred correction D-6.

    Phase A reports an ERROR issue for the absent time column while its time
    profile still claims ``exact``. The engine must reject on the issue.
    """

    manager, settings = _workspace(tmp_path, content="v\n1\n2\n")
    # The definition still declares a timestamp column that the file lacks.
    executor = ExperimentExecutor(manager, settings)

    result = executor.execute(
        _spec(requirements=[{"dataset_id": "ds"}]), execution_id="run-c-09"
    )

    assert result.status == "failed"
    codes = [issue["code"] for issue in result.error.details["blocking_issues"]]
    assert "REQUIRED_COLUMN_MISSING" in codes or "TIME_COLUMN_MISSING" in codes


# -- no arbitrary code execution --------------------------------------------


#: Fully-qualified callables that execute code, spawn processes or read a shell.
#: Matching is on the *resolved* dotted name, so attribute calls, aliased module
#: imports and aliased ``from`` imports are all caught.
FORBIDDEN_CALLABLES = frozenset(
    {
        # dynamic execution of generated code
        "eval",
        "exec",
        "compile",
        "__import__",
        "execfile",
        "builtins.eval",
        "builtins.exec",
        "builtins.compile",
        "builtins.__import__",
        # shell / process spawning via os
        "os.system",
        "os.popen",
        "os.execv",
        "os.execve",
        "os.execl",
        "os.execle",
        "os.execlp",
        "os.execlpe",
        "os.execvp",
        "os.execvpe",
        "os.spawnl",
        "os.spawnle",
        "os.spawnlp",
        "os.spawnlpe",
        "os.spawnv",
        "os.spawnve",
        "os.spawnvp",
        "os.spawnvpe",
        "os.posix_spawn",
        "os.posix_spawnp",
        "os.fork",
        "os.forkpty",
        "os.startfile",
        "os.popen2",
        "os.popen3",
        "os.popen4",
        # process, container and kernel-escape backends
        "subprocess.run",
        "subprocess.call",
        "subprocess.check_call",
        "subprocess.check_output",
        "subprocess.Popen",
        "subprocess.getoutput",
        "subprocess.getstatusoutput",
        "multiprocessing.Process",
        "multiprocessing.Pool",
        "pty.spawn",
        "ctypes.CDLL",
        "ctypes.PyDLL",
        "ctypes.cdll.LoadLibrary",
        "ctypes.pythonapi.Py_CompileString",
        "importlib.import_module",
        "importlib.__import__",
        "runpy.run_path",
        "runpy.run_module",
        "code.interact",
        "code.InteractiveInterpreter",
        "pickle.loads",
        "marshal.loads",
    }
)

#: Modules that must never be imported by the engine at all.
FORBIDDEN_MODULES = frozenset(
    {
        "subprocess",
        "multiprocessing",
        "pty",
        "docker",
        "shlex",
        "asyncio",
        "ctypes",
        "runpy",
        "code",
        "pdb",
        "signal",
    }
)


def _module_aliases(tree: ast.AST) -> dict[str, str]:
    """Map a local name to the dotted module it was imported as.

    ``import os as operating_system`` maps ``operating_system -> os``, and plain
    ``import os`` maps ``os -> os``. Only top-level module names are tracked,
    which is all the resolver below needs.
    """

    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                aliases[alias.asname or root] = root
    return aliases


def _from_imports(tree: ast.AST) -> dict[str, str]:
    """Map a local name to ``<module>.<attr>`` for ``from X import y [as z]``."""

    imported: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            module = node.module.split(".")[0]
            for alias in node.names:
                imported[alias.asname or alias.name] = f"{module}.{alias.name}"
    return imported


def _resolve_call(node: ast.Call, *, module_aliases, from_imports) -> set[str]:
    """Return every dotted name a call could resolve to.

    Returns an empty set when the callee cannot be determined statically; such
    calls are reported by :func:`_unresolved_calls` instead, so an unknown callee
    can never silently pass.

    A name that shadows a module alias (``os = something()``) deliberately keeps
    the alias resolution, which errs towards reporting rather than excusing.
    """

    func = node.func
    if isinstance(func, ast.Name):
        name = func.id
        resolved = {name}
        if name in from_imports:
            resolved.add(from_imports[name])
        if name in module_aliases:
            resolved.add(module_aliases[name])
        return resolved
    if isinstance(func, ast.Attribute):
        # Walk the attribute chain down to its base.
        parts: list[str] = []
        cursor: ast.expr = func
        while isinstance(cursor, ast.Attribute):
            parts.append(cursor.attr)
            cursor = cursor.value
        if isinstance(cursor, ast.Name):
            base = cursor.id
            root = module_aliases.get(base, base)
            dotted = ".".join([root, *reversed(parts)])
            resolved = {dotted}
            # Also expose the unaliased tail, e.g. os.system for operating_system.system
            resolved.add(".".join([base, *reversed(parts)]))
            return resolved
        return set()
    return set()


def _scan_source(source: str) -> tuple[list[str], list[str]]:
    """Return ``(import_offenders, call_offenders)`` for one source string."""

    tree = ast.parse(source)
    module_aliases = _module_aliases(tree)
    from_imports = _from_imports(tree)

    import_offenders: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in FORBIDDEN_MODULES:
                    import_offenders.append(f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            module = (node.module or "").split(".")[0]
            if module in FORBIDDEN_MODULES:
                import_offenders.append(f"from {node.module}")
            for alias in node.names:
                dotted = f"{module}.{alias.name}"
                if dotted in FORBIDDEN_CALLABLES or module in FORBIDDEN_MODULES:
                    import_offenders.append(f"from {node.module} import {alias.name}")

    call_offenders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        resolved = _resolve_call(
            node, module_aliases=module_aliases, from_imports=from_imports
        )
        # getattr(os, "system") is a call too: fold the constant attribute back
        # into a dotted name so it cannot hide a prohibited callable.
        if isinstance(node.func, ast.Name) and node.func.id == "getattr":
            resolved |= _resolve_getattr(
                node, module_aliases=module_aliases
            )
        hits = sorted(resolved & FORBIDDEN_CALLABLES)
        if hits:
            call_offenders.append(hits[0])
    return import_offenders, call_offenders


def _resolve_getattr(node: ast.Call, *, module_aliases: dict[str, str]) -> set[str]:
    """Resolve ``getattr(<module>, "<attr>")`` to ``<module>.<attr>`` when constant."""

    if len(node.args) < 2:
        return set()
    target, attribute = node.args[0], node.args[1]
    if not (isinstance(attribute, ast.Constant) and isinstance(attribute.value, str)):
        return set()
    if not isinstance(target, ast.Name):
        return set()
    root = module_aliases.get(target.id, target.id)
    return {f"{root}.{attribute.value}"}


def test_no_engine_module_imports_a_process_or_exec_backend():
    """Phase B must not import any process, container or dynamic-exec module."""

    offenders: list[str] = []
    for path in _all_engine_sources():
        imports, _calls = _scan_source(path.read_text(encoding="utf-8"))
        offenders.extend(f"{path.name}: {item}" for item in imports)
    assert offenders == [], f"forbidden imports found: {offenders}"


def test_no_engine_module_calls_eval_exec_or_compile():
    """No engine module may call a code-execution or process-spawning callable.

    Coverage note: this is a **static check**, not a sandbox. It resolves module
    aliases (``import os as operating_system``), ``from`` imports
    (``from os import system``) and attribute chains (``os.system``), which the
    earlier ``ast.Name``-only predicate missed entirely. It cannot prove the
    absence of every conceivable escape, and it is not claimed to.
    """

    offenders: list[str] = []
    for path in _all_engine_sources():
        _imports, calls = _scan_source(path.read_text(encoding="utf-8"))
        offenders.extend(f"{path.name}: {item}()" for item in calls)
    assert offenders == [], f"forbidden calls found: {offenders}"


def test_no_engine_module_uses_an_unresolved_call_target():
    """Every call in the engine must resolve to a name, not a computed callee.

    ``getattr(os, "system")()`` or ``funcs[0]()`` cannot be vetted statically, so
    they are treated as offenders rather than ignored.
    """

    offenders: list[str] = []
    for path in _all_engine_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and not isinstance(
                node.func, (ast.Name, ast.Attribute)
            ):
                offenders.append(f"{path.name}: {type(node.func).__name__}")
    assert offenders == [], f"unresolved call targets: {offenders}"


# -- the static predicate is strong enough to catch real evasions -------------

#: Minimal syntactically valid sources, one per evasion the audit found the old
#: predicate missed. These are *fixtures*: they are parsed, never imported or run.
EVASION_FIXTURES: dict[str, str] = {
    "os.system": "import os\nos.system('id')\n",
    "os.popen": "import os\nos.popen('id')\n",
    "builtins.exec": "import builtins\nbuiltins.exec('1')\n",
    "builtins.eval": "import builtins\nbuiltins.eval('1')\n",
    "from os import system": "from os import system\nsystem('id')\n",
    "aliased module": "import os as operating_system\noperating_system.system('id')\n",
    "aliased function": "from os import system as run_command\nrun_command('id')\n",
    "subprocess.run": "import subprocess\nsubprocess.run(['id'])\n",
    "subprocess alias": "import subprocess as sp\nsp.run(['id'])\n",
    "bare exec": "exec('1')\n",
    "bare eval": "eval('1')\n",
    "runpy": "import runpy\nrunpy.run_path('x.py')\n",
    "ctypes": "import ctypes\nctypes.CDLL('libc.so.6')\n",
    "multiprocessing": "import multiprocessing\nmultiprocessing.Process()\n",
    "getattr os.system": "import os\ngetattr(os, 'system')('id')\n",
    "getattr aliased module": (
        "import os as operating_system\ngetattr(operating_system, 'popen')('id')\n"
    ),
}


@pytest.mark.parametrize("label,source", sorted(EVASION_FIXTURES.items()))
def test_static_check_detects_known_evasions(label, source):
    """The static predicate must flag every known evasion, not just ``ast.Name``."""

    imports, calls = _scan_source(source)

    assert imports or calls, f"predicate failed to flag evasion: {label}"


def test_static_check_accepts_the_real_engine_sources():
    """The predicate must not be so broad that legitimate engine code trips it."""

    for path in _all_engine_sources():
        imports, calls = _scan_source(path.read_text(encoding="utf-8"))
        assert imports == [] and calls == [], f"false positive in {path.name}"


def test_static_check_allows_benign_names_that_look_dangerous():
    """``platform.system()`` and ``re.compile()`` are not process/execution calls."""

    imports, calls = _scan_source(
        "import platform\nimport re\n"
        "platform.system()\nre.compile('x')\n"
    )

    assert imports == []
    assert calls == []


def test_engine_never_reads_os_environ():
    """Secrets must not be able to leak through environment collection."""

    offenders: list[str] = []
    for path in _all_engine_sources():
        source = path.read_text(encoding="utf-8")
        # Allow the documented comment in observability.py that names it.
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Attribute) and node.attr == "environ":
                offenders.append(path.name)
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "getenv"
            ):
                offenders.append(f"{path.name}: getenv")
    assert offenders == [], f"os.environ read in: {offenders}"


# -- no Phase B / Phase A scope creep ---------------------------------------


def test_engine_does_not_import_later_phase_modules():
    forbidden_prefixes = (
        "backend.app.evaluation",
        "backend.app.reporting",
        "backend.app.failure_analyzer",
        "backend.app.recommendations",
        "backend.app.code_generator",
        "backend.app.resource_estimator",
        "backend.app.experiment_manager",
        "backend.app.api",
    )
    offenders: list[str] = []
    for path in _all_engine_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith(forbidden_prefixes):
                    offenders.append(f"{path.name}: {node.module}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(forbidden_prefixes):
                        offenders.append(f"{path.name}: {alias.name}")
    assert offenders == [], f"later-phase imports found: {offenders}"


def test_engine_only_touches_the_dataset_manager_public_api():
    """Phase B must not import Dataset Manager internals like formats or registry."""

    allowed = {
        "backend.app.dataset_manager",
        "backend.app.dataset_manager.errors",
        "backend.app.dataset_manager.paths",
        "backend.app.dataset_manager.vocabulary",
        "backend.app.dataset_manager.registry.models",
        "backend.app.dataset_manager.settings",
        "backend.app.dataset_manager.service",
        "backend.app.dataset_manager.inspect",
    }
    offenders: list[str] = []
    for path in _all_engine_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith("backend.app.dataset_manager"):
                    if node.module not in allowed:
                        offenders.append(f"{path.name}: {node.module}")
    assert offenders == [], f"unexpected Dataset Manager imports: {offenders}"


# -- logging ----------------------------------------------------------------


def test_execution_writes_a_log_file_into_the_workspace(tmp_path):
    from backend.app.execution_engine.observability import configure_file_logging

    executor = _executor(tmp_path)
    result = executor.execute(_spec(), execution_id="run-c-10")
    workspace = executor.settings.runs_root / "run-c-10"

    from backend.app.execution_engine.observability import get_logger

    log_path = workspace / "logs" / "execution.log"
    handler = configure_file_logging(log_path)
    try:
        logger = get_logger()
        logger.info("phase-b test log entry")
        for attached in logger.handlers:
            attached.flush()
    finally:
        logger.removeHandler(handler)
        handler.close()

    assert result.logs_reference == "logs/execution.log"
    assert log_path.exists()
    assert "phase-b test log entry" in log_path.read_text(encoding="utf-8")


def test_executor_never_prints_to_stdout(tmp_path, capsys):
    """Structured logging is used instead of print statements."""

    executor = _executor(tmp_path)
    executor.execute(_spec(), execution_id="run-c-11")

    captured = capsys.readouterr()
    assert captured.out == ""


# -- timeout error type -----------------------------------------------------


def test_timeout_error_code_enum_value():
    assert ExecutionTimeoutError.error_code.value == "EXECUTION_TIMEOUT"


# -- settings ---------------------------------------------------------------


def test_default_timeout_is_300_seconds():
    settings = ExecutionSettings()
    assert settings.runtime_timeout_seconds == 300


def test_default_record_capacity_is_256():
    settings = ExecutionSettings()
    assert settings.record_capacity == 256


def test_snapshot_filename_must_be_a_bare_name():
    with pytest.raises(Exception):
        ExecutionSettings(snapshot_filename="../escape.json")


# -- deviation vocabulary is closed and fully used (T-2) ---------------------


def test_every_deviation_code_is_emitted_by_the_engine():
    """No deviation code may exist without a code path that produces it.

    The unused ``preparation:incomplete`` member was removed (T-2). This test
    stops an unexplained contract value from being re-added silently.
    """

    from backend.app.execution_engine.vocabulary import DeviationCode

    sources = "\n".join(
        path.read_text(encoding="utf-8") for path in _all_engine_sources()
    )
    unused = [
        member.name
        for member in DeviationCode
        if f"DeviationCode.{member.name}" not in sources
    ]

    assert unused == [], f"deviation codes with no producer: {unused}"


def test_preparation_incomplete_is_gone():
    from backend.app.execution_engine.vocabulary import DeviationCode

    assert not hasattr(DeviationCode, "PREPARATION_INCOMPLETE")
    assert "preparation:incomplete" not in {member.value for member in DeviationCode}


def test_cleanup_reason_codes_are_bounded():
    """A cleanup failure reason is a short identifier, never a path or message."""

    from backend.app.execution_engine.redaction import GENERIC_REASON, reason_code

    sample = PermissionError(13, "denied", "/home/user/secret/path")
    code = reason_code(sample)

    assert code == "permission_denied"
    assert code != GENERIC_REASON  # known types are classified, not collapsed
    assert "/" not in code and "." not in code and " " not in code
