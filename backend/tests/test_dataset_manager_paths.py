"""Tests for dataset-id validation and path containment."""

import os
from pathlib import Path

import pytest

from backend.app.dataset_manager.errors import (
    DatasetRootEscapeError,
    InvalidDatasetIdError,
    PathTraversalError,
    RawDataWriteBlockedError,
)
from backend.app.dataset_manager.paths import (
    ensure_not_raw_data_root,
    glob_within_root,
    is_within,
    relative_to_root,
    resolve_dataset_directory,
    resolve_within_root,
    validate_dataset_id,
)


@pytest.mark.parametrize(
    "dataset_id",
    ["jena_climate", "opsd_time_series", "beijing_pm25", "usgs_daily_streamflow", "a1"],
)
def test_valid_dataset_ids(dataset_id):
    assert validate_dataset_id(dataset_id) == dataset_id


@pytest.mark.parametrize(
    "dataset_id",
    [
        "",
        "UPPER",
        "with space",
        "../escape",
        "a/b",
        "a\\b",
        ".",
        "..",
        "-leading-hyphen",
        "x" * 65,
    ],
)
def test_invalid_dataset_ids(dataset_id):
    with pytest.raises(InvalidDatasetIdError):
        validate_dataset_id(dataset_id)


def test_resolve_within_root_accepts_nested_relative_path(tmp_path):
    target = tmp_path / "nested" / "file.csv"
    target.parent.mkdir(parents=True)
    target.write_text("a\n1\n", encoding="utf-8")

    resolved = resolve_within_root(tmp_path, "nested/file.csv")

    assert resolved == target.resolve()


@pytest.mark.parametrize("bad_path", ["../outside.csv", "nested/../../outside.csv", "/etc/passwd"])
def test_resolve_within_root_rejects_traversal(tmp_path, bad_path):
    with pytest.raises(PathTraversalError):
        resolve_within_root(tmp_path, bad_path)


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="platform lacks symlink support")
def test_resolve_within_root_rejects_symlink_escape(tmp_path):
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    secret = outside / "secret.csv"
    secret.write_text("x\n", encoding="utf-8")

    root = tmp_path / "raw"
    root.mkdir()
    link = root / "link.csv"
    try:
        link.symlink_to(secret)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not permitted in this environment")

    assert is_within(root, secret) is False
    with pytest.raises(PathTraversalError):
        resolve_within_root(root, "link.csv")


def test_glob_within_root_filters_escaping_symlinks(tmp_path):
    root = tmp_path / "raw"
    root.mkdir()
    real = root / "real.csv"
    real.write_text("a\n1\n", encoding="utf-8")

    outside = tmp_path / "outside.csv"
    outside.write_text("a\n1\n", encoding="utf-8")

    matches = glob_within_root(root, "*.csv")
    assert matches == [real]

    link = root / "linked.csv"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not permitted in this environment")

    matches = glob_within_root(root, "*.csv")
    assert matches == [real], "a symlink escaping the root must be filtered out"


@pytest.mark.parametrize("pattern", ["../*.csv", "/etc/*.csv"])
def test_glob_within_root_rejects_unsafe_patterns(tmp_path, pattern):
    with pytest.raises(PathTraversalError):
        glob_within_root(tmp_path, pattern)


def test_raw_write_protection_blocks_existing_and_prospective_paths(tmp_path):
    raw_root = tmp_path / "data" / "raw"

    ensure_not_raw_data_root(tmp_path / "data" / "processed" / "out.csv", [raw_root])

    with pytest.raises(RawDataWriteBlockedError):
        ensure_not_raw_data_root(raw_root / "jena_climate" / "jena.csv", [raw_root])

    # A path that does not exist yet is still blocked.
    with pytest.raises(RawDataWriteBlockedError):
        ensure_not_raw_data_root(raw_root / "not-yet-created.csv", [raw_root])


def test_relative_location_helper_is_stable(tmp_path):
    root = Path(tmp_path)
    nested = root / "a" / "b.csv"
    nested.parent.mkdir()
    nested.write_text("1\n", encoding="utf-8")

    assert is_within(root, nested)


# -- dataset directory containment (C-4) -----------------------------------


def test_resolve_dataset_directory_accepts_normal_directory(tmp_path):
    (tmp_path / "jena_climate").mkdir()

    resolved = resolve_dataset_directory(tmp_path, "jena_climate")

    assert resolved == (tmp_path / "jena_climate").resolve()


def test_resolve_dataset_directory_accepts_missing_directory(tmp_path):
    """Prospective directories resolve lexically inside the root."""

    resolved = resolve_dataset_directory(tmp_path, "not_created_yet")

    assert resolved == (tmp_path / "not_created_yet").resolve()


def test_resolve_dataset_directory_rejects_symlinked_escape(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    raw = tmp_path / "raw"
    raw.mkdir()
    try:
        (raw / "jena_climate").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not permitted in this environment")

    with pytest.raises(DatasetRootEscapeError) as excinfo:
        resolve_dataset_directory(raw, "jena_climate")

    assert excinfo.value.error_code.value == "DATASET_ROOT_ESCAPE"
    assert excinfo.value.details["resolved"] == str(outside.resolve())


def test_resolve_dataset_directory_validates_the_id(tmp_path):
    with pytest.raises(InvalidDatasetIdError):
        resolve_dataset_directory(tmp_path, "../escape")


# -- relative_to_root (C-4) -------------------------------------------------


def test_relative_to_root_returns_posix_relative_path(tmp_path):
    nested = tmp_path / "a" / "b" / "data.csv"
    nested.parent.mkdir(parents=True)
    nested.write_text("1\n", encoding="utf-8")

    assert relative_to_root(nested, tmp_path) == "a/b/data.csv"


def test_relative_to_root_raises_instead_of_leaking_absolute_paths(tmp_path):
    inside = tmp_path / "raw"
    inside.mkdir()
    outside = tmp_path / "elsewhere.csv"
    outside.write_text("1\n", encoding="utf-8")

    with pytest.raises(PathTraversalError) as excinfo:
        relative_to_root(outside, inside)

    assert excinfo.value.details["path"] == str(outside.resolve())


# -- single containment implementation (M-10) ------------------------------


def test_is_within_accepts_str_and_path_arguments(tmp_path):
    child = tmp_path / "a" / "b.csv"
    child.parent.mkdir()
    child.write_text("1\n", encoding="utf-8")

    assert is_within(str(tmp_path), str(child)) is True
    assert is_within(tmp_path, child) is True
