"""Tests for the delimited text adapter: CSV, TSV, configurable TXT."""

from pathlib import Path

import pandas as pd
import pytest

from backend.app.dataset_manager.errors import (
    DatasetFileNotFoundError,
    DatasetEncodingError,
    DatasetParsingError,
    EmptyDatasetError,
    UnsupportedFormatError,
)
from backend.app.dataset_manager.formats import (
    DelimitedTextAdapter,
    FormatAdapter,
    get_adapter,
    implemented_formats,
)
from backend.app.dataset_manager.registry.models import ParsingSpec
from backend.app.dataset_manager.vocabulary import DatasetFormat, DelimiterStyle

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "datasets"


def _adapter(**parsing) -> DelimitedTextAdapter:
    return DelimitedTextAdapter(ParsingSpec(**parsing))


# -- registry of adapters ---------------------------------------------------


def test_delimited_formats_are_implemented():
    assert set(implemented_formats()) == {
        DatasetFormat.CSV,
        DatasetFormat.TSV,
        DatasetFormat.TXT,
    }


def test_get_adapter_returns_isolated_instances():
    first = get_adapter(DatasetFormat.CSV)
    second = get_adapter(DatasetFormat.CSV)

    assert isinstance(first, FormatAdapter)
    assert first is not second, "instances must not be shared between datasets"


@pytest.mark.parametrize("fmt", [DatasetFormat.JSON, DatasetFormat.PARQUET, DatasetFormat.NETCDF])
def test_unimplemented_formats_raise_unsupported(fmt):
    with pytest.raises(UnsupportedFormatError):
        get_adapter(fmt)


def test_unknown_format_name_raises_unsupported():
    with pytest.raises(UnsupportedFormatError):
        get_adapter("excel")


# -- CSV --------------------------------------------------------------------


def test_csv_read_head_and_missing_values():
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    frame = adapter.read_head(FIXTURES / "simple.csv", nrows=10)

    assert list(frame.columns) == ["timestamp", "load", "region"]
    assert len(frame) == 4
    assert frame["load"].isna().sum() == 1, "'NA' must be honoured as a missing token"
    assert frame["region"].nunique() == 2


def test_csv_read_head_is_bounded():
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    frame = adapter.read_head(FIXTURES / "simple.csv", nrows=2)

    assert len(frame) == 2


def test_csv_row_count_excludes_header():
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    assert adapter.count_rows(FIXTURES / "simple.csv") == 4


def test_count_rows_handles_quoted_embedded_newlines(tmp_path):
    path = tmp_path / "quoted.csv"
    path.write_text('id,note\n1,"line one\nline two"\n2,plain\n', encoding="utf-8")
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    assert adapter.count_rows(path) == 2
    assert len(adapter.read_head(path, nrows=100)) == 2


def test_count_rows_handles_blank_lines(tmp_path):
    path = tmp_path / "blank.csv"
    path.write_text("a,b\n1,2\n\n3,4\n\n", encoding="utf-8")
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    assert adapter.count_rows(path) == 2


def test_count_rows_handles_headerless_files(tmp_path):
    path = tmp_path / "nohdr.csv"
    path.write_text("1,a\n2,b\n3,c\n", encoding="utf-8")
    adapter = _adapter(delimiter=DelimiterStyle.COMMA, has_header=False)

    assert adapter.count_rows(path) == 3
    assert len(adapter.read_head(path, nrows=100)) == 3


def test_count_rows_handles_whitespace_delimiter(tmp_path):
    path = tmp_path / "ws.txt"
    path.write_text("a b c\n1 2 3\n4 5 6\n", encoding="utf-8")
    adapter = _adapter(delimiter=DelimiterStyle.WHITESPACE)

    assert adapter.count_rows(path) == 2


def test_count_rows_ignores_comment_and_blank_lines(tmp_path):
    path = tmp_path / "c.txt"
    path.write_text(
        "# one\n# two\n\na\tb\n1\t2\n\n3\t4\n", encoding="utf-8"
    )
    adapter = _adapter(delimiter=DelimiterStyle.TAB, comment_prefix="#")

    assert adapter.count_rows(path) == 2


def test_iter_chunks_yields_requested_chunk_size():
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    chunks = list(adapter.iter_chunks(FIXTURES / "simple.csv", chunksize=3))

    assert [len(chunk) for chunk in chunks] == [3, 1]


