import contextlib
import functools
import typing
import unittest

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Annotated, Literal

from discord_http import (
    Attachment, Member, Permissions, Role, TextChannel, User, VoiceChannel,
)
from discord_http.commands import (
    Choice, Cog, Command, Range, SubGroup, after_invoke, allow_contexts, bot_has_permissions,
    check, choices, command, cooldown, default_permissions, describe, file_types, group, guild_only,
    has_permissions, interaction, listener, locales, message_command, user_command,
    Interaction, _get_meta, _COMMAND_META_ATTR,
)
from discord_http.errors import BotMissingPermissions, CheckFailed, CommandOnCooldown, UserMissingPermissions
from discord_http.enums import ChannelType, CommandOptionType, InteractionContextType
from discord_http.response import BaseResponse


def _make_command(func, **overrides) -> Command:
    kwargs = {"command": func, "name": "test", "description": "d"}
    kwargs.update(overrides)
    return Command(**kwargs)


def _first_option(func, **overrides) -> dict:
    return _make_command(func, **overrides).options[0]


class TestCommandNameDescriptionValidation(unittest.TestCase):
    async def _f(self, ctx) -> None:
        pass

    def test_uppercase_name_raises(self) -> None:
        async def f(ctx) -> None:
            pass
        with self.assertRaises(ValueError):
            Command(command=f, name="Test", description="d")

    def test_description_over_100_chars_raises(self) -> None:
        async def f(ctx) -> None:
            pass
        with self.assertRaises(ValueError):
            Command(command=f, name="test", description="x" * 101)

    def test_empty_description_raises(self) -> None:
        async def f(ctx) -> None:
            pass
        with self.assertRaises(ValueError):
            Command(command=f, name="test", description="")

    def test_missing_description_falls_back_to_docstring(self) -> None:
        async def f(ctx) -> None:
            """ A docstring description. """
        cmd = Command(command=f, name="test")
        self.assertEqual(cmd.description, "A docstring description.")


class TestCommandAnnotationInferenceBasicTypes(unittest.TestCase):
    def test_str_annotation(self) -> None:
        async def f(ctx, value: str) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.string))
        self.assertTrue(opt["required"])

    def test_int_annotation(self) -> None:
        async def f(ctx, value: int) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.integer))

    def test_float_annotation(self) -> None:
        async def f(ctx, value: float) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.number))

    def test_bool_annotation(self) -> None:
        async def f(ctx, value: bool) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.boolean))

    def test_default_value_marks_option_not_required(self) -> None:
        async def f(ctx, value: str = "x") -> None:
            pass
        opt = _first_option(f)
        self.assertFalse(opt["required"])

    def test_optional_type_still_required_without_default(self) -> None:
        # Optionality of the Discord option comes from having a default
        # value, not from an `int | None` annotation by itself.
        async def f(ctx, value: int | None) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.integer))
        self.assertTrue(opt["required"])

    def test_optional_type_with_default_is_not_required(self) -> None:
        async def f(ctx, value: int | None = None) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.integer))
        self.assertFalse(opt["required"])

    def test_unrecognized_annotation_falls_back_to_string(self) -> None:
        class Whatever:
            pass

        async def f(ctx, value: Whatever) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.string))

    def test_self_parameter_is_skipped_in_addition_to_ctx(self) -> None:
        async def f(self, ctx, value: str) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["name"], "value")


