"""Run one scenario and print its time and peak memory as JSON (used by test_bench.py).

A process of its own, so the peak is the run's and not the test suite's.
Usage: python driver.py SCENARIO OUT JOBS, where JOBS is a number or "auto".
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path


def peak_memory_mb() -> float:
    """This process's peak resident memory in MiB (worker processes are not included)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        # PROCESS_MEMORY_COUNTERS (Windows SDK, psapi.h).
        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        query = kernel32.K32GetProcessMemoryInfo
        query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        if not query(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return float(counters.PeakWorkingSetSize) / 2**20
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # KiB on Linux


def main() -> None:
    from link_lyrebird.pipeline import compute_run
    from link_lyrebird.results import write_run
    from link_lyrebird.scenario import load_scenario

    scenario, out, jobs = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    start = time.perf_counter()
    output = compute_run(
        load_scenario(scenario),
        jobs=None if jobs == "auto" else int(jobs),
        profile_spool=out.parent / "profiles.tmp",
    )
    write_run(
        out,
        output.table,
        output.manifest,
        tracks=output.tracks,
        measured=output.measured,
        profiles=output.profiles,
    )
    seconds = time.perf_counter() - start
    print(json.dumps({"seconds": seconds, "peak_mb": peak_memory_mb(), "rows": output.table.rows}))


if __name__ == "__main__":
    main()
