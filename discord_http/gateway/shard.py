import asyncio
import attr
import logging
import orjson
import sys
import time
import zlib

from aiohttp import WSMsgType, ClientError, ClientWebSocketResponse, ClientSession
from aiohttp.client_ws import DEFAULT_WS_CLIENT_TIMEOUT
from collections.abc import Callable
from datetime import datetime, UTC
from typing import Any, TYPE_CHECKING, overload, Literal

from .. import utils
from ..utils import Snowflake

from .enums import PayloadType, ShardCloseType
from .flags import GatewayCacheFlags, GatewayCapabilities, Intents
from .object import PlayingStatus
from .parser import Parser, GuildMembersChunk

if TYPE_CHECKING:
    from ..client import Client
    from ..guild import Guild, PartialGuild
    from ..member import Member

DEFAULT_GATEWAY = utils.URL("wss://gateway.discord.gg/")
_WS_TIMEOUT = attr.evolve(DEFAULT_WS_CLIENT_TIMEOUT, ws_close=30.0)
_log = logging.getLogger("discord_http")

__all__ = (
    "Shard",
    "ShardEventPayload",
)


class ShardEventPayload:
    """ Represents the payload for shard events. """

    __slots__ = (
        "close_type",
        "exception",
        "id",
        "reason",
        "shard",
    )

    def __init__(
        self,
        shard: "Shard",
        *,
        reason: str | None = None,
        exception: Exception | None = None,
        close_type: ShardCloseType | None = None,
    ):
        self.id: int = shard.shard_id
        """ The ID of the shard that the event is related to. """

        self.shard: "Shard" = shard
        """ The shard that the event is related to. """

        self.reason: str | None = reason
        """ The reason for the event, if any. """

        self.exception: Exception | None = exception
        """ The exception that caused the event, if any. """

        self.close_type: ShardCloseType | None = close_type
        """ The type of close that caused the event, if any. """

    def __repr__(self) -> str:
        return f"<ShardEventPayload id={self.id} shard={self.shard} reason={self.reason}>"

    def is_dead(self) -> bool:
        """ Whether the shard is crashed or not. """
        return self.close_type == ShardCloseType.hard_crash

    def reconnect(self) -> None:
        """ Attempt to reconnect the shard. """
        if self.shard._connection is not None and not self.shard._connection.done():
            self.shard._connection.cancel()

        _log.debug(f"Shard {self.shard.shard_id} reconnecting")
        self.shard.connect()


class GatewayRatelimiter:
    """ Represents the ratelimiter for the gateway. """
    __slots__ = (
        "lock",
        "max",
        "per",
        "remaining",
        "shard_id",
        "window",
    )

    def __init__(
        self,
        shard_id: int,
        count: int = 110,
        per: float = 60.0
    ) -> None:
        self.shard_id: int = shard_id
        """ The ID of the shard that the ratelimiter is for. """

        self.max: int = count
        """ The maximum number of messages that can be sent in the current window. """

        self.remaining: int = count
        """ The number of messages remaining in the current window. """

        self.window: float = 0.0
        """ The start time of the current window. """

        self.per: float = per
        """ The length of the window in seconds. """

        self.lock: asyncio.Lock = asyncio.Lock()
        """ The lock for the ratelimiter, used to block when the ratelimit is hit. """

    def reset(self) -> None:
        """ Resets the ratelimiter. """
        self.remaining = self.max
        self.window = 0.0

    def is_ratelimited(self) -> bool:
        """ Returns whether the shard is currently ratelimited. """
        current = time.monotonic()
        if current > self.window + self.per:
            return False
        return self.remaining == 0

    def get_delay(self) -> float:
        """ Returns the number of seconds to wait before the next send, or 0.0 if not ratelimited. """
        current = time.monotonic()

        # Reset the window if the period has passed
        if current > self.window + self.per:
            self.remaining = self.max
            self.window = current

        if self.remaining > 0:
            self.remaining -= 1
            return 0.0

        # Return how much time is left until the window resets
        return self.per - (current - self.window)

    async def block(self) -> None:
        """ Acquires the lock and sleeps if the shard is ratelimited. """
        async with self.lock:
            if retry_after := self.get_delay():
                _log.warning(
                    "WebSocket ratelimit hit on ShardID "
                    f"{self.shard_id}, waiting {retry_after:.2f}s..."
                )
                await asyncio.sleep(retry_after)
                _log.info(f"WebSocket ratelimit released on ShardID {self.shard_id}")


