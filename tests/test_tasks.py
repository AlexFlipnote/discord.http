import asyncio
import itertools
import unittest
import unittest.mock

from datetime import time as dtime
from datetime import timedelta, datetime, UTC

from discord_http.tasks import Loop, loop


async def _dummy() -> None:
    pass


def _make_loop(**overrides) -> Loop:
    kwargs = {
        "func": _dummy, "seconds": 60, "minutes": None, "hours": None,
        "time": None, "count": None, "reconnect": True,
    }
    kwargs.update(overrides)
    return Loop(**kwargs)


class TestLoopCountValidation(unittest.TestCase):
    def test_zero_count_raises(self) -> None:
        with self.assertRaises(ValueError):
            _make_loop(count=0)

    def test_negative_count_raises(self) -> None:
        with self.assertRaises(ValueError):
            _make_loop(count=-1)

    def test_none_count_is_allowed(self) -> None:
        loop = _make_loop(count=None)
        self.assertIsNone(loop.count)

    def test_positive_count_is_allowed(self) -> None:
        loop = _make_loop(count=3)
        self.assertEqual(loop.count, 3)


class TestHandleIntervalValidation(unittest.TestCase):
    def test_all_zero_interval_raises(self) -> None:
        with self.assertRaises(ValueError):
            _make_loop(seconds=0, minutes=0, hours=0)

    def test_combining_time_and_seconds_raises(self) -> None:
        loop = _make_loop(seconds=60)
        with self.assertRaises(ValueError):
            loop.handle_interval(seconds=5, time=dtime(12, 0))

    def test_relative_interval_sums_all_units(self) -> None:
        loop = _make_loop(seconds=1, minutes=2, hours=1)
        self.assertEqual(loop._sleep, 1 + 2 * 60 + 1 * 3600)

    def test_explicit_time_clears_relative_fields(self) -> None:
        loop = _make_loop(seconds=None, minutes=None, hours=None, time=dtime(12, 0))
        self.assertIsNone(loop._sleep)
        self.assertTrue(loop._is_explicit_time())
        self.assertFalse(loop._is_relative_time())

    def test_relative_time_is_the_default_mode(self) -> None:
        loop = _make_loop()
        self.assertTrue(loop._is_relative_time())
        self.assertFalse(loop._is_explicit_time())


class TestSortStaticTimes(unittest.TestCase):
    def test_single_naive_time_gets_utc_attached(self) -> None:
        loop = _make_loop()
        result = loop._sort_static_times(dtime(12, 0))
        self.assertEqual(result, [dtime(12, 0, tzinfo=UTC)])

    def test_list_is_sorted_and_deduplicated(self) -> None:
        loop = _make_loop()
        result = loop._sort_static_times([
            dtime(20, 0), dtime(10, 0), dtime(10, 0),
        ])
        self.assertEqual(result, [dtime(10, 0, tzinfo=UTC), dtime(20, 0, tzinfo=UTC)])

    def test_non_sequence_raises_type_error(self) -> None:
        loop = _make_loop()
        with self.assertRaises(TypeError):
            loop._sort_static_times(123)  # type: ignore[arg-type]

    def test_empty_list_raises_value_error(self) -> None:
        loop = _make_loop()
        with self.assertRaises(ValueError):
            loop._sort_static_times([])

    def test_non_time_item_in_list_raises_type_error(self) -> None:
        loop = _make_loop()
        with self.assertRaises(TypeError):
            loop._sort_static_times([dtime(10, 0), "noon"])  # type: ignore[list-item]


class TestFindTimeIndex(unittest.TestCase):
    def test_returns_index_of_next_upcoming_time(self) -> None:
        loop = _make_loop(seconds=None, time=[dtime(10, 0), dtime(20, 0)])
        now = datetime(2024, 1, 1, 15, 0, tzinfo=UTC)
        self.assertEqual(loop._find_time_index(now), 1)

    def test_returns_first_index_when_now_is_before_all_times(self) -> None:
        loop = _make_loop(seconds=None, time=[dtime(10, 0), dtime(20, 0)])
        now = datetime(2024, 1, 1, 5, 0, tzinfo=UTC)
        self.assertEqual(loop._find_time_index(now), 0)

    def test_returns_none_when_now_is_after_all_times(self) -> None:
        loop = _make_loop(seconds=None, time=[dtime(10, 0), dtime(20, 0)])
        now = datetime(2024, 1, 1, 22, 0, tzinfo=UTC)
        self.assertIsNone(loop._find_time_index(now))