def test_iter_chunks_with_column_selection():
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    chunks = list(
        adapter.iter_chunks(FIXTURES / "simple.csv", chunksize=10, columns=["load"])
    )

    assert list(chunks[0].columns) == ["load"]


# -- TSV --------------------------------------------------------------------


def test_tsv_declared_tab_delimiter():
    adapter = _adapter(delimiter=DelimiterStyle.TAB)

    frame = adapter.read_head(FIXTURES / "simple.tsv", nrows=10)

    assert list(frame.columns) == ["timestamp", "value", "station"]
    assert len(frame) == 3
    assert adapter.resolved_separator == "\t"


# -- TXT with explicit configuration ---------------------------------------


def test_txt_semicolon_delimiter_and_comma_decimal():
    adapter = _adapter(delimiter=DelimiterStyle.SEMICOLON, decimal_separator=",")

    frame = adapter.read_head(FIXTURES / "semicolon_decimal_comma.txt", nrows=10)

    assert list(frame.columns) == ["Date", "Time", "CO(GT)", "NOx(GT)"]
    # "2,6" must become 2.6 with an explicit comma decimal separator.
    assert frame["CO(GT)"].iloc[0] == pytest.approx(2.6)
    assert frame["CO(GT)"].iloc[1] == pytest.approx(2.0)
    assert frame["NOx(GT)"].iloc[0] == 166


def test_txt_comment_prefix_and_whitespace_delimiter():
    adapter = _adapter(
        delimiter=DelimiterStyle.WHITESPACE,
        comment_prefix="#",
        has_header=True,
    )

    frame = adapter.read_head(FIXTURES / "commented_whitespace.txt", nrows=10)

    assert list(frame.columns) == ["agency_cd", "site_no", "datetime", "value"]
    assert len(frame) == 3, "comment lines must be skipped, not parsed as data"
    assert frame["value"].tolist() == [1234, 1250, 1199]


def test_tsv_row_count_with_blank_and_missing_tokens():
    adapter = _adapter(delimiter=DelimiterStyle.TAB)

    assert adapter.count_rows(FIXTURES / "simple.tsv") == 3


def test_missing_tokens_are_configurable():
    adapter = _adapter(delimiter=DelimiterStyle.COMMA, missing_tokens=["NA", "-9999"])

    frame = adapter.read_head(FIXTURES / "simple.csv", nrows=10)

    assert frame["load"].isna().sum() == 1


# -- malformed and empty input ---------------------------------------------


def test_empty_file_raises_empty_dataset():
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    with pytest.raises(EmptyDatasetError):
        adapter.read_head(FIXTURES / "empty.csv", nrows=10)


def test_header_only_file_yields_zero_rows():
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    frame = adapter.read_head(FIXTURES / "header_only.csv", nrows=10)

    assert frame.empty
    assert adapter.count_rows(FIXTURES / "header_only.csv") == 0


def test_wrong_encoding_raises_encoding_error(tmp_path):
    path = tmp_path / "latin1.csv"
    path.write_bytes("café,valeur\n".encode("latin-1"))

    adapter = _adapter(delimiter=DelimiterStyle.COMMA, encoding="utf-8")

    with pytest.raises(DatasetEncodingError):
        adapter.read_head(path, nrows=5)


def test_ragged_rows_are_not_silently_accepted(tmp_path):
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)
    path = FIXTURES / "malformed_ragged.csv"

    # pandas raises, or pads with NaN; either way the test asserts we surface it as
    # an explicit error or as visible missing values — never as a silent drop.
    try:
        frame = adapter.read_head(path, nrows=10)
    except Exception as exc:  # noqa: BLE001 - assertion below is the real check
        assert "parsed" in str(exc).lower() or "field" in str(exc).lower()
    else:
        assert frame.isna().any().any()


# -- explicit configuration only -------------------------------------------


def test_missing_delimiter_is_an_error_not_a_guess():
    """Sniffing was removed: an undeclared delimiter must fail loudly."""

    adapter = _adapter()  # ParsingSpec(delimiter=None)

    with pytest.raises(DatasetParsingError) as excinfo:
        adapter.read_head(FIXTURES / "simple.csv", nrows=5)
    assert excinfo.value.details["field"] == "parsing.delimiter"

    with pytest.raises(DatasetParsingError):
        adapter.count_rows(FIXTURES / "simple.csv")

    with pytest.raises(DatasetParsingError):
        list(adapter.iter_chunks(FIXTURES / "simple.csv", chunksize=2))


# -- misc -------------------------------------------------------------------