class Status:
    """ Represents the status of a shard. """
    __slots__ = (
        "_last_ack",
        "_last_heartbeat",
        "_last_recv",
        "_last_send",
        "gateway",
        "latency",
        "sequence",
        "session_id",
        "shard_id",
    )

    def __init__(self, shard_id: int):
        self.shard_id: int = shard_id
        """ The ID of the shard. """

        self.sequence: int | None = None
        """ The last sequence number received from the gateway, if any. """

        self.session_id: str | None = None
        """ The session ID of the shard, if any. """

        self.gateway: utils.URL = DEFAULT_GATEWAY
        """ The gateway URL for the shard. """

        self.latency: float = float("inf")
        """ Seconds between the last heartbeat and its acknowledgement, infinite before the first one. """

        now = time.perf_counter()
        self._last_ack: float = now
        self._last_send: float = now
        self._last_recv: float = now
        self._last_heartbeat: float | None = None

    @property
    def ping(self) -> float:
        """ Same as `latency`, but 0.0 if not connected or no heartbeat has been acknowledged yet. """
        if not self.can_resume() or self.latency == float("inf"):
            return 0.0
        return self.latency

    def reset(self) -> None:
        """ Resets the shard status, clearing the session and sequence. """
        self.sequence = None
        self.session_id = None
        self.gateway = DEFAULT_GATEWAY

        self.latency = float("inf")

        now = time.perf_counter()
        self._last_ack = now
        self._last_send = now
        self._last_recv = now
        self._last_heartbeat = None

    def can_resume(self) -> bool:
        """ Returns whether the shard can resume its session. """
        return self.session_id is not None

    def is_zombied(self) -> bool:
        """ Returns whether the last heartbeat we sent was never acknowledged. """
        if self._last_heartbeat is None:
            return False
        return self._last_ack < self._last_heartbeat

    def next_heartbeat_in(self, interval: float) -> float:
        """
        Returns the number of seconds until the next heartbeat is due, 0.0 or less if it already is.

        Parameters
        ----------
        interval
            The heartbeat interval in seconds
        """
        if self._last_heartbeat is None:
            return 0.0
        return interval - (time.perf_counter() - self._last_heartbeat)

    def reset_heartbeat(self) -> None:
        """ Clears heartbeat/ack tracking, used when a new physical connection is established. """
        now = time.perf_counter()
        self._last_ack = now
        self._last_heartbeat = None

    def update_sequence(self, sequence: int) -> None:
        """ Updates the last received sequence number. """
        self.sequence = sequence

    def update_ready_data(self, data: dict | None) -> None:
        """ Updates the session ID and resume gateway URL from a READY payload. """
        if data is None:
            # This should never really happen
            return

        self.session_id = data["session_id"]
        self.gateway = utils.URL(data["resume_gateway_url"])

    def get_payload(self) -> dict:
        """ Returns the heartbeat payload to send to the gateway. """
        return {
            "op": int(PayloadType.heartbeat),
            "d": self.sequence
        }

    def update_send(self) -> None:
        """ Records the current time as the last send timestamp. """
        self._last_send = time.perf_counter()

    def update_heartbeat(self) -> None:
        """ Records the current time as the last heartbeat timestamp. """
        self._last_heartbeat = time.perf_counter()

    def tick(self) -> None:
        """ Records the current time as the last receive timestamp. """
        self._last_recv = time.perf_counter()

    def ack(
        self,
        *,
        ignore_warning: bool = False
    ) -> None:
        """
        Acknowledges the heartbeat.

        Parameters
        ----------
        ignore_warning
            Whether to ignore the warning or not
            (This is only used before the shard is ready)
            ((If I find a way to fix it, I will remove this))
        """
        ack_time = time.perf_counter()
        self._last_ack = ack_time

        if self._last_heartbeat is None:
            return

        self.latency = ack_time - self._last_heartbeat

        if (
            self.latency > 10 and
            not ignore_warning
        ):
            _log.warning(f"Shard {self.shard_id} latency is {self.latency:.2f}s behind")


