"""Format adapters for the Dataset Manager.

The delimited adapter is imported for its registration side effect, so that
``get_adapter(DatasetFormat.CSV)`` works after importing this package.
"""

from backend.app.dataset_manager.formats.base import (
    FormatAdapter,
    get_adapter,
    implemented_formats,
    register_adapter,
)

# Registration side effect: CSV/TSV/TXT become available.
from backend.app.dataset_manager.formats.delimited import DelimitedTextAdapter  # noqa: E402

__all__ = [
    "DelimitedTextAdapter",
    "FormatAdapter",
    "get_adapter",
    "implemented_formats",
    "register_adapter",
]
