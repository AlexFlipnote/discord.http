import aiohttp
import asyncio
import inspect
import logging

from collections.abc import Callable, Sequence
from datetime import time as dtime
from datetime import timedelta, datetime, UTC

from . import utils

_log = logging.getLogger(__name__)

_DEFAULT_WHITELIST_EXCEPTIONS: tuple[type[Exception], ...] = (
    OSError,
    asyncio.TimeoutError,
    aiohttp.ClientError,
)


class Sleeper:
    """ A helper class that handles sleeping until a specified datetime. """
    __slots__ = (
        "future",
        "handle",
        "loop",
    )

    def __init__(self, dt: datetime, *, loop: asyncio.AbstractEventLoop):
        self.loop: asyncio.AbstractEventLoop = loop
        """ The event loop that the sleeper is using. """

        self.future: asyncio.Future = loop.create_future()
        """ The future that is waiting for the timer to finish. """

        self.handle: asyncio.TimerHandle = loop.call_later(
            max((dt - utils.utcnow()).total_seconds(), 0),
            self.future.set_result,
            True
        )
        """ The handle for the timer that is waiting for the specified datetime. """

    def recalculate(self, dt: datetime) -> None:
        """
        Recalculate the timer.

        Parameters
        ----------
        dt
            The new time to wait until
        """
        self.handle.cancel()
        self.handle: asyncio.TimerHandle = self.loop.call_later(
            max((dt - utils.utcnow()).total_seconds(), 0),
            self.future.set_result,
            True
        )

    def wait(self) -> asyncio.Future:
        """ Wait for the timer to finish. """
        return self.future

    def done(self) -> bool:
        """ Returns whether the timer is done or not. """
        return self.future.done()

    def cancel(self) -> None:
        """ Cancels the timer. """
        self.future.cancel()
        self.handle.cancel()


