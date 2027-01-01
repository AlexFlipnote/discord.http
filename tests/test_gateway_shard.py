import asyncio
import json
import time
import unittest
import zlib

from types import SimpleNamespace
from unittest import mock

from discord_http.gateway.client import GatewayClient
from discord_http.gateway.object import PlayingStatus
from discord_http.gateway.shard import GatewayRatelimiter, Shard, Status


class TestGatewayRatelimiter(unittest.TestCase):
    def test_defaults(self) -> None:
        limiter = GatewayRatelimiter(shard_id=0)
        self.assertEqual(limiter.max, 110)
        self.assertEqual(limiter.remaining, 110)
        self.assertEqual(limiter.per, 60.0)

    def test_reset_restores_remaining_and_clears_window(self) -> None:
        limiter = GatewayRatelimiter(shard_id=0, count=2)
        limiter.remaining = 0
        limiter.window = time.monotonic()
        limiter.reset()
        self.assertEqual(limiter.remaining, 2)
        self.assertEqual(limiter.window, 0.0)

    def test_is_ratelimited_true_within_window_when_exhausted(self) -> None:
        limiter = GatewayRatelimiter(shard_id=0, count=2)
        limiter.window = time.monotonic()
        limiter.remaining = 0
        self.assertTrue(limiter.is_ratelimited())

    def test_is_ratelimited_false_within_window_when_remaining(self) -> None:
        limiter = GatewayRatelimiter(shard_id=0, count=2)
        limiter.window = time.monotonic()
        limiter.remaining = 1
        self.assertFalse(limiter.is_ratelimited())

    def test_is_ratelimited_false_once_window_expires_even_if_exhausted(self) -> None:
        limiter = GatewayRatelimiter(shard_id=0, count=2, per=60.0)
        limiter.window = time.monotonic() - 1000
        limiter.remaining = 0
        self.assertFalse(limiter.is_ratelimited())

    def test_get_delay_consumes_tokens_until_exhausted_then_returns_wait_time(self) -> None:
        limiter = GatewayRatelimiter(shard_id=0, count=2, per=60.0)
        limiter.window = time.monotonic() - 1000  # force the initial window-reset branch

        self.assertEqual(limiter.get_delay(), 0.0)
        self.assertEqual(limiter.remaining, 1)

        self.assertEqual(limiter.get_delay(), 0.0)
        self.assertEqual(limiter.remaining, 0)

        delay = limiter.get_delay()
        self.assertGreater(delay, 0.0)
        self.assertLessEqual(delay, 60.0)

    def test_get_delay_resets_window_once_expired(self) -> None:
        limiter = GatewayRatelimiter(shard_id=0, count=1, per=60.0)
        limiter.window = time.monotonic() - 1000
        limiter.remaining = 0

        delay = limiter.get_delay()
        self.assertEqual(delay, 0.0)
        self.assertEqual(limiter.remaining, 0)  # consumed the single token from the fresh window