class TestCommandAnnotationInferenceDiscordTypes(unittest.TestCase):
    def test_member_annotation(self) -> None:
        async def f(ctx, value: Member) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.user))

    def test_user_annotation(self) -> None:
        async def f(ctx, value: User) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.user))

    def test_role_annotation(self) -> None:
        async def f(ctx, value: Role) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.role))

    def test_attachment_annotation(self) -> None:
        async def f(ctx, value: Attachment) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.attachment))

    def test_single_channel_type(self) -> None:
        async def f(ctx, value: TextChannel) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.channel))
        self.assertEqual(opt["channel_types"], [int(ChannelType.guild_text)])

    def test_union_of_channel_types_combines_channel_types(self) -> None:
        async def f(ctx, value: TextChannel | VoiceChannel) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.channel))
        self.assertCountEqual(
            opt["channel_types"],
            [int(ChannelType.guild_text), int(ChannelType.guild_voice)],
        )

    def test_user_then_member_union_resolves_to_user_type(self) -> None:
        async def f(ctx, value: User | Member) -> None:
            pass
        cmd = _make_command(f)
        self.assertEqual(cmd.options[0]["type"], int(CommandOptionType.user))
        self.assertIn("value", cmd._Command__user_member_objects)

    def test_member_then_user_union_resolves_to_user_type(self) -> None:
        async def f(ctx, value: Member | User) -> None:
            pass
        cmd = _make_command(f)
        self.assertEqual(cmd.options[0]["type"], int(CommandOptionType.user))
        self.assertIn("value", cmd._Command__user_member_objects)


class TestCommandAnnotationInferenceChoiceAndRange(unittest.TestCase):
    def test_choice_str_defaults_to_string_type(self) -> None:
        async def f(ctx, value: Choice[str]) -> None:
            pass
        cmd = _make_command(f)
        self.assertEqual(cmd.options[0]["type"], int(CommandOptionType.string))
        self.assertIn("value", cmd._Command__list_choices)

    def test_choice_int_uses_integer_type(self) -> None:
        async def f(ctx, value: Choice[int]) -> None:
            pass
        cmd = _make_command(f)
        self.assertEqual(cmd.options[0]["type"], int(CommandOptionType.integer))

    def test_choice_float_uses_number_type(self) -> None:
        async def f(ctx, value: Choice[float]) -> None:
            pass
        cmd = _make_command(f)
        self.assertEqual(cmd.options[0]["type"], int(CommandOptionType.number))

    def test_literal_annotation_replicates_choice_behaviour(self) -> None:
        from typing import Literal

        async def f(ctx, value: Literal["a", "b"]) -> None:
            pass
        cmd = _make_command(f)
        self.assertEqual(cmd.options[0]["type"], int(CommandOptionType.string))
        self.assertEqual(cmd._meta.choices_params["value"], {"a": "a", "b": "b"})

    def test_range_str_sets_length_bounds(self) -> None:
        async def f(ctx, value: Range[str, 1, 50]) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.string))
        self.assertEqual(opt["min_length"], 1)
        self.assertEqual(opt["max_length"], 50)

    def test_range_int_sets_value_bounds(self) -> None:
        async def f(ctx, value: Range[int, 1, 10]) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.integer))
        self.assertEqual(opt["min_value"], 1)
        self.assertEqual(opt["max_value"], 10)

    def test_range_float_uses_number_type(self) -> None:
        async def f(ctx, value: Range[float, 0.0, 1.0]) -> None:
            pass
        opt = _first_option(f)
        self.assertEqual(opt["type"], int(CommandOptionType.number))


class TestCommandPermissionsChecks(unittest.TestCase):
    def _cmd(self, decorator=None) -> Command:
        async def f(ctx) -> None:
            pass
        if decorator is not None:
            f = decorator(f)
        return _make_command(f)

    def test_has_permissions_returns_zero_without_decorator(self) -> None:
        cmd = self._cmd()
        ctx = SimpleNamespace(user=SimpleNamespace(resolved_permissions=Permissions.none()))
        self.assertEqual(cmd._has_permissions(ctx), Permissions(0))

    def test_has_permissions_is_missing_everything_outside_a_guild(self) -> None:
        # A DM user has no resolved permissions, that must not read as "has them all"
        cmd = self._cmd(has_permissions("manage_messages"))
        ctx = SimpleNamespace(user=SimpleNamespace())
        self.assertIn("manage_messages", cmd._has_permissions(ctx).to_names())

    def test_has_permissions_administrator_bypasses_everything(self) -> None:
        cmd = self._cmd(has_permissions("manage_messages"))
        ctx = SimpleNamespace(
            user=SimpleNamespace(resolved_permissions=Permissions.from_names("administrator")),
        )
        self.assertEqual(cmd._has_permissions(ctx), Permissions(0))

    def test_has_permissions_returns_the_missing_permission(self) -> None:
        cmd = self._cmd(has_permissions("manage_messages"))
        ctx = SimpleNamespace(user=SimpleNamespace(resolved_permissions=Permissions.none()))
        missing = cmd._has_permissions(ctx)
        self.assertIn("manage_messages", missing.to_names())

    def test_bot_has_permissions_returns_zero_without_decorator(self) -> None:
        cmd = self._cmd()
        ctx = SimpleNamespace(app_permissions=Permissions.none())
        self.assertEqual(cmd._bot_has_permissions(ctx), Permissions(0))

    def test_bot_has_permissions_administrator_bypasses_everything(self) -> None:
        cmd = self._cmd(bot_has_permissions("embed_links"))
        ctx = SimpleNamespace(app_permissions=Permissions.from_names("administrator"))
        self.assertEqual(cmd._bot_has_permissions(ctx), Permissions(0))

    def test_bot_has_permissions_returns_the_missing_permission(self) -> None:
        cmd = self._cmd(bot_has_permissions("embed_links"))
        ctx = SimpleNamespace(app_permissions=Permissions.none())
        missing = cmd._bot_has_permissions(ctx)
        self.assertIn("embed_links", missing.to_names())


