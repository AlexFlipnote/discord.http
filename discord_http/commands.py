import functools
import inspect
import logging
import re
import sys
import time
import unicodedata

from collections.abc import Callable, Coroutine, Iterable, Sequence
from dataclasses import dataclass, field, replace
from types import SimpleNamespace, UnionType
from typing import (
    TYPE_CHECKING, Union, Protocol,
    Generic, TypeVar, Literal, Any,
    runtime_checkable, get_origin, get_args, get_type_hints
)

from . import utils
from .channel import (
    TextChannel, VoiceChannel,
    CategoryChannel, NewsThread,
    PublicThread, PrivateThread, StageChannel,
    DirectoryChannel, ForumChannel, StoreChannel,
    NewsChannel, BaseChannel, Thread
)
from .cooldowns import BucketType, Cooldown, CooldownCache
from .enums import ApplicationCommandType, CommandOptionType, ChannelType, InteractionContextType
from .errors import (
    UserMissingPermissions, BotMissingPermissions, CheckFailed,
    InvalidMember, CommandOnCooldown
)
from .flags import Permissions
from .member import Member
from .message import Attachment
from .utils import Snowflake
from .response import BaseResponse, AutocompleteResponse
from .role import Role
from .tasks import Loop
from .user import User
import builtins

if TYPE_CHECKING:
    from .client import Client
    from .context import Context

ChoiceT = TypeVar("ChoiceT", str, int, float)
ConverterT = TypeVar("ConverterT", covariant=True)
FuncT = TypeVar("FuncT")

LocaleTypes = Literal[
    "id", "da", "de", "en-GB", "en-US", "es-ES", "fr",
    "es-419", "hr", "fr", "it", "lt", "hu", "nl", "no", "pl", "pt-BR",
    "ro", "fi", "sv-SE", "vi", "tr", "cs", "el", "bg",
    "ru", "uk", "hi", "th", "zh-CN", "ja", "zh-TW", "ko"
]
ValidLocalesList = get_args(LocaleTypes)

channel_types = {
    BaseChannel: [g for g in ChannelType],
    TextChannel: [ChannelType.guild_text],
    VoiceChannel: [ChannelType.guild_voice],
    CategoryChannel: [ChannelType.guild_category],
    NewsChannel: [ChannelType.guild_news],
    StoreChannel: [ChannelType.guild_store],
    NewsThread: [ChannelType.guild_news_thread],
    PublicThread: [ChannelType.guild_public_thread],
    PrivateThread: [ChannelType.guild_private_thread],
    StageChannel: [ChannelType.guild_stage_voice],
    DirectoryChannel: [ChannelType.guild_directory],
    ForumChannel: [ChannelType.guild_forum],
    Thread: [
        ChannelType.guild_news_thread,
        ChannelType.guild_public_thread,
        ChannelType.guild_private_thread
    ]
}

_literal_types: dict[type, CommandOptionType] = {
    str: CommandOptionType.string,
    int: CommandOptionType.integer,
    float: CommandOptionType.number
}

_log = logging.getLogger(__name__)

__all__ = (
    "Choice",
    "Cog",
    "Command",
    "Converter",
    "Interaction",
    "Listener",
    "LocaleContainer",
    "PartialCommand",
    "Range",
    "SubCommand",
    "SubGroup",
)


class Cog:
    """ Represents a cog, a collection of commands, listeners, and interactions. """
    _cog_commands: dict[tuple[int, str], "Command"]
    _cog_interactions: dict[str, "Interaction"]
    _cog_listeners: dict[str, "Listener"]
    _cog_loops: dict[str, Loop]
    _cog_nested: list["Command"]

    def __new__(cls, *args, **kwargs):  # ruff: ignore[unannotated-args, unused-static-method-parameter]
        """ Create a new cog. """
        commands = {}
        listeners = {}
        interactions = {}
        loops = {}
        nested = []

        for base in reversed(cls.__mro__):
            for _, value in base.__dict__.items():
                match value:
                    case x if isinstance(x, SubCommand):
                        nested.append(x)  # Do not overwrite commands just in case

                    case x if isinstance(x, Command):
                        if x.parent is not None:
                            nested.append(x)
                            continue

                        key = (x.type, x.name)
                        previous = commands.get(key, x)
                        if previous is not x and previous in base.__dict__.values():
                            _log.warning(f"{cls.__name__} has more than one command named {x.name}, only the last one is used")
                        commands[key] = x

                    case x if isinstance(x, Interaction):
                        interactions[value.custom_id] = value

                    case x if isinstance(x, Listener):
                        listeners[value.name] = value

                    case x if isinstance(x, Loop):
                        loops[value.func.__name__] = value

        cls._cog_commands = commands
        cls._cog_interactions = interactions
        cls._cog_listeners = listeners
        cls._cog_loops = loops
        cls._cog_nested = nested

        return super().__new__(cls)

    def _claim_command(self, cmd: "Command") -> None:
        """ Makes this cog the owner of a command, including everything inside it if it is a group. """
        cmd.cog = self
        if isinstance(cmd, SubGroup):
            for subcmd in cmd.subcommands.values():
                self._claim_command(subcmd)

    async def _inject(self, bot: "Client") -> None:
        await self.cog_load()

        module_name = self.__class__.__module__

        if module_name not in bot._cogs:
            bot._cogs[module_name] = []
        bot._cogs[module_name].append(self)

        for cmd in self._cog_nested:
            self._claim_command(cmd)

        for cmd in self._cog_commands.values():
            self._claim_command(cmd)
            bot.add_command(cmd)

        for listener in self._cog_listeners.values():
            listener.cog = self
            bot.add_listener(listener)

        for interaction in self._cog_interactions.values():
            interaction.cog = self
            bot.add_interaction(interaction)

    async def _eject(self, bot: "Client") -> None:
        await self.cog_unload()

        module_name = self.__class__.__module__
        if module_name in bot._cogs:
            bot._cogs[module_name].remove(self)

        for cmd in self._cog_commands.values():
            bot.remove_command(cmd)

        for listener in self._cog_listeners.values():
            bot.remove_listener(listener)

        for interaction in self._cog_interactions.values():
            bot.remove_interaction(interaction)

        for name in self._cog_loops:
            bound_loop = getattr(self, name, None)
            if isinstance(bound_loop, Loop):
                bound_loop.cancel()

    async def cog_load(self) -> None:
        """ Called before the cog is loaded. """

    async def cog_unload(self) -> None:
        """ Called before the cog is unloaded. """


class PartialCommand(Snowflake):
    """ Represents a partial command, usually from an event. """
    def __init__(self, data: dict):
        super().__init__(id=int(data["id"]))

        self.name: str = data["name"]
        """ The name of the command. """

        self.guild_id: int | None = utils.get_int(data, "guild_id")
        """ The ID of the guild this command is in, or None if it's a global command. """

    def __repr__(self):
        return f"<PartialCommand id={self.id} name={self.name}>"

    def __str__(self) -> str:
        return self.name


class LocaleContainer:
    """ Represents a container for localized names and descriptions. """

    __slots__ = ("description", "key", "name")

    def __init__(
        self,
        key: str,
        name: str,
        description: str | None = None
    ):
        self.key: str = key
        """ The key of the option this localization is for, or "_" for the command itself. """

        self.name: str = name
        """ The localized name. """

        self.description: str | None = description or None
        """ The localized description, `None` if only the name was translated. """


@runtime_checkable
class Converter(Protocol[ConverterT]):
    """
    The base class of converting strings to whatever you desire.

    Instead of needing to implement checks inside the command, you can
    use this to convert the value on runtime, both in sync and async mode.
    """
    async def convert(self, ctx: "Context", value: str) -> ConverterT:
        """
        The function where you implement the logic of converting the value into whatever you need to be outputted in command.

        Parameters
        ----------
        ctx
            Context of the bot
        value
            The value returned by the argument in command

        Returns
        -------
            Your converted value
        """
        raise NotImplementedError("convert not implemented")


