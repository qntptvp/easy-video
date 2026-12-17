"""Chat answers that outlive the page (app.agent.chat_runs)."""

import asyncio
import threading
from collections.abc import Iterator
from typing import Any

from app.agent import chat_runs


class SlowRunner:
    """Gives one event, then waits until released (the assistant still working)."""

    def __init__(self) -> None:
        self.go = threading.Event()
        self.stopped = False

    def events(self) -> Iterator[dict[str, Any]]:
        yield {"type": "text", "text": "một"}
        self.go.wait(5)
        yield {"type": "text", "text": "hai"}
        yield {"type": "done", "is_error": False}

    def stop(self) -> None:
        self.stopped = True
        self.go.set()


async def test_a_run_goes_on_when_the_page_leaves_and_can_be_followed_again() -> None:
    runner = SlowRunner()
    run = chat_runs.start(runner)
    assert chat_runs.get(run.id) is run
    seen = []
    async for ev in run.follow(0):  # the page reads the first event, then leaves
        seen.append(ev)
        break
    assert seen == [{"type": "text", "text": "một"}] and not runner.stopped
    runner.go.set()  # the assistant finishes while nobody watches
    rest = [ev async for ev in run.follow(len(seen))]  # the page comes back
    assert [e.get("text", e["type"]) for e in rest] == ["hai", "done"]
    assert run.done and not runner.stopped
    assert [e async for e in run.follow(0)] == run.events  # replay works after the end too


async def test_stop_and_a_broken_runner_end_the_run() -> None:
    runner = SlowRunner()
    run = chat_runs.start(runner)
    await asyncio.sleep(0.05)
    run.stop()
    assert [e["type"] async for e in run.follow(0)] == ["text", "text", "done"]
    assert runner.stopped

    class Broken:
        def events(self) -> Iterator[dict[str, Any]]:
            raise RuntimeError("hỏng")
            yield {}

        def stop(self) -> None: ...

    out = [e async for e in chat_runs.start(Broken()).follow(0)]
    assert out == [{"type": "error", "message": "RuntimeError: hỏng"}]


def test_finished_runs_are_forgotten_after_a_while() -> None:
    run = chat_runs.ChatRun(SlowRunner())
    run.done, run.finished_at = True, -10_000.0
    chat_runs.RUNS[run.id] = run
    chat_runs._prune()
    assert chat_runs.get(run.id) is None