class TestPermissionDecoratorValidation(unittest.TestCase):
    def test_no_args_leaves_function_untouched(self) -> None:
        async def f(ctx) -> None:
            pass
        result = has_permissions()(f)
        self.assertFalse(hasattr(result, _COMMAND_META_ATTR))

    def test_mixed_permissions_object_and_string_raises(self) -> None:
        # Only args[0] is checked for being a Permissions instance - if it's
        # a string instead, every other arg (including a Permissions object)
        # must also be a string, or this raises.
        async def f(ctx) -> None:
            pass
        with self.assertRaises(TypeError):
            has_permissions("manage_messages", Permissions.none())(f)  # type: ignore[arg-type]

    def test_mixed_string_and_non_string_raises(self) -> None:
        async def f(ctx) -> None:
            pass
        with self.assertRaises(TypeError):
            has_permissions("manage_messages", 123)(f)  # type: ignore[arg-type]

    def test_single_permissions_object_is_accepted(self) -> None:
        async def f(ctx) -> None:
            pass
        perms = Permissions.from_names("manage_messages")
        result = has_permissions(perms)(f)
        self.assertEqual(_get_meta(result).has_permissions, perms)

    def test_default_permissions_sets_attribute(self) -> None:
        async def f(ctx) -> None:
            pass
        result = default_permissions("manage_messages")(f)
        self.assertIn("manage_messages", _get_meta(result).default_permissions.to_names())

    def test_bot_has_permissions_sets_attribute(self) -> None:
        async def f(ctx) -> None:
            pass
        result = bot_has_permissions("embed_links")(f)
        self.assertIn("embed_links", _get_meta(result).bot_has_permissions.to_names())


class TestLocalesValidation(unittest.TestCase):
    def test_valid_locale_and_option_are_stored(self) -> None:
        async def f(ctx, value: str) -> None:
            pass
        result = locales({
            "no": {"_": ("ping", "beskrivelse"), "value": ("verdi",)},
        })(f)
        stored = _get_meta(result).locales
        self.assertIn("no", stored)
        keys = {c.key: c for c in stored["no"]}
        self.assertEqual(keys["_"].name, "ping")
        self.assertEqual(keys["_"].description, "beskrivelse")
        self.assertEqual(keys["value"].name, "verdi")
        self.assertIsNone(keys["value"].description)

    def test_unsupported_locale_is_skipped(self) -> None:
        async def f(ctx) -> None:
            pass
        with self.assertLogs("discord_http", level="WARNING"):
            result = locales({"xx-not-real": {"_": ("a", "b")}})(f)
        self.assertNotIn("xx-not-real", _get_meta(result).locales)

    def test_non_dict_translation_value_is_skipped(self) -> None:
        async def f(ctx) -> None:
            pass
        with self.assertLogs("discord_http", level="WARNING"):
            result = locales({"no": "not-a-dict"})(f)  # type: ignore[arg-type]
        self.assertNotIn("no", _get_meta(result).locales)

    def test_empty_values_tuple_is_skipped(self) -> None:
        async def f(ctx) -> None:
            pass
        with self.assertLogs("discord_http", level="WARNING"):
            result = locales({"no": {"_": ()}})(f)
        self.assertNotIn("no", _get_meta(result).locales)

    def test_all_entries_skipped_means_locale_not_added(self) -> None:
        async def f(ctx) -> None:
            pass
        with self.assertLogs("discord_http", level="WARNING"):
            result = locales({"no": {"_": ()}})(f)
        self.assertEqual(_get_meta(result).locales, {})