@dataclass
class _CommandMeta:
    """
    Typed metadata a decorator attaches to a function.

    A decorator (`@commands.check`, `@commands.cooldown`, etc.) attaches this to a
    bare function, before it's known whether that function will end up wrapped in a `Command`.

    `Command.__init__` reads this once (via `_get_meta`) and copies each field onto itself,
    so this class only exists to give decorators one common, typed place to write to instead
    of inventing a new `func.__whatever__` string attribute per decorator.
    """
    checks: list[tuple[utils.NamedCallable, bool]] = field(default_factory=list)
    before_invoke: tuple[Callable, bool] | None = None
    after_invoke: tuple[Callable, bool] | None = None
    cooldown: "CooldownCache | None" = None
    locales: dict[LocaleTypes, list["LocaleContainer"]] = field(default_factory=dict)
    describe_params: dict[str, str] = field(default_factory=dict)
    file_types: dict[str, list[str]] = field(default_factory=dict)
    integration_contexts: list[InteractionContextType | int] | None = None
    choices_params: dict[str, dict] = field(default_factory=dict)
    nsfw: bool = False
    default_permissions: Permissions | None = None
    has_permissions: Permissions | None = None
    bot_has_permissions: Permissions | None = None

    def copy(self) -> "_CommandMeta":
        """ A copy that can be changed without touching the function it came from. """
        return replace(self, checks=list(self.checks), choices_params=dict(self.choices_params))


_COMMAND_META_ATTR = "__discord_http_command_meta__"

_COMMAND_ONLY_META = {
    "choices_params": "choices",
    "default_permissions": "default_permissions",
    "describe_params": "describe",
    "file_types": "file_types",
    "locales": "locales",
}


def _get_meta(func: object) -> _CommandMeta:
    """ Get (or lazily create) the typed `_CommandMeta` attached to a function by decorators. """
    # A decorator placed above `@command()` or `@group()` gets the finished object,
    # write to the metadata it actually reads instead of one nothing looks at
    if isinstance(func, _Guarded):
        return func._meta

    meta = getattr(func, _COMMAND_META_ATTR, None)
    if meta is None:
        meta = _CommandMeta()
        setattr(func, _COMMAND_META_ATTR, meta)
    return meta


def _get_command_meta(func: object, decorator: str) -> _CommandMeta:
    """ Same as `_get_meta`, for the decorators that only mean something on a command. """
    if isinstance(func, Interaction):
        raise TypeError(f"@{decorator} only works on commands, not on interaction {func.custom_id}")
    return _get_meta(func)


def _take_meta(func: object) -> _CommandMeta:
    """ Get a copy of what decorators attached to a function, without attaching anything itself. """
    meta: _CommandMeta | None = getattr(func, _COMMAND_META_ATTR, None)
    return _CommandMeta() if meta is None else meta.copy()


class _CommandFunc(Protocol):
    """ A coroutine function that returns a response, which is what every command has to be. """

    @property
    def __name__(self) -> str: ...  # noqa: PLW3201, the attribute every function has

    def __call__(self, *args: Any, **kwargs: Any) -> Coroutine[Any, Any, BaseResponse]: ...  # noqa: ANN401


def _reject_bare_decorator(value: object, decorator: str) -> None:
    """ Without parentheses the function arrives as the name, and nothing ever gets registered. """
    if callable(value):
        raise TypeError(f"@{decorator} is missing its parentheses, use @{decorator}(...) instead")


def _unwrap_function(func: Callable) -> Callable:
    """ Digs out the function somebody actually wrote, from under partials, staticmethods and wrappers. """
    while True:
        if isinstance(func, functools.partial):
            func = func.func
        elif (inner := getattr(func, "__wrapped__", None)) is not None:
            func = inner
        else:
            return func


def _is_coroutine_function(func: Callable) -> bool:
    inner = _unwrap_function(func)
    return any(
        inspect.iscoroutinefunction(f)
        for f in (func, inner, getattr(inner, "__call__", None))  # noqa: B004, callable objects count too
    )


def _option_parameters(func: Callable) -> list[inspect.Parameter]:
    """ The parameters of a command that are options, so everything after self and ctx. """
    if sys.version_info >= (3, 14):
        from annotationlib import Format

        # The default evaluates everything, then dies because ctx was imported under TYPE_CHECKING
        sig = inspect.signature(func, annotation_format=Format.FORWARDREF)
    else:
        sig = inspect.signature(func)

    skip = 2 if "self" in sig.parameters else 1
    return list(sig.parameters.values())[skip:]


def _resolve_annotation(
    func: Callable,
    parameter: inspect.Parameter,
    name: str
) -> Any:  # ruff: ignore[any-type]
    """
    Turns the annotation of an option into the real type.

    Quoted annotations and `from __future__ import annotations` leave a string behind.
    `Annotated[T, ...]` becomes T on the way.

    Parameters
    ----------
    func
        The function of the command
    parameter
        The parameter to get the type of
    name
        The name of the command, used in the error

    Returns
    -------
        The type of the option

    Raises
    ------
    TypeError
        The annotation could not be resolved
    """
    if parameter.annotation is parameter.empty:
        return parameter.empty

    inner = _unwrap_function(func)
    scope = getattr(inner, "__globals__", None)
    if scope is None:
        scope = getattr(inner.__call__, "__globals__", {})

    try:
        # One at a time, get_type_hints on the whole function chokes on ctx
        return get_type_hints(
            SimpleNamespace(__annotations__={parameter.name: parameter.annotation}),
            globalns=scope
        )[parameter.name]
    except Exception as e:
        raise TypeError(
            f"Command {name}: could not resolve the type of option {parameter.name} ({e}). "
            "It has to be importable at runtime, so not only under TYPE_CHECKING or inside another function."
        ) from e


def _validate_name(name: str, what: str) -> None:
    """ Raises for a name that Discord refuses anyway. """
    if name != name.lower():
        raise ValueError(f"{what} must be lowercase.")

    # Thai and Hindi need the marks (M) for normal words, isalnum() doesn't care
    if not 1 <= len(name) <= 32 or not all(
        c in "-_'" or unicodedata.category(c)[0] in "LMN"
        for c in name
    ):
        raise ValueError(f"{what} must be 1 to 32 characters, using only letters, numbers, - and _.")


def _group_description(func: Callable, description: str | None) -> str | None:
    """ The description of a group, taken from the docstring of its function if there is none. """
    if description is not None:
        return description

    doc: str = (func.__doc__ or "").strip()
    if len(doc) > 100:
        _log.warning(f"Group {getattr(func, '__name__', func)}: docstring is over 100 characters, not used as description")
        return None

    return doc or None


