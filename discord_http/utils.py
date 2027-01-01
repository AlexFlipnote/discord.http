import binascii
import builtins
import functools
import inspect
import io
import logging
import orjson
import posixpath
import random
import re
import secrets
import struct
import sys
import traceback
import unicodedata
import warnings
import zlib

from aiohttp import MultipartWriter
from base64 import b64encode
from collections.abc import Callable
from datetime import datetime, timedelta, UTC
from time import perf_counter
from types import TracebackType, UnionType
from typing import Any, Protocol, Self, TYPE_CHECKING, get_origin, get_args, Union
from urllib.parse import (
    urlparse, parse_qs, urlencode, urlunparse,
    ParseResult, unquote, urljoin,
    quote as url_quote
)

from .file import File

DISCORD_EPOCH = 1420070400000
_PACKED_TIMESTAMP_BITS = 42  # Epoch milliseconds fit in 42 bits until the year 2109
_PACKED_TIMESTAMP_MASK = (1 << _PACKED_TIMESTAMP_BITS) - 1
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

# RegEx patterns
re_channel: re.Pattern = re.compile(r"<#([0-9]{15,20})>")
re_role: re.Pattern = re.compile(r"<@&([0-9]{15,20})>")
re_mention: re.Pattern = re.compile(r"<@!?([0-9]{15,20})>")
re_slash_command: re.Pattern = re.compile(r"</([\w-]{1,32}(?: [\w-]{1,32}){0,2}):([0-9]{15,20})>")
re_emoji: re.Pattern = re.compile(r"<(a)?:([a-zA-Z0-9_]+):([0-9]{15,20})>")
re_common_markdown: re.Pattern = re.compile(r"([_*~`<>|\[\]()#])")
re_jump_url: re.Pattern = re.compile(
    r"https:\/\/(?:.*\.)?discord\.com\/channels\/([0-9]{15,20}|@me)\/([0-9]{15,20})(?:\/([0-9]{15,20}))?"
)


class MultipartData(MultipartWriter):
    """
    Represents multipart data for HTTP requests to Discord API.

    It uses aiohttp's MultipartWriter under the hood to construct multipart/form-data payloads,
    allowing you to attach files, JSON data, and other content seamlessly.
    """

    __slots__ = ("_files_keepalive", "_streams_keepalive")

    def __init__(self, boundary: str | None = None):
        super().__init__("form-data", boundary=boundary or secrets.token_hex(16))

        # Keep a reference to prevent aiohttp from complaining due to race conditions with file-like objects
        # It will be cleared with File.__del__, so it should not cause memory leaks
        self._files_keepalive: list[Any] = []

        # Raw file-like objects passed directly to attach() (not wrapped in File),
        # kept alongside their original stream position so reset() can rewind them too
        self._streams_keepalive: list[tuple[Any, int]] = []

    @property
    def content_type(self) -> str:
        """ The content type of the multipart data. """
        return f"multipart/form-data; boundary={self.boundary}"

    def attach(
        self,
        name: str,
        data: File | io.BufferedIOBase | dict | str | bytes,
        *,
        filename: str | None = None,
        content_type: str | None = None
    ) -> None:
        """
        Attach a part to the multipart data.

        Parameters
        ----------
        name
            The name of the form field.
        data
            The data to attach. Can be a File, a file-like object, a dictionary, a string, or bytes.
        filename
            The filename to use for the attached file, if applicable.
        content_type
            The content type of the attached file, if applicable.
        """
        if data is None:
            return

        if isinstance(data, File):
            self._files_keepalive.append(data)
            data.reset()  # Or sending the same file twice uploads an empty one

            part = self.append(data.data)
            part._autoclose = True  # aiohttp closes the file otherwise, and then a retry has nothing to send
            part.set_content_disposition(
                "form-data",
                name=name,
                filename=filename or getattr(data, "_filename", "file")
            )
        elif isinstance(data, dict):
            part = self.append(orjson.dumps(data))
            part.set_content_disposition("form-data", name=name)
            part.headers["Content-Type"] = "application/json"
        elif hasattr(data, "read"):
            seek: Any = getattr(data, "seek", None)
            tell: Any = getattr(data, "tell", None)
            if callable(seek) and callable(tell):
                try:
                    self._streams_keepalive.append((data, int(tell())))
                except (OSError, ValueError, TypeError):
                    pass

            part = self.append(data)
            part._autoclose = True
            part.set_content_disposition(
                "form-data",
                name=name,
                filename=filename or "file"
            )
        else:
            val = data if isinstance(data, (bytes, str)) else str(data)
            part = self.append(val)

            disp_kwargs: dict[str, Any] = {"name": name, "quote_fields": False}
            if filename:
                disp_kwargs["filename"] = filename

            part.set_content_disposition("form-data", **disp_kwargs)

        if content_type:
            part.headers["Content-Type"] = content_type

    def finish(self) -> MultipartWriter:
        """ [Legacy] Return the MultipartWriter. """
        return self

    def reset(self) -> None:
        """ Reset any attached file streams, so this payload can be re-sent after a failed attempt. """
        for item in self._files_keepalive:
            item.reset()
        for stream, original_pos in self._streams_keepalive:
            stream.seek(original_pos)