class TestNextSleepTime(unittest.TestCase):
    def test_relative_mode_adds_sleep_seconds_to_last_loop(self) -> None:
        loop = _make_loop(seconds=60)
        loop._last_loop = datetime(2024, 1, 1, 12, 0, tzinfo=UTC)
        self.assertEqual(
            loop._next_sleep_time(),
            datetime(2024, 1, 1, 12, 1, tzinfo=UTC),
        )

    def test_explicit_time_uses_todays_remaining_slot(self) -> None:
        loop = _make_loop(seconds=None, time=[dtime(10, 0), dtime(20, 0)])
        now = datetime(2024, 1, 1, 15, 0, tzinfo=UTC)
        result = loop._next_sleep_time(now)
        self.assertEqual(result, datetime(2024, 1, 1, 20, 0, tzinfo=UTC))

    def test_explicit_time_rolls_over_to_tomorrows_first_slot(self) -> None:
        loop = _make_loop(seconds=None, time=[dtime(10, 0), dtime(20, 0)])
        now = datetime(2024, 1, 1, 22, 0, tzinfo=UTC)
        result = loop._next_sleep_time(now)
        self.assertEqual(result, datetime(2024, 1, 2, 10, 0, tzinfo=UTC))


class TestLooperEarlyWakeup(unittest.IsolatedAsyncioTestCase):
    async def test_early_wakeup_waits_for_slot_then_runs_once(self) -> None:
        slot = datetime(2024, 1, 1, 20, 0, 1, tzinfo=UTC)
        early = slot - timedelta(microseconds=500)
        # Initial schedule + two early checks, then the clock reaches the slot
        clock = itertools.chain([early, early, early], itertools.repeat(slot))
        now = clock.__next__
        calls: list[datetime] = []

        async def func() -> None:
            calls.append(now())

        loop = _make_loop(
            func=func, seconds=None, count=1,
            time=[dtime(hour, 0, 1) for hour in range(24)],
        )

        async def fake_sleep(dt: datetime) -> None:
            pass

        loop._try_sleep_until = fake_sleep  # type: ignore[method-assign]
        with (
            unittest.mock.patch("discord_http.tasks.utils.utcnow", side_effect=now),
            self.assertNoLogs("discord_http", level="WARNING"),
        ):
            await loop._looper()

        self.assertEqual(calls, [slot])
        self.assertEqual(loop._last_loop, slot)
        self.assertEqual(loop._next_loop, slot + timedelta(hours=1))