def test_read_head_rejects_invalid_nrows():
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    with pytest.raises(ValueError):
        adapter.read_head(FIXTURES / "simple.csv", nrows=0)


def test_missing_file_raises_parsing_error(tmp_path):
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    with pytest.raises(DatasetParsingError):
        adapter.read_head(tmp_path / "absent.csv", nrows=5)


def test_size_limit_is_enforced_before_reading(tmp_path):
    path = tmp_path / "big.csv"
    path.write_text("a,b\n" + "1,2\n" * 100, encoding="utf-8")
    adapter = DelimitedTextAdapter(ParsingSpec(delimiter="comma"), max_file_bytes=10)

    with pytest.raises(DatasetParsingError) as excinfo:
        adapter.read_head(path, nrows=5)
    assert excinfo.value.details["max_inspection_file_bytes"] == 10

    with pytest.raises(DatasetParsingError):
        adapter.count_rows(path)


def test_reading_does_not_modify_source_file():
    path = FIXTURES / "simple.csv"
    before = (path.read_bytes(), path.stat().st_mtime_ns)

    adapter = _adapter(delimiter=DelimiterStyle.COMMA)
    adapter.read_head(path, nrows=10)
    adapter.count_rows(path)
    list(adapter.iter_chunks(path, chunksize=2))

    after = (path.read_bytes(), path.stat().st_mtime_ns)
    assert before == after


# -- C-1: bounded memory on commented datasets ------------------------------

# The commented-file path previously materialised the whole file (audit measured
# 70 MB for an 8.8 MB file). These tests assert that peak allocation stays a small
# multiple of the chunk being parsed, independent of total file size.

# Peak allocation must not scale with the number of rows. Observed peaks are ~4-5 MB
# flat across 50k/200k/500k rows, so a fixed ceiling (with a small per-chunk
# allowance) detects any return to whole-file materialisation, which allocated
# ~49 MB for 200k rows (audit measured 70 MB for 300k rows).
_STREAMING_PEAK_CEILING_BYTES = 12 * 1024 * 1024


def _write_commented_dataset(path: Path, rows: int, preamble: int = 500) -> int:
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("# preamble line\n" * preamble)
        for index in range(rows):
            handle.write(f"USGS\t{index:08d}\t2020-01-{index % 28 + 1:02d}\t{index}\n")
    return path.stat().st_size


def test_commented_file_read_head_memory_is_bounded(tmp_path):
    import tracemalloc

    path = tmp_path / "big_commented.txt"
    size = _write_commented_dataset(path, rows=200_000)
    adapter = _adapter(delimiter=DelimiterStyle.TAB, comment_prefix="#")

    tracemalloc.start()
    try:
        frame = adapter.read_head(path, nrows=5)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert len(frame) == 5
    # Reading 5 rows must not depend on the file size.
    assert peak < 5 * 1024 * 1024, f"peak {peak/1e6:.2f} MB for a {size/1e6:.1f} MB file"


def test_commented_file_iter_chunks_memory_is_bounded(tmp_path):
    import tracemalloc

    path = tmp_path / "big_commented.txt"
    size = _write_commented_dataset(path, rows=200_000)
    adapter = _adapter(delimiter=DelimiterStyle.TAB, comment_prefix="#")

    tracemalloc.start()
    try:
        total = sum(len(chunk) for chunk in adapter.iter_chunks(path, chunksize=50_000))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert total == 199_999
    assert peak < _STREAMING_PEAK_CEILING_BYTES, (
        f"peak {peak/1e6:.2f} MB for a {size/1e6:.1f} MB file; streaming must not "
        "scale with file size"
    )


def test_commented_file_count_rows_memory_is_bounded(tmp_path):
    import tracemalloc

    path = tmp_path / "big_commented.txt"
    _write_commented_dataset(path, rows=200_000)
    adapter = _adapter(delimiter=DelimiterStyle.TAB, comment_prefix="#")

    tracemalloc.start()
    try:
        count = adapter.count_rows(path)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert count == 199_999
    assert peak < _STREAMING_PEAK_CEILING_BYTES, (
        f"peak {peak/1e6:.2f} MB; counting must not materialise the file"
    )


def test_uncommented_file_is_not_penalised(tmp_path):
    """No regression for files without a comment prefix."""

    import tracemalloc

    path = tmp_path / "big_plain.csv"
    path.write_text(
        "a,b\n" + "".join(f"{i},{i}\n" for i in range(100_000)), encoding="utf-8"
    )
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    tracemalloc.start()
    try:
        frame = adapter.read_head(path, nrows=5)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert len(frame) == 5
    assert peak < 2 * 1024 * 1024


