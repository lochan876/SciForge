"""Format adapter interface and adapter lookup.

An adapter is the *only* extension point for supporting a new file format. Adding
NetCDF or Parquet later means implementing this interface and registering it; it
does not require changes to the registry, inspection or service layers.

Phase A implements delimited text only. ``JSON``, ``JSONL``, ``PARQUET``, ``NETCDF``
and ``GRIB`` are nameable in definitions but resolve to ``UnsupportedFormatError``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd

from backend.app.dataset_manager.errors import UnsupportedFormatError
from backend.app.dataset_manager.vocabulary import DatasetFormat

if TYPE_CHECKING:  # pragma: no cover - typing only
    from backend.app.dataset_manager.registry.models import ParsingSpec


class FormatAdapter(ABC):
    """Read-only access to a dataset file in one format family."""

    #: Format names this adapter can read.
    supported_formats: frozenset[DatasetFormat] = frozenset()

    @property
    def name(self) -> str:
        """Canonical lower-case format name used in ``DatasetMetadata.format``."""

        return next(iter(sorted(fmt.value for fmt in self.supported_formats)), "unknown")

    @abstractmethod
    def read_head(self, path: Path, *, nrows: int) -> pd.DataFrame:
        """Read at most ``nrows`` leading rows. Must not read the whole file."""

    @abstractmethod
    def iter_chunks(
        self,
        path: Path,
        *,
        chunksize: int,
        columns: list[str] | None = None,
    ) -> Iterator[pd.DataFrame]:
        """Yield the file as chunks. Must stream rather than materialise."""

    @abstractmethod
    def count_rows(self, path: Path) -> int:
        """Count data records exactly by streaming the file."""


#: Adapter factories. Factories (not instances) are stored so that each dataset
#: definition gets an adapter bound to its own parsing configuration and limits; a
#: shared instance would leak state between datasets.
AdapterFactory = Callable[["ParsingSpec | None", "int | None"], FormatAdapter]

_REGISTRY: dict[DatasetFormat, AdapterFactory] = {}


def register_adapter(adapter_type: type[FormatAdapter]) -> None:
    """Register an adapter class for each format it declares."""

    for fmt in adapter_type.supported_formats:
        _REGISTRY[fmt] = adapter_type


def get_adapter(
    fmt: DatasetFormat | str,
    parsing: "ParsingSpec | None" = None,
    *,
    max_file_bytes: int | None = None,
) -> FormatAdapter:
    """Return a fresh adapter for a format, bound to ``parsing`` and size limits.

    Raises:
        UnsupportedFormatError: if no adapter is registered for the format.
    """

    try:
        dataset_format = fmt if isinstance(fmt, DatasetFormat) else DatasetFormat(fmt)
    except ValueError as exc:
        raise UnsupportedFormatError(
            f"Unknown dataset format '{fmt}'.",
            details={"supported": [member.value for member in DatasetFormat]},
        ) from exc

    factory = _REGISTRY.get(dataset_format)
    if factory is None:
        raise UnsupportedFormatError(
            f"No adapter is implemented for format '{dataset_format.value}'.",
            details={
                "format": dataset_format.value,
                "implemented": sorted(f.value for f in implemented_formats()),
            },
        )
    return factory(parsing, max_file_bytes)


def implemented_formats() -> list[DatasetFormat]:
    """Formats with a registered adapter."""

    return sorted(_REGISTRY)


__all__ = [
    "FormatAdapter",
    "get_adapter",
    "implemented_formats",
    "register_adapter",
]