class _Guarded:
    """ The checks, permissions and cooldowns shared by commands and interactions. """

    __slots__ = ()

    _meta: _CommandMeta
    cooldown: "CooldownCache | None"

    def _guard_chain(self) -> Sequence["_Guarded"]:
        """ Everything whose guards apply here, outermost first. """
        return (self,)

    def _required_permissions(self, attr: str) -> Permissions | None:
        """ The permissions required here and by every group above it, combined. """
        required: Permissions | None = None
        for cmd in self._guard_chain():
            perms: Permissions | None = getattr(cmd._meta, attr)
            if perms is not None:
                required = perms if required is None else required | perms
        return required

    def _has_permissions(self, ctx: "Context") -> Permissions:
        if (perms := self._required_permissions("has_permissions")) is None:
            return Permissions(0)

        resolved_perms: Permissions | None = getattr(
            ctx.user, "resolved_permissions", None
        )

        if resolved_perms is None:
            # Outside a guild there are no permissions to hold, so nothing is granted
            return perms

        if Permissions.administrator in resolved_perms:
            return Permissions(0)

        return Permissions(sum(
            flag.value for flag in perms
            if flag not in resolved_perms
        ))

    def _bot_has_permissions(self, ctx: "Context") -> Permissions:
        if (perms := self._required_permissions("bot_has_permissions")) is None:
            return Permissions(0)
        if Permissions.administrator in ctx.app_permissions:
            return Permissions(0)

        return Permissions(sum(
            flag.value for flag in perms
            if flag not in ctx.app_permissions
        ))

    async def _command_checks(self, ctx: "Context") -> bool:
        for cmd in self._guard_chain():
            for g, is_coro in cmd._meta.checks:
                if is_coro:
                    result = await g(ctx)
                else:
                    result = g(ctx)

                if result is not True:
                    raise CheckFailed(f"Check {g.__name__} failed.")

        return True

    async def _before_invoke(self, ctx: "Context") -> bool:
        for cmd in self._guard_chain():
            if cmd._meta.before_invoke is None:
                continue

            func, is_coro = cmd._meta.before_invoke

            if is_coro:
                result = await func(ctx)
            else:
                result = func(ctx)

            if result is not True:
                raise CheckFailed("Before invoke failed.")

        return True

    async def _after_invoke(self, ctx: "Context") -> None:
        # Innermost first, the reverse of before_invoke
        for cmd in reversed(self._guard_chain()):
            if cmd._meta.after_invoke is None:
                continue

            func, is_coro = cmd._meta.after_invoke

            if is_coro:
                await func(ctx)
            else:
                func(ctx)

    def _cooldown_checker(self, ctx: "Context") -> None:
        cooldowns = [
            cmd.cooldown for cmd in self._guard_chain()
            if cmd.cooldown is not None
        ]

        # Most commands have no cooldown, stop wasting time for common...
        if not cooldowns:
            return

        current = ctx.created_at.timestamp()
        buckets = [cooldown.get_bucket(ctx, current) for cooldown in cooldowns]

        # Check every bucket before taking a token from any, so a blocked
        # subcommand does not use up its group's cooldown for its siblings
        for bucket in buckets:
            if bucket.get_tokens(current) == 0:
                raise CommandOnCooldown(bucket, bucket.get_retry_after(current))

        for bucket in buckets:
            bucket.update_rate_limit(current)

    async def _run_guards(self, ctx: "Context") -> None:
        """ Raises a `CheckFailed` if anything says no. """
        await self._before_invoke(ctx)
        await self._command_checks(ctx)

        if perms_user := self._has_permissions(ctx):
            raise UserMissingPermissions(perms_user)

        if perms_bot := self._bot_has_permissions(ctx):
            raise BotMissingPermissions(perms_bot)

        self._cooldown_checker(ctx)

    def _schedule_after_invoke(self, ctx: "Context") -> None:
        if all(cmd._meta.after_invoke is None for cmd in self._guard_chain()):
            return

        ctx.bot._create_interaction_task(
            self._after_invoke(ctx),
            name=f"discord.http/after-invoke:{int(time.time())}"
        )