class TestStatus(unittest.TestCase):
    def test_can_resume_false_without_session_id(self) -> None:
        status = Status(shard_id=0)
        self.assertFalse(status.can_resume())

    def test_can_resume_true_with_session_id(self) -> None:
        status = Status(shard_id=0)
        status.session_id = "abc"
        self.assertTrue(status.can_resume())

    def test_ping_is_zero_without_a_resumable_session(self) -> None:
        status = Status(shard_id=0)
        status._last_recv = 100.0
        status._last_send = 1.0
        self.assertEqual(status.ping, 0.0)

    def test_ping_is_the_latency_once_there_is_one(self) -> None:
        status = Status(shard_id=0)
        status.session_id = "abc"
        status._last_send = 1.0
        status._last_recv = 3.5
        self.assertEqual(status.ping, 0.0)

        status.latency = 0.2
        self.assertEqual(status.ping, 0.2)

    def test_is_zombied_false_before_any_heartbeat_sent(self) -> None:
        status = Status(shard_id=0)
        self.assertFalse(status.is_zombied())

    def test_is_zombied_true_when_heartbeat_sent_after_last_ack(self) -> None:
        status = Status(shard_id=0)
        status._last_ack = 1.0
        status._last_heartbeat = 2.0
        self.assertTrue(status.is_zombied())

    def test_is_zombied_false_once_acked_after_heartbeat(self) -> None:
        status = Status(shard_id=0)
        status._last_heartbeat = 1.0
        status._last_ack = 2.0
        self.assertFalse(status.is_zombied())

    def test_reset_clears_session_sequence_and_latency(self) -> None:
        status = Status(shard_id=0)
        status.sequence = 5
        status.session_id = "abc"
        status.latency = 0.2
        status.reset()
        self.assertIsNone(status.sequence)
        self.assertIsNone(status.session_id)
        self.assertEqual(status.latency, float("inf"))

    def test_update_ready_data_none_is_a_noop(self) -> None:
        status = Status(shard_id=0)
        status.update_ready_data(None)  # should not raise
        self.assertIsNone(status.session_id)

    def test_update_ready_data_sets_session_and_gateway(self) -> None:
        status = Status(shard_id=0)
        status.update_ready_data({
            "session_id": "xyz", "resume_gateway_url": "wss://example.com/",
        })
        self.assertEqual(status.session_id, "xyz")
        self.assertEqual(str(status.gateway), "wss://example.com/")

    def test_get_payload_includes_sequence(self) -> None:
        status = Status(shard_id=0)
        status.sequence = 42
        payload = status.get_payload()
        self.assertEqual(payload["d"], 42)

    def test_ack_computes_latency_from_the_heartbeat(self) -> None:
        """ Anything sent between the heartbeat and its ACK used to make the latency look better. """
        status = Status(shard_id=0)
        status._last_heartbeat = time.perf_counter() - 2
        status.update_send()
        status.ack(ignore_warning=True)
        self.assertGreaterEqual(status.latency, 2.0)
        self.assertLess(status.latency, 5.0)

    def test_unexpected_ack_has_no_latency(self) -> None:
        status = Status(shard_id=0)
        status._last_ack = 0.0
        status.ack()
        self.assertEqual(status.latency, float("inf"))
        self.assertGreater(status._last_ack, 0.0)

    def test_ack_warns_on_high_latency_unless_ignored(self) -> None:
        status = Status(shard_id=0)
        status._last_heartbeat = time.perf_counter() - 15
        with self.assertLogs("discord_http", level="WARNING"):
            status.ack()


class FakeRouter:
    def add_get(self, *args, **kwargs) -> None:
        pass


class FakeBackend:
    def __init__(self):
        self.router = FakeRouter()


class FakeBot:
    def __init__(self):
        self.backend = FakeBackend()


class TestShardByGuildId(unittest.TestCase):
    """ shard_by_guild_id() extracts the timestamp bits of a snowflake via a
    22-bit right shift (the same shift used to reconstruct a snowflake's
    creation time) before taking it modulo the shard count. """

    def _client(self, shard_count: int) -> GatewayClient:
        return GatewayClient(bot=FakeBot(), shard_count=shard_count)

    def test_single_shard_always_returns_zero(self) -> None:
        client = self._client(1)
        self.assertEqual(client.shard_by_guild_id(175928847299117063), 0)
        self.assertEqual(client.shard_by_guild_id(500000000000000000), 0)

    def test_known_guild_ids_map_to_expected_shards(self) -> None:
        client = self._client(16)
        self.assertEqual(client.shard_by_guild_id(175928847299117063), 4)
        self.assertEqual(client.shard_by_guild_id(933704302252408853), 4)
        self.assertEqual(client.shard_by_guild_id(500000000000000000), 14)

    def test_accepts_plain_int_and_snowflake_like_objects(self) -> None:
        client = self._client(4)

        class FakeSnowflake:
            def __int__(self) -> int:
                return 500000000000000000

        self.assertEqual(
            client.shard_by_guild_id(500000000000000000),
            client.shard_by_guild_id(FakeSnowflake()),  # type: ignore[arg-type]
        )


class FakeHttpState:
    def __init__(self):
        self.session = object()


class FakeBotState:
    def __init__(self):
        self.http = FakeHttpState()


class FakeGatewayBot:
    def __init__(self):
        self.state = FakeBotState()
        self.gateway_capabilities = None
        self.playing_status = None
        self.guild_ready_timeout = 5
        self.gateway = None
        self.cache = SimpleNamespace(guilds=[])

    def has_any_dispatch(self, _name) -> bool:
        return False

    def dispatch(self, *args, **kwargs) -> None:
        pass


