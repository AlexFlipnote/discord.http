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


class TestCommandRegistry(_ClientTestCase):
    def _slash_and_message(self) -> tuple[Command, Command]:
        slash = self.client.command("quote", description="d")(_answer)
        message = self.client.message_command("quote")(_answer)
        return slash, message

    def test_same_name_different_type_both_stay(self) -> None:
        with self.assertNoLogs("discord_http", level="WARNING"):
            slash, message = self._slash_and_message()
        self.assertEqual(list(self.client._commands.values()), [slash, message])

        async def lookup(type_: int) -> Command | None:
            data = _payload(2, {"name": "quote", "type": type_})
            ctx = Context(self.client, data)
            with mock.patch.object(Command, "_make_context_and_run", mock.AsyncMock(return_value=BaseResponse())):
                await self.client.backend._handle_application_command(ctx, data)
            return ctx.command

        self.assertIs(self.client.loop.run_until_complete(lookup(1)), slash)
        self.assertIs(self.client.loop.run_until_complete(lookup(3)), message)

    def test_commands_still_works_like_a_dict(self) -> None:
        slash, message = self._slash_and_message()
        commands = self.client.commands
        self.assertEqual(len(commands), 1)
        self.assertIs(commands["quote"], slash)
        self.assertEqual(list(commands.items()), [("quote", slash)])
        self.assertIsNone(commands.get("nope"))
        self.assertIs(commands.pop("quote"), slash)
        self.assertIs(commands["quote"], message)
        commands["quote"] = slash
        self.assertIs(commands["quote"], slash)

    def test_duplicate_warns_and_the_last_one_wins(self) -> None:
        first = self.client.command("hey", description="d")(_answer)
        with self.assertLogs("discord_http", level="WARNING"):
            second = self.client.command("hey", description="d")(_answer)
        self.client.remove_command(first)
        self.assertIs(self.client.commands["hey"], second)
        self.client.remove_command(second)
        self.assertEqual(len(self.client.commands), 0)

    def test_decorators_without_parentheses(self) -> None:
        for name in ("command", "user_command", "message_command", "group", "listener", "interaction"):
            with self.subTest(name=name), self.assertRaisesRegex(TypeError, "parentheses"):
                getattr(self.client, name)(_answer)

    def test_interaction_cooldowns_are_swept(self) -> None:
        inter = self.client.interaction("x")(cooldown(1, 1, type=BucketType.user)(_answer))
        ctx = types.SimpleNamespace(user=types.SimpleNamespace(id=1))
        inter.cooldown.update_rate_limit(ctx, 1.0)
        for task in self.client._background_tasks:
            task.cancel()  # They sleep too, and would eat the fake ones
        with mock.patch("discord_http.client.asyncio.sleep", side_effect=[None, asyncio.CancelledError]):
            with self.assertRaises(asyncio.CancelledError):
                self.client.loop.run_until_complete(self.client._cooldown_cleanup_loop())
        self.assertEqual(inter.cooldown._cache, {})


class TestListenerDecorator(_ClientTestCase):
    def test_gives_the_function_back(self) -> None:
        self.assertIs(self.client.listener("on_message_create")(_noop), _noop)


class TestCogCommands(_ClientTestCase):
    def _add(self, cog: Cog) -> None:
        self.client.loop.run_until_complete(self.client.add_cog(cog))

    def test_nested_group_stays_inside_its_parent(self) -> None:
        settings = self.client.command("settings", description="d")(_answer)
        seen: list = []

        class Rank(Cog):
            @group()
            async def rank(self, ctx) -> None: ...

            @rank.group(name="settings")
            async def rank_settings(self, ctx) -> None: ...

            extra = rank.add_group("extra")

            @rank_settings.command(description="d")
            async def show(self, ctx) -> BaseResponse:
                seen.append(self)
                return BaseResponse()

            @extra.command(description="d")
            async def more(self, ctx) -> BaseResponse: ...

        cog = Rank()
        self._add(cog)
        self.assertEqual(list(self.client.commands), ["settings", "rank"])
        self.assertIs(self.client.commands["settings"], settings)

        rank = self.client.commands["rank"]
        assert isinstance(rank, SubGroup)
        self.assertIs(rank.subcommands["extra"].subcommands["more"].cog, cog)

        ctx = Context(self.client, _payload(2, {"name": "rank", "type": 1}))
        self.client.loop.run_until_complete(rank.subcommands["settings"].subcommands["show"].run(ctx))
        self.assertEqual(seen, [cog])

    def test_nested_group_without_an_attribute_gets_the_cog(self) -> None:
        outer = SubGroup(name="outer")

        @outer.add_group("inner").command(description="d")
        async def leaf(self, ctx) -> BaseResponse: ...

        class Holder(Cog):
            grp = outer

        cog = Holder()
        self._add(cog)
        self.assertIs(leaf.cog, cog)

    def test_same_name_in_one_cog(self) -> None:
        class Both(Cog):
            @command("quote", description="d")
            async def slash(self, ctx) -> BaseResponse: ...

            @message_command("quote")
            async def menu(self, ctx, msg) -> BaseResponse: ...

        class Typo(Cog):
            @command("a", description="d")
            async def one(self, ctx) -> BaseResponse: ...

            @command("a", description="d")
            async def two(self, ctx) -> BaseResponse: ...

        self._add(Both())
        self.assertEqual(len(self.client._commands), 2)
        with self.assertLogs("discord_http", level="WARNING"):
            Typo()