class Loop:
    """ A helper class that handles looping a function at a specified interval. """
    def __init__(
        self,
        *,
        func: utils.NamedCallable,
        seconds: float | None,
        minutes: float | None,
        hours: float | None,
        time: dtime | list[dtime] | None = None,
        count: int | None = None,
        reconnect: bool = True
    ):
        self.func: utils.NamedCallable = func
        """ The function to loop. """

        self.reconnect: bool = reconnect
        """ Whether the loop should reconnect if it fails or not. """

        self.count: int | None = count
        """ The number of times to run the loop. If `None`, the loop will run forever. """

        if self.count is not None and self.count <= 0:
            raise ValueError("count must be greater than 0 or None")

        self._task: asyncio.Task | None = None
        self._handle: Sleeper | None = None
        self._injected = None

        self._error: Callable = self._default_error
        self._before_loop: Callable = self._default_before_loop
        self._after_loop: Callable = self._default_after_loop

        self._whitelist_exceptions: tuple[type[Exception], ...] = _DEFAULT_WHITELIST_EXCEPTIONS

        self.handle_interval(
            seconds=seconds,
            minutes=minutes,
            hours=hours,
            time=time
        )

        self._will_cancel: bool = False
        self._should_stop: bool = False
        self._has_faild: bool = False
        self._last_loop_failed: bool = False
        self._last_loop: datetime | None = None
        self._next_loop: datetime | None = None
        self._loop_count: int = 0

    async def __call__(self, *args, **kwargs) -> Callable:  # ruff: ignore[unannotated-args]
        """ Calls the loop. """
        if self._injected is not None:
            args = (self._injected, *args)

        return await self.func(*args, **kwargs)

    def __get__(self, obj: object, objtype: type | None = None):
        if obj is None:
            return self

        copy: Loop = Loop(
            func=self.func,
            seconds=self._seconds,
            minutes=self._minutes,
            hours=self._hours,
            time=self._time,
            count=self.count,
            reconnect=self.reconnect
        )

        copy._injected = obj
        copy._before_loop = self._before_loop
        copy._after_loop = self._after_loop
        copy._error = self._error
        copy._whitelist_exceptions = self._whitelist_exceptions
        setattr(obj, self.func.__name__, copy)
        return copy

    async def _try_sleep_until(self, dt: datetime) -> None:
        """ Attempt to sleeps until a specified datetime depending on the loop configuration. """
        self._handle = Sleeper(dt, loop=asyncio.get_event_loop())
        return await self._handle.wait()

    async def _default_error(self, e: Exception) -> None:
        """ The default error handler for the loop. """
        _log.error(
            f"Unhandled exception in background loop {self.func.__name__}",
            exc_info=e
        )

    async def _default_before_loop(self) -> None:
        """ The default before_loop handler for the loop. """

    async def _default_after_loop(self) -> None:
        """ The default after_loop handler for the loop. """

    async def _call_hook(self, func: Callable, *args: Exception) -> None:
        """ Runs one of the loop hooks, with the cog in front if it wants it. """
        if self._injected is not None and not inspect.ismethod(func):
            try:
                inspect.signature(func).bind(self._injected, *args)
            except TypeError:
                pass  # Written without self, the only way it used to work in a cog
            else:
                args = (self._injected, *args)

        await func(*args)

    async def _looper(self, *args, **kwargs) -> None:  # ruff: ignore[unannotated-args]
        """ Internal looper that handles the behaviour of the loop. """
        try:
            await self._call_hook(self._before_loop)
            self._last_loop_failed = False

            if self._is_explicit_time():
                self._next_loop = self._next_sleep_time()
            else:
                self._next_loop = utils.utcnow()
                await asyncio.sleep(0)

            if self._should_stop:
                return

            while True:
                # A failed run already waited its 5s, retry it now instead of at the next slot
                if self._is_explicit_time() and not self._last_loop_failed:
                    await self._try_sleep_until(self._next_loop)

                    # Timers can fire slightly before the target (uvloop rounds to ms),
                    # so top up with at least 1ms per sleep to avoid a 0ms spin
                    while (remaining := (self._next_loop - utils.utcnow()).total_seconds()) > 0:
                        await asyncio.sleep(max(remaining, 0.001))

                if not self._last_loop_failed:
                    self._last_loop = self._next_loop
                    # Waking exactly on the slot would select it again,
                    # so always schedule strictly after the slot we just ran
                    self._next_loop = self._next_sleep_time(max(
                        utils.utcnow(),
                        self._last_loop + timedelta(microseconds=1)
                    ))

                try:
                    await self.func(*args, **kwargs)
                    self._last_loop_failed = False
                except self._whitelist_exceptions as e:
                    self._last_loop_failed = True
                    if not self.reconnect:
                        raise
                    _log.debug(
                        f"task:{self.func.__name__} hit {e!r}, "
                        "retrying in 5s..."
                    )
                    await asyncio.sleep(5)
                else:
                    if self._should_stop:
                        return

                    if self._is_relative_time():
                        await self._try_sleep_until(self._next_loop)

                    self._loop_count += 1
                    if (
                        self.count and
                        self.loop_count >= self.count
                    ):
                        break

        except asyncio.CancelledError:
            self._will_cancel = True
            raise
        except Exception as e:
            self._has_faild = True
            await self._call_hook(self._error, e)
        finally:
            await self._call_hook(self._after_loop)
            if self._handle:
                self._handle.cancel()
                self._handle = None
            self._will_cancel = False
            self._loop_count = 0
            self._should_stop = False

    def start(self, *args, **kwargs) -> asyncio.Task:  # ruff: ignore[unannotated-args]
        """ Starts the loop. """
        if self._task and not self._task.done():
            raise RuntimeError("The loop is already running")

        if self._injected is not None:
            args = (self._injected, *args)

        self._last_loop_failed = False
        self._task = asyncio.create_task(
            self._looper(*args, **kwargs),
            name=f"discord.http/loop:{self.func.__name__}"
        )
        self._task.add_done_callback(self._on_task_done)
        return self._task

    def _on_task_done(self, task: asyncio.Task) -> None:
        """ Fallback in case an exception escapes _looper's own handling (e.g. a buggy error handler). """
        if task.cancelled():
            return

        if (exc := task.exception()) is not None:
            _log.error(
                f"Unhandled exception escaped background loop {self.func.__name__}",
                exc_info=exc
            )
            exc.__traceback__ = None

    def stop(self) -> None:
        """ Stops the loop. """
        if self._task and not self._task.done():
            self._should_stop = True

    def _can_be_cancelled(self) -> bool:
        return bool(
            not self._will_cancel and
            self._task and
            not self._task.done()
        )

    def cancel(self) -> None:
        """ Cancels the loop if possible. """
        if self._can_be_cancelled():
            self._task.cancel()

    def on_error(self) -> Callable:
        """ Decorator that registers a custom error handler for the loop. """
        def decorator(func: Loop) -> Loop:
            if not inspect.iscoroutinefunction(func):
                raise TypeError("The error handler must be a coroutine function")

            self._error = func
            return func

        return decorator

    def before_loop(self) -> Callable:
        """ Decorator that registers a custom before_loop handler for the loop. """
        def decorator(func: Loop) -> Loop:
            if not inspect.iscoroutinefunction(func):
                raise TypeError("The before_loop must be a coroutine function")

            self._before_loop = func
            return func

        return decorator

    def after_loop(self) -> Callable:
        """ Decorator that registers a custom after_loop handler for the loop. """
        def decorator(func: Loop) -> Loop:
            if not inspect.iscoroutinefunction(func):
                raise TypeError("The after_loop must be a coroutine function")

            self._after_loop = func
            return func

        return decorator

    def is_running(self) -> bool:
        """ Returns whether the loop is running or not. """
        return not bool(self._task.done()) if self._task else False

    @property
    def loop_count(self) -> int:
        """ The number of times the loop has been run. """
        return self._loop_count

    @property
    def failed(self) -> bool:
        """ Whether the loop has failed or not. """
        return self._has_faild

    def _is_relative_time(self) -> bool:
        return self._time is None

    def _is_explicit_time(self) -> bool:
        return self._time is not None

    def is_being_cancelled(self) -> bool:
        """ Returns whether the loop is being cancelled or not. """
        return self._will_cancel

    def fetch_task(self) -> asyncio.Task | None:
        """ Returns the task that is running the loop. """
        return self._task

    def add_exception(self, *exceptions: Exception) -> None:
        """ Adds exceptions to the whitelist of exceptions that are ignored. """
        for e in exceptions:
            if not inspect.isclass(e):
                _log.error(
                    "Loop.add_exception expected a class, "
                    f"received {type(e)} instead, skipping"
                )
                continue

            if not issubclass(e, BaseException):
                _log.error(
                    "Loop.add_exception expected a subclass of BaseException, "
                    f"received {e} instead, skipping"
                )
                continue

            self._whitelist_exceptions += (e,)

    def remove_exception(self, *exceptions: Exception) -> None:
        """ Removes exceptions from the whitelist of exceptions that are ignored. """
        self._whitelist_exceptions = tuple(
            x for x in self._whitelist_exceptions
            if x not in exceptions
        )

    def reset_exceptions(self) -> None:
        """ Resets the whitelist of exceptions that are ignored back to the default. """
        self._whitelist_exceptions = _DEFAULT_WHITELIST_EXCEPTIONS

    def _sort_static_times(
        self,
        times: dtime | Sequence[dtime] | None
    ) -> list[dtime]:
        if isinstance(times, dtime):
            return [
                times
                if times.tzinfo is not None
                else times.replace(tzinfo=UTC)
            ]

        if not isinstance(times, Sequence):
            raise TypeError(f"Expected a list, got {type(times)} instead")
        if not times:
            raise ValueError("Expected at least one item, got an empty list instead")

        output: list[dtime] = []
        for i, ts in enumerate(times):
            if not isinstance(ts, dtime):
                raise TypeError(f"Expected datetime.time, got {type(ts)} (Index: {i})")

            output.append(
                ts
                if ts.tzinfo is not None
                else ts.replace(tzinfo=UTC)
            )

        return sorted(set(output))

    def handle_interval(
        self,
        *,
        seconds: float | None = 0,
        minutes: float | None = 0,
        hours: float | None = 0,
        time: dtime | list[dtime] | None = None
    ) -> None:
        """
        Sets the interval of the loop.

        Parameters
        ----------
        seconds
            Amount of seconds between each iteration of the loop
        minutes
            Amount of minutes between each iteration of the loop
        hours
            Amount of hours between each iteration of the loop
        time
            The time of day to run the loop at

        Raises
        ------
        ValueError
            - The sleep timer cannot be 0
            - `count` must be greater than 0 or `None`
        TypeError
            `time` must be a `datetime.time` object
        """
        if time is None:
            seconds = seconds or 0.0
            minutes = minutes or 0.0
            hours = hours or 0.0

            if (sleep := seconds + (minutes * 60.0) + (hours * 3600.0)) <= 0:
                raise ValueError("The sleep timer cannot be 0")

            self._seconds = float(seconds)
            self._minutes = float(minutes)
            self._hours = float(hours)
            self._sleep = sleep
            self._time: list[dtime] | None = None
        else:
            if any((seconds, minutes, hours)):
                raise ValueError("Cannot use both time and seconds/minutes/hours")

            self._time: list[dtime] | None = self._sort_static_times(time)
            self._sleep = self._seconds = self._minutes = self._hours = None

        if self.is_running() and self._last_loop is not None:
            self._next_loop = self._next_sleep_time()
            if self._handle and not self._handle.done():
                self._handle.recalculate(self._next_loop)

    def _find_time_index(self, now: datetime) -> int | None:
        """
        Finds the index of the next time in the list of times.

        Parameters
        ----------
        now
            The current time

        Returns
        -------
            The index of the next time in the list of times
        """
        if not self._time:
            return None

        for i, ts in enumerate(self._time):
            start = now.astimezone(ts.tzinfo)
            if ts >= start.timetz():
                return i

        return None

    def _next_sleep_time(self, now: datetime | None = None) -> datetime:
        """ Calculates the next time the loop should run. """
        if self._sleep is not None:
            return self._last_loop + timedelta(seconds=self._sleep)

        if now is None:
            now = utils.utcnow()

        if (index := self._find_time_index(now)) is None:
            time = self._time[0]
            tomorrow = now.astimezone(time.tzinfo) + timedelta(days=1)
            date = tomorrow.date()
        else:
            time = self._time[index]
            date = now.astimezone(time.tzinfo).date()

        dt = datetime.combine(date, time, tzinfo=time.tzinfo)
        return dt.astimezone(UTC)


def loop(
    *,
    seconds: float | None = None,
    minutes: float | None = None,
    hours: float | None = None,
    time: dtime | list[dtime] | None = None,
    count: int | None = None,
    reconnect: bool = True
) -> Callable[[utils.NamedCallable], Loop]:
    """
    Decorator that registers a function as a loop.

    Parameters
    ----------
    seconds
        The number of seconds between each iteration of the loop.
    minutes
        The number of minutes between each iteration of the loop.
    hours
        The number of hours between each iteration of the loop.
    time
        The time of day to run the loop at. (UTC only)
    count
        The number of times to run the loop. If ``None``, the loop will run forever.
    reconnect
        Whether the loop should reconnect if it fails or not.
    """
    def decorator(func: utils.NamedCallable) -> Loop:
        return Loop(
            func=func,
            seconds=seconds,
            minutes=minutes,
            hours=hours,
            time=time,
            count=count,
            reconnect=reconnect
        )

    return decorator