class Command(_Guarded):
    """ Represents a Discord command. """
    def __init__(
        self,
        command: Callable,
        name: str,
        description: str | None = None,
        guild_ids: list[Snowflake | int] | None = None,
        guild_install: bool = True,
        user_install: bool = False,
        cmd_type: ApplicationCommandType = ApplicationCommandType.chat_input,
        parent: "SubGroup | None" = None
    ):
        self.id: int | None = None
        """ The ID of the command, None if it's not registered yet. """

        self.command: Callable = command
        """ The function that is called when the command is invoked. """

        self.cog: "Cog | None" = None
        """ The cog this command belongs to, None if it does not belong to a cog. """

        self.type: int = int(cmd_type)
        """ The type of the command, either 1 for chat input, 2 for user context menu, or 3 for message context menu. """

        self.name: str = name
        """ The name of the command. """

        self.description: str | None = description
        """ The description of the command, only applicable for chat input commands. """

        self.options: list[dict] = []
        """ The options of the command, only applicable for chat input commands. """

        self.parent: "SubGroup | None" = parent
        """ The parent subcommand group of this command, if it is a subcommand. """

        self.guild_install: bool = guild_install
        """ Whether this command should be installed in guilds or not. """

        self.user_install: bool = user_install
        """ Whether this command should be installed for users or not. """

        self.list_autocompletes: dict[str, Callable] = {}
        """ A mapping of option names to their autocomplete functions. """

        self.guild_ids: list[Snowflake | int] = guild_ids or []
        """ A list of guild IDs this command is in, empty if it's a global command. """

        self._converters: dict[str, tuple[builtins.type[Converter], bool]] = {}

        self.__list_choices: list[str] = []
        self.__user_objects: dict[str, builtins.type[Member | User]] = {}
        self.__user_member_objects: list[str] = []

        self._meta: _CommandMeta = _take_meta(command)

        self.cooldown: "CooldownCache | None" = self._meta.cooldown
        """ The cooldown rule of the command, if any. """

        if self.type == ApplicationCommandType.chat_input:
            if self.description is None:
                self.description = command.__doc__ or "No description provided."
                self.description = self.description.strip()  # Strip whitespace mainly due to docstrings

            _validate_name(self.name, f"Command name '{self.name}'")

            if not 1 <= len(self.description) <= 100:
                raise ValueError(f"Command {self.name}: descriptions must be between 1 and 100 characters.")

        else:
            self.description = None

        if not _is_coroutine_function(command):
            _log.warning(f"Command {self.name}: the function is not async, it will fail unless it returns a coroutine")

        if (
            self.type is ApplicationCommandType.chat_input.value and
            not self.options
        ):
            self.options = []

            for parameter in _option_parameters(self.command):
                # I am not proud of this, but it works...

                raw_annotation = _resolve_annotation(self.command, parameter, self.name)
                annotation = utils.unwrap_optional(raw_annotation)
                origin = get_origin(annotation) or annotation
                args = get_args(annotation)

                option: dict[str, Any] = {}
                channel_options: list[ChannelType] = []

                # Check if there are multiple types, looking for:
                # - Union[Any, ...] / Optional[Any] / type | None  # ruff: ignore[commented-out-code]

                if get_origin(annotation) is Union:
                    # Example: Optional[int] -> Union[int, NoneType]
                    # or Union[TextChannel, VoiceChannel]
                    non_none_args = [a for a in args if a is not type(None)]

                    # If it's Optional[T], unwrap to T
                    if len(non_none_args) == 1:
                        annotation = non_none_args[0]
                        origin = get_origin(annotation) or annotation
                        args = get_args(annotation)

                # If it's a union of channel types, handle accordingly
                # NoneType is ignored so "TextChannel | VoiceChannel | None" also works
                channel_args = [
                    a for a in get_args(raw_annotation)
                    if a is not type(None)
                ]

                if get_origin(raw_annotation) in (Union, UnionType) and channel_args and all(
                    isinstance(a, type) and
                    a in channel_types for a in channel_args
                ):
                    origin = channel_args[0]  # Just pick the first one, does not matter
                    for a in channel_args:
                        channel_options.extend(channel_types[a])

                # If it's a union, and first arg is User, then second is Member
                if (
                    get_origin(raw_annotation) in (Union, UnionType) and
                    2 <= len(get_args(raw_annotation)) <= 3 and  # No more than 3 args, no less than 2
                    (
                        # Allow "Member | User" and "User | Member"
                        # But strictly only these two ways
                        (
                            get_args(raw_annotation)[0] is User and
                            get_args(raw_annotation)[1] is Member
                        ) or
                        (
                            get_args(raw_annotation)[1] is User and
                            get_args(raw_annotation)[0] is Member
                        )
                    )
                ):
                    origin = get_args(raw_annotation)[0]
                    self.__user_member_objects.append(parameter.name)

                if origin is User or origin is Member:
                    ptype = CommandOptionType.user
                    self.__user_objects[parameter.name] = origin

                elif origin in channel_types:
                    ptype = CommandOptionType.channel

                    if channel_options:
                        # Union[] was used for channels
                        option.update({
                            "channel_types": [int(i) for i in channel_options]
                        })
                    else:
                        # Just a regular channel type
                        option.update({
                            "channel_types": [
                                int(i) for i in channel_types[origin]
                            ]
                        })

                elif origin == Attachment:
                    ptype = CommandOptionType.attachment

                elif origin == Role:
                    ptype = CommandOptionType.role

                elif isinstance(annotation, type) and issubclass(annotation, Choice):
                    self.__list_choices.append(parameter.name)

                    ptype = _literal_types.get(
                        getattr(annotation, "__choice_type__", str),
                        CommandOptionType.string
                    )

                # If literal, replicate Choice
                elif origin is Literal:
                    kinds = {type(g) for g in args}
                    if kinds == {bool}:
                        raise TypeError(
                            f"Command {self.name}: option {parameter.name} is a Literal of booleans, use bool instead"
                        )

                    kind = kinds.pop() if len(kinds) == 1 else str
                    if kind not in _literal_types:
                        kind = str

                    ptype = _literal_types[kind]
                    self._meta.choices_params[parameter.name] = {
                        kind(g): str(g) for g in args
                    }

                elif isinstance(annotation, type) and issubclass(annotation, _RangeClass):
                    typ = getattr(annotation, "__range_type__", str)
                    min_val = getattr(annotation, "__range_min__", None)
                    max_val = getattr(annotation, "__range_max__", None)

                    if typ is str:
                        ptype = CommandOptionType.string
                        option.update({
                            "min_length": min_val,
                            "max_length": max_val
                        })

                    elif typ is int or typ is float:
                        ptype = CommandOptionType.integer if typ is int else CommandOptionType.number
                        option.update({
                            "min_value": min_val,
                            "max_value": max_val
                        })

                    else:
                        raise TypeError(
                            f"Range type must be str, int, or float, not {typ}"
                        )

                elif origin is int:
                    ptype = CommandOptionType.integer

                elif origin is bool:
                    ptype = CommandOptionType.boolean

                elif origin is float:
                    ptype = CommandOptionType.number

                elif origin is str:
                    ptype = CommandOptionType.string

                elif isinstance(origin, type) and issubclass(origin, Converter):
                    self._converters[parameter.name] = (
                        origin,
                        inspect.iscoroutinefunction(origin.convert)
                    )
                    ptype = CommandOptionType.string

                else:
                    ptype = CommandOptionType.string
                    if annotation is not parameter.empty and annotation is not Any:
                        _log.warning(
                            f"Command {self.name}: option {parameter.name} has the unsupported type "
                            f"{annotation!r}, the command will receive a string"
                        )

                _validate_name(parameter.name, f"Command {self.name}: option name '{parameter.name}'")

                option.update({
                    "name": parameter.name,
                    "description": "…",
                    "type": ptype.value,
                    "required": (parameter.default == parameter.empty),
                    "autocomplete": False,
                    "name_localizations": {},
                    "description_localizations": {},
                })

                self.options.append(option)

            self._validate_options()
            self._warn_unknown_options("describe", self._meta.describe_params)
            self._warn_unknown_options("choices", self._meta.choices_params)
            self._warn_unknown_options("file_types", self._meta.file_types)

    def _validate_options(self) -> None:
        """ Raises for a list of options that Discord refuses anyway. """
        if len(self.options) > 25:
            raise ValueError(f"Command {self.name}: has {len(self.options)} options, the limit is 25")

        optional: str | None = None
        for option in self.options:
            if not option["required"]:
                optional = option["name"]
            elif optional is not None:
                raise ValueError(
                    f"Command {self.name}: required option {option['name']} "
                    f"must come before the optional {optional}"
                )

    def _warn_unknown_options(self, decorator: str, names: Iterable[str]) -> None:
        """ Warns if a decorator was given an option that the command does not have. """
        if isinstance(self, SubGroup) or self.type != ApplicationCommandType.chat_input:
            return

        if unknown := [name for name in names if not self._find_option(name)]:
            valid = ", ".join(option["name"] for option in self.options) or "none"
            # Not worth killing a bot over an option someone removed ages ago
            _log.warning(
                f"Command {self.name}: @{decorator} has unknown options "
                f"{', '.join(unknown)} (valid options: {valid})"
            )

    def __repr__(self) -> str:
        return f"<Command name='{self.name}'>"

    @property
    def mention(self) -> str:
        """ A mentionable string for the command. """
        if self.id:
            return f"</{self.name}:{self.id}>"
        return f"`/{self.name}`"

    def mention_sub(self, suffix: str) -> str:
        """
        Returns a mentionable string for a subcommand.

        Parameters
        ----------
        suffix
            The subcommand name.

        Returns
        -------
            The mentionable string.
        """
        if self.id:
            return f"</{self.name} {suffix}:{self.id}>"
        return f"`/{self.name} {suffix}`"

    async def _make_context_and_run(
        self,
        context: "Context"
    ) -> BaseResponse:
        args, kwargs = await context._create_args()

        for name, values in self._meta.choices_params.items():
            if name not in kwargs:
                continue
            if name not in self.__list_choices:
                continue
            kwargs[name] = Choice(
                kwargs[name], values[kwargs[name]]
            )

        for name, value in self.__user_objects.items():
            if name not in kwargs:
                continue

            if name in self.__user_member_objects:
                # Take whatever was first, go for it
                # Can be either Member or User
                continue

            if (
                isinstance(kwargs[name], Member) and
                value is User
            ):
                # Force User if command is expecting a User, but got a Member
                kwargs[name] = kwargs[name]._user

            if not isinstance(kwargs[name], value):
                raise InvalidMember(
                    f"User given by the command `(parameter: {name})` "
                    "is not a member of a guild."
                )

        result = await self.run(context, *args, **kwargs)

        if not isinstance(result, BaseResponse):
            raise TypeError(
                f"Command {self.name} must return a "
                f"Response object, not {type(result)}."
            )

        return result

    def _guard_chain(self) -> Sequence["Command"]:
        """ The groups this command sits in, outermost first, followed by the command itself. """
        chain: list[Command] = [self]
        parent = self.parent
        while parent is not None:
            chain.append(parent)
            parent = parent.parent
        chain.reverse()
        return chain

    async def run(
        self,
        context: "Context",
        *args,  # ruff: ignore[unannotated-args]
        **kwargs
    ) -> BaseResponse:
        """
        Runs the command.

        Parameters
        ----------
        context
            The context of the command.
        *args
            The arguments of the command.
        **kwargs
            The keyword arguments of the command.

        Returns
        -------
            The return type of the command, used by backend.py

        Raises
        ------
        UserMissingPermissions
            User that ran the command is missing permissions.
        BotMissingPermissions
            Bot is missing permissions.
        """
        await self._run_guards(context)

        with context.benchmark.measure("command"):
            if self.cog is not None:
                response = await self.command(self.cog, context, *args, **kwargs)
            else:
                response = await self.command(context, *args, **kwargs)

        self._schedule_after_invoke(context)
        return response

    async def run_autocomplete(
        self,
        context: "Context",
        name: str,
        current: str
    ) -> dict:
        """
        Runs the autocomplete.

        Parameters
        ----------
        context
            Context object for the command
        name
            Name of the option
        current
            Current value of the option

        Returns
        -------
            The return type of the command, used by backend.py

        Raises
        ------
        TypeError
            Autocomplete must return an AutocompleteResponse object
        """
        with context.benchmark.measure("autocomplete"):
            if self.cog is not None:
                result = await self.list_autocompletes[name](self.cog, context, current)
            else:
                result = await self.list_autocompletes[name](context, current)

        if isinstance(result, AutocompleteResponse):
            return result.to_dict()
        raise TypeError("Autocomplete must return an AutocompleteResponse object.")

    def _find_option(self, name: str) -> dict | None:
        return next((g for g in self.options if g["name"] == name), None)

    def to_dict(self) -> dict:
        """ Converts the Discord command to a dict. """
        default_permissions_ = self._meta.default_permissions

        integration_types = []
        if self.guild_install:
            integration_types.append(0)
        if self.user_install:
            integration_types.append(1)

        integration_contexts = [
            int(g) for g in
            self._meta.integration_contexts or InteractionContextType
        ]

        data = {
            "type": self.type,
            "name": self.name,
            "description": self.description,
            "options": self.options,
            "nsfw": self._meta.nsfw,
            "name_localizations": {},
            "description_localizations": {},
            "contexts": integration_contexts
        }

        if integration_types:
            data["integration_types"] = integration_types

        for key, value in self._meta.locales.items():
            for loc in value:
                if loc.key == "_":
                    data["name_localizations"][key] = loc.name
                    if loc.description and self.type == ApplicationCommandType.chat_input:
                        data["description_localizations"][key] = loc.description
                    continue

                opt = self._find_option(loc.key)
                if not opt:
                    _log.warning(
                        f"{self.name} -> {loc.key}: "
                        "Option not found in command, skipping..."
                    )
                    continue

                opt["name_localizations"][key] = loc.name
                if loc.description:
                    opt["description_localizations"][key] = loc.description

        if default_permissions_:
            data["default_member_permissions"] = str(default_permissions_.value)

        for key, value in self._meta.file_types.items():
            opt = self._find_option(key)
            if not opt:
                continue
            opt["file_types"] = [str(g) for g in value]

        for key, value in self._meta.describe_params.items():
            opt = self._find_option(key)
            if not opt:
                continue

            opt["description"] = value

        for key, value in self._meta.choices_params.items():
            opt = self._find_option(key)
            if not opt:
                continue

            opt["choices"] = [
                {"name": v, "value": k}
                for k, v in value.items()
            ]

        return data

    def autocomplete(self, name: str) -> Callable[[Callable], Callable]:
        """
        Decorator to set an option as an autocomplete.

        The function must at the end, return a `Response.send_autocomplete()` object.

        Checks, permissions and cooldowns of the command are not used here,
        so look at `ctx.user` yourself if the suggestions are not for everyone.

        Example usage

        .. code-block:: python

            @commands.command()
            async def ping(ctx, options: str):
                return ctx.response.send_message(f"You chose {options}")

            @ping.autocomplete("options")
            async def search_autocomplete(ctx, current: str):
                return ctx.response.send_autocomplete({
                    "key": "Value shown to user",
                    "feeling_lucky_tm": "I'm feeling lucky!"
                })

        Parameters
        ----------
        name
            Name of the option to set as an autocomplete.
        """
        def wrapper(func: Callable) -> Callable:
            find_option = next((
                option for option in self.options
                if option["name"] == name
            ), None)

            if not find_option:
                raise ValueError(f"Option {name} in command {self.name} not found.")

            find_option["autocomplete"] = True
            self.list_autocompletes[name] = func
            return func

        return wrapper