class TestShardReconnectBackoff(unittest.IsolatedAsyncioTestCase):
    """ Regression tests: _reconnect_attempts used to be reset to 0 as soon as HELLO
    was received, before IDENTIFY/RESUME was confirmed to succeed. That meant a fail
    loop where the socket connects fine but the session keeps getting rejected (e.g.
    repeated invalid session) reconnected with zero backoff forever instead of
    escalating - exactly the scenario backoff exists to protect against. """

    def _shard(self) -> Shard:
        shard = Shard(bot=FakeGatewayBot(), intents=None, shard_id=0, api_version=10)

        async def _noop_send_message(*_args, **_kwargs) -> None:
            return None

        shard.send_message = _noop_send_message  # type: ignore[method-assign]
        return shard

    async def test_hello_does_not_reset_reconnect_attempts(self) -> None:
        shard = self._shard()
        shard._reconnect_attempts = 3

        hello = json.dumps({"op": 10, "d": {"heartbeat_interval": 41250}})
        await shard.received_message(hello)

        self.assertEqual(shard._reconnect_attempts, 3)

    async def test_resumed_resets_reconnect_attempts(self) -> None:
        shard = self._shard()
        shard._reconnect_attempts = 5

        resumed = json.dumps({"op": 0, "t": "RESUMED", "s": 10, "d": None})
        await shard.received_message(resumed)

        self.assertEqual(shard._reconnect_attempts, 0)

    async def test_ready_resets_reconnect_attempts(self) -> None:
        shard = self._shard()
        shard._reconnect_attempts = 5

        ready = json.dumps({
            "op": 0, "t": "READY", "s": 1,
            "d": {"session_id": "abc", "resume_gateway_url": "wss://example.com/", "guilds": []},
        })
        await shard.received_message(ready)

        self.assertEqual(shard._reconnect_attempts, 0)

        # Drain the background _delay_ready() task READY spins up, or it leaks
        if shard._ready_task is not None:
            await shard._ready_task


class TestShardZlibStream(unittest.IsolatedAsyncioTestCase):
    """ The single-frame fast path must decode the same as the buffered multi-frame path. """

    def _shard(self) -> Shard:
        shard = Shard(bot=FakeGatewayBot(), intents=None, shard_id=0, api_version=10)
        self.seen: list[int] = []

        async def _record(name, event) -> None:
            self.seen.append(event["s"])

        shard.on_event = _record  # type: ignore[method-assign]
        return shard

    def _frame(self, compressor, seq: int) -> bytes:
        payload = json.dumps({"op": 0, "t": "TEST", "s": seq, "d": {"x": 1}}).encode()
        return compressor.compress(payload) + compressor.flush(zlib.Z_SYNC_FLUSH)

    async def test_single_frames_decode_without_buffering(self) -> None:
        shard = self._shard()
        compressor = zlib.compressobj()

        await shard.received_message(self._frame(compressor, 1))
        await shard.received_message(self._frame(compressor, 2))

        self.assertEqual(self.seen, [1, 2])
        self.assertEqual(len(shard._buffer), 0)

    async def test_split_frame_is_buffered_until_suffix(self) -> None:
        shard = self._shard()
        compressor = zlib.compressobj()

        frame = self._frame(compressor, 7)
        await shard.received_message(frame[:5])
        self.assertEqual(self.seen, [])
        self.assertEqual(len(shard._buffer), 5)

        await shard.received_message(frame[5:])
        self.assertEqual(self.seen, [7])
        self.assertEqual(len(shard._buffer), 0)

        # Stream context carries over into the next single-frame message
        await shard.received_message(self._frame(compressor, 8))
        self.assertEqual(self.seen, [7, 8])


