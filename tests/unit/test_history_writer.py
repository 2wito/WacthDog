import asyncio
import threading

from app.shared.history_writer import HistoryWriter


def test_writes_keep_their_order():
    async def scenario():
        written = []
        writer = HistoryWriter()
        writer.start()
        for number in range(50):
            writer.submit(written.append, number)
        await writer.stop()
        return written

    assert asyncio.run(scenario()) == list(range(50))


def test_failure_is_reported_and_later_writes_continue():
    async def scenario():
        written = []
        writer = HistoryWriter()
        writer.start()
        writer.submit(lambda: 1 / 0)
        await writer.flush()
        assert not writer.is_healthy
        assert writer.lost_writes == 1

        writer.submit(written.append, "after")
        await writer.flush()
        assert writer.is_healthy
        assert writer.lost_writes == 1
        await writer.stop()
        return written

    assert asyncio.run(scenario()) == ["after"]


def test_long_outage_is_logged_once_and_recovery_too(caplog):
    caplog.set_level("INFO")

    async def scenario():
        writer = HistoryWriter()
        writer.start()
        for _ in range(100):
            writer.submit(lambda: 1 / 0)
        writer.submit(lambda: None)
        await writer.stop()

    asyncio.run(scenario())
    assert [record.levelname for record in caplog.records] == ["ERROR", "INFO"]


def test_hung_storage_blocks_neither_callers_nor_shutdown():
    async def scenario():
        release = threading.Event()
        writer = HistoryWriter(max_pending=2)
        writer.start()
        writer.submit(release.wait)
        await asyncio.sleep(0)
        for _ in range(5):
            writer.submit(print)

        assert writer.lost_writes == 3
        assert not writer.is_healthy
        await writer.stop(timeout_s=0.05)
        release.set()

    asyncio.run(asyncio.wait_for(scenario(), timeout=5))
