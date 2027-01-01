import asyncio
import logging
import sys
import tempfile
import textwrap
import time
import types
import unittest

from pathlib import Path
from unittest import mock

from discord_http import Client
from discord_http.commands import Cog, Command, Interaction, SubGroup, command, cooldown, group, message_command
from discord_http.context import Context
from discord_http.cooldowns import BucketType
from discord_http.errors import HTTPException
from discord_http.http import HTTPResponse
from discord_http.response import BaseResponse
from discord_http.view import Button, View
from tests.test_context import _make_client, _member, _message, _payload, _user, close_client


async def _noop(*_) -> None:
    pass


class _ClientTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.client = _make_client()

    def tearDown(self) -> None:
        close_client(self.client)


class TestFindInteraction(_ClientTestCase):
    def _add(self, custom_id: str, *, regex: bool = True) -> Interaction:
        return self.client.add_interaction(Interaction(_noop, custom_id, regex=regex))

    def test_exact_lookup_wins(self) -> None:
        exact = self._add("ticket:1", regex=False)
        self._add(r"ticket:\d+")
        self.assertIs(self.client.find_interaction("ticket:1"), exact)

    def test_first_registered_regex_wins(self) -> None:
        broad = self._add(r"ticket:")
        narrow = self._add(r"ticket:\d+")
        other = self._add(r"poll:(yes|no)")
        self.assertIs(self.client.find_interaction("ticket:5"), broad)
        self.assertIs(self.client.find_interaction("poll:no"), other)
        self.assertIsNone(self.client.find_interaction("nope"))
        # Uses re.match semantics (anchored at the start only)
        self.assertIsNone(self.client.find_interaction("x-ticket:5"))

        self.client.remove_interaction(broad)
        self.assertIs(self.client.find_interaction("ticket:5"), narrow)


class TestMessagePrefersCachedMember(_ClientTestCase):
    def test_author_and_mentions_use_cached_member(self) -> None:
        guild = self.client.get_partial_guild(100)
        cached = self.client.create_member_from_data(_member("3"), guild=guild)
        fake_guild = types.SimpleNamespace(id=100, get_member=lambda uid: cached if uid == 3 else None)

        data = _message()
        data["member"] = {"roles": [], "joined_at": "2024-01-01T00:00:00+00:00", "flags": 0}
        data["mentions"] = [
            {**_user("3"), "member": {"roles": [], "joined_at": "2024-01-01T00:00:00+00:00", "flags": 0}},
            {**_user("4"), "member": {"roles": [], "joined_at": "2024-01-01T00:00:00+00:00", "flags": 0}},
        ]

        with mock.patch.object(type(self.client.cache), "get_guild", return_value=fake_guild):
            message = self.client.create_message_from_data(data, guild=guild)

        self.assertIs(message.author, cached)
        self.assertIs(message.mentions[0], cached)
        self.assertIsNot(message.mentions[1], cached)
        self.assertEqual(message.mentions[1].id, 4)

    def test_builds_member_without_cache(self) -> None:
        guild = self.client.get_partial_guild(100)
        data = _message()
        data["member"] = {"roles": [], "joined_at": "2024-01-01T00:00:00+00:00", "flags": 0}
        message = self.client.create_message_from_data(data, guild=guild)
        self.assertEqual(message.author.id, 3)
        self.assertEqual(message.author.guild.id, 100)  # type: ignore[union-attr]