class TestIdentifyPacing(unittest.IsolatedAsyncioTestCase):
    """ Only the launch used to be paced, shards that lost their sessions together all identified at once. """

    def setUp(self) -> None:
        patcher = mock.patch("discord_http.gateway.client._IDENTIFY_EVERY", 0.2)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def _identify_all(self, client: GatewayClient, shard_ids: list[int]) -> list[float]:
        start = time.monotonic()

        async def one(shard_id: int) -> float:
            await client._wait_to_identify(shard_id)
            return time.monotonic() - start

        return sorted(await asyncio.gather(*(one(i) for i in shard_ids)))

    async def test_without_max_concurrency_they_go_one_at_a_time(self) -> None:
        times = await self._identify_all(GatewayClient(bot=FakeBot(), shard_count=3), [0, 1, 2])
        self.assertLess(times[0], 0.1)
        self.assertGreaterEqual(times[1], 0.18)
        self.assertGreaterEqual(times[2], 0.38)

    async def test_buckets_do_not_wait_for_each_other(self) -> None:
        client = GatewayClient(bot=FakeBot(), shard_count=4, max_concurrency=2)
        times = await self._identify_all(client, [0, 1, 2, 3])
        self.assertLess(times[1], 0.1)
        self.assertGreaterEqual(times[2], 0.18)

    async def test_single_shard_never_waits(self) -> None:
        times = await self._identify_all(GatewayClient(bot=FakeBot(), shard_count=1), [0, 0, 0])
        self.assertLess(times[2], 0.1)

    async def test_slow_connection_pushes_the_next_one_back(self) -> None:
        client = GatewayClient(bot=FakeBot(), shard_count=2)
        await client._wait_to_identify(0)
        start = time.monotonic()
        waiting = asyncio.ensure_future(client._wait_to_identify(1))
        await asyncio.sleep(0.1)
        client._mark_identify(0)
        await waiting
        self.assertGreaterEqual(time.monotonic() - start, 0.28)

    async def test_cancelled_wait_lets_the_next_one_through(self) -> None:
        client = GatewayClient(bot=FakeBot(), shard_count=3)
        await client._wait_to_identify(0)
        waiting = asyncio.ensure_future(client._wait_to_identify(1))
        await asyncio.sleep(0.01)
        waiting.cancel()
        await asyncio.wait_for(client._wait_to_identify(2), timeout=1)

    async def test_launching_waits_before_the_identify_timeout_starts(self) -> None:
        client = GatewayClient(bot=mock.Mock(), shard_count=2)
        client._mark_identify(0)
        connected: list[float] = []

        def connect(*, paced: bool = False) -> None:
            self.assertTrue(paced)
            connected.append(time.monotonic())

        shard = SimpleNamespace(connect=connect, _connection=asyncio.Future(), _identified=asyncio.Event())
        shard._identified.set()
        start = time.monotonic()
        with mock.patch("discord_http.gateway.client.Shard", return_value=shard):
            await client._launch_shard(1)

        self.assertGreaterEqual(connected[0] - start, 0.18)
        self.assertIs(client.get_shard(1), shard)

    async def test_only_a_shard_without_a_session_waits(self) -> None:
        bot = FakeGatewayBot()
        bot.gateway = SimpleNamespace(_wait_to_identify=mock.AsyncMock(side_effect=asyncio.CancelledError))
        bot.state._default_headers = {"User-Agent": "test"}
        shard = Shard(bot=bot, intents=None, shard_id=3, api_version=10)

        with self.assertRaises(asyncio.CancelledError):
            await shard._socket_manager()
        bot.gateway._wait_to_identify.assert_awaited_once_with(3)

        shard.status.session_id = "session"
        shard.session = SimpleNamespace(ws_connect=mock.Mock(side_effect=asyncio.CancelledError))
        with self.assertRaises(asyncio.CancelledError):
            await shard._socket_manager()
        bot.gateway._wait_to_identify.assert_awaited_once()


class TestGatewayClientPresence(unittest.IsolatedAsyncioTestCase):
    async def test_one_dead_shard_does_not_stop_the_others(self) -> None:
        bot = FakeBot()
        client = GatewayClient(bot=bot, shard_count=2)
        dead = SimpleNamespace(shard_id=0, change_presence=mock.AsyncMock(side_effect=ConnectionResetError))
        alive = SimpleNamespace(shard_id=1, change_presence=mock.AsyncMock())
        client._GatewayClient__shards.update({0: dead, 1: alive})

        status = PlayingStatus(name="hi")
        with self.assertLogs("discord_http", level="WARNING"):
            await client.change_presence(status)

        alive.change_presence.assert_awaited_once_with(status)
        self.assertIs(bot.playing_status, status)


if __name__ == "__main__":
    unittest.main()