class SubCommand(Command):
    """ Represents a subcommand, a command that is part of a subcommand group. """
    def __init__(
        self,
        func: Callable,
        *,
        name: str,
        description: str | None = None,
        guild_install: bool = True,
        user_install: bool = False,
        guild_ids: list[Snowflake | int] | None = None,
        parent: "SubGroup | None " = None
    ):
        super().__init__(
            func,
            name=name,
            description=description,
            guild_install=guild_install,
            user_install=user_install,
            guild_ids=guild_ids,
            parent=parent
        )

    def __repr__(self) -> str:
        return f"<SubCommand name='{self.name}'>"


class SubGroup(Command):
    """ Represents a subcommand group, a collection of subcommands. """
    def __init__(
        self,
        *,
        name: str,
        description: str | None = None,
        guild_ids: list[Snowflake | int] | None = None,
        guild_install: bool = True,
        user_install: bool = False,
        parent: "SubGroup | None" = None
    ):
        _validate_name(name, f"Group name '{name}'")

        self.name: str = name
        """ The name of the subcommand group. """

        self.description: str = description or "..."  # Only used to make Discord happy  # ty: ignore[incompatible-mutable-override]
        """ The description of the subcommand group. """

        self.guild_ids: list[Snowflake | int] = guild_ids or []
        """ A list of guild IDs this subcommand group is in, empty if it's a global subcommand group. """

        self.type: int = int(ApplicationCommandType.chat_input)
        """ The type of the subcommand group, always 1 (chat input). """

        self.cog: "Cog | None" = None
        """ The cog this subcommand group belongs to, None if it does not belong to a cog. """

        self.subcommands: dict[str, SubCommand | SubGroup] = {}
        """ A mapping of subcommand names to their respective SubCommand or SubGroup objects. """

        self.guild_install: bool = guild_install
        """ Whether this subcommand group should be installed in guilds or not. """

        self.user_install: bool = user_install
        """ Whether this subcommand group should be installed for users or not. """

        self.parent: "SubGroup | None" = parent
        """ The parent subcommand group of this subcommand group, if it is a nested subcommand group. """

        self._meta: _CommandMeta = _CommandMeta()
        self.cooldown: "CooldownCache | None" = self._meta.cooldown
        """ The cooldown of this subcommand group, if any. """

    def __repr__(self) -> str:
        subs = [g for g in self.subcommands.values()]
        return f"<SubGroup name='{self.name}', subcommands={subs}>"

    def _adopt_meta(self, func: Callable) -> None:
        """
        Take over what decorators attached to the function the group was declared with.

        Checks, permissions and cooldowns set on a group apply to every command inside it.

        Parameters
        ----------
        func
            The function decorated with `group()`
        """
        self._meta = _take_meta(func)
        self.cooldown = self._meta.cooldown

    def command(
        self,
        name: str | None = None,
        *,
        description: str | None = None,
        guild_ids: list[Snowflake | int] | None = None,
        guild_install: bool = True,
        user_install: bool = False,
    ) -> Callable[[_CommandFunc], SubCommand]:
        """
        Decorator to add a subcommand to a subcommand group.

        Parameters
        ----------
        name
            Name of the command (defaults to the function name)
        description
            Description of the command (defaults to the function docstring)
        guild_ids
            List of guild IDs to register the command in
        user_install
            Whether the command can be installed by users or not
        guild_install
            Whether the command can be installed by guilds or not
        """
        _reject_bare_decorator(name, "command")

        def decorator(func: _CommandFunc) -> SubCommand:
            subcommand = SubCommand(
                func,
                name=name or func.__name__,
                description=description,
                guild_ids=guild_ids,
                guild_install=guild_install,
                user_install=user_install,
                parent=self
            )
            self.subcommands[subcommand.name] = subcommand
            return subcommand

        return decorator

    def group(
        self,
        name: str | None = None,
        *,
        description: str | None = None
    ) -> Callable[[utils.NamedCallable], "SubGroup"]:
        """
        Decorator to add a subcommand group to a subcommand group.

        Parameters
        ----------
        name
            Name of the subcommand group (defaults to the function name)
        description
            Description of the subcommand group (defaults to the function docstring)
        """
        _reject_bare_decorator(name, "group")

        def decorator(func: utils.NamedCallable) -> "SubGroup":
            subgroup = SubGroup(
                name=name or func.__name__,
                description=_group_description(func, description),
                parent=self
            )
            subgroup._adopt_meta(func)
            self.subcommands[subgroup.name] = subgroup
            return subgroup

        return decorator

    def add_group(self, name: str) -> "SubGroup":
        """
        Adds a subcommand group to a subcommand group.

        Parameters
        ----------
        name
            Name of the subcommand group

        Returns
        -------
            The subcommand group
        """
        subgroup = SubGroup(name=name, parent=self)
        self.subcommands[subgroup.name] = subgroup
        return subgroup

    @property
    def options(self) -> list[dict]:
        """ The options of the subcommand group. """
        def build_options(subcommands: dict) -> list[dict]:
            options = []
            for cmd in subcommands.values():
                data = cmd.to_dict()

                for invalid_key in ("nsfw", "integration_types", "contexts", "default_member_permissions"):
                    data.pop(invalid_key, None)

                if isinstance(cmd, SubGroup):
                    data["type"] = int(CommandOptionType.sub_command_group)
                    # Recursively build options for nested subcommand groups
                    data["options"] = build_options(cmd.subcommands)
                else:
                    data["type"] = int(CommandOptionType.sub_command)

                options.append(data)
            return options

        return build_options(self.subcommands)

    @options.setter
    def options(self, value: list[dict]) -> None:  # noqa: ARG002
        raise AttributeError("The options of a subcommand group are built from its subcommands and cannot be set")