class Shard:
    """ Represents a shard for the gateway. """
    def __init__(
        self,
        bot: "Client",
        intents: Intents | None,
        shard_id: int,
        *,
        api_version: int,
        cache_flags: GatewayCacheFlags | None = None,
        shard_count: int | None = None,
        debug_events: bool = False,
    ):
        self.bot: "Client" = bot
        """ The bot instance that the shard belongs to. """

        self.intents: Intents = intents or Intents.none()
        """ The intents that the shard is using, or `None` if not specified. """

        self.capabilities: GatewayCapabilities | None = bot.gateway_capabilities
        """ The opt-in Gateway capabilities bitfield to send in the Identify payload, if any. """

        self.cache_flags: GatewayCacheFlags | None = cache_flags
        """ The cache flags that the shard is using, or `None` if not specified. """

        self.api_version: int = api_version
        """ The API version that the shard is using. """

        self.shard_id: int = shard_id
        """ The ID of the shard. """

        self.shard_count: int | None = shard_count
        """ The total number of shards, or `None` if not specified. """

        self.debug_events: bool = debug_events
        """ Whether to debug events or not. """

        self.ws: ClientWebSocketResponse | None = None
        """ The websocket connection for the shard, if any. """

        session = self.bot.state.http.session
        if session is None:
            raise RuntimeError("The HTTP session has to be created before any shard is made")

        self.session: ClientSession = session
        """ The HTTP session for the shard. """

        self.parser: Parser = Parser(bot)
        """ The parser for the shard. """

        self.status: Status = Status(shard_id)
        """ The status of the shard. """

        self.playing_status: PlayingStatus | None = bot.playing_status
        """ The playing status of the shard, if any. """

        self._ready: asyncio.Event = asyncio.Event()
        self._identified: asyncio.Event = asyncio.Event()
        self._ready_task: asyncio.Task | None = None
        self._guild_ready_timeout: float = float(bot.guild_ready_timeout)
        self._expected_guild_count: int = 0
        self._guild_create_queue: "asyncio.Queue[tuple[Guild | PartialGuild, str]]" = asyncio.Queue()
        self._ratelimiter: GatewayRatelimiter = GatewayRatelimiter(shard_id)

        self._connection = None
        self._should_kill = False
        self._reconnect_attempts: int = 0
        # Stays set across reconnects, unlike `_identified`. Until the first READY
        # the launcher owns retrying, after it the shard has to look after itself
        self._was_ready: bool = False
        self._replaying: bool = False

        self._buffer: bytearray = bytearray()
        self._zlib: zlib._Decompress = zlib.decompressobj()

        self._heartbeat_interval: float = 41_250 / 1000  # 41.25 seconds
        self._close_code: int | None = None
        self._last_activity_ts: float = time.time()

        self._parser_cache = {}
        self._special_handlers: dict[str, tuple[Callable, bool]] = {
            "GUILD_CREATE": (self._parse_guild_create, True),
            "GUILD_DELETE": (self._parse_guild_delete, False),
            "GUILD_MEMBERS_CHUNK": (self._parse_guild_members_chunk, True),
            "VOICE_STATE_UPDATE": (self._parse_voice_state_update, False),
            "VOICE_SERVER_UPDATE": (self._parse_voice_server_update, False),
            "INTERACTION_CREATE": (self._parse_interaction_create, False),
        }

    @property
    def _last_activity(self) -> datetime:
        """ When the shard last sent or received anything, only built into a datetime when asked for. """
        return datetime.fromtimestamp(self._last_activity_ts, tz=UTC)

    @property
    def url(self) -> str:
        """ The websocket url for the client. """
        if not isinstance(self.api_version, int):
            raise TypeError("api_version must be of type int")

        return str(self.status.gateway.update_query(
            v=self.api_version,
            encoding="json",
            compress="zlib-stream"
        ))

    def _reset_buffer(self) -> None:
        self._buffer = bytearray()
        self._zlib = zlib.decompressobj()

    def _reset_instance(self) -> None:
        self._reset_buffer()
        self.status.reset()

        self._close_code = None
        self._ready.clear()
        self._identified.clear()
        self._expected_guild_count = 0
        self._guild_create_queue = asyncio.Queue()
        self._replaying = False

        if self._ready_task is not None and not self._ready_task.done():
            self._ready_task.cancel()
            self._ready_task = None

        for chunk_request in self.parser._chunk_requests.values():
            chunk_request.fail(
                ConnectionResetError("Shard connection was reset while waiting for a member chunk")
            )

        self.parser._chunk_requests.clear()

    def _is_fatal_close(self) -> bool:
        """ Check if the close code is completely unrecoverable. """
        code = self._close_code or (self.ws.close_code if self.ws else None)
        # 4004: Authentication failed
        # 4010: Invalid shard
        # 4011: Sharding required
        # 4012: Invalid API version
        # 4013: Invalid intent(s)
        # 4014: Disallowed intent(s)
        return code in (4004, 4010, 4011, 4012, 4013, 4014)

    def _can_handle_close(self) -> bool:
        if self._is_fatal_close():
            return False

        code = self._close_code or (self.ws.close_code if self.ws else None)
        return code != 1000

    def _was_normal_close(self) -> bool:
        code = self._close_code or self.ws.close_code
        return code == 1000

    async def send_message(
        self,
        message: dict | PayloadType,
        *,
        ratelimit: bool = False
    ) -> None:
        """
        Sends a message to the websocket.

        Parameters
        ----------
        message
            The message to send to the websocket
        ratelimit
            Whether to ratelimit the message or not
        """
        if isinstance(message, PayloadType):
            message = self.payload(message)

        if not isinstance(message, dict):
            raise TypeError("message must be of type dict")

        if ratelimit:
            await self._ratelimiter.block()

        # IDENTIFY and RESUME carry the bot token, keep it out of the logs and
        # away from debug listeners, which mostly exist to print what they get
        has_token = message.get("op") in (PayloadType.identify, PayloadType.resume)

        if self.debug_events:
            visible = message
            if has_token and isinstance(message.get("d"), dict):
                visible = {**message, "d": {**message["d"], "token": "[redacted]"}}
            self.bot.dispatch("raw_socket_sent", visible)

        if has_token:
            _log.debug(f"Sending message: op {message['op']} (token redacted)")
        else:
            _log.debug(f"Sending message: {message}")

        await self.ws.send_json(message)

        self.status.update_send()
        self._last_activity_ts = time.time()

    async def close(
        self,
        code: int | None = 1000,
        *,
        kill: bool = False
    ) -> None:
        """
        Closes the websocket for good, or forcefully.

        Parameters
        ----------
        code
            The close code to use
        kill
            Whether to kill the shard and never reconnect instance
        """
        code = code or 1000
        self._close_code = code
        self._should_kill = kill
        try:
            if self.ws is not None:
                await self.ws.close(code=code)
        finally:
            # It might be asleep between reconnects, closing a dead socket won't stop that
            if (
                kill and
                self._connection is not None and
                self._connection is not asyncio.current_task()
            ):
                self._connection.cancel()

    async def received_message(self, raw_msg: str | bytes) -> None:
        """
        Handling the recieved data from the websocket.

        Parameters
        ----------
        raw_msg
            The message to receive
        """
        self._last_activity_ts = time.time()

        if type(raw_msg) is bytes:
            # Discord's zlib-stream suffix
            if not raw_msg.endswith(b"\x00\x00\xff\xff"):
                self._buffer.extend(raw_msg)
                return

            if self._buffer:
                self._buffer.extend(raw_msg)
                decompressed_bytes = self._zlib.decompress(self._buffer)
                self._buffer = bytearray()
            else:
                # Common case, whole payload in one frame, skip copying it into the buffer
                decompressed_bytes = self._zlib.decompress(raw_msg)

            msg: dict = orjson.loads(decompressed_bytes)

            # There has been times it keeps in memory
            # Thanks Python, very cool...
            del decompressed_bytes
        else:
            msg: dict = orjson.loads(raw_msg)

        op = PayloadType(msg.get("op"))
        data = msg.get("d")
        if (seq := msg.get("s")) is not None:
            self.status.update_sequence(seq)

        self.status.tick()

        if event := msg.get("t"):
            await self.on_event(event, msg)

        if op != PayloadType.dispatch:
            match op:
                case PayloadType.reconnect:
                    _log.debug(f"Shard {self.shard_id} got requrested to reconnect")
                    await self.close(code=1013)  # 1013 = Try again later

                case PayloadType.heartbeat_ack:
                    self.status.ack(
                        ignore_warning=not self._ready.is_set()
                    )
                    _log.debug(f"Shard {self.shard_id} heartbeat ACK")

                case PayloadType.heartbeat:
                    _log.debug(f"Shard {self.shard_id} heartbeat from event-case")
                    await self.send_message(PayloadType.heartbeat)

                case PayloadType.hello:
                    self._heartbeat_interval = (
                        int(data["heartbeat_interval"]) / 1000
                    )

                    if self.status.can_resume():
                        _log.debug(f"Shard {self.shard_id} resuming session")
                        self._replaying = True
                        await self.send_message(PayloadType.resume)

                    else:
                        _log.debug(f"Shard {self.shard_id} identifying...")
                        if self.bot.gateway is not None:
                            self.bot.gateway._mark_identify(self.shard_id)
                        await self.send_message(PayloadType.identify)

                case PayloadType.invalidate_session:
                    if data is True:
                        # Session is still resumable, keep session_id/sequence intact
                        _log.warning(f"Shard {self.shard_id} session invalidated, will attempt to resume")
                    else:
                        # Session is no longer resumable, must identify fresh
                        _log.warning(f"Shard {self.shard_id} session invalidated, resetting instance")
                        self._reset_instance()

                    _log.debug(f"Shard {self.shard_id} invalidation data: {msg}")

                    await self.close(code=4000)

                case _:
                    pass  # Not handled, pass for now

            return  # In the end, we don't need to process anymore

        match event:
            case "READY":
                self._replaying = False
                self.status.update_sequence(msg["s"])
                self.status.update_ready_data(data)
                guilds = data.get("guilds") or []
                self._forget_missing_guilds({int(g["id"]) for g in guilds})
                self._expected_guild_count = len(guilds)
                self._identified.set()
                self._was_ready = True
                self._reconnect_attempts = 0

                if self._ready_task is not None and not self._ready_task.done():
                    self._ready_task.cancel()

                self._ready_task = asyncio.create_task(
                    self._delay_ready(),
                    name=f"discord.http/gateway/shard-{self.shard_id}/delay_ready"
                )

            case "RESUMED":
                self._replaying = False
                self._reconnect_attempts = 0

                if self.bot.has_any_dispatch("shard_resumed"):
                    self.bot.dispatch(
                        "shard_resumed",
                        ShardEventPayload(
                            shard=self,
                            reason=f"Shard {self.shard_id} resumed from gateway."
                        )
                    )
                else:
                    _log.info(f"Shard {self.shard_id} resumed")

            case _:
                pass

    async def send_guild_members_chunk(
        self,
        guild_id: Snowflake | int,
        *,
        query: str | None = None,
        limit: int = 0,
        presences: bool = False,
        user_ids: list[Snowflake | int] | None = None,
        nonce: str | None = None
    ) -> None:
        """
        Sends a guild members chunk.

        Parameters
        ----------
        guild_id
            The guild id to send the chunk to
        query
            What to query for, by default None
        limit
            The limit of members to fetch, by default 0
        presences
            If to fetch presences, by default False
        user_ids
            UserIDs to find, by default None
        nonce
            The nonce to use, by default None
        """
        payload: dict[str, str | int | list[str]] = {
            "guild_id": str(guild_id)
        }

        if user_ids:
            payload["user_ids"] = [str(int(g)) for g in user_ids]
        else:
            payload["query"] = str(query or "")
            payload["limit"] = int(limit)

        if presences:
            payload["presences"] = True

        if nonce is not None:
            nonce_ = str(nonce)
            if len(nonce_) > 32:
                _log.warning("Nonce is probably too long, it might be ignored by Discord")

            payload["nonce"] = nonce_

        await self.send_message(
            {"op": int(PayloadType.request_guild_members), "d": payload},
            ratelimit=True
        )

    async def query_members(
        self,
        guild_id: Snowflake | int,
        *,
        query: str | None = None,
        limit: int = 0,
        presences: bool = False,
        user_ids: list[Snowflake | int] | None = None
    ) -> list["Member"]:
        """
        Query members.

        Parameters
        ----------
        guild_id
            The guild id to query
        query
            The query to use, by default None
        limit
            The limit of members to fetch, by default 0
        presences
            If to fetch presences, by default False
        user_ids
            UserIDs to find, by default None

        Returns
        -------
            The members found
        """
        chunker = GuildMembersChunk(state=self.bot.state, guild_id=int(guild_id))
        self.parser._chunk_requests[chunker.nonce] = chunker

        try:
            await self.send_guild_members_chunk(
                guild_id=guild_id,
                query=query,
                limit=limit,
                presences=presences,
                user_ids=user_ids,
                nonce=chunker.nonce
            )

            try:
                return await asyncio.wait_for(chunker.wait(), timeout=30.0)
            except TimeoutError:
                _log.warning(
                    "Timed out while waiting for guild members chunk "
                    f"(guild_id={guild_id}, query={query}, limit={limit})"
                )
                raise
        finally:
            self.parser._chunk_requests.pop(chunker.nonce, None)

    @overload
    async def chunk_guild(
        self,
        guild_id: Snowflake | int,
        *,
        wait: bool = False,
        timeout: float | None = None
    ) -> asyncio.Future[list["Member"]]:
        ...

    @overload
    async def chunk_guild(
        self,
        guild_id: Snowflake | int,
        *,
        wait: bool = True,
        timeout: float | None = None
    ) -> list["Member"]:
        ...

    async def chunk_guild(
        self,
        guild_id: Snowflake | int,
        *,
        wait: bool = True,
        timeout: float | None = None
    ) -> list["Member"] | asyncio.Future[list["Member"]]:
        """
        Chunks the guild.

        Parameters
        ----------
        guild_id
            The guild id to chunk
        wait
            Whether to wait for the chunk to be ready or not
        timeout
            How many seconds Discord gets to send every member,
            by default 30 seconds or more depending on the size of the guild

        Returns
        -------
            The chunk of members

        Raises
        ------
        TimeoutError
            If Discord did not send every member in time, raised by the future if `wait` is `False`
        """
        chunker = GuildMembersChunk(
            state=self.bot.state, guild_id=int(guild_id),
            cache=True, collect=False
        )
        requests = self.parser._chunk_requests
        requests[chunker.nonce] = chunker

        if timeout is None:
            guild = self.bot.cache.get_guild(int(guild_id))
            timeout = max(30.0, self._chunk_timeout(guild) if guild else 0.0)

        try:
            await self.send_guild_members_chunk(
                guild_id=guild_id,
                query="",
                limit=0,
                nonce=chunker.nonce
            )
        except BaseException:
            requests.pop(chunker.nonce, None)
            raise

        if wait:
            try:
                return await asyncio.wait_for(chunker.wait(), timeout=timeout)
            except TimeoutError:
                _log.warning(f"Timed out while waiting for guild members chunk (guild_id={int(guild_id)})")
                raise
            finally:
                requests.pop(chunker.nonce, None)

        future = chunker.get_future()
        timer = self.bot.loop.call_later(
            timeout, chunker.fail,
            TimeoutError(f"Timed out while waiting for guild members chunk (guild_id={int(guild_id)})")
        )

        def _forget(done: asyncio.Future) -> None:
            timer.cancel()
            requests.pop(chunker.nonce, None)
            if not done.cancelled():
                done.exception()  # Or asyncio complains about it never being retrieved

        future.add_done_callback(_forget)
        return future

    def _dispatch_close_reason(
        self,
        reason: str,
        close_type: ShardCloseType,
        *,
        exception: Exception | None = None,
    ) -> None:
        if self.bot.has_any_dispatch("shard_closed"):
            payload = ShardEventPayload(
                shard=self,
                reason=reason,
                exception=exception,
                close_type=close_type
            )
            self.bot.dispatch("shard_closed", payload)
        else:
            _log.warning(reason)

    async def _socket_manager(self, *, paced: bool = False) -> None:
        try:
            if not paced and not self.status.can_resume() and self.bot.gateway is not None:
                await self.bot.gateway._wait_to_identify(self.shard_id)

            keep_waiting: bool = True
            self._reset_buffer()
            self._ratelimiter.reset()

            async with self.session.ws_connect(
                self.url,
                max_msg_size=0,
                timeout=_WS_TIMEOUT,
                headers={"User-Agent": self.bot.state._default_headers["User-Agent"]},
                autoclose=False,
                compress=0,
            ) as ws:
                self.ws = ws
                self._close_code = None
                self.status.reset_heartbeat()

                try:
                    while keep_waiting:
                        if self.status.next_heartbeat_in(self._heartbeat_interval) <= 0:
                            if self.status.is_zombied():
                                raise ConnectionAbortedError(
                                    f"Shard {self.shard_id} did not receive a heartbeat ACK, connection is zombied"
                                )

                            _log.debug(f"Shard {self.shard_id} sending heartbeat")
                            await self.send_message(PayloadType.heartbeat)

                        try:
                            # aiohttp reads a timeout of 0 as "wait forever", because why not
                            evt = await self.ws.receive(timeout=max(
                                self.status.next_heartbeat_in(self._heartbeat_interval), 0.01
                            ))

                        except TimeoutError:
                            continue

                        except asyncio.CancelledError:
                            await self.ws.ping()
                            raise

                        else:
                            match evt.type:
                                case WSMsgType.TEXT | WSMsgType.BINARY:
                                    await self.received_message(evt.data)

                                case WSMsgType.CLOSE | WSMsgType.CLOSED | WSMsgType.CLOSING:
                                    if evt.data is not None:
                                        self._close_code = evt.data
                                    raise ConnectionAbortedError(
                                        f"Shard {self.shard_id} received close frame with code {evt.data}"
                                    )

                                case WSMsgType.ERROR:
                                    raise ConnectionError(f"Shard {self.shard_id} received websocket error: {evt.data}")

                except Exception as e:
                    keep_waiting = False

                    if self._should_kill is True:
                        # Library is shutting down, custom close was called
                        _log.debug(f"Shard {self.shard_id} received a kill signal, shutting down")
                        return

                    if self._is_fatal_close():
                        # Fatal close code received, do not attempt to reconnect, just shutdown the shard
                        self._dispatch_close_reason(
                            f"Shard {self.shard_id} received fatal close code {self._close_code}, shutting down.",
                            ShardCloseType.hard_crash,
                            exception=e
                        )
                        return

                    _log.debug(f"Shard {self.shard_id} error", exc_info=e)

                    if self._close_code is None:
                        self._close_code = ws.close_code or 4000

                    # aiohttp would say goodbye with 1000, and then Discord throws the whole session away
                    try:
                        await asyncio.wait_for(ws.close(code=4000), timeout=1.0)
                    except Exception as close_error:
                        _log.debug(f"Shard {self.shard_id} did not close cleanly", exc_info=close_error)

                    if self._can_handle_close():
                        self._reset_buffer()
                        self._dispatch_close_reason(
                            f"Shard {self.shard_id} closed, attempting reconnect due to resume event.",
                            ShardCloseType.resume,
                            exception=e
                        )

                    else:  # Something went wrong, reset the instance
                        was_normal = self._was_normal_close()  # The reset forgets the close code
                        self._reset_instance()
                        if was_normal:
                            # Possibly Discord closed the connection due to load balancing
                            self._dispatch_close_reason(
                                f"Shard {self.shard_id} closed, attempting new connection due to normal close.",
                                ShardCloseType.reconnect,
                                exception=e
                            )

                        else:
                            self._dispatch_close_reason(
                                f"Shard {self.shard_id} crashed, attempting new connection.",
                                ShardCloseType.normal_crash,
                                exception=e
                            )

                    # Reset back to 0 only once READY/RESUMED confirms the session actually established
                    self._reconnect_attempts += 1

                    # First attempt reconnects instantly (the common case: a brief
                    # blip). Only a second consecutive failure starts backing off.
                    backoff = (
                        0.0 if self._reconnect_attempts <= 1
                        else min(2 ** min(self._reconnect_attempts - 2, 6), 60)
                    )

                    if backoff:
                        jitter = backoff * 0.25 * self.bot.state.create_jitter()
                        _log.debug(
                            f"Shard {self.shard_id} waiting {backoff + jitter:.2f}s before reconnecting "
                            f"(attempt {self._reconnect_attempts})"
                        )
                        await asyncio.sleep(backoff + jitter)

                    self.connect()

        except Exception as e:
            if (
                self._was_ready and
                not self._should_kill and
                isinstance(e, (ClientError, OSError, TimeoutError))
            ):
                # The websocket could not be opened again: an outage, a reset at the
                # wrong moment, a 5xx on the upgrade. None of that is a reason to
                # stop for good, keep the session and try again
                self._reconnect_attempts += 1
                backoff = min(2 ** min(self._reconnect_attempts - 1, 6), 60)
                delay = backoff + backoff * 0.25 * self.bot.state.create_jitter()
                self._dispatch_close_reason(
                    f"Shard {self.shard_id} could not connect ({e!r}), "
                    f"trying again in {delay:.1f}s (attempt {self._reconnect_attempts})",
                    ShardCloseType.reconnect,
                    exception=e
                )
                await asyncio.sleep(delay)
                if not self._should_kill:
                    self.connect()
                return

            self._reset_instance()
            _log.error(f"Shard {self.shard_id} crashed completly", exc_info=e)
            self._dispatch_close_reason(
                f"Shard {self.shard_id} crashed completly: {e}",
                ShardCloseType.hard_crash,
                exception=e
            )

    def _guild_needs_chunking(self, guild: "Guild | PartialGuild") -> bool:
        cache_flags = self.bot.cache.cache_flags
        caches_members = cache_flags is not None and (
            GatewayCacheFlags.members in cache_flags or
            GatewayCacheFlags.partial_members in cache_flags
        )

        if not caches_members and not self.bot.has_any_dispatch("guild_members_chunk"):
            return False

        return (
            self.bot.chunk_guilds_on_startup and
            not guild.chunked and
            not (
                Intents.guild_presences in self.intents and
                not guild.large
            )
        )

    def _chunk_timeout(self, guild: "Guild | PartialGuild") -> float:
        return max(5.0, (guild.member_count or 0) / 10_000)

    async def _chunk_and_dispatch(
        self,
        guild: "Guild | PartialGuild",
        event_name: str
    ) -> None:
        timeout = self._chunk_timeout(guild)

        try:
            await asyncio.wait_for(self.chunk_guild(guild.id), timeout=timeout)
        except TimeoutError:
            _log.warning(
                f"Timed out while waiting for guild members chunk "
                f"(guild_id={guild.id}, timeout={timeout})"
            )
        except Exception as e:
            _log.warning(f"Could not chunk guild members (guild_id={guild.id}): {e!r}")

        self._send_dispatch(event_name, guild)

    async def _delay_ready(self) -> None:
        """
        Purposfully delays the ready event.

        Then make shard ready as soon as every guild reported in the READY
        payload has sent its GUILD_CREATE, or when GUILD_CREATE traffic goes
        quiet for `guild_ready_timeout` seconds, whichever happens first.
        The timeout is only a fallback for a guild stuck unavailable.
        """
        loop_start = time.perf_counter()
        received = 0
        chunk_time = 0.0

        try:
            states: list[tuple[Guild | PartialGuild, asyncio.Future[list[Member]]]] = []
            while received < self._expected_guild_count:
                try:
                    parsed_guild, _ = await asyncio.wait_for(
                        self._guild_create_queue.get(),
                        timeout=self._guild_ready_timeout
                    )
                except TimeoutError:
                    break  # It's supposed to timeout
                else:
                    received += 1

                    if self._guild_needs_chunking(parsed_guild):
                        try:
                            future = await self.chunk_guild(parsed_guild.id, wait=False)
                        except Exception as e:
                            _log.warning(f"Could not chunk guild members (guild_id={parsed_guild.id}): {e!r}")
                        else:
                            states.append((parsed_guild, future))

            chunk_start = time.perf_counter()
            for guild, future in states:
                timeout = self._chunk_timeout(guild)

                try:
                    await asyncio.wait_for(future, timeout=timeout)
                except TimeoutError:
                    _log.warning(
                        f"Timed out while waiting for guild members chunk "
                        f"(guild_id={guild.id}, timeout={timeout})"
                    )
                except Exception as e:
                    _log.warning(f"Could not chunk guild members (guild_id={guild.id}): {e!r}")

            chunk_time = time.perf_counter() - chunk_start

        except asyncio.CancelledError:
            return

        except Exception as e:
            _log.error(f"Shard {self.shard_id} failed to sync its guilds", exc_info=e)

        total_time = time.perf_counter() - loop_start
        _log.debug(
            f"Shard {self.shard_id} guild sync: {received}/{self._expected_guild_count} guild(s) "
            f"in {total_time:.3f}s (member chunking: {chunk_time:.3f}s, "
            "rest was waiting on the socket)"
        )

        self._ready.set()

        if self.bot.has_any_dispatch("shard_ready"):
            self.bot.dispatch(
                "shard_ready",
                ShardEventPayload(
                    shard=self,
                    reason=f"Shard {self.shard_id} is now ready."
                )
            )
        else:
            _log.info(f"Shard {self.shard_id} ready")

        while not self._guild_create_queue.empty():
            self._announce_guild(*self._guild_create_queue.get_nowait())

    def _forget_missing_guilds(self, guild_ids: set[int]) -> None:
        """ Drop the guilds the bot left while disconnected, as Discord never sends GUILD_DELETE for those. """
        shard_count = int(self.shard_count or 1)
        for guild in self.bot.cache.guilds:
            if (guild.id >> 22) % shard_count == self.shard_id and guild.id not in guild_ids:
                self._parse_guild_delete({"id": guild.id})

    async def wait_until_ready(self) -> None:
        """ Waits until the shard is ready. """
        await self._ready.wait()

    async def on_event(self, name: str, event: dict) -> None:
        """
        Handles an event.

        Parameters
        ----------
        name
            The name of the event
        event
            The event data
        """
        if not (data := event.get("d")):
            return

        if self.debug_events:
            self.bot.dispatch("raw_socket_received", event)

        # First check special shard-level overrides
        if name in self._special_handlers:
            handler, is_coro = self._special_handlers[name]
            try:
                await handler(data) if is_coro else handler(data)
            except Exception as e:
                _log.error(f"Error while handling event {name}", exc_info=e)
            return

        # Check if parser has the method cached (keyed by the original,
        # un-lowered name so repeat dispatches skip the .lower() call too)
        cached: tuple[str, Callable[[dict], tuple[Any, ...]] | Literal[False]] | None = self._parser_cache.get(name)

        if cached is None:
            # If not, now use getattr to get it and cache it if found
            new_name = name.lower()
            parser_method: Callable[[dict], tuple[Any, ...]] | Literal[False] = (
                getattr(self.parser, new_name, None) or False
            )
            cached = (new_name, parser_method)
            self._parser_cache[name] = cached

        new_name, parser_method = cached

        if parser_method:
            # Parse data, this will also cache depending on developer flags
            try:
                payload = parser_method(data)
            except Exception as e:
                _log.error(f"Error while parsing payload for event {new_name}", exc_info=e)
                return

            # If the developer is listening to the event, dispatch it
            if self.bot.has_any_dispatch(new_name):
                try:
                    self._send_dispatch(new_name, *payload)
                except Exception as e:
                    _log.error(f"Error while parsing event {new_name}", exc_info=e)

    def _send_dispatch(self, name: str, *args: Any) -> None:  # ruff: ignore[any-type]
        try:
            self.bot.dispatch(name, *args)
        except Exception as e:
            _log.error(f"Error while parsing event {name}", exc_info=e)

    def _parse_interaction_create(self, data: dict) -> None:
        # Only sent when the application has no interactions endpoint URL
        self.bot._handle_gateway_interaction(data, replayed=self._replaying)

    async def _parse_guild_create(self, data: dict) -> None:
        if (unavailable := data.get("unavailable")) is True:
            return

        if unavailable is False:
            (guild,) = self.parser.guild_available(data)
            guild.unavailable = False
            event_name = "guild_available"

        else:
            (guild,) = self.parser.guild_create(data)
            event_name = "guild_create"

        if not self._ready.is_set():
            self._guild_create_queue.put_nowait((guild, event_name))
            return

        self._announce_guild(guild, event_name)

    def _announce_guild(self, guild: "Guild | PartialGuild", event_name: str) -> None:
        """ Dispatch a guild that arrived after the shard was ready, chunking its members first if needed. """
        if self._guild_needs_chunking(guild):
            task = asyncio.create_task(
                self._chunk_and_dispatch(guild, event_name),
                name=f"discord.http/gateway/shard-{self.shard_id}/chunk-{guild.id}"
            )
            self.bot._background_tasks.add(task)
            task.add_done_callback(self.bot._cleanup_task)
            return

        self._send_dispatch(event_name, guild)

    def _parse_guild_delete(self, data: dict) -> None:
        if data.get("unavailable"):
            (guild,) = self.parser.guild_unavailable(data)
            guild.unavailable = True
            event_name = "guild_unavailable"

        else:
            (guild,) = self.parser.guild_delete(data)
            event_name = "guild_delete"

        self._send_dispatch(event_name, guild)

    def _parse_voice_state_update(self, data: dict) -> None:
        # The voice client goes first, so a cache parsing error can't stall its handshake
        bot_user = self.bot.application.bot if self.bot.application else None
        if (
            bot_user is not None
            and data.get("guild_id") is not None
            and int(data["user_id"]) == bot_user.id
        ):
            vc = self.bot.get_voice_client(int(data["guild_id"]))
            if vc is not None:
                try:
                    vc.on_voice_state_update(data)
                except Exception:
                    _log.exception(f"Voice client for guild {data['guild_id']} failed to handle a voice state update")

        payload = self.parser.voice_state_update(data)

        if self.bot.has_any_dispatch("voice_state_update"):
            self._send_dispatch("voice_state_update", *payload)

    def _parse_voice_server_update(self, data: dict) -> None:
        vc = self.bot.get_voice_client(int(data["guild_id"]))
        if vc is not None:
            try:
                vc.on_voice_server_update(data)
            except Exception:
                _log.exception(f"Voice client for guild {data['guild_id']} failed to handle a voice server update")

        (payload,) = self.parser.voice_server_update(data)

        if self.bot.has_any_dispatch("voice_server_update"):
            self._send_dispatch("voice_server_update", payload)

    async def _parse_guild_members_chunk(self, data: dict) -> None:
        result = self.parser.guild_members_chunk(data)

        # If the user IS actually listening to the event, dispatch it
        if self.bot.has_any_dispatch("guild_members_chunk"):
            self._send_dispatch("guild_members_chunk", *result)

    def connect(self, *, paced: bool = False) -> None:
        """
        Connect the websocket.

        Parameters
        ----------
        paced
            Whether the shard already waited for its turn to identify
        """
        current_task = asyncio.current_task()
        if (
            self._connection is not None and
            self._connection is not current_task and
            not self._connection.done()
        ):
            self._connection.cancel()
        self._connection = asyncio.ensure_future(self._socket_manager(paced=paced))

    async def change_presence(self, status: PlayingStatus) -> None:
        """
        Changes the presence of the shard to the specified status.

        Parameters
        ----------
        status
            The status to change to.
        """
        _log.debug(f"Changing presence in Shard {self.shard_id} to {status}")
        self.playing_status = status
        await self.send_message({
            "op": int(PayloadType.presence),
            "d": status.to_dict()
        }, ratelimit=True)

    async def change_voice_state(
        self,
        *,
        guild_id: int,
        channel_id: int | None,
        self_mute: bool = False,
        self_deaf: bool = False
    ) -> None:
        """
        Changes the voice state of the shard for the specified guild.

        Parameters
        ----------
        guild_id
            The guild to change the voice state in.
        channel_id
            The voice channel to connect to, or ``None`` to disconnect.
        self_mute
            Whether the bot is self-muted.
        self_deaf
            Whether the bot is self-deafened.
        """
        _log.debug(f"Changing voice state in Shard {self.shard_id} for guild {guild_id} to channel {channel_id}")
        await self.send_message({
            "op": int(PayloadType.voice_state),
            "d": {
                "guild_id": str(guild_id),
                "channel_id": str(channel_id) if channel_id is not None else None,
                "self_mute": bool(self_mute),
                "self_deaf": bool(self_deaf)
            }
        }, ratelimit=True)

    async def request_soundboard_sounds(self, *guild_ids: Snowflake | int) -> None:
        """
        Requests the soundboard sounds of the guilds.

        The sounds are dispatched in `soundboard_sounds` events, one per guild.

        Parameters
        ----------
        guild_ids
            The guild IDs to request the soundboard sounds for
        """
        await self.send_message(
            {
                "op": int(PayloadType.request_soundboard_sounds),
                "d": {"guild_ids": [str(int(g)) for g in guild_ids]}
            },
            ratelimit=True
        )

    async def request_channel_info(
        self,
        guild_id: Snowflake | int,
        *,
        fields: list[Literal["status", "voice_start_time"]] | None = None
    ) -> None:
        """
        Requests the ephemeral channel data of a guild.

        The data is dispatched in a `channel_info` event.

        Parameters
        ----------
        guild_id
            The guild ID to request the channel info for
        fields
            The fields to request, defaults to both `status` and `voice_start_time`
        """
        await self.send_message(
            {
                "op": int(PayloadType.request_channel_info),
                "d": {
                    "guild_id": str(int(guild_id)),
                    "fields": fields or ["status", "voice_start_time"]
                }
            },
            ratelimit=True
        )

    def payload(self, op: PayloadType) -> dict:
        """
        Returns a payload for the websocket.

        Parameters
        ----------
        op
            The op to get the payload for

        Returns
        -------
            The payload
        """
        if not isinstance(op, PayloadType):
            raise TypeError("op must be of type PayloadType")

        match op:
            case PayloadType.heartbeat:
                self.status.update_heartbeat()
                return self.status.get_payload()

            case PayloadType.hello:
                return {
                    "op": int(op),
                    "d": {
                        "heartbeat_interval": int(self._heartbeat_interval * 1000)
                    }
                }

            case PayloadType.resume:
                return {
                    "op": int(op),
                    "d": {
                        "seq": self.status.sequence,
                        "session_id": self.status.session_id,
                        "token": self.bot.token,
                    }
                }

            case _:
                payload = {
                    "op": int(op),
                    "d": {
                        "token": self.bot.token,
                        "intents": (
                            self.intents.value
                            if self.intents else 0
                        ),
                        "properties": {
                            "os": sys.platform,
                            "browser": "discord.http",
                            "device": "discord.http"
                        },
                        "compress": True,
                        "large_threshold": 250,
                    }
                }

                if self.shard_count is not None:
                    payload["d"]["shard"] = [self.shard_id, int(self.shard_count)]

                if self.playing_status is not None:
                    payload["d"]["presence"] = self.playing_status.to_dict()

                if self.capabilities is not None:
                    payload["d"]["capabilities"] = int(self.capabilities)

                return payload