class TestSubGroupOptionsRecursiveStripping(unittest.TestCase):
    def test_flat_subcommand_becomes_sub_command_type(self) -> None:
        parent = SubGroup(name="parent", description="d")

        async def sub1(ctx, value: str) -> None:
            pass
        parent.command(name="sub1", description="d1")(sub1)

        options = parent.options
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["type"], int(CommandOptionType.sub_command))
        self.assertEqual(options[0]["options"][0]["name"], "value")

    def test_nested_group_becomes_sub_command_group_type_recursively(self) -> None:
        parent = SubGroup(name="parent", description="d")

        async def group_func(ctx) -> None:
            pass
        nested = parent.group(name="nested", description="d2")(group_func)

        async def sub2(ctx) -> None:
            pass
        nested.command(name="sub2", description="d3")(sub2)

        options = parent.options
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["type"], int(CommandOptionType.sub_command_group))
        inner = options[0]["options"]
        self.assertEqual(inner[0]["name"], "sub2")
        self.assertEqual(inner[0]["type"], int(CommandOptionType.sub_command))

    def test_invalid_top_level_keys_are_stripped(self) -> None:
        parent = SubGroup(name="parent", description="d")

        async def sub1(ctx) -> None:
            pass
        parent.command(name="sub1", description="d1")(sub1)

        option = parent.options[0]
        for key in ("nsfw", "integration_types", "contexts", "default_member_permissions"):
            self.assertNotIn(key, option)


