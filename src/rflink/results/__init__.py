"""Results: the in-memory table, run folder, manifest and exports (design doc section 13).

The Parquet functions import pyarrow when called, so this package imports
without it.
"""

from rflink.results.csv_export import results_csv
from rflink.results.run_folder import (
    MANIFEST_FILE,
    RESULTS_FILE,
    RunFolderError,
    read_run,
    write_run,
)
from rflink.results.table import Column, Kind, ResultsTable, ResultsTableError

__all__ = [
    "MANIFEST_FILE",
    "RESULTS_FILE",
    "Column",
    "Kind",
    "ResultsTable",
    "ResultsTableError",
    "RunFolderError",
    "read_run",
    "results_csv",
    "write_run",
]