class BenchmarkEntry:
    """
    One step of an interaction's timeline.

    Either a span with a start and an end, or a single point in time where both are the same.
    """

    __slots__ = ("_benchmark", "_end", "_start", "detail", "name")

    def __init__(
        self,
        benchmark: "Benchmark",
        name: str,
        start: float | None = None,
        end: float | None = None
    ) -> None:
        self._benchmark: Benchmark = benchmark
        self._start: float | None = start
        self._end: float | None = end

        self.name: str = name
        """ The name of the step. """

        self.detail: str | None = None
        """ Extra information about the step, like the error it raised. """

    def __enter__(self) -> "BenchmarkEntry":
        self._start = perf_counter()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None
    ) -> None:
        self._end = perf_counter()
        if exc_type is not None and self.detail is None:
            self.detail = f"raised {exc_type.__name__}"

    def __repr__(self) -> str:
        return f"<BenchmarkEntry name={self.name!r} elapsed={self.format()}>"

    def start(self) -> None:
        """ Start the timer, for steps that can't be wrapped in a `with` block. """
        self._start = perf_counter()

    def stop(self) -> None:
        """ Stop the timer. """
        self._end = perf_counter()

    def is_complete(self) -> bool:
        """ Whether the step has both started and stopped. """
        return self._start is not None and self._end is not None

    @property
    def offset(self) -> float:
        """ How many seconds after the interaction arrived the step started, `0.0` if it has not started. """
        if self._start is None:
            return 0.0
        return self._start - self._benchmark._perf_anchor

    @property
    def elapsed(self) -> float:
        """ How many seconds the step took, counting up while it is still running. """
        if self._start is None:
            return 0.0
        if self._end is None:
            return perf_counter() - self._start
        return self._end - self._start

    @property
    def created_at(self) -> "datetime | None":
        """ When the step started. """
        if self._start is None:
            return None
        return self._benchmark._wall_anchor + timedelta(seconds=self._start - self._benchmark._perf_anchor)

    @property
    def finished_at(self) -> "datetime | None":
        """ When the step stopped. """
        if self._end is None:
            return None
        return self._benchmark._wall_anchor + timedelta(seconds=self._end - self._benchmark._perf_anchor)

    def format(self) -> str:
        """ The elapsed time as a human-readable string. """
        return format_small_unit(self.elapsed)

    def to_dict(self) -> dict[str, Any]:
        """ Converts the step into a dictionary. """
        created_at, finished_at = self.created_at, self.finished_at
        return {
            "name": self.name,
            "offset": self.offset,
            "elapsed": self.elapsed,
            "detail": self.detail,
            "start_iso": created_at.isoformat() if created_at else None,
            "end_iso": finished_at.isoformat() if finished_at else None,
        }


class Benchmark:
    """
    The timeline of a single interaction, freed together with its Context.

    The library records these steps:

    - `received`: from the request arriving to its Context being ready
    - `command`, `interaction`, `view` or `autocomplete`: the function that handled it
    - `response_sent`: the moment the response was handed to Discord
    - `call_after`: the background function given to the response, if any

    Gaps between steps are the library's own work, like checks and building arguments.
    Measure your own code with `measure()`.
    """

    __slots__ = ("_perf_anchor", "_wall_anchor", "entries")

    def __init__(self):
        self.entries: list[BenchmarkEntry] = []
        """ The steps in the order they were recorded. """

        self._perf_anchor: float = perf_counter()
        self._wall_anchor: datetime = utcnow()

    def _received(self, start: float) -> None:
        """
        Records the `received` step and makes its start the moment the interaction arrived.

        Parameters
        ----------
        start
            The `perf_counter()` value from when the request arrived
        """
        self._wall_anchor -= timedelta(seconds=self._perf_anchor - start)
        self._perf_anchor = start
        self.entries.insert(0, BenchmarkEntry(self, "received", start, perf_counter()))

    def measure(self, name: str) -> BenchmarkEntry:
        """
        Adds a step, use it as a context manager to time a block of code.

        Parameters
        ----------
        name
            The name of the step, the same name can be used more than once

        Returns
        -------
            The step, started once the `with` block is entered
        """
        entry = BenchmarkEntry(self, name)
        self.entries.append(entry)
        return entry

    def mark(self, name: str) -> BenchmarkEntry:
        """
        Adds a single point in time, for moments rather than spans.

        Parameters
        ----------
        name
            The name of the point

        Returns
        -------
            The point that was added
        """
        now = perf_counter()
        entry = BenchmarkEntry(self, name, now, now)
        self.entries.append(entry)
        return entry

    def get(self, name: str) -> BenchmarkEntry | None:
        """
        Returns the most recent step with that name.

        Parameters
        ----------
        name
            The name of the step

        Returns
        -------
            The step, `None` if there is none with that name
        """
        for entry in reversed(self.entries):
            if entry.name == name:
                return entry
        return None

    def create_summary(self) -> str:
        """
        Returns the timeline as plain text, one step per line.

        Each line shows when the step started after the interaction arrived,
        its name, how long it took (blank for single points) and any detail.
        """
        rows = [
            (
                f"+{format_small_unit(e.offset)}",
                e.name,
                "" if e._start == e._end else e.format(),
                e.detail or ""
            )
            for e in self.entries
        ]
        if not rows:
            return ""

        widths = [max(len(row[i]) for row in rows) for i in range(3)]
        return "\n".join(
            f"{offset.rjust(widths[0])}  {name.ljust(widths[1])}  {took.rjust(widths[2])}  {detail}".rstrip()
            for offset, name, took, detail in rows
        )

    def to_dict(self) -> list[dict[str, Any]]:
        """ Converts the timeline into a list of dictionaries, one per step. """
        return [entry.to_dict() for entry in self.entries]