class TestGuardPlacement(unittest.IsolatedAsyncioTestCase):
    """ Guards apply wherever the decorator sits, and group guards cover the commands inside. """

    @staticmethod
    def _ctx(**user) -> SimpleNamespace:
        benchmark = SimpleNamespace(measure=lambda *_a, **_k: contextlib.nullcontext())
        return SimpleNamespace(
            user=SimpleNamespace(**user),
            app_permissions=Permissions.none(),
            benchmark=benchmark,
            created_at=datetime.now(UTC),
            guild=None,
            channel=None,
        )

    def test_decorators_above_command_reach_the_command(self) -> None:
        async def f(ctx) -> None:
            pass

        cmd = _make_command(f)
        has_permissions("administrator")(cmd)
        default_permissions("administrator")(cmd)
        allow_contexts(bot_dm=False)(cmd)
        cooldown(1, 60)(cmd)
        check(lambda ctx: False)(cmd)

        self.assertIn("administrator", cmd._has_permissions(self._ctx()).to_names())
        self.assertIsNotNone(cmd.cooldown)
        self.assertEqual(len(cmd._meta.checks), 1)
        self.assertEqual(cmd.to_dict()["contexts"], [0, 2])
        self.assertIsNotNone(cmd.to_dict()["default_member_permissions"])
        self.assertFalse(hasattr(cmd, _COMMAND_META_ATTR))

    async def test_group_guards_cover_subcommands(self) -> None:
        async def admin(ctx) -> None:
            pass

        for placement in ("below", "above"):
            with self.subTest(placement=placement):
                if placement == "below":
                    grp = group()(has_permissions("administrator")(admin))
                else:
                    grp = has_permissions("administrator")(group()(admin))

                @grp.command()
                async def wipe(ctx) -> None:
                    pass

                nobody = self._ctx(resolved_permissions=Permissions.none())
                self.assertIn("administrator", wipe._has_permissions(nobody).to_names())

                boss = self._ctx(resolved_permissions=Permissions.from_names("administrator"))
                self.assertEqual(wipe._has_permissions(boss), Permissions(0))

    async def test_group_checks_and_cooldown_cover_subcommands(self) -> None:
        async def tools(ctx) -> None:
            pass

        grp = group()(cooldown(1, 60)(check(lambda ctx: ctx.allowed)(tools)))

        @grp.command()
        async def run(ctx) -> None:
            pass

        ctx = self._ctx()
        ctx.allowed = False
        with self.assertRaises(CheckFailed):
            await run._command_checks(ctx)

        ctx.allowed = True
        self.assertTrue(await run._command_checks(ctx))

        run._cooldown_checker(ctx)
        with self.assertRaises(CommandOnCooldown):
            run._cooldown_checker(ctx)

    def test_blocked_subcommand_does_not_use_the_group_cooldown(self) -> None:
        async def tools(ctx) -> None:
            pass

        grp = group()(cooldown(2, 60)(tools))

        @grp.command()
        @cooldown(1, 60)
        async def slow(ctx) -> None:
            pass

        @grp.command()
        async def fast(ctx) -> None:
            pass

        ctx = self._ctx()
        slow._cooldown_checker(ctx)
        for _ in range(3):
            with self.assertRaises(CommandOnCooldown):
                slow._cooldown_checker(ctx)
        fast._cooldown_checker(ctx)
        with self.assertRaises(CommandOnCooldown):
            fast._cooldown_checker(ctx)

    async def test_group_after_invoke_runs_after_the_subcommand_one(self) -> None:
        calls: list[str] = []

        async def tools(ctx) -> None:
            pass

        grp = group()(after_invoke(lambda ctx: calls.append("group"))(tools))

        @grp.command()
        @after_invoke(lambda ctx: calls.append("run"))
        async def run(ctx) -> None:
            pass

        await run._after_invoke(self._ctx())
        self.assertEqual(calls, ["run", "group"])

    def test_group_default_permissions_are_registered(self) -> None:
        async def admin(ctx) -> None:
            pass

        grp = group()(default_permissions("administrator")(allow_contexts(bot_dm=False)(admin)))
        data = grp.to_dict()
        self.assertEqual(data["default_member_permissions"], str(Permissions.administrator.value))
        self.assertEqual(data["contexts"], [0, 2])


class TestIntegrationContexts(unittest.TestCase):
    def test_default_contexts_are_all_ints(self) -> None:
        async def f(ctx) -> None:
            pass
        self.assertEqual(_make_command(f).to_dict()["contexts"], [0, 1, 2])

    def test_allow_contexts_serialises_to_ints(self) -> None:
        async def f(ctx) -> None:
            pass
        f = allow_contexts(bot_dm=False)(f)
        self.assertEqual(
            _get_meta(f).integration_contexts,
            [InteractionContextType.guild, InteractionContextType.private_channel]
        )
        self.assertEqual(_make_command(f).to_dict()["contexts"], [0, 2])

    def test_raw_int_contexts_still_supported(self) -> None:
        async def f(ctx) -> None:
            pass
        _get_meta(f).integration_contexts = [1]
        self.assertEqual(_make_command(f).to_dict()["contexts"], [1])


def _types(cmd: Command) -> list[int]:
    return [opt["type"] for opt in cmd.options]


class TestStringAnnotations(unittest.TestCase):
    """ What `from __future__ import annotations` and quoted types leave behind. """

    def test_future_import(self) -> None:
        scope = {"__name__": "future_bot", "Member": Member, "Range": Range, "Choice": Choice}
        exec(  # noqa: S102, the future import applies to a whole file
            "from __future__ import annotations\n"
            "async def ban(ctx: Context, member: Member, days: int, r: Range[int, 1, 5], c: Choice[int], s: bool = False): ...",
            scope
        )
        cmd = _make_command(scope["ban"])
        self.assertEqual(_types(cmd), [6, 4, 4, 4, 5])
        self.assertEqual(cmd.options[2]["max_value"], 5)

    def test_quoted_types(self) -> None:
        async def f(self, ctx: "NotImported", who: "Member | None", what: typing.Optional["Role"] = None) -> None:  # noqa: F821, UP045
            pass
        self.assertEqual(_types(_make_command(f)), [6, 8])

    def test_partial_and_wrapped_functions(self) -> None:
        async def f(ctx, days: "int") -> None:
            pass

        @functools.wraps(f)
        async def wrapper(*args, **kwargs) -> None:
            pass
        self.assertEqual(_types(_make_command(functools.partial(f))), [4])
        self.assertEqual(_types(_make_command(wrapper)), [4])
        self.assertEqual(_types(_make_command(staticmethod(f))), [4])

    def test_unresolvable_option_names_the_culprit(self) -> None:
        async def f(ctx, who: "OnlyForTypeChecking") -> None:  # noqa: F821
            pass
        with self.assertRaisesRegex(TypeError, "test.*who.*OnlyForTypeChecking"):
            _make_command(f)


