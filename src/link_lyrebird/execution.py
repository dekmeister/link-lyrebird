"""Running a list of independent tasks in order, in this process or in several.

The tasks and what each computes do not depend on the number of processes, so
a run's results do not either (design doc 11.3; decision 0022). Results come
back in task order, and the first failing task in that order decides the
error, as in a serial run.

Worker processes are always *spawned*, on Linux as on Windows: one behaviour to
test, and forking a process that has loaded GDAL, PROJ and Arrow is not safe.
Each worker builds one ``state`` from a picklable ``context`` and keeps it, so
DEM tiles and profiles are cached per process.
"""

from __future__ import annotations

import multiprocessing
import os
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from types import TracebackType
from typing import Any

MAX_JOBS = 61
"""Windows can wait on at most 61 worker processes (Python, concurrent.futures)."""


class WorkerError(RuntimeError):
    """A worker process ended without returning a result."""


def default_jobs() -> int:
    """One process per logical processor, within the Windows limit."""
    return min(os.cpu_count() or 1, MAX_JOBS)


_state: Any = None
"""This worker process's state (set by :func:`_start_worker`)."""


def _start_worker(build: Callable[[Any], Any], context: Any) -> None:
    global _state
    _state = build(context)


def _call(function: Callable[[Any, Any], Any], task: Any) -> Any:
    return function(_state, task)


class TaskRunner[Context, State]:
    """Runs ``function(state, task)`` over tasks; use as a context manager.

    ``build(context)`` makes the state: once in this process when first needed,
    and once in each worker. With ``jobs`` above 1, ``build``, ``context``, the
    functions and the tasks must be picklable. Worker processes start only when
    a call to :meth:`run` has more than one task.
    """

    def __init__(self, build: Callable[[Context], State], context: Context, jobs: int) -> None:
        if not 1 <= jobs <= MAX_JOBS:
            raise ValueError(f"the number of processes must be 1 to {MAX_JOBS}, got {jobs}")
        self._build = build
        self._context = context
        self._jobs = jobs
        self._local: State | None = None
        self._pool: ProcessPoolExecutor | None = None
        self._workers = 0

    def limit(self, jobs: int) -> None:
        """Use at most ``jobs`` processes from now on."""
        self._jobs = min(self._jobs, jobs)

    def __enter__(self) -> TaskRunner[Context, State]:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=True, cancel_futures=True)
            self._pool = None

    def run[Task, Result](
        self, function: Callable[[State, Task], Result], tasks: Sequence[Task]
    ) -> Iterator[Result]:
        """Yield each task's result, in task order."""
        if self._jobs == 1 or len(tasks) < 2:
            if self._local is None:
                self._local = self._build(self._context)
            for task in tasks:
                yield function(self._local, task)
            return
        # No more processes than tasks; a later, longer list gets a larger pool.
        workers = min(self._jobs, len(tasks))
        if self._pool is not None and workers > self._workers:
            self._pool.shutdown()
            self._pool = None
        if self._pool is None:
            self._workers = workers
            self._pool = ProcessPoolExecutor(
                max_workers=workers,
                mp_context=multiprocessing.get_context("spawn"),
                initializer=_start_worker,
                initargs=(self._build, self._context),
            )
        try:
            futures = [self._pool.submit(_call, function, task) for task in tasks]
            futures.reverse()
            while futures:
                yield futures.pop().result()  # popped, so a used result can be freed
        except BrokenProcessPool as exc:
            raise WorkerError(
                "a worker process ended unexpectedly. It may have run out of memory: try fewer "
                "processes (--jobs). A script that asks for several processes must also guard "
                'its entry point with if __name__ == "__main__":'
            ) from exc