class ExponentialBackoff:
    """
    A small helper that produces exponentially increasing delays.

    Each call to :meth:`delay` returns ``base * 2 ** exp`` (capped at
    ``max_delay``), incrementing an internal exponent so successive calls grow
    geometrically. Optional jitter spreads retries out to avoid thundering-herd
    reconnect storms. Calling :meth:`reset` returns the backoff to its initial
    state, e.g. after a successful reconnect.

    Parameters
    ----------
    base
        The base delay, in seconds, used as the multiplier for the exponent.
    max_delay
        The maximum delay, in seconds, that any single call may return.
    jitter
        Whether to apply random jitter to each returned delay.
    """

    def __init__(self, base: float = 1.0, *, max_delay: float = 60.0, jitter: bool = True):
        self.base: float = base
        """ The base delay, in seconds. """

        self.max_delay: float = max_delay
        """ The maximum delay, in seconds, returned by :meth:`delay`. """

        self.jitter: bool = jitter
        """ Whether random jitter is applied to each delay. """

        self._exp: int = 0

    def delay(self) -> float:
        """ Return the next backoff delay and advance the internal exponent. """
        # Capped so a long run of calls without reset() can't overflow the float maths
        self._exp = min(self._exp + 1, 64)
        value = min(self.base * (2 ** (self._exp - 1)), self.max_delay)

        if self.jitter:
            value *= random.uniform(0.5, 1.0)

        return value

    def reset(self) -> None:
        """ Reset the internal exponent so the next delay starts from the base. """
        self._exp = 0


def format_small_unit(seconds: float | timedelta) -> str:
    """
    Helper to scale sub-second values to the appropriate unit.

    Parameters
    ----------
    seconds
        The duration in seconds, or a timedelta.

    Returns
    -------
        A human-readable string representing the duration.
    """
    if isinstance(seconds, timedelta):
        seconds = seconds.total_seconds()

    if seconds == 0:
        return "0ns"
    if seconds < 0.000001:  # Nanoseconds
        return f"{seconds * 1e9:.0f}ns"
    if seconds < 0.001:  # Microseconds
        return f"{seconds * 1e6:.0f}µs"  # ruff: ignore[ambiguous-unicode-character-string]
    if seconds < 1:  # Milliseconds
        return f"{seconds * 1e3:.0f}ms"
    return f"{seconds:.2f}s"


