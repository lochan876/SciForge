"""Tests for streaming SHA-256 fingerprinting."""

import hashlib
from pathlib import Path

import pytest

from backend.app.dataset_manager.errors import DatasetFileNotFoundError
from backend.app.dataset_manager.fingerprint import (
    FINGERPRINT_ALGORITHM,
    file_fingerprint,
    verify_fingerprint,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "datasets"


def test_fingerprint_is_sha256_of_bytes():
    path = FIXTURES / "simple.csv"
    expected = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()

    assert file_fingerprint(path) == expected
    assert file_fingerprint(path).startswith(f"{FINGERPRINT_ALGORITHM}:")


def test_fingerprint_is_deterministic_across_calls():
    path = FIXTURES / "simple.csv"

    assert file_fingerprint(path) == file_fingerprint(path) == file_fingerprint(path)


def test_fingerprint_is_independent_of_chunk_size():
    path = FIXTURES / "commented_whitespace.txt"

    default = file_fingerprint(path)
    assert file_fingerprint(path, chunk_size=1) == default
    assert file_fingerprint(path, chunk_size=7) == default


def test_fingerprint_changes_when_content_changes(tmp_path):
    path = tmp_path / "data.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    first = file_fingerprint(path)

    path.write_text("a,b\n1,3\n", encoding="utf-8")

    assert file_fingerprint(path) != first


def test_fingerprint_detects_single_byte_change(tmp_path):
    path = tmp_path / "data.bin"
    path.write_bytes(b"\x00" * 1024)
    first = file_fingerprint(path)

    path.write_bytes(b"\x00" * 1023 + b"\x01")

    assert file_fingerprint(path) != first


def test_missing_file_raises():
    with pytest.raises(DatasetFileNotFoundError):
        file_fingerprint(FIXTURES / "nope.csv")


def test_directory_argument_raises(tmp_path):
    with pytest.raises(DatasetFileNotFoundError):
        file_fingerprint(tmp_path)


def test_invalid_chunk_size_raises():
    with pytest.raises(ValueError):
        file_fingerprint(FIXTURES / "simple.csv", chunk_size=0)


def test_verify_fingerprint():
    path = FIXTURES / "simple.csv"
    actual = file_fingerprint(path)

    assert verify_fingerprint(path, actual) is True
    assert verify_fingerprint(path, "sha256:" + "0" * 64) is False


def test_fingerprinting_does_not_modify_the_file():
    path = FIXTURES / "simple.csv"
    before = (path.read_bytes(), path.stat().st_mtime_ns)

    file_fingerprint(path)

    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