class TestShutdown(unittest.IsolatedAsyncioTestCase):
    """ Stopping the bot lets the work users are waiting on finish first. """

    async def asyncSetUp(self) -> None:
        self.order: list[str] = []
        self.client = self._client()

    def _client(self, **kwargs) -> Client:
        client = Client(token="a.b.c", logging_level=logging.CRITICAL, **kwargs)
        client.gateway = types.SimpleNamespace(close=self._close_gateway)
        self.addCleanup(lambda: [task.cancel() for task in client._background_tasks])
        return client

    async def _close_gateway(self) -> None:
        self.order.append("gateway closed")

    def _defer(self, client: Client, delay: float) -> None:
        async def after() -> None:
            try:
                await asyncio.sleep(delay)
                self.order.append("call_after done")
            except asyncio.CancelledError:
                self.order.append("call_after cancelled")
                raise

        ctx = Context(client, _payload(2))
        ctx.response.defer(call_after=after)
        ctx._response_sent_event.set()

    async def test_call_after_finishes_before_the_gateway_closes(self) -> None:
        self._defer(self.client, 0.05)
        with self.assertLogs("discord_http.client", level="INFO") as logs:
            await self.client._Client__cleanup()

        self.assertEqual(self.order, ["call_after done", "gateway closed"])
        self.assertIn("TestShutdown._defer.<locals>.after", logs.output[0])

    async def test_work_started_by_the_work_is_waited_for_too(self) -> None:
        async def first() -> None:
            await asyncio.sleep(0.01)
            self._defer(self.client, 0.05)

        self.client._create_interaction_task(first(), name="first")
        await self.client._Client__cleanup()
        self.assertEqual(self.order, ["call_after done", "gateway closed"])

    async def test_gives_up_at_the_deadline(self) -> None:
        client = self._client(shutdown_timeout=0.05)
        self._defer(client, 60)
        with self.assertLogs("discord_http.client", level="WARNING") as logs:
            await asyncio.wait_for(client._Client__cleanup(), timeout=2)

        self.assertEqual(self.order, ["gateway closed", "call_after cancelled"])
        self.assertIn("cancelled 1 running", logs.output[0])

    async def test_zero_does_not_wait(self) -> None:
        client = self._client(shutdown_timeout=0)
        self._defer(client, 60)
        await asyncio.sleep(0)
        await client._Client__cleanup()
        self.assertEqual(self.order, ["gateway closed", "call_after cancelled"])

    async def test_other_background_tasks_are_not_waited_for(self) -> None:
        started = time.perf_counter()
        await self.client._Client__cleanup()
        self.assertLess(time.perf_counter() - started, 1)

    async def test_no_new_gateway_interactions_while_shutting_down(self) -> None:
        await self.client._begin_shutdown()
        self.client._handle_gateway_interaction(_payload(2, {"name": "ping"}))
        self.assertEqual(self.client._interaction_tasks, set())

    async def test_open_views_time_out_instead_of_holding_it_up(self) -> None:
        views = [View(Button(label="a", custom_id="a")) for _ in range(2)]

        async def after(view: View, ctx: Context) -> None:
            self.order.append(await view.wait(ctx, timeout=60))

        ctx = Context(self.client, _payload(2))
        for view in views:
            self.client._create_interaction_task(after(view, ctx), name="after")
        await asyncio.sleep(0)

        started = time.perf_counter()
        await self.client._Client__cleanup()
        self.assertLess(time.perf_counter() - started, 1)
        self.assertEqual(self.order, [None, None, "gateway closed"])

    async def test_interactions_work_again_after_a_cleanup(self) -> None:
        await self.client._Client__cleanup()
        self.client._handle_gateway_interaction(_payload(2, {"name": "ping"}))
        self.assertEqual(len(self.client._interaction_tasks), 1)

    async def test_http_server_and_background_work_share_the_deadline(self) -> None:
        client = self._client(shutdown_timeout=8)
        with mock.patch("discord_http.backend.web.run_app") as run_app:
            client.backend.start()
        self.assertEqual(run_app.call_args.kwargs["shutdown_timeout"], 4)

        with (
            mock.patch.object(client, "loop"), mock.patch.object(client, "_fetch_application", mock.Mock()),
            mock.patch.object(client.backend, "start")
        ):
            client.start()
        self.assertIn(client._begin_shutdown, client.backend.on_shutdown)

    async def test_negative_timeout_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            self._client(shutdown_timeout=-1)

    async def test_aiohttp_never_gets_a_zero_timeout(self) -> None:
        client = self._client(shutdown_timeout=0)
        with mock.patch("discord_http.backend.web.run_app") as run_app:
            client.backend.start()
        self.assertGreater(run_app.call_args.kwargs["shutdown_timeout"], 0)


class TestEmptyToken(unittest.IsolatedAsyncioTestCase):
    async def test_refused_at_start_and_not_before(self) -> None:
        for token in (None, "", "  "):
            with self.subTest(token=token):
                client = Client(token=token, logging_level=logging.CRITICAL)  # type: ignore[arg-type]
                self.addCleanup(lambda c=client: [task.cancel() for task in c._background_tasks])
                with self.assertRaisesRegex(RuntimeError, "environment variable"):
                    await client._fetch_application()
                self.assertIsNone(client.state.http.session)


async def _answer(*_) -> BaseResponse:
    return BaseResponse()


if __name__ == "__main__":
    unittest.main()