def create_missing_texture(*, size: int = 256, tiles: int = 8) -> bytes:
    """
    Generate a PNG image of the classic magenta and black checkerboard pattern.

    Parameters
    ----------
    size
        The width and height of the image, in pixels, defaults to 256
    tiles
        The number of tiles across and down the image, defaults to 8

    Returns
    -------
        The PNG image as bytes
    """
    # Dear code reviewer;
    # Yes, I am fully aware that Pillow can do this much easier.
    # However, I do not want to add a dependency just for this.
    magenta = (0xFF, 0x00, 0xFF, 0xFF)
    black = (0x00, 0x00, 0x00, 0xFF)

    def chunk(t: bytes, d: bytes) -> bytes:
        """ Create a PNG chunk. """
        return (
            struct.pack(">I", len(d)) + t + d +
            struct.pack(">I", binascii.crc32(t + d) & 0xFFFFFFFF)
        )

    w = h = size
    tile = max(1, w // tiles)

    rows = [
        b"\x00" + b"".join(
            bytes(magenta if ((x // tile + parity) & 1) == 0 else black)
            for x in range(w)
        )
        for parity in (0, 1)
    ]
    raw = b"".join(rows[(y // tile) & 1] for y in range(h))

    compressed = zlib.compress(raw, 9)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)

    return (
        b"\x89PNG\r\n\x1a\n" +
        chunk(b"IHDR", ihdr) +
        chunk(b"IDAT", compressed) +
        chunk(b"IEND", b"")
    )


def traceback_maker(
    err: Exception,
    *,
    advance: bool = True
) -> str:
    """
    Takes a traceback from an error and returns it as a string.

    Useful if you wish to get traceback in any other forms than the console

    Parameters
    ----------
    err
        The error to get the traceback from
    advance
        Whether to include the traceback or not

    Returns
    -------
        The traceback of the error
    """
    if err.__traceback__ is None:
        return f"{type(err).__name__}: {err}"
    traceback_ = "".join(traceback.format_tb(err.__traceback__))
    error = f"{traceback_}{type(err).__name__}: {err}"
    return error if advance else f"{type(err).__name__}: {err}"


def escape_markdown(text: str, *, remove: bool = False) -> str:
    """
    Escape common markdown characters.

    Parameters
    ----------
    text
        The text to escape
    remove
        Whether to remove the markdown characters instead of escaping them

    Returns
    -------
        The escaped text or markdown characters removed, depending on the `remove` parameter
    """
    return re_common_markdown.sub(
        "" if remove else r"\\\1",
        text
    )


def unwrap_optional(annotation: type) -> type:
    """
    Unwraps Optional[T] to T.

    Parameters
    ----------
    annotation
        The annotation to unwrap, usually a type hint.

    Returns
    -------
        The unwrapped annotation
    """
    if (origin := get_origin(annotation)) is Union or origin is UnionType:
        args = get_args(annotation)
        non_none_args = [a for a in args if a is not type(None)]
        if len(non_none_args) == 1:
            return non_none_args[0]
    return annotation


class Snowflake:
    """
    A Discord ID, and the base class of every object that has one.

    Use it on its own when you only have an ID and want to pass it to a method
    that asks for an object, for example `Snowflake(id=123)` in place of a role.
    It compares and hashes by ID, so it equals a plain `int` with the same value
    and can be mixed with full objects in sets and dict keys.

    Parameters
    ----------
    id
        The ID, as an int or a numeric str

    Raises
    ------
    TypeError
        If the ID cannot be converted to an integer
    """
    __slots__ = ("id",)

    def __init__(
        self,
        id: int | str  # ruff: ignore[builtin-parameter-shadowing]
    ):
        try:
            id = int(id)  # ruff: ignore[builtin-variable-shadowing]
        except ValueError:
            raise TypeError(f"id must be an integer or convertible to integer, not {type(id)}")

        self.id: int = id
        """ The ID of the snowflake. """

    def __repr__(self) -> str:
        return f"<Snowflake id={self.id}>"

    def __int__(self) -> int:
        return self.id

    def __hash__(self) -> int:
        return hash(self.id)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Snowflake):
            return self.id == other.id
        if isinstance(other, int):
            return self.id == other
        return False

    def __gt__(self, other: "Snowflake | int") -> bool:
        if isinstance(other, Snowflake):
            return self.id > other.id
        if isinstance(other, int):
            return self.id > other
        raise TypeError(
            f"Cannot compare 'Snowflake' to '{type(other).__name__}'"
        )

    def __lt__(self, other: "Snowflake | int") -> bool:
        if isinstance(other, Snowflake):
            return self.id < other.id
        if isinstance(other, int):
            return self.id < other
        raise TypeError(
            f"Cannot compare 'Snowflake' to '{type(other).__name__}'"
        )

    def __ge__(self, other: "Snowflake | int") -> bool:
        if isinstance(other, Snowflake):
            return self.id >= other.id
        if isinstance(other, int):
            return self.id >= other
        raise TypeError(
            f"Cannot compare 'Snowflake' to '{type(other).__name__}'"
        )

    def __le__(self, other: "Snowflake | int") -> bool:
        if isinstance(other, Snowflake):
            return self.id <= other.id
        if isinstance(other, int):
            return self.id <= other
        raise TypeError(
            f"Cannot compare 'Snowflake' to '{type(other).__name__}'"
        )

    @property
    def created_at(self) -> datetime:
        """ The datetime of the snowflake. """
        return snowflake_time(self.id)


def snowflake_time(
    id: "Snowflake | int"  # ruff: ignore[builtin-parameter-shadowing]
) -> datetime:
    """
    Get the datetime from a discord snowflak.

    Parameters
    ----------
    id
        The snowflake to get the datetime from

    Returns
    -------
        The datetime of the snowflake
    """
    return datetime.fromtimestamp(
        ((int(id) >> 22) + DISCORD_EPOCH) / 1000,
        tz=UTC
    )


def time_snowflake(
    dt: datetime,
    *,
    high: bool = False
) -> int:
    """
    Get a discord snowflake from a datetime.

    Parameters
    ----------
    dt
        The datetime to get the snowflake from
    high
        Whether to get the high snowflake or not

    Returns
    -------
        The snowflake of the datetime

    Raises
    ------
    TypeError
        Wrong timestamp type provided
    """
    if not isinstance(dt, datetime):
        raise TypeError(f"dt must be a datetime object, got {type(dt)} instead")

    return (
        (int(dt.timestamp() * 1000 - DISCORD_EPOCH) << 22) +
        (2 ** 22 - 1 if high else 0)
    )


def parse_time(ts: str | int) -> datetime:
    """
    Parse a timestamp from a string or int.

    Parameters
    ----------
    ts
        The timestamp to parse

    Returns
    -------
        The datetime of the timestamp

    Raises
    ------
    TypeError
        If the provided timestamp is not a string or int
    """
    if isinstance(ts, int):
        if ts > 1_000_000_000_000_000:  # 10^15, Microseconds
            ts //= 1_000_000
        elif ts > 1_000_000_000_000:  # 10^12, Milliseconds
            ts //= 1000
        return datetime.fromtimestamp(ts, tz=UTC)

    if isinstance(ts, str):
        return datetime.fromisoformat(ts)

    raise TypeError(f"ts must be a str or int, not {type(ts)}")


def _to_epoch_ms(ts: "str | int | datetime") -> int:
    """
    Converts a timestamp to epoch milliseconds.

    Parameters
    ----------
    ts
        The timestamp to convert, ints use the same unit detection as `parse_time()`

    Returns
    -------
        The timestamp as epoch milliseconds
    """
    # Hot path when building cached objects, so str goes first and skips parse_time()
    if isinstance(ts, str):
        ts = datetime.fromisoformat(ts)

    elif isinstance(ts, int):
        if ts > 1_000_000_000_000_000:  # 10^15, Microseconds
            return ts // 1000
        if ts > 1_000_000_000_000:  # 10^12, Milliseconds
            return ts
        return ts * 1000

    if ts.tzinfo is None:
        return int(ts.timestamp() * 1000)

    # Integer maths is both faster than timestamp() and avoids float rounding
    delta: timedelta = ts - _UNIX_EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1000 + delta.microseconds // 1000


def pack_timestamps(*timestamps: "str | int | datetime | None") -> int:
    """
    Pack timestamps into a single int, as epoch milliseconds.

    Used to keep timestamps on cached objects cheaper than storing datetime objects,
    read them back with `unpack_timestamp()` using the same order.

    Parameters
    ----------
    timestamps
        The timestamps to pack, `None` is stored as not set

    Returns
    -------
        The packed timestamps
    """
    packed = 0
    shift = 0

    for ts in timestamps:
        if ts is not None:
            packed |= _to_epoch_ms(ts) << shift
        shift += _PACKED_TIMESTAMP_BITS

    return packed


def repack_timestamp(packed: int, index: int, ts: "str | int | datetime | None") -> int:
    """
    Replace a single timestamp packed by `pack_timestamps()`.

    Parameters
    ----------
    packed
        The packed timestamps
    index
        The position of the timestamp when it was packed
    ts
        The new timestamp, `None` to unset it

    Returns
    -------
        The packed timestamps with the timestamp replaced
    """
    shift = index * _PACKED_TIMESTAMP_BITS
    packed &= ~(_PACKED_TIMESTAMP_MASK << shift)

    if ts is not None:
        packed |= _to_epoch_ms(ts) << shift

    return packed


def unpack_timestamp(packed: int, index: int) -> datetime | None:
    """
    Unpack a single timestamp packed by `pack_timestamps()`.

    Parameters
    ----------
    packed
        The packed timestamps
    index
        The position of the timestamp when it was packed

    Returns
    -------
        The datetime of the timestamp, `None` if it was not set
    """
    timestamp_ms = (packed >> (index * _PACKED_TIMESTAMP_BITS)) & _PACKED_TIMESTAMP_MASK
    if not timestamp_ms:
        return None

    return datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC)


def normalize_entity_id(
    entry: "datetime | int | str | Snowflake"
) -> int:
    """
    Translates a search ID or datetime to a Snowflake.

    Mostly used for audit-logs, messages, and similar API calls

    Parameters
    ----------
    entry
        The entry to translate

    Returns
    -------
        The translated

    Raises
    ------
    TypeError
        If the entry is not a datetime, int, str, or Snowflake
    """
    match entry:
        case x if isinstance(x, int):
            return x

        case x if getattr(x, "id", None):
            # This is potentially a Snowflake
            # Due to circular imports, can't 100% check it, just trust it
            return int(x.id)

        case x if isinstance(x, str):
            if not x.isdigit():
                raise TypeError("Got a string that was not a Snowflake ID")
            return int(x)

        case x if isinstance(x, datetime):
            return time_snowflake(x)

        case _:
            raise TypeError(f"Expected datetime, int, str, or Snowflake, got {type(entry)}")


def quote_path(value: object) -> str:
    """
    Percent-encode a value so it stays a single path segment of an API route.

    Parameters
    ----------
    value
        The value to place in a route, like an invite code or a webhook token

    Returns
    -------
        The value with every reserved character encoded, including `/`, `?` and `#`
    """
    return url_quote(str(value), safe="")


def unicode_name(text: str) -> str:
    """
    Get the unicode name of a string.

    Parameters
    ----------
    text
        The text to get the unicode name from

    Returns
    -------
        The unicode name of the text
    """
    try:
        return unicodedata.name(text[0]).replace(" ", "_")
    except (TypeError, ValueError, IndexError):
        return text


def oauth_url(
    client_id: "Snowflake | int",
    /,
    scope: str | None = None,
    user_install: bool = False,
    **kwargs: str
) -> str:
    """
    Get the oauth url of a user.

    Parameters
    ----------
    client_id
        Application ID to invite to the server
    scope
        Changing the scope of the oauth url, default: `bot+applications.commands`
    user_install
        Whether the bot is allowed to be installed on the user's account
    kwargs
        The query parameters to add to the url

    Returns
    -------
        The oauth url of the user
    """
    url = URL("https://discord.com/oauth2/authorize").update_query(
        client_id=int(client_id),
        scope=scope or "bot+applications.commands"
    )

    if user_install:
        url = url.update_query(interaction_type=1)

    if kwargs:
        url = url.update_query(**kwargs)

    return str(url)


def utcnow() -> datetime:
    """ Alias for `datetime.now(UTC)`. """
    return datetime.now(UTC)


def add_to_datetime(
    ts: datetime | timedelta | int
) -> datetime:
    """
    Converts different Python timestamps to a `datetime` object.

    Parameters
    ----------
    ts
        The timestamp to convert
        - `datetime`: Returns the datetime, but in UTC format
        - `timedelta`: Adds the timedelta to the current time
        - `int`: Adds seconds to the current time

    Returns
    -------
        The timestamp in UTC format

    Raises
    ------
    ValueError
        `datetime` object must be timezone aware
    TypeError
        Invalid type for timestamp provided
    """
    now = utcnow()

    match ts:
        case x if isinstance(x, datetime):
            if x.tzinfo is None:
                raise ValueError(
                    "datetime object must be timezone aware"
                )

            if x.tzinfo is UTC:
                return x

            return x.astimezone(UTC)

        case x if isinstance(x, timedelta):
            return now + x

        case x if isinstance(x, int):
            return now + timedelta(seconds=x)

        case _:
            raise TypeError(
                "Invalid type for timestamp, expected "
                f"datetime, timedelta or int, got {type(ts)} instead"
            )


def mime_type_image(image: bytes) -> str:
    """
    Get the mime type of an image.

    Parameters
    ----------
    image
        The image to get the mime type from

    Returns
    -------
        The mime type of the image

    Raises
    ------
    ValueError
        The image bytes provided is not supported sadly
    """
    match image:
        case x if x.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"

        case x if x.startswith(b"\x89\x50\x4E\x47\x0D\x0A\x1A\x0A"):
            return "image/png"

        case x if x.startswith((
            b"\x47\x49\x46\x38\x37\x61",
            b"\x47\x49\x46\x38\x39\x61"
        )):
            return "image/gif"

        case x if x.startswith(b"RIFF") and x[8:12] == b"WEBP":
            return "image/webp"

        case _:
            raise ValueError("Image bytes provided is not supported sadly")


def mime_type_audio(audio: bytes) -> str:
    """
    Get the mime type of an audio.

    Parameters
    ----------
    audio
        The audio to get the mime type from

    Returns
    -------
        The mime type of the audio

    Raises
    ------
    ValueError
        The audio bytes provided is not supported sadly
    """
    match audio:
        case x if x.startswith(b"OggS"):
            return "audio/ogg"

        case x if (
            x.startswith((b"ID3", b"\xff\xd8\xff")) or
            (x[0] == 255 and x[1] & 224 == 224)
        ):
            return "audio/mpeg"

        case _:
            raise ValueError("Audio bytes provided is not supported sadly")


def bytes_to_base64(image: File | bytes) -> str:
    """
    Convert bytes to base64.

    Parameters
    ----------
    image
        The image to convert to base64

    Returns
    -------
        The base64 of the image

    Raises
    ------
    ValueError
        The image provided is not supported sadly
    """
    if isinstance(image, File):
        image = image.data.read()
    elif isinstance(image, bytes):
        pass
    else:
        raise ValueError(
            "Attempted to parse bytes, was expecting "
            f"File or bytes, got {type(image)} instead."
        )

    return (
        f"data:{mime_type_image(image)};"
        f"base64,{b64encode(image).decode('ascii')}"
    )


def get_int(
    data: dict,
    key: str,
    *,
    default: Any | None = None  # ruff: ignore[any-type]
) -> int | None:
    """
    Get an integer from a dictionary, similar to `dict.get`.

    Parameters
    ----------
    data
        The dictionary to get the integer from
    key
        The key to get the integer from
    default
        The default value to return if the key is not found

    Returns
    -------
        The integer from the dictionary

    Raises
    ------
    ValueError
        The key returned a non-digit value
    """
    output: str | None = data.get(key)
    if output is None:
        return default
    if isinstance(output, int):
        return output

    try:
        return int(output)
    except ValueError:
        raise ValueError(f"Key {key} returned a non-digit value")


class URL:
    """
    A lightweight, immutable URL builder and parser.

    Allows reading, updating, and reconstructing URLs in a convenient way.
    Similar to yarl.URL, but implemented using Python's standard library instead.
    """

    __slots__ = ("_parsed",)

    def __init__(
        self,
        url: "str | ParseResult | URL"
    ):
        if isinstance(url, URL):
            self._parsed = url._parsed
        elif isinstance(url, ParseResult):
            self._parsed = url
        else:
            self._parsed = urlparse(str(url))

    def __str__(self) -> str:
        return self.url

    def __repr__(self) -> str:
        return f"<URL url={self!s}>"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, (URL, str)):
            return NotImplemented
        return str(self) == str(other)

    def __hash__(self) -> int:
        return hash(self.url)

    def __truediv__(self, part: str) -> "URL":
        return self.update_path(part, append=True)

    def __getitem__(self, key: str) -> str | list[str] | None:
        """ Access query parameters directly: url['v']. """
        return self.query.get(key)

    # Properties
    @property
    def url(self) -> str:
        """ The full URL as a string. """
        return urlunparse(self._parsed)

    @property
    def scheme(self) -> str:
        """ The scheme of the URL (e.g., 'https'). """
        return self._parsed.scheme

    @property
    def netloc(self) -> str:
        """ The network location part (e.g., 'user:pass@host:port'). """
        return self._parsed.netloc

    @property
    def host(self) -> str | None:
        """ The hostname (netloc without port or auth). """
        return self._parsed.hostname

    @property
    def port(self) -> int | None:
        """ The port if specified. """
        return self._parsed.port

    @property
    def path(self) -> str:
        """ The path of the URL. """
        return self._parsed.path

    @property
    def query(self) -> dict[str, str | list[str]]:
        """ The query parameters as a dictionary. """
        return {
            k: v[0] if len(v) == 1 else v
            for k, v in parse_qs(self._parsed.query, keep_blank_values=True).items()
        }

    @property
    def fragment(self) -> str:
        """ The fragment (the part after #). """
        return self._parsed.fragment

    @property
    def user(self) -> str | None:
        """ The username if specified. """
        return self._parsed.username

    @property
    def password(self) -> str | None:
        """ The password if specified. """
        return self._parsed.password

    # Path-specific Properties (Pathlib style)
    @property
    def name(self) -> str:
        """ The last part of the path (e.g., 'bar' or 'image.png'). """
        return posixpath.basename(self.path.rstrip("/"))

    @property
    def stem(self) -> str:
        """ The name without the extension (e.g., 'image'). """
        return posixpath.splitext(self.name)[0]

    @property
    def suffix(self) -> str:
        """ The file extension including the dot (e.g., '.png'). """
        return posixpath.splitext(self.name)[1]

    @property
    def parent(self) -> "URL":
        """ The URL with the last segment of the path removed. """
        new_path = posixpath.dirname(self.path.rstrip("/"))
        return self.update_path(new_path or "/")

    # Web-specific Properties
    @property
    def origin(self) -> str:
        """ Scheme + netloc (e.g., https://example.com). """
        return f"{self.scheme}://{self.netloc}"

    @property
    def request_uri(self) -> str:
        """ The path, query, and fragment (e.g., /test?v=1#hello). """
        uri = self.path
        if self._parsed.query:
            uri += f"?{self._parsed.query}"
        if self.fragment:
            uri += f"#{self.fragment}"
        return uri

    # Methods
    def human_repr(self) -> str:
        """ Return a more human-readable version of the URL. """
        return unquote(self.url)

    def join(self, path: str) -> "URL":
        """
        Resolves a relative or absolute path against the current URL.

        Parameters
        ----------
        path
            The path to join to the URL

        Returns
        -------
            The URL with the joined path
        """
        return URL(urljoin(self.url, path))

    def clear_query(self) -> "URL":
        """ Returns the URL with all query parameters removed. """
        return URL(self._parsed._replace(query=""))

    def update_user(
        self,
        username: str | None,
        password: str | None = None
    ) -> "URL":
        """
        Returns a new URL with updated credentials.

        Parameters
        ----------
        username
            The new username, or None to remove credentials
        password
            The new password, or None to omit password

        Returns
        -------
            The URL with updated credentials
        """
        host = self._parsed.hostname or ""
        port = f":{self._parsed.port}" if self._parsed.port else ""

        if username is None:
            new_netloc = f"{host}{port}"
        else:
            auth = username
            if password:
                auth += f":{password}"
            new_netloc = f"{auth}@{host}{port}"

        return URL(self._parsed._replace(netloc=new_netloc))

    def update_query(
        self,
        **params: Any | list[Any] | tuple[Any, ...] | None  # ruff: ignore[any-type]
    ) -> "URL":
        """
        Updates query parameters to the URL.

        Parameters
        ----------
        params
            The query parameters to update in the URL
            Use `None` to remove a query parameter

        Returns
        -------
            The URL with the query parameters updated
        """
        q = parse_qs(self._parsed.query, keep_blank_values=True)

        for key, val in params.items():
            if val is None:
                q.pop(key, None)
            elif isinstance(val, (list, tuple)):
                q[key] = [str(x) for x in val]
            else:
                q[key] = [str(val)]

        new_query = urlencode(q, doseq=True)
        return URL(self._parsed._replace(query=new_query))

    def update_path(
        self,
        path: str,
        *,
        append: bool = False,
        ensure_leading_slash: bool = True
    ) -> "URL":
        """
        Replace or append to the path.

        Parameters
        ----------
        path
            The path to set or append to the URL
        append
            Whether to append the path to the existing path or replace it
        ensure_leading_slash
            Whether to ensure the resulting path starts with a leading slash

        Returns
        -------
            The URL with the new path
        """
        if append:
            base = self._parsed.path or "/"
            new_path = posixpath.join(base, path.lstrip("/"))
        else:
            new_path = path

        if ensure_leading_slash and not new_path.startswith("/"):
            new_path = "/" + new_path

        return URL(self._parsed._replace(path=new_path))

    def update_fragment(self, fragment: str | None) -> "URL":
        """
        Updates fragment to the URL.

        Parameters
        ----------
        fragment
            The fragment to add to the URL

        Returns
        -------
            The URL with the fragment added
        """
        return URL(self._parsed._replace(fragment=(fragment or "")))

    def update_scheme(self, scheme: str) -> "URL":
        """
        Updates scheme to the URL.

        Parameters
        ----------
        scheme
            The scheme to update in the URL

        Returns
        -------
            The URL with the scheme updated
        """
        return URL(self._parsed._replace(scheme=scheme))

    def update_netloc(self, netloc: str) -> "URL":
        """
        Updates netloc to the URL.

        Parameters
        ----------
        netloc
            The netloc to update in the URL

        Returns
        -------
            The URL with the netloc updated
        """
        return URL(self._parsed._replace(netloc=netloc))


class DiscordTimestamp:
    """
    A class to represent a Discord timestamp.

    This takes a datetime, int or timedelta and
    converts it to a Discord timestamp.
    """

    __slots__ = ("_ts",)

    def __init__(self, ts: int | datetime | timedelta):
        self._ts = ts
        if isinstance(ts, datetime):
            self._ts = int(ts.timestamp())
        elif isinstance(ts, timedelta):
            self._ts = int((utcnow() + ts).timestamp())

        if not isinstance(self._ts, int):
            raise TypeError("ts must be an int, datetime or timedelta")

    def __str__(self) -> str:
        return self.default

    def __int__(self) -> int:
        if not isinstance(self._ts, int):
            raise TypeError("ts somehow manged to be a non-int")

        return self._ts

    def __repr__(self) -> str:
        return f"<DiscordTimestamp ts={self._ts}>"

    def _fmt(self, fmt: str | None = None) -> str:
        """
        Returns the timestamp in a specified format.

        Mostly used internally, but can be used externally I guess..?

        Parameters
        ----------
        fmt
            The format to return the timestamp in

        Returns
        -------
            The timestamp in the specified format for Discord
        """
        if fmt is None:
            return f"<t:{self._ts}>"
        return f"<t:{self._ts}:{fmt}>"

    @property
    def default(self) -> str:
        """ Returned format: 31. January 2000 16:01. """
        return self._fmt()

    @property
    def short_time(self) -> str:
        """ Returned format: 16:01. """
        return self._fmt("t")

    @property
    def long_time(self) -> str:
        """ Returned format: 16:01:02. """
        return self._fmt("T")

    @property
    def short_date(self) -> str:
        """ Returned format: 31/01/2000. """
        return self._fmt("d")

    @property
    def long_date(self) -> str:
        """ Returned format: 31. January 2000. """
        return self._fmt("D")

    @property
    def short_date_time(self) -> str:
        """ Returned format: 31. January 2000 16:01. """
        return self._fmt("f")

    @property
    def long_date_time(self) -> str:
        """ Returned format: Monday 31. January 2000 16:01. """
        return self._fmt("F")

    @property
    def relative_time(self) -> str:
        """ 21 years ago. """
        return self._fmt("R")


if TYPE_CHECKING:
    # Type checkers only understand sentinels from here (pyright only knows the capitalised name)
    from typing_extensions import Sentinel as sentinel  # noqa: N813
elif sys.version_info >= (3, 15):
    sentinel = builtins.sentinel
else:
    class sentinel:  # noqa: N801
        """
        A unique marker value, a small runtime version of PEP 661's `sentinel`.

        Python 3.15 has this built-in, and type checkers read the
        `typing_extensions` version above, so only the runtime part lives here.
        """

        __slots__ = ("_name", "_repr")

        def __init__(self, name: str, /, *, repr: str | None = None) -> None:  # noqa: A002
            self._name = name
            self._repr = repr if repr is not None else name

        def __init_subclass__(cls) -> None:
            raise TypeError("sentinel cannot be subclassed")

        def __repr__(self) -> str:
            return self._repr

        def __reduce__(self) -> str:
            # Pickles as a reference to the module level name, keeping it a singleton
            return self._name

        def __copy__(self) -> Self:
            return self

        def __deepcopy__(self, memo: dict) -> Self:
            return self

        def __or__(self, other: Any) -> Any:  # noqa: ANN401
            return Union[self, other]  # noqa: UP007, `self | other` would call this again

        def __ror__(self, other: Any) -> Any:  # noqa: ANN401
            return Union[other, self]  # noqa: UP007


MISSING = sentinel("MISSING", repr="<MISSING>")
"""
Marks an argument that was not given, to tell it apart from `None`.

Use it in type hints as well, e.g. `name: str | MISSING | None = MISSING`.
"""


class NamedCallable(Protocol):
    """
    Any callable that has a `__name__`, such as a function, coroutine function or bound method.

    Used where the library reads the name, so things like `functools.partial` are rejected.
    """

    @property
    def __name__(self) -> str: ...  # noqa: PLW3201, the attribute every function has

    def __call__(self, *args: Any, **kwargs: Any) -> Any: ...  # noqa: ANN401, D102


if sys.version_info >= (3, 13):
    from warnings import deprecated
elif TYPE_CHECKING:
    from typing_extensions import deprecated
else:
    def deprecated(
        message: str,
        /,
        *,
        category: type[Warning] | None = DeprecationWarning,
        stacklevel: int = 1
    ) -> Callable[[Callable], Callable]:
        """
        A small runtime version of `warnings.deprecated` (PEP 702), which is built-in from 3.13.

        Type checkers read the `typing_extensions` version above,
        so only the runtime warning lives here.
        """
        def decorator(func: Callable) -> Callable:
            if category is None:
                func.__deprecated__ = message
                return func

            if inspect.iscoroutinefunction(func):
                @functools.wraps(func)
                async def async_wrapper(*args: object, **kwargs: object) -> Any:  # noqa: ANN401
                    warnings.warn(message, category=category, stacklevel=stacklevel + 1)
                    return await func(*args, **kwargs)

                async_wrapper.__deprecated__ = message
                return async_wrapper

            @functools.wraps(func)
            def wrapper(*args: object, **kwargs: object) -> Any:  # noqa: ANN401
                warnings.warn(message, category=category, stacklevel=stacklevel + 1)
                return func(*args, **kwargs)

            wrapper.__deprecated__ = message
            return wrapper

        return decorator


class CustomFormatter(logging.Formatter):
    """
    A custom logging formatter that adds colors and prefixes to log messages.

    It has hardcoded colours to avoid adding a dependency just for this (such as colorama or similar).

    In order to use this logger, do the following:

    .. code-block:: python

        import logging
        _log = logging.getLogger("discord_http")
        # And now you can use _log.debug, _log.info, etc. and it will be formatted with the CustomFormatter
    """
    reset = "\x1b[0m"

    # Normal colours
    white = "\x1b[38;21m"
    grey = "\x1b[38;5;240m"
    blue = "\x1b[38;5;39m"
    yellow = "\x1b[38;5;226m"
    red = "\x1b[38;5;196m"
    bold_red = "\x1b[31;1m"

    # Light colours
    light_white = "\x1b[38;5;250m"
    light_grey = "\x1b[38;5;244m"
    light_blue = "\x1b[38;5;75m"
    light_yellow = "\x1b[38;5;229m"
    light_red = "\x1b[38;5;203m"
    light_bold_red = "\x1b[38;5;197m"

    def __init__(self, datefmt: str | None = None):
        super().__init__()
        self._datefmt = datefmt

        self._formatters: dict[int, logging.Formatter] = {
            logging.DEBUG: self._make_formatter("DEBUG", self.grey, self.light_grey),
            logging.INFO: self._make_formatter("INFO", self.blue, self.light_blue),
            logging.WARNING: self._make_formatter("WARN", self.yellow, self.light_yellow),
            logging.ERROR: self._make_formatter("ERROR", self.red, self.light_red),
            logging.CRITICAL: self._make_formatter("CRIT", self.bold_red, self.light_bold_red),
        }
        self._default_formatter = self._make_formatter("OTHER", self.white, self.light_white)

    def _prefix_fmt(
        self,
        name: str,
        primary: str,
        secondary: str
    ) -> str:
        # Cut name if longer than 5 characters
        # If shorter, right-justify it to 5 characters
        name = name[:5].rjust(5)

        return (
            f"{secondary}[ {primary}{name}{self.reset} "
            f"{secondary}]{self.reset}"
        )

    def _make_formatter(self, name: str, primary: str, secondary: str) -> logging.Formatter:
        prefix = self._prefix_fmt(name, primary, secondary)
        return logging.Formatter(
            f"{prefix} {self.grey}%(asctime)s.%(msecs)03d{self.reset} "
            f"%(message)s{self.reset}",
            datefmt=self._datefmt
        )

    def format(self, record: logging.LogRecord) -> str:
        """ Format the log. """
        formatter = self._formatters.get(record.levelno, self._default_formatter)
        return formatter.format(record)


def setup_logger(
    *,
    level: int = logging.INFO
) -> None:
    """
    Setup the logger.

    Parameters
    ----------
    level
        The level of the logger
    """
    lib, _, _ = __name__.partition(".")
    logger = logging.getLogger(lib)

    for existing in logger.handlers[:]:
        if isinstance(existing, logging.StreamHandler) and isinstance(existing.formatter, CustomFormatter):
            logger.removeHandler(existing)

    handler = logging.StreamHandler(sys.stdout)
    formatter = CustomFormatter(datefmt="%Y-%m-%d %H:%M:%S")

    handler.setFormatter(formatter)
    logger.setLevel(level)
    logger.addHandler(handler)
