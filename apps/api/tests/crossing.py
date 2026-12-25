"""Two people acting at the same moment, for tests."""

import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker


async def crossing(db, first, second):
    """Run `second` while `first` has done its work but not saved it yet, each
    on its own session. Returns both results; a refusal is returned too."""
    make = async_sessionmaker(db.bind, expire_on_commit=False)
    ready, go = asyncio.Event(), asyncio.Event()
    async with make() as one, make() as two:
        commit = one.commit

        async def held():
            ready.set()
            await go.wait()
            await commit()

        one.commit = held
        a = asyncio.create_task(first(one))
        await asyncio.wait_for(ready.wait(), 10)
        b = asyncio.create_task(second(two))
        await asyncio.wait({b}, timeout=0.3)  # long enough to get past any check
        go.set()
        return await asyncio.gather(a, b, return_exceptions=True)