class Interaction(_Guarded):
    """
    Represents a Discord interaction, usually from a component or modal.

    Checks, permissions, cooldowns and invoke hooks work the same as on commands.
    They only cover what this handler receives: clicks caught by `View.wait()` never get here,
    and checks from `Client.add_global_cmd_check()` are for commands only.
    """
    def __init__(
        self,
        func: Callable,
        custom_id: str,
        *,
        regex: bool = False
    ):
        self.func: Callable = func
        """ The function that is called when the interaction is invoked. """

        self.custom_id: str = custom_id
        """ The custom ID of the interaction, used to match with incoming interactions. """

        self.regex: bool = regex
        """ Whether the custom ID is a regex pattern or not. """

        self.cog: "Cog | None" = None
        """ The cog this interaction belongs to, None if it does not belong to a cog. """

        self._meta: _CommandMeta = _take_meta(func)
        for attr, decorator in _COMMAND_ONLY_META.items():
            if getattr(self._meta, attr):
                raise TypeError(f"@{decorator} only works on commands, not on interaction {custom_id}")

        self.cooldown: "CooldownCache | None" = self._meta.cooldown
        """ The cooldown rule of the interaction, if any. """

        self._pattern: re.Pattern | None = (
            re.compile(custom_id)
            if self.regex else None
        )

    def __repr__(self) -> str:
        return (
            f"<Interaction custom_id='{self.custom_id}' "
            f"regex={self.regex}>"
        )

    def match(self, custom_id: str) -> bool:
        """
        Matches the custom ID with the interaction.

        Will always return False if the interaction is not a regex.

        Parameters
        ----------
        custom_id
            The custom ID to match.

        Returns
        -------
            Whether the custom ID matched or not.
        """
        if not self.regex:
            return False
        return bool(self._pattern.match(custom_id))

    async def run(self, context: "Context") -> BaseResponse:
        """
        Runs the interaction.

        Parameters
        ----------
        context
            The context of the interaction.

        Returns
        -------
            The return type of the interaction, used by backend.py

        Raises
        ------
        TypeError
            Interaction must be a Response object
        CheckFailed
            A check, permission or cooldown refused the interaction
        """
        await self._run_guards(context)

        with context.benchmark.measure("interaction"):
            if self.cog is not None:
                result = await self.func(self.cog, context)
            else:
                result = await self.func(context)

        if not isinstance(result, BaseResponse):
            raise TypeError(
                f"Interaction {self.custom_id} must return a "
                f"Response object, not {type(result)}."
            )

        self._schedule_after_invoke(context)
        return result


class Listener:
    """ Represents a Discord event listener. """
    def __init__(
        self,
        *,
        name: str,
        coro: Callable
    ):
        self.name: str = name
        """ The name of the event to listen to, e.g. "on_message_create". """

        self.coro: Callable = coro
        """ The coroutine function that is called when the event is triggered. """

        self.cog: "Cog | None" = None
        """ The cog this listener belongs to, None if it does not belong to a cog. """

    def __repr__(self) -> str:
        return f"<Listener name='{self.name}'>"

    async def run(self, *args, **kwargs) -> None:  # ruff: ignore[unannotated-args]
        """ Runs the listener. """
        if self.cog is not None:
            await self.coro(self.cog, *args, **kwargs)
        else:
            await self.coro(*args, **kwargs)


class ChoiceMeta(type):
    def __getitem__(cls, item_type: type):
        if item_type not in (str, int, float):
            raise TypeError("Choice type must be str, int, or float")

        return ChoiceMeta(
            f"Choice[{item_type.__name__}]",
            (cls,),
            {"__choice_type__": item_type, "__origin__": Choice, "__module__": cls.__module__}
        )


class Choice(Generic[ChoiceT], metaclass=ChoiceMeta):
    """
    Makes it possible to access both the name and value of a choice.

    Defaults to a string type

    Paramaters
    ----------
    key:
        The key of the choice from your dict.
    value:
        The value of your choice (the one that is shown to public)
    """
    def __init__(self, key: ChoiceT, value: ChoiceT):
        self.key: ChoiceT = key
        """ The key of the choice (the internal value sent to the command). """

        self.value: ChoiceT = value
        """ The value of the choice (the label shown to the user). """

        self.type: CommandOptionType = CommandOptionType.string
        """ The option type of the choice, inferred from the key type. """

        if isinstance(key, str):
            self.type = CommandOptionType.string
        elif isinstance(key, int):
            self.type = CommandOptionType.integer
        elif isinstance(key, float):
            self.type = CommandOptionType.number
        else:
            raise TypeError(f"Invalid key type: {type(key)}")

    def __str__(self) -> str:
        return str(self.key)


# Making it so type checkers understand that the range type is a normal type
if TYPE_CHECKING:
    from typing import Annotated as Range

    _RangeClass: type
    """ The runtime `Range` class, for subclass checks, which type checkers see as `Annotated` instead. """

else:
    class RangeMeta(type):
        def __getitem__(cls, item: tuple[str | int | float, ...]):
            if not isinstance(item, tuple):
                raise TypeError("Range[...] must be a tuple of (type, min, max)")

            if len(item) == 2:
                item = (*item, None)
            elif len(item) != 3:
                raise TypeError("Range must be a tuple of length 2 or 3")

            obj_type, min_val, max_val = item

            if min_val is None and max_val is None:
                raise TypeError("Range must have a minimum or maximum value")

            if min_val is not None and max_val is not None and type(min_val) is not type(max_val):
                raise TypeError("Range min and max must be the same type")

            if obj_type not in (str, int, float):
                raise TypeError("Range type must be str, int, or float")

            class _Range(cls, metaclass=RangeMeta):
                __range_type__ = obj_type
                __range_min__ = min_val
                __range_max__ = max_val
                __origin__ = Range

            return _Range

    class Range(metaclass=RangeMeta):
        """
        Constrains a command option to a specific type and value range.

        Used as a type annotation for command parameters, e.g. ``Range[int, 1, 10]``
        to require an integer between 1 and 10.

        Parameters
        ----------
        type
            The type of the option (str, int, or float)
        min
            The minimum value (or minimum length for str)
        max
            The maximum value (or maximum length for str), optional
        """

    _RangeClass = Range


def command(
    name: str | None = None,
    *,
    description: str | None = None,
    guild_ids: list[Snowflake | int] | None = None,
    guild_install: bool = True,
    user_install: bool = False,
) -> Callable[[_CommandFunc], Command]:
    """
    Decorator to register a command.

    Parameters
    ----------
    name
        Name of the command (defaults to the function name)
    description
        Description of the command (defaults to the function docstring)
    guild_ids
        List of guild IDs to register the command in
    user_install
        Whether the command can be installed by users or not
    guild_install
        Whether the command can be installed by guilds or not
    """
    _reject_bare_decorator(name, "command")

    def decorator(func: _CommandFunc) -> Command:
        return Command(
            func,
            name=name or func.__name__,
            description=description,
            guild_ids=guild_ids,
            guild_install=guild_install,
            user_install=user_install
        )

    return decorator