class TestLiteralAndAnnotated(unittest.TestCase):
    def _choices(self, func) -> tuple[int, list[dict]]:
        opt = _make_command(func).to_dict()["options"][0]
        return opt["type"], opt.get("choices")

    def test_optional_literal(self) -> None:
        async def f(ctx, value: Literal["x", "y"] | None = None) -> None:
            pass
        self.assertEqual(self._choices(f), (3, [{"name": "x", "value": "x"}, {"name": "y", "value": "y"}]))

    def test_integer_and_float_literal(self) -> None:
        async def i(ctx, value: Literal[1, 2]) -> None:
            pass

        async def n(ctx, value: Literal[1.5]) -> None:
            pass
        self.assertEqual(self._choices(i), (4, [{"name": "1", "value": 1}, {"name": "2", "value": 2}]))
        self.assertEqual(self._choices(n), (10, [{"name": "1.5", "value": 1.5}]))

    def test_mixed_literal_stays_text(self) -> None:
        async def f(ctx, value: Literal[1, "b"]) -> None:
            pass
        self.assertEqual(self._choices(f), (3, [{"name": "1", "value": "1"}, {"name": "b", "value": "b"}]))

    def test_boolean_literal_raises(self) -> None:
        async def f(ctx, value: Literal[True]) -> None:
            pass
        with self.assertRaisesRegex(TypeError, "use bool"):
            _make_command(f)

    def test_annotated_is_unwrapped(self) -> None:
        async def f(ctx, a: Annotated[int, "x"], b: Annotated[Member, "x"] | None = None) -> None:
            pass
        self.assertEqual(_types(_make_command(f)), [4, 6])

    def test_unknown_type_warns(self) -> None:
        async def f(ctx, when: datetime, plain) -> None:
            pass
        with self.assertLogs("discord_http", level="WARNING") as logs:
            self.assertEqual(_types(_make_command(f)), [3, 3])
        self.assertEqual(len(logs.output), 1)
        self.assertIn("option when", logs.output[0])