class TestLooperRetry(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_time_retries_after_5s_without_double_run(self) -> None:
        slot = datetime(2024, 1, 1, 20, 0, 1, tzinfo=UTC)
        clock = [slot - timedelta(minutes=1)]
        calls: list[datetime] = []

        async def func() -> None:
            if not calls and clock[0] == slot:
                calls.append(clock[0])
                raise OSError("boom")
            calls.append(clock[0])

        loop = _make_loop(
            func=func, seconds=None, count=2,
            time=[dtime(hour, 0, 1) for hour in range(24)],
        )

        async def fake_sleep_until(dt: datetime) -> None:
            clock[0] = max(clock[0], dt)

        async def fake_sleep(seconds: float) -> None:
            clock[0] += timedelta(seconds=seconds)

        loop._try_sleep_until = fake_sleep_until  # type: ignore[method-assign]
        with (
            unittest.mock.patch("discord_http.tasks.utils.utcnow", side_effect=lambda: clock[0]),
            unittest.mock.patch("discord_http.tasks.asyncio.sleep", side_effect=fake_sleep),
        ):
            await loop._looper()

        self.assertEqual(calls, [
            slot,  # Fails
            slot + timedelta(seconds=5),  # Retry
            slot + timedelta(hours=1),  # Next slot, once
        ])


class TestExceptionWhitelist(unittest.TestCase):
    def test_default_whitelist(self) -> None:
        import aiohttp
        import asyncio
        loop = _make_loop()
        self.assertEqual(
            loop._whitelist_exceptions,
            (OSError, asyncio.TimeoutError, aiohttp.ClientError),
        )

    def test_add_exception_appends_valid_exception_class(self) -> None:
        loop = _make_loop()
        loop.add_exception(ValueError)
        self.assertIn(ValueError, loop._whitelist_exceptions)

    def test_add_exception_skips_non_class(self) -> None:
        loop = _make_loop()
        before = loop._whitelist_exceptions
        with self.assertLogs("discord_http", level="ERROR"):
            loop.add_exception(5)  # type: ignore[arg-type]
        self.assertEqual(loop._whitelist_exceptions, before)

    def test_add_exception_skips_non_exception_class(self) -> None:
        loop = _make_loop()
        before = loop._whitelist_exceptions

        class NotAnException:
            pass

        with self.assertLogs("discord_http", level="ERROR"):
            loop.add_exception(NotAnException)  # type: ignore[arg-type]
        self.assertEqual(loop._whitelist_exceptions, before)

    def test_remove_exception(self) -> None:
        loop = _make_loop()
        loop.remove_exception(OSError)
        self.assertNotIn(OSError, loop._whitelist_exceptions)

    def test_reset_exceptions_restores_defaults(self) -> None:
        import aiohttp
        import asyncio
        loop = _make_loop()
        loop.add_exception(ValueError)
        loop.remove_exception(OSError)
        loop.reset_exceptions()
        self.assertEqual(
            loop._whitelist_exceptions,
            (OSError, asyncio.TimeoutError, aiohttp.ClientError),
        )


class TestLoopDecoratorValidation(unittest.TestCase):
    def test_on_error_rejects_non_coroutine(self) -> None:
        loop = _make_loop()
        with self.assertRaises(TypeError):
            loop.on_error()(lambda e: None)

    def test_before_loop_rejects_non_coroutine(self) -> None:
        loop = _make_loop()
        with self.assertRaises(TypeError):
            loop.before_loop()(lambda: None)

    def test_after_loop_rejects_non_coroutine(self) -> None:
        loop = _make_loop()
        with self.assertRaises(TypeError):
            loop.after_loop()(lambda: None)

    def test_on_error_accepts_coroutine_and_registers_it(self) -> None:
        loop = _make_loop()

        async def handler(e: Exception) -> None:
            pass

        loop.on_error()(handler)
        self.assertIs(loop._error, handler)


class TestLoopMisc(unittest.TestCase):
    def test_is_running_false_without_a_task(self) -> None:
        loop = _make_loop()
        self.assertFalse(loop.is_running())

    def test_loop_count_starts_at_zero(self) -> None:
        loop = _make_loop()
        self.assertEqual(loop.loop_count, 0)

    def test_failed_starts_false(self) -> None:
        loop = _make_loop()
        self.assertFalse(loop.failed)

    def test_is_being_cancelled_starts_false(self) -> None:
        loop = _make_loop()
        self.assertFalse(loop.is_being_cancelled())


class TestHooksInsideACog(unittest.IsolatedAsyncioTestCase):
    async def _run(self, cog: object) -> list[str]:
        await cog.lp.start()  # type: ignore[attr-defined]
        return cog.calls  # type: ignore[attr-defined]

    async def test_hooks_receive_self(self) -> None:
        class Cog:
            def __init__(self) -> None:
                self.calls: list[str] = []

            @loop(seconds=1, count=1)
            async def lp(self) -> None:
                self.calls.append("body")
                raise ValueError("oh no")

            @lp.before_loop()
            async def before(self) -> None:
                self.calls.append("before")

            @lp.on_error()
            async def failed(self, e: Exception) -> None:
                self.calls.append(str(e))

            @lp.after_loop()
            async def after(self) -> None:
                self.calls.append("after")

        self.assertEqual(await self._run(Cog()), ["before", "body", "oh no", "after"])

    async def test_hooks_without_self_still_work(self) -> None:
        calls: list[str] = []

        class Cog:
            def __init__(self) -> None:
                self.calls = calls

            @loop(seconds=1, count=1)
            async def lp(self) -> None:
                raise ValueError("oh no")

            @lp.before_loop()
            async def before() -> None:  # type: ignore[misc]
                calls.append("before")

            @lp.on_error()
            async def failed(e: Exception) -> None:  # type: ignore[misc]  # noqa: N805
                calls.append(str(e))

        self.assertEqual(await self._run(Cog()), ["before", "oh no"])

    async def test_bound_method_hook_gets_self_once(self) -> None:
        class Cog:
            def __init__(self) -> None:
                self.calls: list[str] = []
                self.lp.before_loop()(self.before)

            async def before(self) -> None:
                self.calls.append("before")

            @loop(seconds=1, count=1)
            async def lp(self) -> None:
                self.calls.append("body")

        cog = Cog()
        task = cog.lp.start()
        while "body" not in cog.calls:
            await asyncio.sleep(0)
        cog.lp.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(cog.calls, ["before", "body"])


if __name__ == "__main__":
    unittest.main()