def user_command(
    name: str | None = None,
    *,
    guild_ids: list[Snowflake | int] | None = None,
    guild_install: bool = True,
    user_install: bool = False,
) -> Callable[[_CommandFunc], Command]:
    """
    Decorator to register a user command.

    Example usage

    .. code-block:: python

        @user_command()
        async def content(ctx, user: Union[Member, User]):
            return ctx.response.send_message(f"Target: {user.name}")

    Parameters
    ----------
    name
        Name of the command (defaults to the function name)
    guild_ids
        List of guild IDs to register the command in
    user_install
        Whether the command can be installed by users or not
    guild_install
        Whether the command can be installed by guilds or not
    """
    _reject_bare_decorator(name, "user_command")

    def decorator(func: _CommandFunc) -> Command:
        return Command(
            func,
            name=name or func.__name__,
            cmd_type=ApplicationCommandType.user,
            guild_ids=guild_ids,
            guild_install=guild_install,
            user_install=user_install
        )

    return decorator


def cooldown(
    rate: int,
    per: float,
    *,
    type: BucketType | None = None  # ruff: ignore[builtin-parameter-shadowing]
) -> Callable[[FuncT], FuncT]:
    """
    Decorator to set a cooldown for a command or interaction.

    Example usage

    .. code-block:: python

        @commands.command()
        @commands.cooldown(1, 5.0)
        async def ping(ctx):
            return ctx.response.send_message("Pong!")

    Parameters
    ----------
    rate
        The number of times the command can be used within the cooldown period
    per
        The cooldown period in seconds
    type
        The bucket type to use for the cooldown
        If not set, it will be using default, which is a global cooldown
    """
    if type is None:
        type = BucketType.default  # ruff: ignore[builtin-variable-shadowing]
    if not isinstance(type, BucketType):
        raise TypeError("Key must be a BucketType")

    def decorator(func: FuncT) -> FuncT:
        cache = CooldownCache(Cooldown(rate, per), type)
        _get_meta(func).cooldown = cache
        if isinstance(func, (Command, Interaction)):
            func.cooldown = cache
        return func

    return decorator


def message_command(
    name: str | None = None,
    *,
    guild_ids: list[Snowflake | int] | None = None,
    guild_install: bool = True,
    user_install: bool = False,
) -> Callable[[_CommandFunc], Command]:
    """
    Decorator to register a message command.

    Example usage

    .. code-block:: python

        @message_command()
        async def content(ctx, msg: Message):
            return ctx.response.send_message(f"Content: {msg.content}")

    Parameters
    ----------
    name
        Name of the command (defaults to the function name)
    guild_ids
        List of guild IDs to register the command in
    user_install
        Whether the command can be installed by users or not
    guild_install
        Whether the command can be installed by guilds or not
    """
    _reject_bare_decorator(name, "message_command")

    def decorator(func: _CommandFunc) -> Command:
        return Command(
            func,
            name=name or func.__name__,
            cmd_type=ApplicationCommandType.message,
            guild_ids=guild_ids,
            guild_install=guild_install,
            user_install=user_install
        )

    return decorator


def before_invoke(invoke: Callable) -> Callable[[FuncT], FuncT]:
    """
    Decorator to register a function to be called before the command is invoked.

    If it returns anything other than `True`, the command will not be invoked.
    However if you raise a `CheckFailed` exception, it will fail and you can add a message to it.

    Parameters
    ----------
    invoke
        The function to be called before the command is invoked.
    """
    def decorator(func: FuncT) -> FuncT:
        _get_meta(func).before_invoke = (invoke, inspect.iscoroutinefunction(invoke))
        return func

    return decorator


def after_invoke(invoke: Callable) -> Callable[[FuncT], FuncT]:
    """
    Decorator to register a function to be called after the command is invoked.

    This acts like before_invoke, however it only runs after the command has been invoked successfully.

    Parameters
    ----------
    invoke
        The function to be called after the command is invoked.
    """
    def decorator(func: FuncT) -> FuncT:
        _get_meta(func).after_invoke = (invoke, inspect.iscoroutinefunction(invoke))
        return func

    return decorator


def locales(
    translations: dict[
        LocaleTypes,
        dict[
            str,
            list[str] | tuple[str] | tuple[str, str]
        ]
    ]
) -> Callable[[FuncT], FuncT]:
    """
    Decorator to set translations for a command.

    _ = Reserved for the root command name and description.

    The description can be left out, Discord then shows the untranslated one.

    Example usage:

    .. code-block:: python

        @commands.command(name="ping")
        @commands.locales({
            # Norwegian
            "no": {
                "_": ("ping", "Sender en 'pong' melding")
                "funny": ("morsomt", "Morsomt svar")
            }
        })
        async def ping(ctx, funny: str):
            return ctx.response.send_message(f"pong {funny}")

    Parameters
    ----------
    translations
        The translations for the command name, description, and options.
    """
    def decorator(func: FuncT) -> FuncT:
        name = getattr(func, "__name__", None) or getattr(func, "name", func)
        container = {}

        for key, value in translations.items():
            temp_value: list[LocaleContainer] = []

            if not isinstance(key, str):
                _log.error(f"{name}: Translation key must be a string, not a {type(key)}")
                continue

            if key not in ValidLocalesList:
                _log.warning(f"{name}: Unsupported locale {key} skipped (might be a typo)")
                continue

            if not isinstance(value, dict):
                _log.error(f"{name} -> {key}: Translation value must be a dict, not a {type(value)}")
                continue

            for tname, tvalues in value.items():
                if not isinstance(tname, str):
                    _log.error(f"{name} -> {key}: Translation option must be a string, not a {type(tname)}")
                    continue

                if not isinstance(tvalues, list | tuple):
                    _log.error(f"{name} -> {key} -> {tname}: Translation values must be a list or tuple, not a {type(tvalues)}")
                    continue

                if len(tvalues) < 1:
                    _log.error(f"{name} -> {key} -> {tname}: Translation values must have a minimum of 1 value")
                    continue

                temp_value.append(
                    LocaleContainer(
                        tname,
                        *tvalues[:2]  # Only use the first 2 values, ignore the rest
                    )
                )

            if not temp_value:
                _log.warning(f"{name} -> {key}: Found an empty translation dict, skipping...")
                continue

            container[key] = temp_value

        _get_command_meta(func, "locales").locales = container
        return func

    return decorator


def group(
    name: str | None = None,
    *,
    description: str | None = None,
    guild_ids: list[Snowflake | int] | None = None,
    guild_install: bool = True,
    user_install: bool = False,
) -> Callable[[utils.NamedCallable], SubGroup]:
    """
    Decorator to register a command group.

    Parameters
    ----------
    name
        Name of the command group (defaults to the function name)
    description
        Description of the command group (defaults to the function docstring)
    guild_ids
        List of guild IDs to register the command group in
    user_install
        Whether the command group can be installed by users or not
    guild_install
        Whether the command group can be installed by guilds or not
    """
    _reject_bare_decorator(name, "group")

    def decorator(func: utils.NamedCallable) -> SubGroup:
        subgroup = SubGroup(
            name=name or func.__name__,
            description=_group_description(func, description),
            guild_ids=guild_ids,
            guild_install=guild_install,
            user_install=user_install
        )
        subgroup._adopt_meta(func)
        return subgroup

    return decorator


def describe(**kwargs: str) -> Callable[[FuncT], FuncT]:
    """
    Decorator to set descriptions for a command.

    Example usage:

    .. code-block:: python

        @commands.command()
        @commands.describe(user="User to ping")
        async def ping(ctx, user: Member):
            return ctx.response.send_message(f"Pinged {user.mention}")
    """
    def decorator(func: FuncT) -> FuncT:
        meta = _get_command_meta(func, "describe")
        if isinstance(func, Command):
            func._warn_unknown_options("describe", kwargs)
        meta.describe_params = kwargs
        return func

    return decorator


