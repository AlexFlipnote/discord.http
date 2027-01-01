import asyncio
import itertools
import orjson
import unittest

from collections.abc import Callable
from types import SimpleNamespace
from unittest import mock

from aiohttp import ClientSession, WSMsgType, web

from discord_http.gateway.enums import PayloadType, ShardCloseType
from discord_http.gateway.object import PlayingStatus
from discord_http.gateway.parser import GuildMembersChunk
from discord_http.gateway.shard import Shard
from discord_http.utils import URL

TOKEN = "a.b.c"


class _WS:
    close_code = None

    def __init__(self, events: list | None = None) -> None:
        self.sent: list[dict] = []
        self.events = events or []

    async def send_json(self, message: dict) -> None:
        self.sent.append(message)

    async def receive(self, timeout: float | None = None):  # noqa: ANN201, ARG002
        if self.events:
            return self.events.pop(0)
        # Not asyncio.sleep, the reconnect tests replace that with a no-op
        await asyncio.Event().wait()

    async def ping(self) -> None:
        pass

    async def close(self, *, code: int = 1000) -> None:
        self.closed_with = code


class _Connect:
    def __init__(self, ws: _WS | None = None, exc: Exception | None = None) -> None:
        self.ws, self.exc = ws, exc

    async def __aenter__(self) -> _WS | None:
        if self.exc is not None:
            raise self.exc
        return self.ws

    async def __aexit__(self, *_exc: object) -> bool:
        return False


class _Session:
    def __init__(self, plan: list[_Connect]) -> None:
        self.plan = plan
        self.calls = 0

    def ws_connect(self, _url: str, **_kwargs: object) -> _Connect:
        self.calls += 1
        return self.plan.pop(0)


def _shard(session: object = None, *, debug_events: bool = False) -> tuple[Shard, list]:
    # A shard needs the HTTP session to exist, like it always does once the bot has started
    if session is None:
        session = _Session([])

    dispatched: list[tuple[str, tuple]] = []
    bot = SimpleNamespace(
        state=SimpleNamespace(
            http=SimpleNamespace(session=session),
            _default_headers={"User-Agent": "test"},
            create_jitter=lambda: 0.0,
        ),
        token=TOKEN,
        gateway_capabilities=None,
        playing_status=None,
        guild_ready_timeout=5,
        chunk_guilds_on_startup=False,
        cache=SimpleNamespace(cache_flags=None, guilds=[], get_guild=lambda _: None),
        gateway=None,
        loop=asyncio.get_running_loop(),
        _gateway_cache=None,
        _background_tasks=set(),
        _cleanup_task=lambda _: None,
        has_any_dispatch=lambda name: name == "shard_closed",
        dispatch=lambda name, *args: dispatched.append((name, args)),
    )
    bot.state.bot = bot
    shard = Shard(
        bot=bot, intents=None, cache_flags=None, shard_id=0, shard_count=1,  # type: ignore[arg-type]
        api_version=10, debug_events=debug_events,
    )
    return shard, dispatched


class TestTokenStaysOutOfDebugEvents(unittest.IsolatedAsyncioTestCase):
    async def test_identify_and_resume_are_redacted_for_listeners(self) -> None:
        shard, dispatched = _shard(debug_events=True)
        shard.ws = _WS()  # type: ignore[assignment]

        for op in (PayloadType.identify, PayloadType.resume):
            await shard.send_message({"op": int(op), "d": {"token": TOKEN, "seq": 1}})

        seen = [args[0] for name, args in dispatched if name == "raw_socket_sent"]
        self.assertEqual(len(seen), 2)
        for message in seen:
            self.assertEqual(message["d"]["token"], "[redacted]")
            self.assertEqual(message["d"]["seq"], 1)

        # What goes over the wire is untouched
        self.assertEqual([m["d"]["token"] for m in shard.ws.sent], [TOKEN, TOKEN])  # type: ignore[union-attr]


class TestOutboundCommandsAreRatelimited(unittest.IsolatedAsyncioTestCase):
    async def test_voice_state_and_presence_count_against_the_limit(self) -> None:
        shard, _ = _shard()
        shard.ws = _WS()  # type: ignore[assignment]
        before = shard._ratelimiter.max

        await shard.change_voice_state(guild_id=1, channel_id=2)
        await shard.change_presence(SimpleNamespace(to_dict=dict))  # type: ignore[arg-type]

        self.assertEqual(shard._ratelimiter.remaining, before - 2)


