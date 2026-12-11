"""Delimited text adapter: CSV, TSV and delimited TXT.

Scope boundary: this adapter handles **character-delimited** text only. It does not
handle fixed-width (column-position based) files, which need a separate adapter.

Parsing is fully explicit. Every option (delimiter, encoding, header, comment
prefix, decimal separator, quote character, missing-value tokens) comes from the
dataset definition. There is no delimiter sniffing: a definition that does not
declare what is needed is a definition error, not an invitation to guess.

Comment and blank-line filtering is performed by a **lazy** line reader, so a file
with a large commented preamble is never materialised in memory. Both ``read_head``
and ``iter_chunks`` stream through the same mechanism, and both refuse files above
``max_file_bytes``.
"""

from __future__ import annotations

import io
from collections.abc import Iterator
from pathlib import Path

import pandas as pd

from backend.app.dataset_manager.errors import (
    DatasetEncodingError,
    DatasetFileNotFoundError,
    DatasetParsingError,
    EmptyDatasetError,
)
from backend.app.dataset_manager.formats.base import FormatAdapter, register_adapter
from backend.app.dataset_manager.registry.models import ParsingSpec
from backend.app.dataset_manager.vocabulary import DatasetFormat, DelimiterStyle

#: Rows per chunk used when counting records without materialising the file.
COUNT_CHUNK_ROWS = 65_536


def _delimiter_for_pandas(style: DelimiterStyle) -> str:
    """Translate a declared delimiter style into a pandas ``sep`` value."""

    if style is DelimiterStyle.WHITESPACE:
        return r"\s+"
    return style.value


class _LineFilteringReader(io.TextIOBase):
    """Lazy, read-only text stream that drops comment and blank lines.

    pandas reads from this object line by line; nothing beyond the current line is
    buffered, so memory use is independent of file size. The underlying file handle
    is closed when this object is closed.
    """

    def __init__(
        self,
        path: Path,
        *,
        encoding: str,
        comment_prefix: str | None,
        skip_blank_lines: bool,
    ) -> None:
        super().__init__()
        self._handle = open(path, encoding=encoding, newline="")  # noqa: SIM115
        self._comment_prefix = comment_prefix
        self._skip_blank_lines = skip_blank_lines

    # -- io.TextIOBase ------------------------------------------------------

    def readable(self) -> bool:  # pragma: no cover - trivial
        return True

    def seekable(self) -> bool:  # pragma: no cover - trivial
        return False

    def writable(self) -> bool:  # pragma: no cover - trivial
        return False

    def close(self) -> None:
        if not self._handle.closed:
            self._handle.close()
        super().close()

    # -- filtering ----------------------------------------------------------

    def _is_dropped(self, line: str) -> bool:
        if self._comment_prefix and line.lstrip().startswith(self._comment_prefix):
            return True
        return bool(self._skip_blank_lines and not line.strip())

    def readline(self, size: int = -1) -> str:  # noqa: D401 - stdlib signature
        while True:
            line = self._handle.readline()
            if not line:
                return ""
            if not self._is_dropped(line):
                return line

    def read(self, size: int = -1) -> str:
        parts: list[str] = []
        consumed = 0
        while size is None or size < 0 or consumed < size:
            line = self.readline()
            if not line:
                break
            parts.append(line)
            consumed += len(line)
        return "".join(parts)

    def __iter__(self) -> "_LineFilteringReader":
        return self

    def __next__(self) -> str:
        line = self.readline()
        if not line:
            raise StopIteration
        return line