def file_types(**kwargs: list[str]) -> Callable[[FuncT], FuncT]:
    """
    Decorator to set the allowed file types for attachments added to commands.

    The list can be `image`, `video`, `audio` or any dot-prefixed extensions such as `.pdf`

    Example usage:

    .. code-block:: python

        @commands.command()
        @commands.file_types(file=[".png", ".jpeg", ".jpg", "audio"])
        async def upload(ctx, file: Attachment):
            ...
    """
    def decorator(func: FuncT) -> FuncT:
        meta = _get_command_meta(func, "file_types")
        if isinstance(func, Command):
            func._warn_unknown_options("file_types", kwargs)
        meta.file_types = kwargs
        return func

    return decorator


def allow_contexts(
    *,
    guild: bool = True,
    bot_dm: bool = True,
    private_dm: bool = True
) -> Callable[[FuncT], FuncT]:
    """
    Decorator to set the places you are allowed to use the command.

    Can only be used if the Command has user_install set to True.

    Parameters
    ----------
    guild
        Weather the command can be used in guilds.
    bot_dm
        Weather the command can be used in bot DMs.
    private_dm
        Weather the command can be used in private DMs.
    """
    def decorator(func: FuncT) -> FuncT:
        contexts: list[InteractionContextType | int] = []

        if guild:
            contexts.append(InteractionContextType.guild)
        if bot_dm:
            contexts.append(InteractionContextType.bot_dm)
        if private_dm:
            contexts.append(InteractionContextType.private_channel)

        _get_meta(func).integration_contexts = contexts

        return func
    return decorator


def choices(
    **kwargs: dict[
        str | int | float,
        str | int | float
    ]
) -> Callable[[FuncT], FuncT]:
    """
    Decorator to set choices for a command.

    Example usage:

    .. code-block:: python

        @commands.command()
        @commands.choices(
            options={
                "opt1": "Choice 1",
                "opt2": "Choice 2",
                ...
            }
        )
        async def ping(ctx, options: Choice[str]):
            return ctx.response.send_message(f"You chose {choice.value}")
    """
    def decorator(func: FuncT) -> FuncT:
        for k, v in kwargs.items():
            if not isinstance(v, dict):
                raise TypeError(
                    f"Choice {k} must be a dict, not a {type(v)}"
                )

        meta = _get_command_meta(func, "choices")
        if isinstance(func, Command):
            func._warn_unknown_options("choices", kwargs)
        meta.choices_params = kwargs
        return func

    return decorator


def guild_only() -> Callable[[FuncT], FuncT]:
    """
    Decorator to set a command as guild only.

    This is a alias to two particular functions:
    - `commands.allow_contexts(guild=True, bot_dm=False, private_dm=False)`
    - `commands.check(...)` (which checks for Context.guild to be available)
    """
    def _guild_only_check(ctx: "Context") -> bool:
        if not ctx.guild:
            raise CheckFailed("Command can only be used in servers")
        return True

    def decorator(func: FuncT) -> FuncT:
        meta = _get_meta(func)
        meta.checks.append((_guild_only_check, inspect.iscoroutinefunction(_guild_only_check)))
        meta.integration_contexts = [InteractionContextType.guild]
        return func

    return decorator


def is_nsfw() -> Callable[[FuncT], FuncT]:
    """ Decorator to set a command as NSFW. """
    def decorator(func: FuncT) -> FuncT:
        _get_meta(func).nsfw = True
        return func

    return decorator


def default_permissions(*args: Permissions | str) -> Callable[[FuncT], FuncT]:
    """ Decorator to set default permissions for a command. """
    def decorator(func: FuncT) -> FuncT:
        if not args:
            return func

        if isinstance(args[0], Permissions):
            _get_command_meta(func, "default_permissions").default_permissions = args[0]
        else:
            names = [arg for arg in args if isinstance(arg, str)]
            if len(names) != len(args):
                raise TypeError(
                    "All permissions must be strings "
                    "or only 1 Permissions object"
                )

            _get_command_meta(func, "default_permissions").default_permissions = Permissions.from_names(*names)

        return func

    return decorator


def has_permissions(*args: Permissions | str) -> Callable[[FuncT], FuncT]:
    """
    Decorator to set permissions for a command or interaction.

    Example usage:

    .. code-block:: python

        @commands.command()
        @commands.has_permissions("manage_messages")
        async def ban(ctx, user: Member):
            ...
    """
    def decorator(func: FuncT) -> FuncT:
        if not args:
            return func

        if isinstance(args[0], Permissions):
            _get_meta(func).has_permissions = args[0]
        else:
            names = [arg for arg in args if isinstance(arg, str)]
            if len(names) != len(args):
                raise TypeError(
                    "All permissions must be strings "
                    "or only 1 Permissions object"
                )

            _get_meta(func).has_permissions = Permissions.from_names(*names)

        return func

    return decorator


def bot_has_permissions(*args: Permissions | str) -> Callable[[FuncT], FuncT]:
    """
    Decorator to set permissions for a command or interaction.

    Example usage:

    .. code-block:: python

        @commands.command()
        @commands.bot_has_permissions("embed_links")
        async def cat(ctx):
            ...
    """
    def decorator(func: FuncT) -> FuncT:
        if not args:
            return func

        if isinstance(args[0], Permissions):
            _get_meta(func).bot_has_permissions = args[0]
        else:
            names = [arg for arg in args if isinstance(arg, str)]
            if len(names) != len(args):
                raise TypeError(
                    "All permissions must be strings "
                    "or only 1 Permissions object"
                )

            _get_meta(func).bot_has_permissions = Permissions.from_names(*names)

        return func

    return decorator


def check(predicate: utils.NamedCallable) -> Callable[[FuncT], FuncT]:
    """
    Decorator to set a check for a command or interaction.

    Example usage:

    .. code-block:: python

        def is_owner(ctx):
            return ctx.user.id == 123456789

        @commands.command()
        @commands.check(is_owner)
        async def foo(ctx):
            ...
    """
    def decorator(func: FuncT) -> FuncT:
        _get_meta(func).checks.append((predicate, inspect.iscoroutinefunction(predicate)))
        return func

    return decorator


def interaction(
    custom_id: str,
    *,
    regex: bool = False
) -> Callable[[Callable[..., Coroutine[Any, Any, BaseResponse]]], Interaction]:
    """
    Decorator to register an interaction.

    This supports the usage of regex to match multiple custom IDs.

    Parameters
    ----------
    custom_id
        The custom ID of the interaction. (can be partial, aka. regex)
    regex
        Whether the custom_id is a regex or not
    """
    _reject_bare_decorator(custom_id, "interaction")

    def decorator(func: Callable[..., Coroutine[Any, Any, BaseResponse]]) -> Interaction:
        return Interaction(
            func,
            custom_id=custom_id,
            regex=regex
        )

    return decorator


def listener(name: str | None = None) -> Callable[[utils.NamedCallable], Listener]:
    """
    Decorator to register a listener.

    Parameters
    ----------
    name
        Name of the listener (defaults to the function name)

    Raises
    ------
    TypeError
        - If name was not a string
        - If the listener was not a coroutine function
    """
    _reject_bare_decorator(name, "listener")

    if name is not None and not isinstance(name, str):
        raise TypeError(f"Listener name must be a string, not {type(name)}")

    def decorator(func: utils.NamedCallable) -> Listener:
        actual = func
        if isinstance(actual, staticmethod):
            actual = actual.__func__
        if not inspect.iscoroutinefunction(actual):
            raise TypeError("Listeners has to be coroutine functions")
        return Listener(
            name=name or func.__name__,
            coro=func
        )

    return decorator