class TestReconnectSurvivesAFailedConnect(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        patcher = mock.patch("discord_http.gateway.shard.asyncio.sleep", new=mock.AsyncMock())
        patcher.start()
        self.addCleanup(patcher.stop)

    async def _settle(self, shard: Shard) -> None:
        for _ in range(20):
            await asyncio.get_running_loop().run_in_executor(None, lambda: None)
            if shard._connection is None or shard._connection.done():
                break

    async def test_keeps_trying_after_the_websocket_fails_to_open(self) -> None:
        dropped = _WS([SimpleNamespace(type=WSMsgType.ERROR, data="boom")])
        back = _WS()
        session = _Session([
            _Connect(dropped),
            _Connect(exc=OSError("network is down")),
            _Connect(exc=TimeoutError()),
            _Connect(back),
        ])
        shard, dispatched = _shard(session)
        shard._was_ready = True
        shard.status.session_id = "session"
        shard.status.sequence = 5

        shard.connect()
        for _ in range(50):
            await asyncio.get_running_loop().run_in_executor(None, lambda: None)
            if session.calls >= 4:
                break

        self.assertEqual(session.calls, 4)
        self.assertIs(shard.ws, back)
        # The session survived, so the next thing sent can be a RESUME
        self.assertEqual(shard.status.session_id, "session")

        kinds = [args[0].close_type for name, args in dispatched if name == "shard_closed"]
        self.assertNotIn(ShardCloseType.hard_crash, kinds)
        self.assertEqual(kinds.count(ShardCloseType.reconnect), 2)

        shard._should_kill = True
        if shard._connection is not None:
            shard._connection.cancel()

    async def test_startup_failure_is_left_to_the_launcher(self) -> None:
        session = _Session([_Connect(exc=OSError("network is down"))])
        shard, dispatched = _shard(session)

        shard.connect()
        await self._settle(shard)

        self.assertEqual(session.calls, 1)
        kinds = [args[0].close_type for name, args in dispatched if name == "shard_closed"]
        self.assertEqual(kinds, [ShardCloseType.hard_crash])

    async def test_unexpected_errors_still_stop_the_shard(self) -> None:
        session = _Session([_Connect(exc=RuntimeError("bug"))])
        shard, dispatched = _shard(session)
        shard._was_ready = True

        shard.connect()
        await self._settle(shard)

        self.assertEqual(session.calls, 1)
        kinds = [args[0].close_type for name, args in dispatched if name == "shard_closed"]
        self.assertEqual(kinds, [ShardCloseType.hard_crash])


class _FakeGateway:
    """ A local gateway that acknowledges, identifies and resumes, and remembers everything it was sent. """

    def __init__(self, *, interval: float = 41.25, ack: bool = True) -> None:
        self.interval, self.ack = interval, ack
        self.guilds: list[int] = []
        self.connections: list[web.WebSocketResponse] = []
        self.received: list[tuple[float, int, dict]] = []
        self.closes: list[int | None] = []

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/", self._handle)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0, shutdown_timeout=0.1)
        await site.start()
        self.url = f"ws://127.0.0.1:{self.runner.addresses[0][1]}/"

    def ops(self, connection: int) -> list[int]:
        return [m["op"] for _, i, m in self.received if i == connection]

    async def _handle(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        index = len(self.connections)
        self.connections.append(ws)
        await ws.send_json({"op": 10, "d": {"heartbeat_interval": self.interval * 1000}})

        async for message in ws:
            data = message.json()
            self.received.append((asyncio.get_running_loop().time(), index, data))
            match data["op"]:
                case 1 if self.ack:
                    await ws.send_json({"op": 11})
                case 2:
                    await ws.send_json({"op": 0, "t": "READY", "s": 1, "d": {
                        "session_id": "session", "resume_gateway_url": self.url,
                        "guilds": [{"id": str(g), "unavailable": True} for g in self.guilds],
                    }})
                case 6:
                    await ws.send_json({"op": 0, "t": "RESUMED", "s": 2, "d": {"x": 1}})

        self.closes.append(ws.close_code)
        return ws


class TestAgainstAFakeGateway(unittest.IsolatedAsyncioTestCase):
    async def _start(self, **kwargs: object) -> tuple[_FakeGateway, Shard]:
        gateway = _FakeGateway(**kwargs)  # type: ignore[arg-type]
        await gateway.start()
        self.addAsyncCleanup(gateway.runner.cleanup)
        session = ClientSession()
        self.addAsyncCleanup(session.close)

        patcher = mock.patch("discord_http.gateway.shard.DEFAULT_GATEWAY", URL(gateway.url))
        patcher.start()
        self.addCleanup(patcher.stop)

        shard, self.dispatched = _shard(session)
        shard._heartbeat_interval = gateway.interval
        self.addAsyncCleanup(shard.close, kill=True)
        shard.connect()
        await self._until(shard._ready.is_set)
        return gateway, shard

    async def _until(self, check: Callable[[], bool], *, limit: float = 5) -> None:
        async with asyncio.timeout(limit):
            while not check():
                await asyncio.sleep(0.01)

    async def test_zombied_connection_closes_with_4000_and_resumes(self) -> None:
        """ Closing with 1000, the aiohttp default, tells Discord to throw the session away. """
        gateway, _ = await self._start(interval=0.3, ack=False)
        await self._until(lambda: 6 in gateway.ops(1))
        await self._until(lambda: bool(gateway.closes))
        self.assertEqual(gateway.closes[0], 4000)
        self.assertNotIn(2, gateway.ops(1))

    async def test_only_a_new_session_counts_as_an_identify(self) -> None:
        with mock.patch.object(Shard, "connect"):
            shard, _ = _shard()
        shard.bot.gateway = mock.Mock(_wait_to_identify=mock.AsyncMock())
        shard.ws = _WS()  # type: ignore[assignment]
        hello = orjson.dumps({"op": 10, "d": {"heartbeat_interval": 41250}, "s": None, "t": None}).decode()

        await shard.received_message(hello)
        shard.bot.gateway._mark_identify.assert_called_once_with(shard.shard_id)

        with mock.patch.object(type(shard.status), "can_resume", return_value=True):
            await shard.received_message(hello)
        shard.bot.gateway._mark_identify.assert_called_once()

    async def test_reconnect_request_keeps_the_session(self) -> None:
        """ The server answers our close with 1000, which isn't why it closed. """
        gateway, _ = await self._start()
        await gateway.connections[0].send_json({"op": 7, "d": None})
        await self._until(lambda: bool(set(gateway.ops(1)) & {2, 6}))
        self.assertIn(6, gateway.ops(1))
        self.assertNotIn(2, gateway.ops(1))

    async def test_dead_link_does_not_hold_up_the_reconnect(self) -> None:
        gateway, shard = await self._start(interval=0.3, ack=False)

        async def hang(**_: object) -> None:
            await asyncio.sleep(60)

        with mock.patch.object(shard.ws, "close", hang):
            await self._until(lambda: len(gateway.connections) > 1, limit=20)

    async def test_receive_never_waits_forever(self) -> None:
        """ aiohttp takes a timeout of 0 as no timeout at all. """
        _, shard = await self._start(interval=0.3)
        timeouts: list[float] = []
        receive = shard.ws.receive  # type: ignore[union-attr]

        async def spy(timeout: float) -> object:  # noqa: ASYNC109
            timeouts.append(timeout)
            return await receive(timeout=timeout)

        with (
            mock.patch.object(shard.ws, "receive", spy),
            mock.patch.object(type(shard.status), "next_heartbeat_in", side_effect=itertools.cycle([0.2, 0.0])),
        ):
            await self._until(lambda: len(timeouts) > 2)
        self.assertGreater(min(timeouts), 0)

    async def test_events_do_not_delay_the_heartbeat(self) -> None:
        gateway, _ = await self._start(interval=0.5)

        for _ in range(3):
            await asyncio.sleep(0.4)
            await gateway.connections[0].send_json({"op": 0, "t": "NOTHING", "s": 3, "d": {"x": 1}})

        beats = [at for at, _, m in gateway.received if m["op"] == 1]
        self.assertGreaterEqual(len(beats), 3)
        self.assertLess(max(b - a for a, b in itertools.pairwise(beats)), 0.7)

    async def test_presence_survives_a_new_session(self) -> None:
        gateway, shard = await self._start()
        await shard.change_presence(PlayingStatus(name="new status"))
        await gateway.connections[0].send_json({"op": 9, "d": False})
        await self._until(lambda: 2 in gateway.ops(1))
        identify = next(m for _, i, m in gateway.received if i == 1 and m["op"] == 2)
        self.assertEqual(identify["d"]["presence"]["activities"][0]["name"], "new status")

    async def test_kill_while_waiting_to_reconnect(self) -> None:
        """ The old socket is long closed by then, so closing it again didn't stop anything. """
        gateway, shard = await self._start()
        shard._reconnect_attempts = 1
        await gateway.connections[0].close(code=4000)
        await self._until(lambda: any(name == "shard_closed" for name, _ in self.dispatched))
        await asyncio.sleep(0.05)
        connection = shard._connection
        self.assertFalse(connection.done())  # type: ignore[union-attr]

        await shard.close(kill=True)
        await asyncio.wait([connection], timeout=0.5)  # type: ignore[list-item]
        self.assertTrue(connection.done())  # type: ignore[union-attr]
        self.assertIs(shard._connection, connection)
        self.assertEqual(len(gateway.connections), 1)

    async def test_kill_before_the_first_connection(self) -> None:
        shard, _ = _shard()
        await shard.close(kill=True)  # Used to raise, there was no websocket yet


class TestDelayReady(unittest.IsolatedAsyncioTestCase):
    """ One failed member chunk used to leave the shard not ready forever, queueing every guild after it. """

    def _guild(self, guild_id: int) -> SimpleNamespace:
        return SimpleNamespace(id=guild_id, member_count=1, chunked=False, large=False)

    def _startup(self, *guild_ids: int) -> Shard:
        shard, self.dispatched = _shard()
        shard.bot.chunk_guilds_on_startup = True
        shard._guild_needs_chunking = lambda _: True  # type: ignore[method-assign]
        shard._expected_guild_count = len(guild_ids)
        for guild_id in guild_ids:
            shard._guild_create_queue.put_nowait((self._guild(guild_id), "guild_available"))  # type: ignore[arg-type]
        return shard

    async def test_rate_limited_chunk(self) -> None:
        shard = self._startup(10, 11)

        async def rate_limit(*, nonce: str, **_: object) -> None:
            asyncio.get_running_loop().call_soon(shard.parser.rate_limited, {
                "opcode": 8, "retry_after": 20.0, "meta": {"nonce": nonce}
            })

        shard.send_guild_members_chunk = rate_limit  # type: ignore[method-assign]
        with self.assertLogs("discord_http", level="WARNING") as logs:
            await asyncio.wait_for(shard._delay_ready(), timeout=1)
        self.assertTrue(shard._ready.is_set())
        self.assertEqual("".join(logs.output).count("Rate limited while requesting guild members"), 2)

    async def test_closed_socket(self) -> None:
        shard = self._startup(10)
        shard.send_guild_members_chunk = mock.AsyncMock(side_effect=ConnectionResetError)  # type: ignore[method-assign]
        with self.assertLogs("discord_http", level="WARNING"):
            await shard._delay_ready()
        self.assertTrue(shard._ready.is_set())

    async def test_guild_arriving_during_the_chunking_is_not_lost(self) -> None:
        shard = self._startup(10)
        late = self._guild(12)

        async def answer(*, nonce: str, **_: object) -> None:
            shard._guild_create_queue.put_nowait((late, "guild_create"))  # type: ignore[arg-type]
            shard._guild_needs_chunking = lambda _: False  # type: ignore[method-assign]
            asyncio.get_running_loop().call_soon(shard.parser._process_chunk_request, 10, nonce, [], True)

        shard.send_guild_members_chunk = answer  # type: ignore[method-assign]
        await asyncio.wait_for(shard._delay_ready(), timeout=1)
        self.assertEqual([args for name, args in self.dispatched if name == "guild_create"], [(late,)])

    async def test_requests_made_by_the_user_are_kept(self) -> None:
        shard = self._startup()
        mine = GuildMembersChunk(state=shard.bot.state, guild_id=5)
        shard.parser._chunk_requests[mine.nonce] = mine
        await shard._delay_ready()
        self.assertIn(mine.nonce, shard.parser._chunk_requests)

    async def test_late_guild_is_dispatched_even_if_its_chunk_fails(self) -> None:
        shard = self._startup()
        shard.send_guild_members_chunk = mock.AsyncMock(side_effect=ConnectionResetError)  # type: ignore[method-assign]
        with self.assertLogs("discord_http", level="WARNING"):
            await shard._chunk_and_dispatch(self._guild(10), "guild_create")  # type: ignore[arg-type]
        self.assertEqual([name for name, _ in self.dispatched], ["guild_create"])


class TestChunkGuildTimeout(unittest.IsolatedAsyncioTestCase):
    """ A request that died with its socket used to be waited for, and remembered, forever. """

    def _silent_shard(self) -> Shard:
        shard, _ = _shard()
        shard.send_guild_members_chunk = mock.AsyncMock()  # type: ignore[method-assign]
        return shard

    async def test_waiting_times_out(self) -> None:
        shard = self._silent_shard()
        with self.assertLogs("discord_http", level="WARNING"), self.assertRaises(TimeoutError):
            await asyncio.wait_for(shard.chunk_guild(1, timeout=0.01), timeout=1)
        self.assertEqual(shard.parser._chunk_requests, {})

    async def test_unanswered_futures_do_not_pile_up(self) -> None:
        shard = self._silent_shard()
        futures = [await shard.chunk_guild(1, wait=False, timeout=0.01) for _ in range(3)]
        self.assertEqual(len(shard.parser._chunk_requests), 3)
        await asyncio.sleep(0.1)
        self.assertEqual(shard.parser._chunk_requests, {})
        with self.assertRaises(TimeoutError):
            await futures[0]

    async def test_abandoned_future_is_forgotten_right_away(self) -> None:
        shard = self._silent_shard()
        future = await shard.chunk_guild(1, wait=False)
        future.cancel()
        await asyncio.sleep(0)
        self.assertEqual(shard.parser._chunk_requests, {})

    async def test_cancelled_while_ratelimited(self) -> None:
        shard = self._silent_shard()
        shard.send_guild_members_chunk = lambda **_: asyncio.Event().wait()  # type: ignore[method-assign, assignment]
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(shard.chunk_guild(1), timeout=0.01)
        self.assertEqual(shard.parser._chunk_requests, {})

    async def test_default_is_longer_for_large_guilds(self) -> None:
        shard = self._silent_shard()
        shard.bot.loop = mock.Mock(wraps=asyncio.get_running_loop())
        for members, expected in ((10, 30.0), (900_000, 90.0)):
            shard.bot.cache.get_guild = lambda _, m=members: SimpleNamespace(member_count=m)
            future = await shard.chunk_guild(1, wait=False)
            self.assertEqual(shard.bot.loop.call_later.call_args.args[0], expected)
            future.cancel()


class TestReadyForgetsMissingGuilds(unittest.IsolatedAsyncioTestCase):
    async def test_only_guilds_of_this_shard_that_are_gone(self) -> None:
        """ Discord sends no GUILD_DELETE for guilds left while disconnected, so they stayed cached forever. """
        shard, dispatched = _shard()
        shard.shard_count = 2
        cached = {i << 22: SimpleNamespace(id=i << 22) for i in (2, 4, 5)}
        shard.bot.cache.guilds = list(cached.values())
        shard.bot.cache.get_guild = cached.get
        shard.bot.cache.remove_guild = lambda guild_id: cached.pop(guild_id)

        await shard.received_message(orjson.dumps({"op": 0, "t": "READY", "s": 1, "d": {
            "session_id": "abc", "resume_gateway_url": "wss://example.com/",
            "guilds": [{"id": str(2 << 22), "unavailable": True}],
        }}).decode())
        shard._ready_task.cancel()  # type: ignore[union-attr]

        self.assertEqual(set(cached), {2 << 22, 5 << 22})
        gone = [args[0].id for name, args in dispatched if name == "guild_delete"]
        self.assertEqual(gone, [4 << 22])


if __name__ == "__main__":
    unittest.main()