class DelimitedTextAdapter(FormatAdapter):
    """Adapter for CSV, TSV and configurable delimited TXT files."""

    supported_formats = frozenset(
        {DatasetFormat.CSV, DatasetFormat.TSV, DatasetFormat.TXT}
    )

    def __init__(
        self,
        parsing: ParsingSpec | None = None,
        max_file_bytes: int | None = None,
    ) -> None:
        self._parsing = parsing or ParsingSpec()
        self._max_file_bytes = max_file_bytes

    # -- configuration ------------------------------------------------------

    @property
    def parsing(self) -> ParsingSpec:
        return self._parsing

    @property
    def resolved_separator(self) -> str:
        """The pandas ``sep`` value implied by the declared delimiter.

        Raises:
            DatasetParsingError: when the definition declares no delimiter. The
                adapter never guesses one.
        """

        if self._parsing.delimiter is None:
            raise DatasetParsingError(
                "The dataset definition does not declare a delimiter; the delimited "
                "adapter does not guess parsing configuration.",
                details={"field": "parsing.delimiter"},
            )
        return _delimiter_for_pandas(self._parsing.delimiter)

    # -- reading ------------------------------------------------------------

    def read_head(self, path: Path, *, nrows: int) -> pd.DataFrame:
        """Read at most ``nrows`` data rows, streaming and bounded."""

        if nrows < 1:
            raise ValueError("nrows must be >= 1.")
        self._assert_within_size_limit(path)
        reader = self._open_reader(path)
        try:
            return pd.read_csv(
                reader,
                sep=self.resolved_separator,
                nrows=nrows,
                **_read_csv_options(self._parsing),
            )
        except pd.errors.EmptyDataError as exc:
            raise EmptyDatasetError(
                "Dataset file contains no parseable content.",
                details={"path": str(path)},
            ) from exc
        except UnicodeDecodeError as exc:
            raise DatasetEncodingError(
                f"Dataset file cannot be decoded as '{self._parsing.encoding}'.",
                details={"path": str(path), "encoding": self._parsing.encoding},
            ) from exc
        except pd.errors.ParserError as exc:
            raise DatasetParsingError(
                f"Dataset file could not be parsed: {exc}",
                details={"path": str(path)},
            ) from exc
        finally:
            reader.close()

    def iter_chunks(
        self,
        path: Path,
        *,
        chunksize: int,
        columns: list[str] | None = None,
    ) -> Iterator[pd.DataFrame]:
        """Stream the file in chunks of at most ``chunksize`` rows."""

        if chunksize < 1:
            raise ValueError("chunksize must be >= 1.")
        self._assert_within_size_limit(path)
        options = _read_csv_options(self._parsing)
        if columns is not None:
            options["usecols"] = columns

        reader = self._open_reader(path)
        try:
            frame_iterator = pd.read_csv(
                reader,
                sep=self.resolved_separator,
                chunksize=chunksize,
                **options,
            )
            yield from frame_iterator
        except pd.errors.EmptyDataError as exc:
            raise EmptyDatasetError(
                "Dataset file contains no parseable content.",
                details={"path": str(path)},
            ) from exc
        except UnicodeDecodeError as exc:
            raise DatasetEncodingError(
                f"Dataset file cannot be decoded as '{self._parsing.encoding}'.",
                details={"path": str(path), "encoding": self._parsing.encoding},
            ) from exc
        except pd.errors.ParserError as exc:
            raise DatasetParsingError(
                f"Dataset file could not be parsed: {exc}",
                details={"path": str(path)},
            ) from exc
        finally:
            reader.close()

    def count_rows(self, path: Path) -> int:
        """Count data records exactly, quoting-aware.

        Counting is delegated to the CSV reader through pandas' chunked parser, so
        quoted embedded newlines, quoted delimiters, blank lines and header
        handling all follow the same rules as the data read itself. Whitespace
        delimiters are supported because the value is passed to pandas, not to
        :mod:`csv`.

        Every column is parsed, because the record boundaries are only correct
        when the full row is tokenised; a partial projection would miscount rows
        containing quoted delimiters in unread columns. Memory stays flat because
        the reader is consumed one chunk at a time and each chunk is discarded
        before the next is parsed.

        Raises:
            DatasetParsingError: if the definition declares no delimiter, the file
                is absent, or it exceeds the configured size limit.
            DatasetEncodingError: if the file cannot be decoded with the declared
                encoding, mirroring ``read_head`` and ``iter_chunks``.
            EmptyDatasetError: if the file has no parseable content.
        """

        self._assert_within_size_limit(path)
        options = _read_csv_options(self._parsing)
        reader = self._open_reader(path)
        total = 0
        try:
            frame_iterator = pd.read_csv(
                reader,
                sep=self.resolved_separator,
                chunksize=COUNT_CHUNK_ROWS,
                **options,
            )
            for chunk in frame_iterator:
                total += len(chunk)
        except pd.errors.EmptyDataError as exc:
            raise EmptyDatasetError(
                "Dataset file contains no parseable content.",
                details={"path": str(path)},
            ) from exc
        except UnicodeDecodeError as exc:
            raise DatasetEncodingError(
                f"Dataset file cannot be decoded as '{self._parsing.encoding}'.",
                details={"path": str(path), "encoding": self._parsing.encoding},
            ) from exc
        except pd.errors.ParserError as exc:
            raise DatasetParsingError(
                f"Dataset file could not be parsed: {exc}",
                details={"path": str(path)},
            ) from exc
        finally:
            reader.close()
        return total

    # -- internals ----------------------------------------------------------

    def _open_reader(self, path: Path) -> _LineFilteringReader:
        try:
            return _LineFilteringReader(
                path,
                encoding=self._parsing.encoding,
                comment_prefix=self._parsing.comment_prefix,
                skip_blank_lines=self._parsing.skip_blank_lines,
            )
        except UnicodeDecodeError as exc:  # pragma: no cover - opened lazily
            raise DatasetEncodingError(
                f"Dataset file cannot be decoded as '{self._parsing.encoding}'.",
                details={"path": str(path), "encoding": self._parsing.encoding},
            ) from exc
        except OSError as exc:
            raise DatasetParsingError(
                f"Unable to read dataset file: {exc}", details={"path": str(path)}
            ) from exc

    def _assert_within_size_limit(self, path: Path) -> None:
        """Refuse files above the configured inspection limit.

        The stat call is translated so callers see typed Dataset Manager errors
        instead of a raw ``FileNotFoundError``: a missing file is reported as such,
        and a file that cannot be stat-ed stays a parsing error. Only those two
        cases are handled — permission problems are deliberately left visible
        rather than masked.
        """

        if self._max_file_bytes is None:
            return
        try:
            size = Path(path).stat().st_size
        except FileNotFoundError as exc:
            raise DatasetFileNotFoundError(
                "Dataset file does not exist.", details={"path": str(path)}
            ) from exc
        except OSError as exc:
            raise DatasetParsingError(
                f"Unable to inspect dataset file: {exc}", details={"path": str(path)}
            ) from exc
        if size > self._max_file_bytes:
            raise DatasetParsingError(
                "Dataset file exceeds the configured inspection size limit.",
                details={
                    "path": str(path),
                    "file_size_bytes": size,
                    "max_inspection_file_bytes": self._max_file_bytes,
                },
            )


def _read_csv_options(parsing: ParsingSpec) -> dict[str, object]:
    return {
        "header": 0 if parsing.has_header else None,
        "decimal": parsing.decimal_separator,
        "quotechar": parsing.quote_char,
        "doublequote": True,
        "skip_blank_lines": False,  # blank lines are filtered by the reader
        "na_values": list(parsing.missing_tokens),
        "keep_default_na": True,
        "low_memory": False,
    }


register_adapter(DelimitedTextAdapter)


__all__ = [
    "COUNT_CHUNK_ROWS",
    "DelimitedTextAdapter",
]