class TestSyncCommands(_ClientTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.calls: dict[int | None, list[str]] = {}
        self.client.state.update_commands = self._update  # type: ignore[method-assign]
        self.refuse: dict[int | None, dict] = {}

    async def _update(self, data: list[dict], guild_id: int | None = None) -> list[dict]:
        self.assertNotIn(guild_id, self.calls, "a second sync wipes the first")
        self.calls[guild_id] = [cmd["name"] for cmd in data]
        if response := self.refuse.get(guild_id):
            raise HTTPException(HTTPResponse(status=400, response=response, reason="Bad Request", res_method="json", headers={}))
        return [{"id": str((guild_id or 0) * 100 + i), "name": cmd["name"], "type": cmd["type"]} for i, cmd in enumerate(data, 1)]

    def _command(self, name: str, **kwargs) -> Command:
        return self.client.command(name, description="d", **kwargs)(_answer)

    def _sync(self) -> None:
        self.client.loop.run_until_complete(self.client.sync_commands())

    def test_each_guild_is_synced_once_with_everything(self) -> None:
        self.client.guild_id = 7
        a, dev, other = self._command("a"), self._command("dev", guild_ids=[7]), self._command("other", guild_ids=[8])
        self._sync()
        self.assertEqual(self.calls, {7: ["a", "dev"], 8: ["other"]})
        self.assertEqual((a.id, dev.id, other.id), (701, 702, 801))

    def test_ids_match_the_type(self) -> None:
        slash = self._command("quote")
        message = self.client.message_command("quote")(_answer)
        self._sync()
        self.assertEqual((slash.id, message.id), (1, 2))

    def test_no_commands_still_clears_the_old_ones(self) -> None:
        self._sync()
        self.assertEqual(self.calls, {None: []})

    def test_refused_sync_names_the_command_and_keeps_going(self) -> None:
        async def ban(ctx, member: str) -> BaseResponse: ...
        self._command("ok")
        cmd = self.client.command(description="d")(ban)
        other = self._command("other", guild_ids=[8])
        self.refuse[None] = {"code": 50035, "message": "Invalid Form Body", "errors": {
            "1": {"options": {"0": {"name": {"_errors": [{"code": "X", "message": "did not match"}]}}}}
        }}
        with self.assertLogs("discord_http", level="ERROR") as logs:
            self._sync()
        self.assertIn('command "ban" > option "member" > name: did not match', logs.output[0])
        self.assertIsNone(cmd.id)
        self.assertEqual(other.id, 801)

    def test_refused_without_details(self) -> None:
        self.refuse[None] = {"code": 50001, "message": "Missing Access"}
        with self.assertLogs("discord_http", level="ERROR") as logs:
            self._sync()
        self.assertIn("Missing Access", logs.output[0])


class TestExtensions(_ClientTestCase):
    NAME = "discord_http_test_extension"

    def setUp(self) -> None:
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(sys.modules.pop, self.NAME, None)
        self.enterContext(mock.patch.object(sys, "path", [folder.name, *sys.path]))
        # Two writes in the same second would load the first one from the bytecode cache
        self.enterContext(mock.patch.object(sys, "dont_write_bytecode", True))
        self.file = Path(folder.name, f"{self.NAME}.py")

    def _write(self, ending: str = "") -> None:
        self.file.write_text(textwrap.dedent("""
            from discord_http import commands

            class Hey(commands.Cog):
                @commands.command(description="d")
                async def hey(self, ctx): ...

            async def setup(bot):
                await bot.add_cog(Hey())
        """) + ending, encoding="utf-8")

    def _run(self, coro) -> None:
        self.client.loop.run_until_complete(coro)

    def test_failed_setup_leaves_nothing_behind(self) -> None:
        self._write("    raise ValueError('oh no')\n")
        with self.assertRaisesRegex(ValueError, "oh no"):
            self._run(self.client.load_extension(self.NAME))
        self.assertEqual(len(self.client.commands), 0)

        self._write()
        self._run(self.client.load_extension(self.NAME))
        self.assertIn("hey", self.client.commands)

    def test_reload_keeps_the_command_id(self) -> None:
        self._write()
        self._run(self.client.load_extension(self.NAME))
        old = self.client.commands["hey"]
        old.id = 5
        self._run(self.client.reload_extension(self.NAME))
        self.assertIsNot(self.client.commands["hey"], old)
        self.assertEqual(self.client.commands["hey"].mention, "</hey:5>")

    def test_failed_reload_restores_the_old_cog(self) -> None:
        self._write()
        self._run(self.client.load_extension(self.NAME))
        old = self.client.commands["hey"]
        self._write("    raise ValueError('oh no')\n")
        with self.assertRaisesRegex(RuntimeError, "previous state restored"):
            self._run(self.client.reload_extension(self.NAME))
        self.assertIs(self.client.commands["hey"], old)


if __name__ == "__main__":
    unittest.main()
