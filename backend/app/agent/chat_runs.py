"""Chat answers that outlive the page (decision 0013, changed 2026-12-17).

A message starts a run here; its events are kept in memory so the page can leave and come back
(`follow(after=n)` replays from event n, then waits for new ones). Leaving the page no longer
stops the assistant: only `stop()` (the Stop button) does. Runs live in the API process: a
restart forgets them. Finished runs are kept a while so a page that comes back late still
gets the end of the answer.
"""

import asyncio
import contextlib
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any, Protocol

KEEP_FINISHED_S = 30 * 60


class Runner(Protocol):  # chat.Run and openai_chat.Run
    def events(self) -> Any: ...  # blocking iterator of event dicts

    def stop(self) -> None: ...


class ChatRun:
    def __init__(self, runner: Runner) -> None:
        self.id = str(uuid.uuid4())
        self.runner = runner
        self.events: list[dict[str, Any]] = []
        self.done = False
        self.finished_at: float | None = None
        self._changed = asyncio.Event()
        self._task: asyncio.Future[None] | None = None

    def start(self) -> None:
        loop = asyncio.get_running_loop()

        def pump() -> None:  # in a thread: the runners block
            try:
                for ev in self.runner.events():
                    loop.call_soon_threadsafe(self._add, ev)
            except Exception as e:  # a broken runner still ends the run
                err = {"type": "error", "message": f"{e.__class__.__name__}: {e}"}
                loop.call_soon_threadsafe(self._add, err)
            finally:
                loop.call_soon_threadsafe(self._finish)

        self._task = loop.run_in_executor(None, pump)

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    def _add(self, ev: dict[str, Any]) -> None:
        self.events.append(ev)
        self._wake()

    def _finish(self) -> None:
        self.done, self.finished_at = True, time.monotonic()
        self._wake()

    async def follow(self, after: int = 0) -> AsyncIterator[dict[str, Any]]:
        """Events from index `after` on, until the run ends."""
        i = max(0, after)
        while True:
            while i < len(self.events):
                yield self.events[i]
                i += 1
            if self.done:
                return
            await self._changed.wait()

    def stop(self) -> None:
        with contextlib.suppress(Exception):
            self.runner.stop()


RUNS: dict[str, ChatRun] = {}


def _prune() -> None:
    now = time.monotonic()
    old = [r.id for r in RUNS.values()
           if r.finished_at is not None and now - r.finished_at > KEEP_FINISHED_S]  # fmt: skip
    for rid in old:
        del RUNS[rid]


def start(runner: Runner) -> ChatRun:
    _prune()
    run = ChatRun(runner)
    RUNS[run.id] = run
    run.start()
    return run


def get(run_id: str) -> ChatRun | None:
    return RUNS.get(run_id)
