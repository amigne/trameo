"""The background job queue itself."""

from types import SimpleNamespace
from typing import Any, cast

import procrastinate
from fastapi import FastAPI
from sqlalchemy import text

from trameo.core.config import get_settings


async def test_finished_jobs_are_purged_after_a_week(app: FastAPI) -> None:
    from trameo.jobs.app import jobs_purge

    task = "test.purge"
    engine = app.state.services.engine
    # (status, days since its last event, kept by the purge)
    cases = [
        ("succeeded", 8, False),
        ("failed", 8, False),
        ("cancelled", 8, False),
        ("aborted", 8, False),
        ("succeeded", 6, True),
        ("failed", 6, True),
        ("todo", 8, True),
        ("doing", 8, True),
    ]
    kept = set()
    async with engine.begin() as conn:
        for status, days, keep in cases:
            job = await conn.scalar(
                text(
                    "INSERT INTO procrastinate_jobs (queue_name, task_name)"
                    " VALUES ('test', :task) RETURNING id"
                ),
                {"task": task},
            )
            # Changed after the insertion, as the queue does: its triggers write the events.
            await conn.execute(
                text(
                    "UPDATE procrastinate_jobs SET"
                    " status = CAST(:status AS procrastinate_job_status) WHERE id = :job"
                ),
                {"status": status, "job": job},
            )
            await conn.execute(
                text(
                    "UPDATE procrastinate_events SET at = now() - make_interval(days => :days)"
                    " WHERE job_id = :job"
                ),
                {"days": days, "job": job},
            )
            # A scheduled job is also known by the table that avoids running it twice.
            await conn.execute(
                text(
                    "INSERT INTO procrastinate_periodic_defers"
                    " (task_name, defer_timestamp, job_id) VALUES (:task, :job, :job)"
                ),
                {"task": task, "job": job},
            )
            if keep:
                kept.add(job)

    queue = procrastinate.App(
        connector=procrastinate.PsycopgConnector(conninfo=get_settings().database_url_sync)
    )
    try:
        async with queue.open_async():
            context = cast(procrastinate.JobContext, SimpleNamespace(app=queue))
            await cast(Any, jobs_purge).func(context, 0)
        async with engine.connect() as conn:
            left = await conn.scalars(
                text("SELECT id FROM procrastinate_jobs WHERE task_name = :task"), {"task": task}
            )
            assert set(left) == kept
            orphans = await conn.scalar(
                text(
                    "SELECT count(*) FROM procrastinate_events e WHERE NOT EXISTS"
                    " (SELECT 1 FROM procrastinate_jobs j WHERE j.id = e.job_id)"
                )
            )
            assert orphans == 0
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM procrastinate_jobs WHERE task_name = :task"), {"task": task}
            )
            await conn.execute(
                text("DELETE FROM procrastinate_periodic_defers WHERE task_name = :task"),
                {"task": task},
            )


async def test_the_jobs_of_a_killed_worker_let_the_next_ones_run(app: FastAPI) -> None:
    """Killed while it held a lock, a worker left its job running for ever (#1212)."""
    from trameo.jobs.app import jobs_unblock

    engine = app.state.services.engine
    queue = procrastinate.App(
        connector=procrastinate.PsycopgConnector(conninfo=get_settings().database_url_sync)
    )
    ran: list[str] = []

    @queue.task(name="test.locked", queue="test-locked", lock="test-locked")
    async def locked(name: str) -> None:
        ran.append(name)

    workers = "INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now() - make_interval("
    try:
        async with queue.open_async():
            jobs = [
                await locked.configure(lock=lock).defer_async(name=lock)
                for lock in ("test-locked", "test-forgotten")
            ]
            async with engine.begin() as conn:
                gone = await conn.scalar(text(workers + "mins => 5)) RETURNING id"))
                alive = await conn.scalar(text(workers + "secs => 1)) RETURNING id"))
                other = await conn.scalar(
                    text(
                        "INSERT INTO procrastinate_jobs (queue_name, task_name)"
                        " VALUES ('test-other', 'test.locked') RETURNING id"
                    )
                )
                # A worker without a heartbeat is removed: its job then names none.
                for job, worker in ((jobs[0], gone), (jobs[1], None), (other, alive)):
                    await conn.execute(
                        text(
                            "UPDATE procrastinate_jobs SET status = 'doing', worker_id = :worker"
                            " WHERE id = :job"
                        ),
                        {"job": job, "worker": worker},
                    )
            await locked.defer_async(name="next")
            await queue.run_worker_async(queues=["test-locked"], wait=False)
            assert ran == []

            context = cast(procrastinate.JobContext, SimpleNamespace(app=queue))
            await cast(Any, jobs_unblock).func(context, 0)
            await queue.run_worker_async(queues=["test-locked"], wait=False)
            assert ran == ["next"]
        async with engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT id, status FROM procrastinate_jobs WHERE task_name = 'test.locked'")
            )
            status = {row.id: row.status for row in rows}
        assert [status[jobs[0]], status[jobs[1]], status[other]] == ["failed", "failed", "doing"]
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM procrastinate_jobs WHERE task_name = 'test.locked'")
            )
            await conn.execute(text("DELETE FROM procrastinate_workers"))
