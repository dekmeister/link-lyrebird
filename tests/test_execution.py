"""Running tasks in order in one process or several (Stage 10; decision 0022)."""

from __future__ import annotations

import os

import pytest

from link_lyrebird.execution import MAX_JOBS, TaskRunner, WorkerError, default_jobs

pytestmark = pytest.mark.unit


class State:
    def __init__(self, offset: int) -> None:
        self.offset = offset
        self.pid = os.getpid()
        self.calls = 0


def add(state: State, task: int) -> tuple[int, int]:
    assert state.pid == os.getpid()  # built in the process that uses it
    state.calls += 1
    return state.offset + task, state.pid


def fail_above_two(state: State, task: int) -> int:
    if task > 2:
        raise ValueError(f"task {task}")
    return task


def die(state: State, task: int) -> int:
    os._exit(3)


@pytest.mark.parametrize("jobs", [1, 2])
def test_results_come_back_in_task_order(jobs: int) -> None:
    with TaskRunner(State, 100, jobs) as runner:
        out = list(runner.run(add, list(range(20))))
    assert [value for value, _ in out] == list(range(100, 120))
    pids = {pid for _, pid in out}
    assert (pids == {os.getpid()}) if jobs == 1 else (os.getpid() not in pids)


@pytest.mark.parametrize("jobs", [1, 2])
def test_the_first_failing_task_in_order_decides_the_error(jobs: int) -> None:
    with TaskRunner(State, 0, jobs) as runner, pytest.raises(ValueError, match=r"^task 3$"):
        list(runner.run(fail_above_two, [0, 1, 2, 3, 4, 5]))


def test_one_task_runs_in_this_process_whatever_jobs_says() -> None:
    with TaskRunner(State, 0, 4) as runner:
        assert list(runner.run(add, [7])) == [(7, os.getpid())]


def test_a_dead_worker_is_an_explicit_error() -> None:
    with TaskRunner(State, 0, 2) as runner, pytest.raises(WorkerError, match="ended unexpectedly"):
        list(runner.run(die, [1, 2, 3]))


def test_a_longer_list_gets_a_larger_pool() -> None:
    # Two tasks need two workers; the next twelve may use all three.
    with TaskRunner(State, 0, 3) as runner:
        assert [v for v, _ in runner.run(add, [1, 2])] == [1, 2]
        assert runner._workers == 2
        assert [v for v, _ in runner.run(add, list(range(12)))] == list(range(12))
        assert runner._workers == 3
        runner.limit(1)
        assert list(runner.run(add, [4, 5])) == [(4, os.getpid()), (5, os.getpid())]


@pytest.mark.parametrize("jobs", [0, -1, MAX_JOBS + 1])
def test_the_number_of_processes_is_checked(jobs: int) -> None:
    with pytest.raises(ValueError, match="number of processes"):
        TaskRunner(State, 0, jobs)


def test_the_default_is_within_the_windows_limit() -> None:
    assert 1 <= default_jobs() <= 61