class TestDeclarationMistakes(unittest.TestCase):
    def test_invalid_names(self) -> None:
        async def f(ctx) -> None:
            pass
        for name in ("my cmd", "bad!", "x" * 33, ""):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    _make_command(f, name=name)
                with self.assertRaises(ValueError):
                    SubGroup(name=name)

    def test_every_script_discord_allows(self) -> None:
        async def f(ctx) -> None:
            pass
        for name in ("a-b_c'1", "blåbær", "नमस्ते", "ที่นี่", "日本語"):
            with self.subTest(name=name):
                self.assertEqual(_make_command(f, name=name).name, name)

    def test_context_menu_names_are_free(self) -> None:
        async def f(ctx, user) -> None:
            pass
        self.assertEqual(user_command(name="Show Avatar!")(f).name, "Show Avatar!")

    def test_invalid_option_name(self) -> None:
        async def f(ctx, userName: str) -> None:  # noqa: N803
            pass
        with self.assertRaisesRegex(ValueError, "userName"):
            _make_command(f)

    def test_required_after_optional(self) -> None:
        async def f(ctx, a: str = "", *, b: str) -> None:
            pass
        with self.assertRaisesRegex(ValueError, "required option b"):
            _make_command(f)

    def test_too_many_options(self) -> None:
        scope: dict = {}
        exec(f"async def f(ctx, {', '.join(f'a{i}' for i in range(26))}): ...", scope)  # noqa: S102
        with self.assertRaisesRegex(ValueError, "limit is 25"):
            _make_command(scope["f"])

    def test_unknown_option_in_decorators(self) -> None:
        for decorator in (describe(usr="x"), choices(usr={"a": "b"}), file_types(usr=["image"])):
            async def f(ctx, user: str) -> None:
                pass
            cmd = _make_command(f)
            for declare in (lambda d=decorator, c=cmd: d(c), lambda d=decorator, g=f: _make_command(d(g))):
                with self.assertLogs("discord_http", level="WARNING") as logs:
                    declare()
                self.assertRegex(logs.output[0], "usr.*valid options: user")

    def test_only_a_real_sync_function_warns(self) -> None:
        async def f(ctx) -> None:
            pass

        def plain(ctx) -> None:
            pass

        @functools.wraps(f)
        def returns_coroutine(ctx) -> None:
            return f(ctx)

        with self.assertNoLogs("discord_http", level="WARNING"):
            _make_command(f)
            _make_command(returns_coroutine)
            _make_command(functools.partial(f))
        with self.assertLogs("discord_http", level="WARNING"):
            _make_command(plain)

    def test_description_error_names_the_command(self) -> None:
        async def f(ctx) -> None:
            pass
        with self.assertRaisesRegex(ValueError, "test"):
            _make_command(f, description="x" * 101)

    def test_group_description_comes_from_the_docstring(self) -> None:
        async def documented(ctx) -> None:
            """ All the settings """

        async def rambling(ctx) -> None:
            pass
        rambling.__doc__ = "x" * 101

        parent = group()(documented)
        self.assertEqual(parent.description, "All the settings")
        self.assertEqual(parent.group()(documented).description, "All the settings")
        self.assertEqual(group(description="mine")(documented).description, "mine")
        with self.assertLogs("discord_http", level="WARNING"):
            self.assertEqual(group()(rambling).description, "...")

    def test_decorators_without_parentheses(self) -> None:
        async def f(ctx) -> None:
            pass
        grp = SubGroup(name="grp")
        for decorator in (command, user_command, message_command, group, listener, interaction, grp.command, grp.group):
            with self.subTest(decorator=decorator), self.assertRaisesRegex(TypeError, "parentheses"):
                decorator(f)  # type: ignore[arg-type]


class TestNameOnlyLocales(unittest.TestCase):
    def test_description_is_left_to_discord(self) -> None:
        async def f(ctx, user: str) -> None:
            pass
        data = _make_command(locales({
            "no": {"_": ("ping",), "user": ["bruker"]},
            "da": {"_": ("ping", "beskrivelse")},
        })(f)).to_dict()
        self.assertEqual(data["name_localizations"], {"no": "ping", "da": "ping"})
        self.assertEqual(data["description_localizations"], {"da": "beskrivelse"})
        self.assertEqual(data["options"][0]["name_localizations"], {"no": "bruker"})
        self.assertEqual(data["options"][0]["description_localizations"], {})

    def test_context_menus_never_get_a_description(self) -> None:
        async def f(ctx, user) -> None:
            pass
        data = user_command()(locales({"no": {"_": ("ping", "beskrivelse")}})(f)).to_dict()
        self.assertEqual(data["name_localizations"], {"no": "ping"})
        self.assertEqual(data["description_localizations"], {})


class _RunContext(SimpleNamespace):
    """ Enough of a context to go through run(), keeping what was scheduled. """
    def __init__(self, **permissions):
        self.scheduled: list = []
        super().__init__(
            user=SimpleNamespace(id=1, **permissions),
            app_permissions=Permissions.none(),
            benchmark=SimpleNamespace(measure=lambda *_a, **_k: contextlib.nullcontext()),
            created_at=datetime.now(UTC),
            guild=None,
            channel=None,
            bot=SimpleNamespace(_create_interaction_task=lambda coro, *, name: self.scheduled.append(coro)),
        )


