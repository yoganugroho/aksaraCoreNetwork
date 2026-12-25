"""What `enqueue()` sends, for tests: no Redis, no worker."""

from app.workers import queue_tasks


def send_at_once(monkeypatch) -> None:
    """Send work queued with enqueue() as soon as its transaction commits.
    Without this, conftest.py leaves it in `queued_tasks`."""
    monkeypatch.setattr(
        queue_tasks.send_queued, "apply_async", lambda args: queue_tasks._send(*args)
    )


def on_queued(monkeypatch, task, send) -> None:
    """Call `send(*args)` for each `task` queued with enqueue(), once its
    transaction commits."""
    send_at_once(monkeypatch)
    monkeypatch.setattr(task, "apply_async", lambda args, **_: send(*args))