# -- A-1/A-2 (correction): typed adapter errors ------------------------------


def _undecodable_file(tmp_path) -> Path:
    """A file that is guaranteed to fail UTF-8 decoding."""

    path = tmp_path / "undecodable.csv"
    path.write_bytes(b"a,b\n\xff\xfe,2\n3,4\n")
    return path


def test_count_rows_wraps_unicode_decode_error(tmp_path):
    """``count_rows`` must agree with ``read_head``/``iter_chunks`` on encoding."""

    path = _undecodable_file(tmp_path)
    adapter = _adapter(delimiter=DelimiterStyle.COMMA, encoding="utf-8")

    with pytest.raises(DatasetEncodingError) as excinfo:
        adapter.count_rows(path)

    assert excinfo.value.error_code.value == "DATASET_ENCODING_ERROR"
    assert excinfo.value.details["encoding"] == "utf-8"
    # The original failure is chained, not swallowed.
    assert isinstance(excinfo.value.__cause__, UnicodeDecodeError)


def test_all_read_paths_agree_on_encoding_errors(tmp_path):
    """The same file produces the same typed error from every entry point."""

    path = _undecodable_file(tmp_path)
    adapter = _adapter(delimiter=DelimiterStyle.COMMA, encoding="utf-8")

    with pytest.raises(DatasetEncodingError):
        adapter.read_head(path, nrows=5)
    with pytest.raises(DatasetEncodingError):
        adapter.count_rows(path)
    with pytest.raises(DatasetEncodingError):
        list(adapter.iter_chunks(path, chunksize=2))


def test_size_limit_check_reports_missing_file_as_typed_error(tmp_path):
    """A size guard must not leak a raw ``FileNotFoundError``."""

    adapter = DelimitedTextAdapter(
        ParsingSpec(delimiter="comma"), max_file_bytes=1024
    )

    with pytest.raises(DatasetFileNotFoundError) as excinfo:
        adapter.count_rows(tmp_path / "absent.csv")

    assert excinfo.value.error_code.value == "DATASET_FILE_NOT_FOUND"
    assert isinstance(excinfo.value.__cause__, FileNotFoundError)

    with pytest.raises(DatasetFileNotFoundError):
        adapter.read_head(tmp_path / "absent.csv", nrows=5)

    with pytest.raises(DatasetFileNotFoundError):
        list(adapter.iter_chunks(tmp_path / "absent.csv", chunksize=2))


def test_missing_file_without_size_limit_is_still_typed(tmp_path):
    """Without a limit the guard is skipped, so the open path must be typed too."""

    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    with pytest.raises(DatasetParsingError):
        adapter.count_rows(tmp_path / "absent.csv")


def test_permission_errors_are_not_reported_as_missing_files(tmp_path):
    """Only absence becomes ``DatasetFileNotFoundError``.

    A directory without execute permission makes ``stat`` fail with
    ``PermissionError``. That is not a missing file, so it must surface as a
    parsing error instead of a misleading "not found".
    """

    import os
    import stat

    if os.geteuid() == 0:  # pragma: no cover - root bypasses permission bits
        pytest.skip("permission bits are not enforced for root")

    directory = tmp_path / "locked"
    directory.mkdir()
    blocked = directory / "data.csv"
    blocked.write_text("a,b\n1,2\n", encoding="utf-8")
    directory.chmod(0o000)  # no execute bit: stat cannot resolve the path

    adapter = DelimitedTextAdapter(
        ParsingSpec(delimiter="comma"), max_file_bytes=1024
    )
    try:
        with pytest.raises(DatasetParsingError) as excinfo:
            adapter.count_rows(blocked)
    finally:
        directory.chmod(stat.S_IRWXU)

    assert not isinstance(excinfo.value, DatasetFileNotFoundError)
    assert not isinstance(excinfo.value.__cause__, FileNotFoundError)


def test_count_rows_parses_every_column_for_record_boundaries(tmp_path):
    """Row counting must not project away columns that affect tokenisation."""

    path = tmp_path / "quoted_late.csv"
    path.write_text(
        'a,b\n1,"x,y"\n2,"p,q"\n3,plain\n', encoding="utf-8"
    )
    adapter = _adapter(delimiter=DelimiterStyle.COMMA)

    assert adapter.count_rows(path) == 3