class TestNestedGroups(unittest.IsolatedAsyncioTestCase):
    async def test_add_group_keeps_the_parent_guards(self) -> None:
        async def adm(ctx) -> None:
            pass
        nested = group()(has_permissions("administrator")(adm)).add_group("n")

        @nested.command()
        async def go(ctx) -> None:
            pass
        with self.assertRaises(UserMissingPermissions):
            await go.run(_RunContext(resolved_permissions=Permissions.none()))

    async def test_group_after_invoke_runs_for_a_plain_subcommand(self) -> None:
        calls: list[str] = []

        async def tools(ctx) -> None:
            pass
        grp = group()(after_invoke(lambda ctx: calls.append("group"))(tools))

        @grp.command()
        async def plain(ctx) -> None:
            pass
        ctx = _RunContext()
        await plain.run(ctx)
        for coro in ctx.scheduled:
            await coro
        self.assertEqual(calls, ["group"])


class TestCogWithOutsideGroup(unittest.IsolatedAsyncioTestCase):
    async def test_nested_commands_get_their_cog(self) -> None:
        outer = SubGroup(name="settings", description="d")

        class Settings(Cog):
            @outer.group(name="lang", description="d")
            async def lang(self, ctx) -> None:
                pass

            @lang.command(name="set", description="d")
            async def set_lang(self, ctx) -> None:
                pass

            @outer.command(name="reset", description="d")
            async def reset(self, ctx) -> None:
                pass

        added = []
        cog = Settings()
        await cog._inject(SimpleNamespace(_cogs={}, add_command=added.append))  # type: ignore[arg-type]
        self.assertEqual(added, [])
        self.assertIs(outer.subcommands["lang"].subcommands["set"].cog, cog)
        self.assertIs(outer.subcommands["reset"].cog, cog)


class TestInteractionGuards(unittest.IsolatedAsyncioTestCase):
    async def test_guards_run_in_both_decorator_orders(self) -> None:
        nobody = {"resolved_permissions": Permissions.none()}
        for decorator, error in (
            (has_permissions("administrator"), UserMissingPermissions),
            (bot_has_permissions("embed_links"), BotMissingPermissions),
            (check(lambda ctx: False), CheckFailed),
            (guild_only(), CheckFailed),
        ):
            async def handler(ctx) -> BaseResponse:
                return BaseResponse()

            for inter in (
                decorator(interaction("cid")(handler)),
                interaction("cid")(decorator(handler)),
            ):
                with self.subTest(error=error), self.assertRaises(error):
                    await inter.run(_RunContext(**nobody))

    async def test_cooldown(self) -> None:
        async def handler(ctx) -> BaseResponse:
            return BaseResponse()
        for inter in (cooldown(1, 60)(interaction("a")(handler)), interaction("b")(cooldown(1, 60)(handler))):
            ctx = _RunContext()
            await inter.run(ctx)
            with self.assertRaises(CommandOnCooldown):
                await inter.run(ctx)

    async def test_after_invoke_is_scheduled(self) -> None:
        calls: list[int] = []

        async def handler(ctx) -> BaseResponse:
            return BaseResponse()
        ctx = _RunContext()
        await interaction("a")(after_invoke(lambda ctx: calls.append(1))(handler)).run(ctx)
        for coro in ctx.scheduled:
            await coro
        self.assertEqual(calls, [1])

    async def test_bound_method_handler(self) -> None:
        class Thing:
            async def handler(self, ctx) -> BaseResponse:
                return BaseResponse()
        self.assertIsInstance(await Interaction(Thing().handler, "x").run(_RunContext()), BaseResponse)

    def test_command_only_decorators_raise(self) -> None:
        for decorator in (
            describe(a="b"), choices(a={"b": "c"}), default_permissions("administrator"), locales({"no": {"_": ("a",)}}),
        ):
            async def handler(ctx) -> BaseResponse:
                return BaseResponse()
            with self.assertRaisesRegex(TypeError, "only works on commands"):
                decorator(interaction("cid")(handler))
            with self.assertRaisesRegex(TypeError, "only works on commands"):
                interaction("cid")(decorator(handler))


if __name__ == "__main__":
    unittest.main()
