"""Configuration for the Dataset Manager.

Roots mirror the documented storage layout in ``SYSTEM_ARCHITECTURE.md`` §7:
``data/raw/``, ``data/processed/`` and ``data/metadata/``.

Nothing here is read from environment variables: shared configuration is owned by
``backend/app/core/``, which is still empty. These are plain, injectable settings
with filesystem defaults, and they defer to core configuration once it exists.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.dataset_manager.errors import SettingsInvalidError
from backend.app.dataset_manager.paths import is_within

#: Repository root inferred from this file: backend/app/dataset_manager -> repo root.
_REPO_ROOT = Path(__file__).resolve().parents[3]


class DatasetManagerSettings(BaseModel):
    """Filesystem roots and inspection limits for the Dataset Manager.

    Attributes:
        raw_root: Root containing unmodified source datasets. Never written to.
        processed_root: Root reserved for prepared artifacts (Phase C).
        metadata_root: Root for dataset metadata manifests (later phases).
        definitions_root: Directory containing registry definition files.
        inspection_sample_rows: Maximum rows read during bounded inspection.
        inspection_chunk_size: Chunk size used for streaming reads.
        max_inspection_file_bytes: Read/parse guard. Any inspection read of a
            larger file is refused rather than loaded.
        duplicate_window: Number of preceding rows used for the bounded
            duplicate-timestamp count during a full streaming pass. Bounded by
            design; duplicates further apart than this window are not seen by that
            count, which is reported as windowed. The exact count comes from
            adjacent equality and is only labelled exact when the whole file was
            verified monotonically non-decreasing, so this window never changes an
            exact result.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    raw_root: Path = Field(default=_REPO_ROOT / "data" / "raw")
    processed_root: Path = Field(default=_REPO_ROOT / "data" / "processed")
    metadata_root: Path = Field(default=_REPO_ROOT / "data" / "metadata")
    definitions_root: Path = Field(
        default=_REPO_ROOT / "backend" / "app" / "dataset_manager" / "registry" / "definitions"
    )

    inspection_sample_rows: int = Field(default=5_000, ge=1, le=1_000_000)
    inspection_chunk_size: int = Field(default=65_536, ge=1, le=1_048_576)
    max_inspection_file_bytes: int = Field(default=512 * 1024 * 1024, ge=1)
    duplicate_window: int = Field(default=10_000, ge=1, le=1_000_000)

    @field_validator("raw_root", "processed_root", "metadata_root", "definitions_root")
    @classmethod
    def _expand_path(cls, value: Path) -> Path:
        expanded = Path(value).expanduser()
        if not str(expanded):
            raise ValueError("Path must not be empty.")
        return expanded

    @property
    def raw_roots(self) -> tuple[Path, ...]:
        """Roots that must never be written to (raw data only, so far)."""

        return (self.raw_root,)

    @model_validator(mode="after")
    def _validate_root_separation(self) -> "DatasetManagerSettings":
        """Enforce raw/processed separation at construction time.

        Raises:
            SettingsInvalidError: if the raw and processed roots are identical or
                one contains the other.
        """

        raw = self.raw_root.resolve()
        processed = self.processed_root.resolve()
        if raw == processed:
            raise SettingsInvalidError(
                "raw_root and processed_root must be different directories.",
                details={"raw_root": str(raw)},
            )
        if is_within(raw, processed) or is_within(processed, raw):
            raise SettingsInvalidError(
                "raw_root and processed_root must not contain one another.",
                details={"raw_root": str(raw), "processed_root": str(processed)},
            )
        return self


__all__ = ["DatasetManagerSettings"]
