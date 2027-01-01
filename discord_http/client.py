import asyncio
import importlib
import inspect
import logging
import signal
import sys
import time

from aiohttp import web
from collections.abc import Callable, AsyncIterator, Coroutine, Iterator, MutableMapping
from datetime import datetime, timedelta
from typing import Any, TYPE_CHECKING, TypeVar

from . import utils, __version__
from .audit import AuditLogEntry
from .automod import PartialAutoModRule, AutoModRule
from .backend import DiscordHTTP
from .channel import PartialChannel, BaseChannel, PublicThread, PrivateThread, Thread, ForumThread, VoiceRegion
from .commands import (
    Command, Interaction, Listener, Cog, SubGroup,
    _CommandFunc, _group_description, _reject_bare_decorator
)
from .context import Context
from .emoji import PartialEmoji, Emoji
from .entitlements import PartialSKU, SKU, PartialEntitlements, Entitlements
from .enums import ApplicationCommandType
from .errors import CheckFailed, HTTPException, LoginFailed, Unauthorized
from .file import File
from .gateway.cache import Cache
from .guild import PartialGuild, Guild, PartialScheduledEvent, ScheduledEvent
from .http import DiscordAPI, HTTPResponse
from .integrations import Integration
from .invite import PartialInvite, Invite
from .member import PartialMember, Member, ThreadMember, PartialThreadMember
from .mentions import AllowedMentions
from .message import PartialMessage, Message, WebhookMessage
from .utils import Snowflake
from .response import BaseResponse
from .role import PartialRole, Role
from .soundboard import SoundboardSound, PartialSoundboardSound
from .sticker import PartialSticker, Sticker, StickerPack
from .user import User, PartialUser, Application
from .view import InteractionStorage
from .voice import PartialVoiceState, VoiceState
from .webhook import PartialWebhook, Webhook

if TYPE_CHECKING:
    from .gateway.client import GatewayClient
    from .gateway.flags import GatewayCacheFlags, GatewayCapabilities, Intents
    from .gateway.object import PlayingStatus
    from .voice.client import VoiceClient

_log = logging.getLogger(__name__)

T = TypeVar("T")
Coro = Coroutine[Any, Any, T]
ListenerT = TypeVar("ListenerT", bound=utils.NamedCallable)

__all__ = (
    "Client",
)


class _CommandView(MutableMapping[str, Command]):
    """
    The registered commands by name, for `Client.commands`.

    A slash command and a context menu command can share a name,
    the slash command is the one you get here.
    """

    __slots__ = ("_registry",)

    def __init__(self, registry: dict[tuple[int, str], Command]):
        self._registry: dict[tuple[int, str], Command] = registry

    def __repr__(self) -> str:
        return repr(dict(self))

    def __getitem__(self, name: str) -> Command:
        for cmd_type in ApplicationCommandType:
            if cmd := self._registry.get((int(cmd_type), name)):
                return cmd
        raise KeyError(name)

    def __setitem__(self, name: str, cmd: Command) -> None:
        self._registry[cmd.type, name] = cmd

    def __delitem__(self, name: str) -> None:
        del self._registry[self[name].type, name]

    def __iter__(self) -> Iterator[str]:
        return iter(dict.fromkeys(name for _, name in self._registry))

    def __len__(self) -> int:
        return len({name for _, name in self._registry})


def _read_sync_errors(
    errors: Any,  # ruff: ignore[any-type]
    sent: Any,  # ruff: ignore[any-type]
    path: tuple[str, ...] = (),
    kind: str = "command"
) -> list[str]:
    """
    Turns the errors of a rejected sync into lines that say which command and option it is about.

    Discord only refers to them by their position in the list it was sent.

    Parameters
    ----------
    errors
        The (nested) errors Discord returned
    sent
        The part of the payload the errors are about
    path
        Where in the payload we are, in readable form
    kind
        What the items are, if `sent` is a list

    Returns
    -------
        One line for each error
    """
    if not isinstance(errors, dict):
        return []

    lines: list[str] = []
    for key, value in errors.items():
        if key == "_errors":
            reason = ", ".join(str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in value)
            lines.append(f"{' > '.join(path) or 'all commands'}: {reason}")

        elif isinstance(sent, list):
            item = sent[int(key)] if key.isdigit() and int(key) < len(sent) else None
            name = item.get("name", key) if isinstance(item, dict) else key
            lines += _read_sync_errors(value, item, (*path, f'{kind} "{name}"'))

        else:
            item = sent.get(key) if isinstance(sent, dict) else None
            if isinstance(item, list):
                lines += _read_sync_errors(value, item, path, key.removesuffix("s"))
            else:
                lines += _read_sync_errors(value, item, (*path, key))

    return lines


class Client:
    """
    The main client class for discord.http.

    Parameters
    ----------
    token
        Discord bot token
    guild_id
        Guild ID to sync commands to, if not provided, it will sync to global
    sync
        Whether to sync commands on boot or not (defaults to `True`)
    max_pending_connections
        The maximum number of queued connections passed to the interaction URL, by default 128.
        If your bot is receiving a lot of traffic, you might want to increase this value.
    global_ratelimit
        How many requests per second the bot may send before it waits on its own, by default 50 (Discord's default).
        Raise it if Discord granted your bot a higher global rate limit.
        Interaction and webhook requests are never counted against it.
    api_version
        API version to use for both HTTP and WS, if not provided, it will use the default (10)
    api_base_url
        Base URL to use for the API, if not provided, it will use the default (`https://discord.com/api`)
    loop
        Event loop to use, if not provided, it will use `asyncio.get_running_loop()`
    allowed_mentions
        Allowed mentions to use, if not provided, it will use `AllowedMentions.all()`
    automatic_shards
        Whether to automatically shard the bot or not
    playing_status
        The playing status to use, if not provided, it will use `None`.
        This is only used when the gateway is running.
    chunk_guilds_on_startup
        Whether to chunk guilds or not when booting, which will reduce the amount of requests
    guild_ready_timeout
        **Gateway**: How long to wait for last GUILD_CREATE to be recieved
        before triggering shard ready
    gateway_cache
        How the gateway should cache, only used when the gateway is running.
        Leave empty to use no cache.
    intents
        Intents to use, passing any starts the gateway to receive their events.
        The gateway also starts without them if the application has no interactions endpoint URL,
        since Discord then sends interactions over the gateway instead.
    gateway_capabilities
        Opt-in Gateway capabilities bitfield to send in the Identify payload, only used when
        the gateway is running. Currently only used to test upcoming, opt-in Gateway behavior.
    logging_level
        Logging level to use, if not provided, it will use `logging.INFO`
    debug_events
        Whether to log events or not, if not provided, `on_raw_*` events will not be useable
    interaction_path
        Path to the interaction endpoint, if not provided, it will use the default path which is just `/` (aka. root).
    webhook_events_path
        Path to the webhook events endpoint (configured separately from the interaction endpoint in your app's
        settings), if not provided, webhook events will not be served.
    disable_default_get_path
        Whether to disable the default GET path or not, if not provided, it will use `False`.
        The default GET path only provides information about the bot and when it was last rebooted.
        Usually a great tool to just validate that your bot is online.
    disable_http_server
        Whether to never start the HTTP server, if not provided, it will use `False`.
        The bot then always runs on the gateway alone, even if an interactions endpoint URL is set,
        useful for bots that only handle gateway events while something else answers the URL.
        Keep it running while setting the interactions endpoint URL, Discord sends a request to it before saving.
    voice_reconnect_attempts: int
        How many times a voice connection will try to fully reconnect after an
        unexpected close before giving up, if not provided, it will use `5`.
    voice_reconnect_base: float
        The base delay, in seconds, for the voice reconnect exponential backoff,
        if not provided, it will use `1.0`.
    voice_reconnect_max_delay: float
        The maximum delay, in seconds, for the voice reconnect exponential
        backoff, if not provided, it will use `30.0`.
    shutdown_timeout: float
        How many seconds commands and their `call_after` get to finish when the bot is stopped,
        before they are cancelled, if not provided, it will use `8.0`. Use `0` to not wait at all.
        Docker kills a container after 10 seconds by default, so raise its limit too if you go higher.
    """
    def __init__(
        self,
        *,
        token: str,
        guild_id: int | None = None,
        sync: bool = True,
        api_version: int = 10,
        api_base_url: str | None = None,
        loop: asyncio.AbstractEventLoop | None = None,
        allowed_mentions: AllowedMentions | None = None,
        automatic_shards: bool = True,
        max_pending_connections: int = 128,
        global_ratelimit: int = 50,
        playing_status: "PlayingStatus | None" = None,
        chunk_guilds_on_startup: bool = False,
        guild_ready_timeout: float = 2.0,
        gateway_cache: "GatewayCacheFlags | None" = None,
        interaction_path: str | None = None,
        webhook_events_path: str | None = None,
        intents: "Intents | None" = None,
        gateway_capabilities: "GatewayCapabilities | None" = None,
        logging_level: int = logging.INFO,
        disable_default_get_path: bool = False,
        disable_http_server: bool = False,
        debug_events: bool = False,
        voice_reconnect_attempts: int = 5,
        voice_reconnect_base: float = 1.0,
        voice_reconnect_max_delay: float = 30.0,
        shutdown_timeout: float = 8.0
    ):
        self._raw_boot_time: float = time.perf_counter()

        # Setup log instantly
        self.logging_level: int = logging_level
        """ The logging level used by the library. """

        utils.setup_logger(level=self.logging_level)

        # Cache level, keep them at top
        self._view_storage: dict[str | int, InteractionStorage] = {}
        self._default_allowed_mentions = allowed_mentions or AllowedMentions.all()

        self._cogs: dict[str, list[Cog]] = {}

        self._before_invoke: tuple[Callable, bool] | None = None
        self._after_invoke: tuple[Callable, bool] | None = None
        self._waiting_listeners: dict[str, list[tuple[asyncio.Future, Callable]]] = {}
        self._background_tasks: set[asyncio.Task] = set()
        self._interaction_tasks: set[asyncio.Task] = set()
        self._shutdown_deadline: float | None = None
        self._voice_clients: dict[int, "VoiceClient"] = {}

        self._global_cmd_checks: list[tuple[utils.NamedCallable, bool]] = []
        self._gateway_cache: "GatewayCacheFlags | None" = gateway_cache
        self._ready: asyncio.Event | None = asyncio.Event()
        self._shards_ready: asyncio.Event | None = asyncio.Event()
        self._context: Callable[["Client", dict], Context] = Context

        self.application: Application | None = None
        """ The application object for the bot. """

        self.api_version: int = int(api_version)
        """ The API version used for both HTTP and the gateway. """

        self.api_base_url: str = str(api_base_url or "https://discord.com/api")
        """ The base URL used for API requests. """

        self.token: str = token
        """ The bot token. """

        self.automatic_shards: bool = automatic_shards
        """ Whether the bot is automatically sharded or not. """

        self.guild_id: int | None = guild_id
        """ The guild ID commands are synced to, `None` if synced globally. """

        self.sync: bool = sync
        """ Whether commands are synced on boot or not. """

        self.debug_events: bool = debug_events
        """ Whether events are logged or not, required for `on_raw_*` events. """

        # Intents are what ask for the gateway, a missing interactions endpoint URL turns it on later too
        self.enable_gateway: bool = intents is not None
        """ Whether the gateway is enabled or not, set from `intents` and the interactions endpoint URL. """

        if voice_reconnect_attempts < 0:
            raise ValueError("voice_reconnect_attempts must be >= 0")
        self.voice_reconnect_attempts: int = voice_reconnect_attempts
        """
        How many times a voice connection will try to fully reconnect after an
        unexpected close before giving up.
        """
        if voice_reconnect_base <= 0:
            raise ValueError("voice_reconnect_base must be > 0")
        self.voice_reconnect_base: float = voice_reconnect_base
        """ The base delay, in seconds, for the voice reconnect exponential backoff. """
        if voice_reconnect_max_delay <= 0:
            raise ValueError("voice_reconnect_max_delay must be > 0")
        self.voice_reconnect_max_delay: float = voice_reconnect_max_delay
        """ The maximum delay, in seconds, for the voice reconnect exponential backoff. """

        if shutdown_timeout < 0:
            raise ValueError("shutdown_timeout must be >= 0")
        self.shutdown_timeout: float = shutdown_timeout
        """ How many seconds running commands get to finish when the bot is stopped. """

        self.playing_status: "PlayingStatus | None" = playing_status
        """ The playing status used when connecting to the gateway, if any. """

        self.guild_ready_timeout: float = guild_ready_timeout
        """ How long to wait for the last GUILD_CREATE before triggering shard ready. """

        self.chunk_guilds_on_startup: bool = chunk_guilds_on_startup
        """ Whether guilds are chunked when booting or not. """

        self.intents: Intents | None = intents
        """ The intents used for the gateway, if any. """

        self.gateway_capabilities: "GatewayCapabilities | None" = gateway_capabilities
        """ The opt-in gateway capabilities sent in the Identify payload, if any. """

        self.interaction_path: str | None = interaction_path or "/"
        """ The path of the interaction endpoint. """

        self.webhook_events_path: str | None = webhook_events_path
        """ The path of the webhook events endpoint, `None` if webhook events are not served. """

        self.max_pending_connections: int = max_pending_connections
        """ The maximum number of queued connections to the interaction endpoint. """

        if global_ratelimit < 1:
            raise ValueError("global_ratelimit must be at least 1")

        self.global_ratelimit: int = int(global_ratelimit)
        """ The amount of requests per second the bot sends before waiting on its own global rate limit. """

        self.gateway: "GatewayClient | None" = None
        """ The gateway client, if enabled. """

        self.disable_default_get_path: bool = disable_default_get_path
        """ Whether the default GET path is disabled or not. """

        self.disable_http_server: bool = disable_http_server
        """ Whether the HTTP server is never started, leaving the bot on the gateway alone. """

        try:
            self.loop: asyncio.AbstractEventLoop = loop or asyncio.get_running_loop()
            _log.debug(f"asyncio/uvloop loop found, using it ({self.loop})")
        except RuntimeError:
            if sys.platform != "win32":
                import uvloop
                self.loop: asyncio.AbstractEventLoop = uvloop.new_event_loop()
                _log.debug("asyncio/uvloop loop not found, creating uvloop")
            else:
                self.loop: asyncio.AbstractEventLoop = asyncio.new_event_loop()
                _log.debug("asyncio loop not found, creating one")

            asyncio.set_event_loop(self.loop)

        # Discord allows a slash and a context menu command with the same name, because of course it does
        self._commands: dict[tuple[int, str], Command] = {}

        self.commands: MutableMapping[str, Command] = _CommandView(self._commands)
        """
        The commands registered to the client by name.

        If a slash command and a context menu command share a name, this has the slash command.
        """

        self.listeners: dict[str, list[Listener]] = {}
        """ The listeners registered to the client, keyed by event name. """

        self.interactions: dict[str, Interaction] = {}
        """ The interactions registered to the client. """

        self.interactions_regex: dict[str, Interaction] = {}
        """ The interactions registered to the client with regex. """

        self.cache: Cache = Cache(client=self)
        """ The cache for the client, used for caching guilds, users, etc. """

        self.state: DiscordAPI = DiscordAPI(client=self)
        """ The state for the client, used for making HTTP requests. """

        self.backend: DiscordHTTP = DiscordHTTP(client=self)
        """ The backend for the client, used for serving HTTP requests. """

    def _cleanup_task(self, task: asyncio.Task) -> None:
        """ A helper function to clean up asyncio tasks properly. """
        self._background_tasks.discard(task)
        self._interaction_tasks.discard(task)
        try:
            if not task.cancelled() and task.exception():
                _log.error(f"Task failed: {task.get_name()}", exc_info=task.exception())
        except Exception:
            pass

    def _create_interaction_task(self, coro: Coroutine, *, name: str) -> asyncio.Task:
        """
        Runs part of an interaction in the background, a shutdown waits for it unlike other tasks.

        Parameters
        ----------
        coro
            The coroutine to run
        name
            The name of the task, logged if a shutdown has to wait for it

        Returns
        -------
            The task that was created
        """
        task: asyncio.Task = self.loop.create_task(coro, name=name)
        self._background_tasks.add(task)
        self._interaction_tasks.add(task)
        task.add_done_callback(self._cleanup_task)
        return task

    def get_voice_client(self, guild_id: int) -> "VoiceClient | None":
        """
        Get the voice client for a guild, if one is registered.

        Parameters
        ----------
        guild_id
            The guild to get the voice client for.

        Returns
        -------
            The voice client, or ``None`` if none is registered.
        """
        return self._voice_clients.get(guild_id)

    def _add_voice_client(self, guild_id: int, voice_client: "VoiceClient") -> None:
        """
        Register a voice client for a guild.

        Parameters
        ----------
        guild_id
            The guild to register the voice client for.
        voice_client
            The voice client to register.
        """
        self._voice_clients[guild_id] = voice_client

    def _remove_voice_client(self, guild_id: int) -> None:
        """
        Remove the voice client for a guild, if one is registered.

        Parameters
        ----------
        guild_id
            The guild to remove the voice client for.
        """
        self._voice_clients.pop(guild_id, None)

    def _sweep_command_cooldown(self, cmd: Command | Interaction, now: float) -> None:
        """ Sweeps the cooldown cache of an interaction, or a command and its subcommands, if any. """
        if cmd.cooldown is not None:
            cmd.cooldown._cleanup_cache(now)

        if isinstance(cmd, SubGroup):
            for subcmd in cmd.subcommands.values():
                self._sweep_command_cooldown(subcmd, now)

    async def _cooldown_cleanup_loop(self) -> None:
        """ Periodically sweeps expired cooldown buckets that accumulate between invocations. """
        while True:
            await asyncio.sleep(300)
            now = time.time()
            for handler in (
                *self._commands.values(),
                *self.interactions.values(),
                *self.interactions_regex.values()
            ):
                self._sweep_command_cooldown(handler, now)

    async def _run_global_checks(self, ctx: Context) -> bool:
        for g, is_coro in self._global_cmd_checks:
            if is_coro:
                result = await g(ctx)
            else:
                result = g(ctx)

            if result is not True:
                raise CheckFailed(f"Check {g.__name__} failed.")

        return True

    async def _run_event(
        self,
        listener: "Listener",
        event_name: str,
        *args, **kwargs,  # ruff: ignore[unannotated-args]
    ) -> None:
        try:
            if listener.cog is not None:
                await listener.coro(listener.cog, *args, **kwargs)
            else:
                await listener.coro(*args, **kwargs)

        except asyncio.CancelledError:
            raise

        except Exception as e:

            try:
                if self.has_any_dispatch("event_error"):
                    self.dispatch("event_error", self, e)
                else:
                    _log.error(
                        f"Error in {event_name} event",
                        exc_info=e
                    )
            except asyncio.CancelledError:
                pass

    async def _fetch_application(self) -> None:
        """ Creates the HTTP session and fetches the application, needed before anything else can run. """
        try:
            if not self.token or not self.token.strip():
                raise LoginFailed(
                    "No bot token was given. If it comes from an environment variable "
                    "or a .env file, check that it is set and loaded"
                )

            await self.state.http._create_session()
            await self.update_me()
        except RuntimeError as e:
            # If this failed, kill the bot, it will fail..
            _log.error(e)
            await self.state.http._close_session()
            raise

    async def _prepare_bot(self, _app: web.Application | None = None) -> None:
        """ Run prepare_setup() before boot to make the user set up needed vars. """
        if self.application is None:
            await self._fetch_application()

        client: User = self.user

        await self.setup_hook()

        self._resolve_connection_mode()

        if self.enable_gateway:
            from .gateway import GatewayClient  # Circular import
            self.gateway = GatewayClient(
                bot=self,
                intents=self.intents,
                automatic_shards=self.automatic_shards,
                cache_flags=self._gateway_cache
            )
            self.gateway.start()

        await self._prepare_commands()

        task = self.loop.create_task(
            self._cooldown_cleanup_loop(),
            name="discord.http/cooldown_cleanup_loop"
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._cleanup_task)

        self._ready.set()

        if self.has_any_dispatch("ready"):
            self.dispatch("ready", client)
        else:
            backend = self.backend
            serving: str = (
                f" on http://{backend.host}:{backend.port}{backend.interaction_path}"
                if backend.host is not None else ""
            )
            _log.info(f"discord.http is now ready{serving} (took {utils.format_small_unit(self.uptime)})")

    def _resolve_connection_mode(self) -> str:
        """
        Enables the gateway if the bot can only run on it, then logs and returns the connection mode.

        Discord only sends interactions over the gateway when the application has no
        interactions endpoint URL, so without one the gateway is required to receive them.
        A disabled HTTP server always means the gateway, even with an endpoint URL set,
        for bots that only handle gateway events while something else answers the URL.
        The mode is either `HTTP`, `HTTP+WS`, `WS` or `WS+`.
        """
        endpoint_url: str | None = self.application.interactions_endpoint_url if self.application else None

        if not endpoint_url or self.disable_http_server:
            self.enable_gateway = True

        # What each mode means is explained in the README, so only the name is logged
        mode: str
        if not endpoint_url or self.disable_http_server:
            # With an endpoint URL and HTTP disabled, it's "Trust me, I know what I am doing" mode,
            # Discord keeps sending interactions to the URL and this bot only gets gateway events
            mode = "WS+" if self.intents else "WS"
        elif self.enable_gateway:
            mode = "HTTP+WS"
        else:
            mode = "HTTP"

        disabled_note: str = " (HTTP server disabled)" if self.disable_http_server else ""
        _log.info(f"Starting discord.http v{__version__} in {mode} mode{disabled_note}")

        if not endpoint_url and not self.disable_http_server:
            # Kept running so Discord can verify an endpoint URL when it is saved
            _log.info(
                "HTTP server kept running so Discord can verify an endpoint URL "
                "(disable_http_server=True turns it off)"
            )

        return mode

    def _handle_gateway_interaction(self, data: dict, *, replayed: bool = False) -> None:
        """
        Schedules an interaction received over the gateway to be handled in the background.

        Ran as a task so a slow command never blocks the shard from reading events.

        Parameters
        ----------
        data
            The raw interaction payload from `INTERACTION_CREATE`
        replayed
            Whether the interaction was replayed by Discord after a resume
        """
        if self._shutdown_deadline is not None:
            _log.debug("Ignored a gateway interaction, the bot is shutting down")
            return

        self._create_interaction_task(
            self.backend.handle_gateway_interaction(data, replayed=replayed),
            name=f"discord.http/gateway/{self.backend._interaction_label(data)}"
        )

    async def _begin_shutdown(self, _: web.Application | None = None) -> None:
        """ Starts the clock of `shutdown_timeout`, shared by the HTTP server and the background work. """
        if self._shutdown_deadline is None:
            self._shutdown_deadline = self.loop.time() + self.shutdown_timeout

    async def _drain_interactions(self) -> None:
        """ Lets interactions that are still running finish, until the shutdown deadline. """
        await self._begin_shutdown()

        def pending() -> str:
            names = sorted(task.get_name() for task in self._interaction_tasks)
            more = ", ..." if len(names) > 10 else ""
            return f"{len(names)} running interaction task(s): {', '.join(names[:10])}{more}"

        if self._interaction_tasks and self.shutdown_timeout:
            _log.info(f"Shutting down, waiting up to {self.shutdown_timeout:g}s for {pending()}")

            for storage in list(self._view_storage.values()):
                self._create_interaction_task(storage._end_wait(), name="discord.http/view:end_wait")

        while self._interaction_tasks and (remaining := self._shutdown_deadline - self.loop.time()) > 0:
            await asyncio.wait(self._interaction_tasks, timeout=remaining)

        if self._interaction_tasks:
            _log.warning(f"Shutting down without waiting any longer, cancelled {pending()}")

    async def __cleanup(self, _: web.Application | None = None) -> None:
        """ Called when the bot is shutting down. """
        _log.debug("Shutting down discord.http...")

        await self._drain_interactions()

        if self.gateway:
            _log.debug("Shutting down discord.http/gateway...")
            await self.gateway.close()

        if self._background_tasks:
            for task in self._background_tasks:
                task.cancel()
            await asyncio.gather(*self._background_tasks, return_exceptions=True)

        await self.state.http._close_session()

        self._shutdown_deadline = None

    def _update_command_ids(self, data: list[dict] | dict) -> None:
        if not isinstance(data, list):
            return

        for g in data:
            if cmd := self._commands.get((g.get("type", 1), g["name"])):
                cmd.id = int(g["id"])

    def _schedule_event(
        self,
        listener: "Listener",
        event_name: str,
        *args, **kwargs  # ruff: ignore[unannotated-args]
    ) -> asyncio.Task:
        """ Schedules an event to be dispatched. """
        wrapped = self._run_event(
            listener, event_name,
            *args, **kwargs
        )

        task = self.loop.create_task(
            wrapped,
            name=f"discord.http/aiohttp:{event_name}"
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._cleanup_task)
        return task

    async def _prepare_commands(self) -> None:
        """ Only used to sync commands on boot. """
        if self.sync:
            await self.sync_commands()

        else:
            data = await self.state.fetch_commands(
                guild_id=self.guild_id
            )
            self._update_command_ids(data)

    async def update_me(self) -> User:
        """ Get's the current application and returns the bot user. """
        self.application = await self.state.me()
        _log.debug(f"/applications/@me -> {self.user} ({self.user.id})")
        return self.user

    @property
    def application_id(self) -> int | None:
        """ Alias for getting the application ID. """
        return self.application.id if self.application else None

    @property
    def public_key(self) -> str | None:
        """ Alias for getting the public key of the bot. """
        return self.application.verify_key if self.application else None

    def get_shard_by_guild_id(
        self,
        guild_id: Snowflake | int
    ) -> int | None:
        """
        Returns the shard ID of the shard that the guild is in.

        Parameters
        ----------
        guild_id
            The ID of the guild to get the shard ID of

        Returns
        -------
            The shard ID of the guild, or `None` if not found

        Raises
        ------
        NotImplementedError
            If the gateway is not available
        """
        if not self.gateway:
            raise NotImplementedError("gateway is not available")

        return self.gateway.shard_by_guild_id(
            int(guild_id)
        )

    async def query_members(
        self,
        guild_id: Snowflake | int,
        *,
        query: str | None = None,
        limit: int = 0,
        presences: bool = False,
        user_ids: list[Snowflake | int] | None = None,
        shard_id: int | None = None
    ) -> list[Member]:
        """
        Query members in a guild.

        Parameters
        ----------
        guild_id
            The ID of the guild to query members in
        query
            The query to search for (defaults to an empty string, which will return all members)
        limit
            The maximum amount of members to return (defaults to 0, which will return all members)
        presences
            Whether to include presences in the response
        user_ids
            The user IDs to fetch members for
        shard_id
            The shard ID to query the members from

        Returns
        -------
            The members that matched the query

        Raises
        ------
        ValueError
            - If `shard_id` is not provided
            - If `shard_id` is not valid
        """
        if not self.gateway:
            raise NotImplementedError("gateway is not available")

        if shard_id is None and (shard_id := self.get_shard_by_guild_id(guild_id)) is None:  # Just double check
            raise ValueError("shard_id must be provided")

        shard = self.gateway.get_shard(shard_id)
        if not shard:
            raise ValueError("shard_id is not valid")

        return await shard.query_members(
            guild_id=guild_id,
            query=query,
            limit=limit,
            presences=presences,
            user_ids=user_ids
        )

    async def sync_commands(self) -> None:
        """
        Make the bot fetch all current commands, to then sync them all to Discord API.

        If Discord refuses them, the reason is logged and the previously synced commands stay in use.
        """
        default: int | None = int(self.guild_id) if self.guild_id else None

        targets: dict[int | None, list[Command]] = {default: []}
        for cmd in self._commands.values():
            if cmd.parent is not None:
                continue

            for guild_id in {int(g) for g in cmd.guild_ids} or {default}:
                targets.setdefault(guild_id, []).append(cmd)

        for guild_id, commands in targets.items():
            payload = [cmd.to_dict() for cmd in commands]

            try:
                data = await self.state.update_commands(data=payload, guild_id=guild_id)
            except Unauthorized:
                raise
            except HTTPException as e:
                response = e.request.response
                errors = response.get("errors") if isinstance(response, dict) else None
                reasons = _read_sync_errors(errors, payload) or [str(e)]
                target = f"in guild {guild_id}" if guild_id else "globally"
                _log.error(
                    f"Failed to sync commands {target}, the previously synced ones stay in use:\n- " +
                    "\n- ".join(reasons)
                )
            else:
                self._update_command_ids(data)

    @property
    def user(self) -> User:
        """
        The bot's user object.

        Raises
        ------
        AttributeError
            - If used before the bot is ready
            - If the application does not have a bot user associated with it
        """
        if not self.application:
            raise AttributeError(
                "User object is not available yet "
                "(bot is not ready)"
            )

        if not self.application.bot:
            raise AttributeError(
                "Application does not have a bot user associated with it."
            )

        return self.application.bot

    @property
    def voice_clients(self) -> list["VoiceClient"]:
        """ A list of all the voice clients the bot is connected to. """
        return list(self._voice_clients.values())

    @property
    def guilds(self) -> list[Guild | PartialGuild]:
        """
        A list of all the guilds the bot is in.

        Only useable if you are using gateway and caching
        """
        return self.cache.guilds

    def get_guild(self, guild_id: int) -> Guild | PartialGuild | None:
        """
        Get a guild object from the cache.

        Parameters
        ----------
        guild_id
            The ID of the guild to get.

        Returns
        -------
            The guild object with the specified ID, or `None` if not found.
        """
        return self.cache.get_guild(guild_id)

    def is_ready(self) -> bool:
        """ Indicates if the client is ready. """
        return (
            self._ready is not None and
            self._ready.is_set()
        )

    def is_shards_ready(self) -> bool:
        """ Indicates if the client is shards ready. """
        return (
            self._shards_ready is not None and
            self._shards_ready.is_set()
        )

    @property
    def uptime(self) -> timedelta:
        """ How long it has been since the client was created. """
        return timedelta(seconds=time.perf_counter() - self._raw_boot_time)

    def set_context(
        self,
        *,
        cls: Callable | None = None
    ) -> None:
        """
        Get the context for a command, while allowing custom context as well.

        Example of making one:

        .. code-block:: python

            from discord_http import Context

            class CustomContext(Context):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, **kwargs)

            Client.set_context(cls=CustomContext)

        Parameters
        ----------
        cls
            The context to use for commands.
            Leave empty to use the default context.
        """
        if cls is None:
            cls = Context

        self._context = cls

    def set_backend(
        self,
        *,
        cls: Callable | None = None
    ) -> None:
        """
        Set the backend to use for the bot.

        Example of making one:

        .. code-block:: python

            from discord_http import DiscordHTTP

            class CustomBackend(DiscordHTTP):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, **kwargs)

            Client.set_backend(cls=CustomBackend)

        Parameters
        ----------
        cls
            The backend to use for everything.
            Leave empty to use the default backend.
        """
        if cls is None:
            cls = DiscordHTTP

        self.backend = cls(client=self)

    async def setup_hook(self) -> None:
        """
        Runs before the bot is ready, to get variables set up.

        You can overwrite this function to do your own setup

        Example:

        .. code-block:: python

            async def setup_hook(self) -> None:
                # Making database connection available through the bot
                self.pool = SQLite.Database()
        """

    async def _background_task_without_http(
        self,
        func: Callable[[], Coroutine[Any, Any, None]],
    ) -> None:
        await self.state.http._create_session()

        try:
            await self.update_me()
        except RuntimeError as e:
            # Make sure the error is readable and stop HTTP server here
            _log.error(e)
            await self.__cleanup()
            return

        try:
            await func()
        finally:
            await self.__cleanup()

    def offline_run(
        self,
        func: Callable[[], Coroutine[Any, Any, None]],
    ) -> None:
        """
        Used to run Discord API instructions without booting the bot.

        The function will be ran only once and then the script ends.
        Useful for when you just want to run simple things without needing to run a full bot.

        Parameters
        ----------
        func
            The async function to run.
        """
        if not inspect.iscoroutinefunction(func):
            raise TypeError("func must be a coroutine function")

        self.loop.run_until_complete(
            self._background_task_without_http(func)
        )

    def start(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 8080
    ) -> None:
        """
        Boot up the bot and start the HTTP server.

        The HTTP server always starts, even without an interactions endpoint URL,
        since Discord needs it running to verify the URL before it can be saved.
        Pass `disable_http_server=True` to the client to run on the gateway alone.

        Parameters
        ----------
        host
            Host to use, if not provided, it will use `127.0.0.1`
        port
            Port to use, if not provided, it will use `8080`
        """
        # Needed up front to warn about anything a disabled HTTP server would leave unanswered
        self.loop.run_until_complete(self._fetch_application())

        if not self._needs_http_server():
            self._run_without_http()
            return

        self.backend.on_startup.append(self._prepare_bot)
        self.backend.on_shutdown.append(self._begin_shutdown)
        self.backend.on_cleanup.append(self.__cleanup)
        self.backend.start(host=host, port=port)

    def _needs_http_server(self) -> bool:
        """
        Whether the HTTP server is started, warns when disabling it leaves something unanswered.

        It runs by default, even without an interactions endpoint URL,
        since Discord sends a request to the URL to verify it before saving it.
        """
        if not self.disable_http_server:
            return True

        endpoint_url: str | None = self.application.interactions_endpoint_url if self.application else None
        if endpoint_url:
            _log.warning(
                "The HTTP server is disabled, but an interactions endpoint URL is set, "
                "interactions sent to it are not answered by this bot"
            )
        if self.webhook_events_path:
            _log.warning("The HTTP server is disabled, webhook events will not be received")

        return False

    def _run_without_http(self) -> None:
        """ Runs the bot on the gateway alone, used when the HTTP server is disabled with `disable_http_server=True`. """
        if sys.platform != "win32":
            # Same as aiohttp does for the HTTP server, so stopping the bot still cleans up
            for sig in (signal.SIGINT, signal.SIGTERM):
                self.loop.add_signal_handler(sig, self.loop.stop)

        try:
            self.loop.run_until_complete(self._prepare_bot())
            self.loop.run_forever()
        except KeyboardInterrupt:
            pass
        finally:
            try:
                self.loop.run_until_complete(self.__cleanup())

                # Same as aiohttp does when the HTTP server stops, so no task is left pending
                remaining: set[asyncio.Task] = asyncio.all_tasks(self.loop)
                for task in remaining:
                    task.cancel()
                self.loop.run_until_complete(asyncio.gather(*remaining, return_exceptions=True))

                self.loop.run_until_complete(self.loop.shutdown_asyncgens())
            finally:
                self.loop.close()

    async def wait_until_ready(self) -> None:
        """ Waits until the client is ready using `asyncio.Event.wait()`. """
        if self._ready is None:
            raise RuntimeError(
                "Client has not been initialized yet, "
                "please use Client.start() to initialize the client."
            )

        await self._ready.wait()

    async def wait_until_shards_ready(self) -> None:
        """ Waits until the client is ready using `asyncio.Event.wait()`. """
        if self._shards_ready is None:
            raise RuntimeError(
                "Client has not been initialized yet, "
                "please use Client.start() to initialize the client."
            )

        await self._shards_ready.wait()

    def dispatch(
        self,
        event_name: str,
        /,
        *args, **kwargs  # ruff: ignore[unannotated-args]
    ) -> None:
        """
        Dispatches an event to all listeners of that event.

        Parameters
        ----------
        event_name
            The name of the event to dispatch.
        *args
            The arguments to pass to the event.
        **kwargs
            The keyword arguments to pass to the event.
        """
        method = f"on_{event_name.lower()}"

        for listener in self.listeners.get(method, []):
            self._schedule_event(
                listener,
                event_name,
                *args, **kwargs
            )

        # Now check if there are any listeners waiting for this event
        if not (listeners := self._waiting_listeners.get(method, None)):
            return

        removed = []
        for i, (future, check) in enumerate(listeners):
            if future.cancelled():
                removed.append(i)
                continue

            try:
                result = check(*args)
            except Exception as e:
                future.set_exception(e)
                removed.append(i)
            else:
                if result:
                    if len(args) == 0:
                        future.set_result(None)
                    elif len(args) == 1:
                        future.set_result(args[0])
                    else:
                        future.set_result(args)
                    removed.append(i)

        if len(removed) == len(listeners):
            self._waiting_listeners.pop(method)
        else:
            for i in reversed(removed):
                del listeners[i]

    def has_any_dispatch(
        self,
        event_name: str
    ) -> bool:
        """
        Checks if the bot has any listeners for the event.

        Parameters
        ----------
        event_name
            The name of the event to check for.

        Returns
        -------
            Whether the bot has any listeners for the event.
        """
        method = f"on_{event_name}"
        return bool(self.listeners.get(method)) or bool(self._waiting_listeners.get(method))

    async def load_extension(
        self,
        package: str
    ) -> None:
        """
        Loads an extension.

        Parameters
        ----------
        package
            The package to load the extension from.

        Raises
        ------
        RuntimeError
            - If the extension is already loaded
            - If the extension has no setup function
        """
        if package in self._cogs:
            raise RuntimeError(f"Cog {package} is already loaded")

        was_imported = package in sys.modules
        lib = importlib.import_module(package)
        if was_imported:
            lib = importlib.reload(lib)

        if not (setup := getattr(lib, "setup", None)):
            raise RuntimeError(f"Cog {package} does not have a setup function")

        try:
            await setup(self)
        except Exception:
            # Half a cog is worse than none, it blocks the next try too
            for cog in list(self._cogs.get(package, [])):
                try:
                    await self.remove_cog(cog)
                except Exception as e:
                    _log.error(f"Failed to remove {cog.__class__.__name__} after {package} failed to load", exc_info=e)

            self._cogs.pop(package, None)
            raise

    async def unload_extension(
        self,
        package: str
    ) -> None:
        """
        Unloads an extension.

        Parameters
        ----------
        package
            The package to unload the extension from.
        """
        if package not in self._cogs:
            raise RuntimeError(f"Cog {package} is not loaded")

        for cog in list(self._cogs[package]):
            await self.remove_cog(cog)

        del self._cogs[package]

    async def reload_extension(
        self,
        package: str
    ) -> None:
        """
        Reloads an extension.

        Parameters
        ----------
        package
            The package to reload the extension from.

        Raises
        ------
        RuntimeError
            - If the extension failed to reload, but the previous state was restored successfully
            - If the extension failed to reload, and the previous state failed to be restored
        """
        if package not in self._cogs:
            raise RuntimeError(f"Cog {package} is not loaded")

        previous_module = sys.modules.get(package)
        previous_cogs = list(self._cogs[package])
        previous_ids = {key: cmd.id for key, cmd in self._commands.items()}

        await self.unload_extension(package)

        try:
            await self.load_extension(package)
        except Exception as reload_error:
            if previous_module is not None:
                sys.modules[package] = previous_module

            try:
                for cog in previous_cogs:
                    await self.add_cog(cog)
            except Exception as restore_error:
                raise RuntimeError(
                    f"Failed to reload extension {package}, and failed to restore previous state"
                ) from restore_error

            raise RuntimeError(
                f"Failed to reload extension {package}; previous state restored"
            ) from reload_error

        for key, cmd in self._commands.items():
            if cmd.id is None:
                cmd.id = previous_ids.get(key)

    async def add_cog(self, cog: "Cog") -> None:
        """
        Adds a cog to the bot.

        Parameters
        ----------
        cog
            The cog to add to the bot.
        """
        await cog._inject(self)

    async def remove_cog(self, cog: "Cog") -> None:
        """
        Removes a cog from the bot.

        Parameters
        ----------
        cog
            The cog to remove from the bot.
        """
        await cog._eject(self)

    async def wait_for(
        self,
        event_name: str,
        *,
        check: Callable[..., bool] | None = None,
        timeout: float | None = None
    ) -> Coroutine[Any, Any, Any]:
        """
        Waits for an event to be dispatched.

        This requires gateway to be enabled.
        Otherwise it will log a warning and return `None`.

        Parameters
        ----------
        event_name
            The name of the event to wait for.
        check
            The check to use, by default None.
        timeout
            The timeout to use, by default None.

        Returns
        -------
            The event parameters

        Raises
        ------
        TimeoutError
            If the event was not dispatched within the timeout
        """
        if not self.enable_gateway:
            _log.warning("Gateway is not enabled, skipped due to no events to wait for...")
            return asyncio.sleep(0.01)

        future = self.loop.create_future()

        if check is None:
            def _check(*_) -> bool:  # ruff: ignore[unannotated-args]
                return True
            check = _check

        ev = f"on_{event_name.lower()}"

        if not self._waiting_listeners.get(ev, None):
            self._waiting_listeners[ev] = []

        self._waiting_listeners[ev].append((future, check))

        if timeout is None:
            # 1 hour, just to avoid waiting forever
            timeout = 3600

        try:
            return await asyncio.wait_for(future, timeout=timeout)
        finally:
            try:
                self._waiting_listeners[ev].remove((future, check))
                if not self._waiting_listeners[ev]:
                    del self._waiting_listeners[ev]
            except (ValueError, KeyError):
                pass

    def command(
        self,
        name: str | None = None,
        *,
        description: str | None = None,
        guild_ids: list[Snowflake | int] | None = None,
        guild_install: bool = True,
        user_install: bool = False,
    ) -> Callable[[_CommandFunc], Command]:
        """
        Used to register a command.

        Parameters
        ----------
        name
            Name of the command, if not provided, it will use the function name
        description
            Description of the command, if not provided, it will use the function docstring
        guild_ids
            List of guild IDs to register the command in
        user_install
            Whether the command can be installed by users or not
        guild_install
            Whether the command can be installed by guilds or not
        """
        _reject_bare_decorator(name, "command")

        def decorator(func: _CommandFunc) -> Command:
            command = Command(
                func,
                name=name or func.__name__,
                description=description,
                guild_ids=guild_ids,
                guild_install=guild_install,
                user_install=user_install
            )
            self.add_command(command)
            return command

        return decorator

    def user_command(
        self,
        name: str | None = None,
        *,
        guild_ids: list[Snowflake | int] | None = None,
        guild_install: bool = True,
        user_install: bool = False,
    ) -> Callable[[_CommandFunc], Command]:
        """
        Used to register a user command.

        Example usage

        .. code-block:: python

            @user_command()
            async def content(ctx, user: Union[Member, User]):
                await ctx.send(f"Target: {user.name}")

        Parameters
        ----------
        name
            Name of the command, if not provided, it will use the function name
        guild_ids
            List of guild IDs to register the command in
        user_install
            Whether the command can be installed by users or not
        guild_install
            Whether the command can be installed by guilds or not
        """
        _reject_bare_decorator(name, "user_command")

        def decorator(func: _CommandFunc) -> Command:
            command = Command(
                func,
                name=name or func.__name__,
                cmd_type=ApplicationCommandType.user,
                guild_ids=guild_ids,
                guild_install=guild_install,
                user_install=user_install
            )
            self.add_command(command)
            return command

        return decorator

    def message_command(
        self,
        name: str | None = None,
        *,
        guild_ids: list[Snowflake | int] | None = None,
        guild_install: bool = True,
        user_install: bool = False,
    ) -> Callable[[_CommandFunc], Command]:
        """
        Used to register a message command.

        Example usage

        .. code-block:: python

            @message_command()
            async def content(ctx, msg: Message):
                await ctx.send(f"Content: {msg.content}")

        Parameters
        ----------
        name
            Name of the command, if not provided, it will use the function name
        guild_ids
            List of guild IDs to register the command in
        user_install
            Whether the command can be installed by users or not
        guild_install
            Whether the command can be installed by guilds or not
        """
        _reject_bare_decorator(name, "message_command")

        def decorator(func: _CommandFunc) -> Command:
            command = Command(
                func,
                name=name or func.__name__,
                cmd_type=ApplicationCommandType.message,
                guild_ids=guild_ids,
                guild_install=guild_install,
                user_install=user_install
            )
            self.add_command(command)
            return command

        return decorator

    def before_invoke(self) -> Callable:
        """
        Decorator to register a function to be called before a command is ran globally.

        If it returns anything other than `True`, the command will not be invoked.
        However if you raise a `CheckFailed` exception, it will fail and you can add a message to it.

        Parameters
        ----------
        func
            The function to be called before the command is invoked.
        """
        def decorator(func: Callable) -> Callable:
            self._before_invoke = (func, inspect.iscoroutinefunction(func))
            return func

        return decorator

    def after_invoke(self) -> Callable:
        """
        Decorator to register a function to be called after a command is ran globally.

        This acts like before_invoke, however it only runs after the command has been invoked successfully.

        Parameters
        ----------
        func
            The function to be called after the command is invoked.
        """
        def decorator(func: Callable) -> Callable:
            self._after_invoke = (func, inspect.iscoroutinefunction(func))
            return func

        return decorator

    def group(
        self,
        name: str | None = None,
        *,
        description: str | None = None
    ) -> Callable[[utils.NamedCallable], SubGroup]:
        """
        Used to register a sub-command group.

        Parameters
        ----------
        name
            Name of the group, if not provided, it will use the function name
        description
            Description of the group, if not provided, it will use the function docstring
        """
        _reject_bare_decorator(name, "group")

        def decorator(func: utils.NamedCallable) -> SubGroup:
            subgroup = SubGroup(
                name=name or func.__name__,
                description=_group_description(func, description)
            )
            subgroup._adopt_meta(func)
            self.add_command(subgroup)
            return subgroup

        return decorator

    def add_group(self, name: str) -> SubGroup:
        """
        Used to add a sub-command group.

        Parameters
        ----------
        name
            Name of the group

        Returns
        -------
            The created group
        """
        subgroup = SubGroup(name=name)
        self.add_command(subgroup)
        return subgroup

    def interaction(
        self,
        custom_id: str,
        *,
        regex: bool = False
    ) -> Callable[[Callable[..., Coroutine[Any, Any, BaseResponse]]], Interaction]:
        """
        Used to register an interaction.

        This does support regex, so you can use `r"regex here"` as the custom_id

        Parameters
        ----------
        custom_id
            Custom ID of the interaction
        regex
            Whether the custom_id is a regex or not
        """
        _reject_bare_decorator(custom_id, "interaction")

        def decorator(func: Callable[..., Coroutine[Any, Any, BaseResponse]]) -> Interaction:
            return self.add_interaction(Interaction(
                func,
                custom_id=custom_id,
                regex=regex
            ))

        return decorator

    def listener(
        self,
        name: str | None = None
    ) -> Callable[[ListenerT], ListenerT]:
        """
        Used to register a listener.

        Parameters
        ----------
        name
            Name of the listener, if not provided, it will use the function name

        Raises
        ------
        TypeError
            - If the listener name is not a string
            - If the listener is not a coroutine function
        """
        _reject_bare_decorator(name, "listener")

        if not isinstance(name, str | type(None)):
            raise TypeError(f"Listener name must be a string, not {type(name)}")

        def decorator(func: ListenerT) -> ListenerT:
            actual = func
            if isinstance(actual, staticmethod):
                actual = actual.__func__
            if not inspect.iscoroutinefunction(actual):
                raise TypeError("Listeners has to be coroutine functions")
            self.add_listener(Listener(
                name=name or func.__name__,
                coro=func
            ))
            return func

        return decorator

    def get_channel(
        self,
        channel_id: int | None,
        *,
        guild_id: int | None = None
    ) -> BaseChannel | PartialChannel | None:
        """
        Get a channel object from the cache.

        Parameters
        ----------
        channel_id
            The ID of the channel to get.
        guild_id
            The ID of the guild the channel belongs to, if known.
            Providing this avoids a linear scan of every cached guild.

        Returns
        -------
            The channel object with the specified ID, or `None` if not found.
        """
        if channel_id is None:
            return None

        if guild_id is not None:
            return self.cache.get_channel(guild_id, channel_id)

        for guild in self.guilds:
            if channel := guild.get_channel(channel_id):
                return channel

        return None

    def get_partial_channel(
        self,
        channel_id: int,
        *,
        guild_id: int | None = None,
        parent_id: int | None = None
    ) -> PartialChannel:
        """
        Creates a partial channel object.

        Parameters
        ----------
        channel_id
            Channel ID to create the partial channel object with.
        guild_id
            Guild ID to create the partial channel object with.
        parent_id
            ID of the parent channel or category, if any.

        Returns
        -------
            The partial channel object.
        """
        return PartialChannel(
            state=self.state,
            id=channel_id,
            guild_id=guild_id,
            parent_id=parent_id
        )

    def create_public_thread_from_data(self, data: dict) -> PublicThread:
        """
        Creates a public thread object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the public thread object with.

        Returns
        -------
            The public thread object.
        """
        return PublicThread(state=self.state, data=data)

    def create_private_thread_from_data(self, data: dict) -> PrivateThread:
        """
        Creates a private thread object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the private thread object with.

        Returns
        -------
            The private thread object.
        """
        return PrivateThread(state=self.state, data=data)

    def create_thread_from_data(self, data: dict) -> Thread:
        """
        Creates a thread object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the thread object with.

        Returns
        -------
            The thread object.
        """
        return Thread(state=self.state, data=data)

    def create_forum_thread_from_data(self, data: dict) -> ForumThread:
        """
        Creates a forum thread object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the forum thread object with.

        Returns
        -------
            The forum thread object.
        """
        return ForumThread(state=self.state, data=data)

    async def fetch_current_application(self) -> Application:
        """ Fetches and update cache of the current application object. """
        app = await self.state.me()
        self.application = app
        return app

    def create_application_from_data(self, data: dict) -> Application:
        """
        Creates an application object from raw API data.

        Parameters
        ----------
        data
            The data to create the application object with.

        Returns
        -------
            The application object.
        """
        return Application(state=self.state, data=data)

    async def fetch_voice_regions(self) -> list[VoiceRegion]:
        """ Fetches the list of voice regions available on Discord. """
        r = await self.state.query("GET", "/voice/regions")

        return [
            VoiceRegion(data=g)
            for g in r.response
        ]

    async def fetch_channel(
        self,
        channel_id: int,
        *,
        guild_id: int | None = None
    ) -> BaseChannel:
        """
        Fetches a channel object.

        Parameters
        ----------
        channel_id
            Channel ID to fetch the channel object with.
        guild_id
            Guild ID to fetch the channel object with.

        Returns
        -------
            The channel object.
        """
        c = self.get_partial_channel(channel_id, guild_id=guild_id)
        return await c.fetch()

    def get_partial_automod_rule(
        self,
        rule_id: int,
        guild_id: int
    ) -> PartialAutoModRule:
        """
        Creates a partial automod object.

        Parameters
        ----------
        rule_id
            The ID of the automod rule
        guild_id
            The Guild ID where it comes from

        Returns
        -------
            The partial automod object
        """
        return PartialAutoModRule(
            state=self.state,
            id=rule_id,
            guild_id=guild_id
        )

    async def fetch_automod_rule(
        self,
        rule_id: int,
        guild_id: int
    ) -> AutoModRule:
        """
        Fetches a automod object.

        Parameters
        ----------
        rule_id
            The ID of the automod rule
        guild_id
            The Guild ID where it comes from

        Returns
        -------
            The automod object
        """
        automod = self.get_partial_automod_rule(
            rule_id=rule_id,
            guild_id=guild_id
        )

        return await automod.fetch()

    def get_partial_invite(
        self,
        invite_code: str,
        *,
        channel_id: int | None = None,
        guild_id: int | None = None
    ) -> PartialInvite:
        """
        Creates a partial invite object.

        Parameters
        ----------
        invite_code
            Invite code to create the partial invite object with.
        channel_id
            Channel ID to create the partial invite object with.
        guild_id
            Guild ID to create the partial invite object with.

        Returns
        -------
            The partial invite object.
        """
        return PartialInvite(
            state=self.state,
            code=invite_code,
            channel_id=channel_id,
            guild_id=guild_id
        )

    def get_partial_voice_state(
        self,
        member_id: int,
        *,
        guild_id: int | None = None,
        channel_id: int | None = None
    ) -> PartialVoiceState:
        """
        Creates a partial voice state object.

        Parameters
        ----------
        member_id
            The ID of the member to create the partial voice state from
        guild_id
            Guild ID to create the partial voice state from
        channel_id
            Channel ID to create the partial voice state from

        Returns
        -------
            The partial voice state object.
        """
        return PartialVoiceState(
            state=self.state,
            id=member_id,
            guild_id=guild_id,
            channel_id=channel_id
        )

    async def fetch_voice_state(
        self,
        member_id: int,
        guild_id: int | None = None
    ) -> VoiceState:
        """
        Fetches a voice state object.

        Parameters
        ----------
        member_id
            The ID of the member to fetch the voice state from
        guild_id
            Guild ID to fetch the voice state from

        Returns
        -------
            The voice state object.
        """
        vs = self.get_partial_voice_state(
            member_id,
            guild_id=guild_id
        )

        return await vs.fetch()

    def get_partial_emoji(
        self,
        emoji_id: int,
        *,
        guild_id: int | None = None
    ) -> PartialEmoji:
        """
        Creates a partial emoji object.

        Parameters
        ----------
        emoji_id
            Emoji ID to create the partial emoji object with.
        guild_id
            Guild ID of where the emoji comes from.
            If None, it will get the emoji from the application.

        Returns
        -------
            The partial emoji object.
        """
        return PartialEmoji(
            state=self.state,
            id=emoji_id,
            guild_id=guild_id
        )

    def create_emoji_from_data(
        self,
        data: dict,
        *,
        guild: "PartialGuild | Guild | None" = None
    ) -> Emoji:
        """
        Creates an emoji object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the emoji object with.
        guild
            The guild the emoji belongs to. If None, it's an application-owned emoji.

        Returns
        -------
            The emoji object.
        """
        return Emoji(state=self.state, data=data, guild=guild)

    async def fetch_emoji(
        self,
        emoji_id: int,
        *,
        guild_id: int | None = None
    ) -> Emoji:
        """
        Fetches an emoji object.

        Parameters
        ----------
        emoji_id
            The ID of the emoji in question
        guild_id
            Guild ID of the emoji.
            If None, it will fetch the emoji from the application

        Returns
        -------
            The emoji object
        """
        e = self.get_partial_emoji(
            emoji_id,
            guild_id=guild_id
        )

        return await e.fetch()

    def get_partial_sticker(
        self,
        sticker_id: int,
        *,
        guild_id: int | None = None
    ) -> PartialSticker:
        """
        Creates a partial sticker object.

        Parameters
        ----------
        sticker_id
            Sticker ID to create the partial sticker object with.
        guild_id
            Guild ID to create the partial sticker object with.

        Returns
        -------
            The partial sticker object.
        """
        return PartialSticker(
            state=self.state,
            id=sticker_id,
            guild_id=guild_id
        )

    def create_sticker_from_data(
        self,
        data: dict,
        *,
        guild: "PartialGuild | None" = None
    ) -> Sticker:
        """
        Creates a sticker object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the sticker object with.
        guild
            The guild the sticker belongs to, if any.

        Returns
        -------
            The sticker object.
        """
        return Sticker(state=self.state, data=data, guild=guild)

    async def fetch_sticker(
        self,
        sticker_id: int,
        *,
        guild_id: int | None = None
    ) -> Sticker:
        """
        Fetches a sticker object.

        Parameters
        ----------
        sticker_id
            Sticker ID to fetch the sticker object with.
        guild_id
            Guild ID to fetch the sticker object from.

        Returns
        -------
            The sticker object.
        """
        sticker = self.get_partial_sticker(
            sticker_id,
            guild_id=guild_id
        )

        return await sticker.fetch()

    async def fetch_sticker_packs(self) -> list[StickerPack]:
        """ Fetches all the standard sticker packs available on Discord. """
        r = await self.state.query(
            "GET",
            "/sticker-packs"
        )

        return [
            StickerPack(state=self.state, data=g)
            for g in r.response["sticker_packs"]
        ]

    async def fetch_sticker_pack(
        self,
        pack_id: int
    ) -> StickerPack:
        """
        Fetches a standard sticker pack.

        Parameters
        ----------
        pack_id
            Sticker pack ID to fetch the sticker pack object with.

        Returns
        -------
            The sticker pack object.
        """
        r = await self.state.query(
            "GET",
            f"/sticker-packs/{int(pack_id)}"
        )

        return StickerPack(state=self.state, data=r.response)

    def get_partial_soundboard_sound(
        self,
        sound_id: int,
        *,
        guild_id: int | None = None
    ) -> PartialSoundboardSound:
        """
        Creates a partial sticker object.

        Parameters
        ----------
        sound_id
            Sound ID to create the partial soundboard sound object with.
        guild_id
            Guild ID to create the partial soundboard sound object with.

        Returns
        -------
            The partial soundboard sound object.
        """
        return PartialSoundboardSound(
            state=self.state,
            id=sound_id,
            guild_id=guild_id
        )

    def create_soundboard_sound_from_data(
        self,
        data: dict,
        *,
        guild: "PartialGuild | Guild | None" = None
    ) -> SoundboardSound:
        """
        Creates a soundboard sound object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the soundboard sound object with.
        guild
            The guild the soundboard sound belongs to, if any.

        Returns
        -------
            The soundboard sound object.
        """
        return SoundboardSound(state=self.state, data=data, guild=guild)

    async def fetch_soundboard_sound(
        self,
        sound_id: int,
        guild_id: int
    ) -> SoundboardSound:
        """
        Fetches a soundboard sound object.

        Parameters
        ----------
        sound_id
            Sound ID to fetch the soundboard sound object with.
        guild_id
            Guild ID to fetch the soundboard sound object from.

        Returns
        -------
            The soundboard sound object.
        """
        sound = self.get_partial_soundboard_sound(
            sound_id,
            guild_id=guild_id
        )

        return await sound.fetch()

    async def fetch_default_soundboard_sounds(self) -> list[SoundboardSound]:
        """ Fetches the default soundboard sounds that can be used by all users. """
        r = await self.state.query(
            "GET",
            "/soundboard-default-sounds"
        )

        return [
            self.create_soundboard_sound_from_data(g)
            for g in r.response
        ]

    async def fetch_invite(
        self,
        invite_code: str
    ) -> Invite:
        """
        Fetches an invite object.

        Parameters
        ----------
        invite_code
            Invite code to fetch the invite object with.

        Returns
        -------
            The invite object.
        """
        invite = self.get_partial_invite(invite_code)
        return await invite.fetch()

    def create_invite_from_data(self, data: dict) -> Invite:
        """
        Creates an invite object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the invite object with.

        Returns
        -------
            The invite object.
        """
        return Invite(state=self.state, data=data)

    def get_partial_message(
        self,
        message_id: int,
        channel_id: int,
        guild_id: int | None = None
    ) -> PartialMessage:
        """
        Creates a partial message object.

        Parameters
        ----------
        message_id
            Message ID to create the partial message object with.
        channel_id
            Channel ID to create the partial message object with.
        guild_id
            Guild ID to create the partial message object with.

        Returns
        -------
            The partial message object.
        """
        return PartialMessage(
            state=self.state,
            id=message_id,
            channel_id=channel_id,
            guild_id=guild_id
        )

    async def fetch_message(
        self,
        message_id: int,
        channel_id: int,
        guild_id: int | None = None
    ) -> Message:
        """
        Fetches a message object.

        Parameters
        ----------
        message_id
            Message ID to fetch the message object with.
        channel_id
            Channel ID to fetch the message object with.
        guild_id
            Guild ID to fetch the message object from.

        Returns
        -------
            The message object
        """
        msg = self.get_partial_message(message_id, channel_id, guild_id)
        return await msg.fetch()

    def create_message_from_data(
        self,
        data: dict,
        *,
        guild: "PartialGuild | None" = None
    ) -> Message:
        """
        Creates a message object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the message object with.
        guild
            The guild the message was sent in, if any.

        Returns
        -------
            The message object.
        """
        return Message(state=self.state, data=data, guild=guild)

    def get_partial_webhook(
        self,
        webhook_id: int,
        *,
        webhook_token: str | None = None
    ) -> PartialWebhook:
        """
        Creates a partial webhook object.

        Parameters
        ----------
        webhook_id
            Webhook ID to create the partial webhook object with.
        webhook_token
            Webhook token to create the partial webhook object with.

        Returns
        -------
            The partial webhook object.
        """
        return PartialWebhook(
            state=self.state,
            id=webhook_id,
            token=webhook_token
        )

    async def fetch_webhook(
        self,
        webhook_id: int,
        *,
        webhook_token: str | None = None
    ) -> Webhook:
        """
        Fetches a webhook object.

        Parameters
        ----------
        webhook_id
            Webhook ID to fetch the webhook object with.
        webhook_token
            Webhook token to fetch the webhook object with.

        Returns
        -------
            The webhook object.
        """
        webhook = self.get_partial_webhook(
            webhook_id,
            webhook_token=webhook_token
        )

        return await webhook.fetch()

    def create_webhook_message_from_data(
        self,
        data: dict,
        *,
        application_id: int,
        token: str,
        guild: "PartialGuild | None" = None
    ) -> WebhookMessage:
        """
        Creates a webhook message object from raw API data.

        Parameters
        ----------
        data
            The data to create the webhook message object with.
        application_id
            The ID of the application/webhook that sent the message.
        token
            The token of the webhook that sent the message.
        guild
            The guild the message was sent in, if known.

        Returns
        -------
            The webhook message object.
        """
        return WebhookMessage(
            state=self.state,
            data=data,
            application_id=application_id,
            token=token,
            guild=guild
        )

    def get_partial_user(
        self,
        user_id: int
    ) -> PartialUser:
        """
        Creates a partial user object.

        Parameters
        ----------
        user_id
            User ID to create the partial user object with.

        Returns
        -------
            The partial user object.
        """
        return PartialUser(
            state=self.state,
            id=user_id
        )

    async def fetch_user(
        self,
        user_id: int
    ) -> User:
        """
        Fetches a user object.

        Parameters
        ----------
        user_id
            User ID to fetch the user object with.

        Returns
        -------
            The user object.
        """
        user = self.get_partial_user(user_id)
        return await user.fetch()

    def create_user_from_data(self, data: dict) -> User:
        """
        Creates a user object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the user object with.

        Returns
        -------
            The user object.
        """
        if self.cache._user_dedup_enabled:
            return self.cache._user_from_data(data)
        return User(state=self.state, data=data)

    def get_partial_member(
        self,
        user_id: int,
        guild_id: int
    ) -> PartialMember:
        """
        Creates a partial member object.

        Parameters
        ----------
        user_id
            User ID to create the partial member object with.
        guild_id
            Guild ID that the member is in.

        Returns
        -------
            The partial member object.
        """
        return PartialMember(
            state=self.state,
            id=user_id,
            guild_id=guild_id,
        )

    async def fetch_member(
        self,
        user_id: int,
        guild_id: int
    ) -> Member:
        """
        Fetches a member object.

        Parameters
        ----------
        guild_id
            Guild ID that the member is in.
        user_id
            User ID to fetch the member object with.

        Returns
        -------
            The member object.
        """
        member = self.get_partial_member(user_id, guild_id)
        return await member.fetch()

    def create_member_from_data(self, data: dict, *, guild: "Guild | PartialGuild") -> Member:
        """
        Creates a member object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the member object with.
        guild
            The guild the member is in.

        Returns
        -------
            The member object.
        """
        return Member(state=self.state, guild=guild, data=data)

    def create_thread_member_from_data(self, data: dict, *, guild: "PartialGuild") -> ThreadMember:
        """
        Creates a thread member object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the thread member object with.
        guild
            The guild the thread is in.

        Returns
        -------
            The thread member object.
        """
        return ThreadMember(state=self.state, guild=guild, data=data)

    def create_partial_thread_member_from_data(self, data: dict, *, guild_id: int) -> PartialThreadMember:
        """
        Creates a partial thread member object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the partial thread member object with.
        guild_id
            The ID of the guild the thread is in.

        Returns
        -------
            The partial thread member object.
        """
        return PartialThreadMember(state=self.state, data=data, guild_id=guild_id)

    async def fetch_application_emojis(self) -> list[Emoji]:
        """ Fetches all emojis available to the application. """
        r = await self.state.query(
            "GET",
            f"/applications/{self.application_id}/emojis"
        )

        return [
            self.create_emoji_from_data(g)
            for g in r.response.get("items", [])
        ]

    async def create_application_emoji(
        self,
        name: str,
        *,
        image: File | bytes
    ) -> Emoji:
        """
        Creates an emoji for the application.

        Parameters
        ----------
        name
            Name of emoji
        image
            The image data to use for the emoji.

        Returns
        -------
            The created emoji object.
        """
        r = await self.state.query(
            "POST",
            f"/applications/{self.application_id}/emojis",
            json={
                "name": name,
                "image": utils.bytes_to_base64(image)
            }
        )

        return self.create_emoji_from_data(r.response)

    def get_partial_sku(
        self,
        sku_id: int
    ) -> PartialSKU:
        """
        Creates a partial SKU object.

        Returns
        -------
            The partial SKU object.
        """
        return PartialSKU(
            state=self.state,
            id=sku_id
        )

    def create_sku_from_data(self, data: dict) -> SKU:
        """
        Creates a SKU object from raw API data.

        Parameters
        ----------
        data
            The data to create the SKU object with.

        Returns
        -------
            The SKU object.
        """
        return SKU(state=self.state, data=data)

    async def fetch_skus(self) -> list[SKU]:
        """ Fetches all SKUs available to the bot. """
        r = await self.state.query(
            "GET",
            f"/applications/{self.application_id}/skus"
        )

        return [
            self.create_sku_from_data(g)
            for g in r.response
        ]

    def get_partial_entitlement(
        self,
        entitlement_id: int
    ) -> PartialEntitlements:
        """
        Creates a partial entitlement object.

        Parameters
        ----------
        entitlement_id
            Entitlement ID to create the partial entitlement object with.

        Returns
        -------
            The partial entitlement object.
        """
        return PartialEntitlements(
            state=self.state,
            id=entitlement_id
        )

    async def fetch_entitlement(
        self,
        entitlement_id: int
    ) -> Entitlements:
        """
        Fetches an entitlement object.

        Parameters
        ----------
        entitlement_id
            Entitlement ID to fetch the entitlement object with.

        Returns
        -------
            The entitlement object.
        """
        ent = self.get_partial_entitlement(entitlement_id)
        return await ent.fetch()

    def create_entitlements_from_data(self, data: dict) -> Entitlements:
        """
        Creates an entitlement object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the entitlement object with.

        Returns
        -------
            The entitlement object.
        """
        return Entitlements(state=self.state, data=data)

    def create_integration_from_data(self, data: dict, *, guild: "Guild | PartialGuild") -> Integration:
        """
        Creates an integration object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the integration object with.
        guild
            The guild the integration belongs to.

        Returns
        -------
            The integration object.
        """
        return Integration(state=self.state, data=data, guild=guild)

    async def fetch_entitlement_list(
        self,
        *,
        user_id: int | None = None,
        sku_ids: list[int] | None = None,
        before: int | None = None,
        after: int | None = None,
        limit: int | None = 100,
        guild_id: int | None = None,
        exclude_ended: bool = False
    ) -> AsyncIterator[Entitlements]:
        """
        Fetches a list of entitlement objects with optional filters.

        Parameters
        ----------
        user_id
            Show entitlements for a specific user ID.
        sku_ids
            Show entitlements for a specific SKU ID.
        before
            Only show entitlements before this entitlement ID.
        after
            Only show entitlements after this entitlement ID.
        limit
            Limit the amount of entitlements to fetch.
            Use `None` to fetch all entitlements.
        guild_id
            Show entitlements for a specific guild ID.
        exclude_ended
            Whether to exclude ended entitlements or not.

        Yields
        ------
            The entitlement objects.
        """
        params: dict[str, Any] = {
            "exclude_ended": "true" if exclude_ended else "false"
        }

        if user_id is not None:
            params["user_id"] = int(user_id)
        if sku_ids is not None:
            params["sku_ids"] = ",".join([str(int(g)) for g in sku_ids])
        if guild_id is not None:
            params["guild_id"] = int(guild_id)

        def _resolve_id(entry: str | int | Snowflake) -> int:
            match entry:
                case x if isinstance(x, Snowflake):
                    return int(x)

                case x if isinstance(x, int):
                    return x

                case x if isinstance(x, str):
                    if not x.isdigit():
                        raise TypeError("Got a string that was not a Snowflake ID for before/after")
                    return int(x)

                case x if isinstance(x, datetime):
                    return utils.time_snowflake(x)

                case _:
                    raise TypeError("Got an unknown type for before/after")

        async def _get_history(limit: int, **kwargs) -> HTTPResponse[dict]:
            params["limit"] = min(limit, 100)
            for key, value in kwargs.items():
                if value is None:
                    continue
                params[key] = _resolve_id(value)

            return await self.state.query(
                "GET",
                f"/applications/{self.application_id}/entitlements",
                params=params
            )

        async def _after_http(
            http_limit: int,
            after_id: int | None,
            limit: int | None
        ) -> tuple[dict, int | None, int | None]:
            r = await _get_history(limit=http_limit, after=after_id)

            if r.response:
                if limit is not None:
                    limit -= len(r.response)
                after_id = int(r.response[0]["id"])

            return r.response, after_id, limit

        async def _before_http(
            http_limit: int,
            before_id: int | None,
            limit: int | None
        ) -> tuple[dict, int | None, int | None]:
            r = await _get_history(limit=http_limit, before=before_id)

            if r.response:
                if limit is not None:
                    limit -= len(r.response)
                before_id = int(r.response[-1]["id"])

            return r.response, before_id, limit

        if after:
            strategy, state = _after_http, _resolve_id(after)
        elif before:
            strategy, state = _before_http, _resolve_id(before)
        else:
            strategy, state = _before_http, None

        while True:
            http_limit: int = 100 if limit is None else min(limit, 100)
            if http_limit <= 0:
                break

            strategy: Callable
            messages, state, limit = await strategy(http_limit, state, limit)

            i = 0
            for ent in messages:
                yield self.create_entitlements_from_data(ent)
                i += 1

            if i < 100:
                break

    def get_partial_scheduled_event(
        self,
        event_id: int,
        guild_id: int
    ) -> PartialScheduledEvent:
        """
        Creates a partial scheduled event object.

        Parameters
        ----------
        event_id
            The ID of the scheduled event.
        guild_id
            The guild ID of the scheduled event.

        Returns
        -------
            The partial scheduled event object.
        """
        return PartialScheduledEvent(
            state=self.state,
            id=event_id,
            guild_id=guild_id
        )

    async def fetch_scheduled_event(
        self,
        event_id: int,
        guild_id: int
    ) -> ScheduledEvent:
        """
        Fetches a scheduled event object.

        Parameters
        ----------
        event_id
            The ID of the scheduled event.
        guild_id
            The guild ID of the scheduled event.

        Returns
        -------
            The scheduled event object.
        """
        event = self.get_partial_scheduled_event(
            event_id, guild_id
        )
        return await event.fetch()

    def get_partial_guild(
        self,
        guild_id: int
    ) -> PartialGuild:
        """
        Creates a partial guild object.

        Parameters
        ----------
        guild_id
            Guild ID to create the partial guild object with.

        Returns
        -------
            The partial guild object.
        """
        return PartialGuild(
            state=self.state,
            id=guild_id
        )

    async def fetch_guild(
        self,
        guild_id: int
    ) -> Guild:
        """
        Fetches a guild object.

        Parameters
        ----------
        guild_id
            Guild ID to fetch the guild object with.

        Returns
        -------
            The guild object.
        """
        guild = self.get_partial_guild(guild_id)
        return await guild.fetch()

    async def fetch_guilds(
        self,
        *,
        before: "datetime | Snowflake | int | None" = None,
        after: "datetime | Snowflake | int | None" = None,
        limit: int | None = 200,
        with_counts: bool = False,
        shard: int | None = None
    ) -> AsyncIterator[Guild]:
        """
        Fetches the guilds the bot is in.

        Guilds are partial, only containing `id`, `name`, `icon`,
        `banner`, `features` and optionally the approximate counts.

        Parameters
        ----------
        before
            Get guilds before this guild ID.
        after
            Get guilds after this guild ID.
        limit
            The maximum amount of guilds to fetch.
            `None` will fetch all guilds.
        with_counts
            Whether to include `approximate_member_count` and `approximate_presence_count` or not.
        shard
            Only fetch the guilds in this shard (`0` to `max_concurrency - 1`).
            Required if the bot is using large bot sharding, iterate over every shard to get all guilds.
            This is not the same as the gateway shard ID.

        Yields
        ------
            The guild object.
        """
        async def _get_guilds(limit: int, **kwargs) -> HTTPResponse[list[dict]]:
            params: dict[str, Any] = {
                "limit": limit,
                "with_counts": "true" if with_counts else "false"
            }

            if shard is not None:
                params["shard"] = shard

            for key, value in kwargs.items():
                if value is None:
                    continue
                params[key] = utils.normalize_entity_id(value)

            return await self.state.query(
                "GET",
                "/users/@me/guilds",
                params=params
            )  # ty: ignore[invalid-explicit-return]

        async def _after_http(
            http_limit: int,
            after_id: int | None,
            limit: int | None
        ) -> tuple[list[dict], int | None, int | None]:
            r = await _get_guilds(limit=http_limit, after=after_id)

            if r.response:
                if limit is not None:
                    limit -= len(r.response)
                after_id = int(r.response[-1]["id"])

            return r.response, after_id, limit

        async def _before_http(
            http_limit: int,
            before_id: int | None,
            limit: int | None
        ) -> tuple[list[dict], int | None, int | None]:
            r = await _get_guilds(limit=http_limit, before=before_id)

            if r.response:
                if limit is not None:
                    limit -= len(r.response)
                before_id = int(r.response[0]["id"])

            return r.response, before_id, limit

        # Only used when paginating backwards with both before and after
        after_bound: int | None = None

        if before:
            strategy, state = _before_http, utils.normalize_entity_id(before)
            if after:
                after_bound = utils.normalize_entity_id(after)
        else:
            strategy, state = _after_http, (
                utils.normalize_entity_id(after) if after else None
            )

        while True:
            http_limit: int = 200 if limit is None else min(limit, 200)
            if http_limit <= 0:
                break

            strategy: Callable
            guilds, state, limit = await strategy(http_limit, state, limit)

            if after_bound is not None:
                filtered = [g for g in guilds if int(g["id"]) > after_bound]
                reached_bound = len(filtered) < len(guilds)
            else:
                filtered, reached_bound = guilds, False

            for g in filtered:
                yield self.create_guild_from_data(g, populate_cache=False)

            if reached_bound or len(guilds) < 200:
                break

    def create_guild_from_data(self, data: dict, *, populate_cache: bool = True) -> Guild:
        """
        Creates a guild object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the guild object with.
        populate_cache
            Whether to populate the guild's role/emoji/sticker cache from the data.

        Returns
        -------
            The guild object.
        """
        return Guild(state=self.state, data=data, populate_cache=populate_cache)

    def create_audit_log_entry_from_data(
        self,
        data: dict,
        *,
        guild: "PartialGuild | None" = None,
        users: dict[int, User] | None = None
    ) -> AuditLogEntry:
        """
        Creates an audit log entry object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the audit log entry object with.
        guild
            The guild the audit log entry belongs to, if already known.
        users
            A mapping of user IDs to already-resolved `User` objects, used to
            avoid re-resolving users referenced multiple times in the same audit log page.

        Returns
        -------
            The audit log entry object.
        """
        return AuditLogEntry(state=self.state, data=data, guild=guild, users=users)

    async def create_guild(
        self,
        name: str,
        *,
        icon: File | bytes | None = None,
        reason: str | None = None
    ) -> "Guild":
        """
        Create a guild.

        Note that the bot must be in less than 10 guilds to use this endpoint

        Parameters
        ----------
        name
            The name of the guild
        icon
            The icon of the guild
        reason
            The reason for creating the guild

        Returns
        -------
            The created guild
        """
        payload = {"name": name}

        if icon is not None:
            payload["icon"] = utils.bytes_to_base64(icon)

        r = await self.state.query(
            "POST",
            "/guilds",
            json=payload,
            reason=reason
        )

        return self.create_guild_from_data(r.response)

    def get_partial_role(
        self,
        role_id: int,
        guild_id: int
    ) -> PartialRole:
        """
        Creates a partial role object.

        Parameters
        ----------
        role_id
            Role ID to create the partial role object with.
        guild_id
            Guild ID that the role is in.

        Returns
        -------
            The partial role object.
        """
        return PartialRole(
            state=self.state,
            id=role_id,
            guild_id=guild_id
        )

    def create_role_from_data(self, data: dict, *, guild: "Guild | PartialGuild") -> Role:
        """
        Creates a role object from raw API/gateway data.

        Parameters
        ----------
        data
            The data to create the role object with.
        guild
            The guild the role belongs to.

        Returns
        -------
            The role object.
        """
        return Role(state=self.state, guild=guild, data=data)

    def find_interaction(
        self,
        custom_id: str
    ) -> "Interaction | None":
        """
        Finds an interaction by its Custom ID.

        Parameters
        ----------
        custom_id
            The Custom ID to find the interaction with.
            Will automatically convert to regex matching
            if some interaction Custom IDs are regex.

        Returns
        -------
            The interaction that was found if any.
        """
        if inter := self.interactions.get(custom_id, None):
            return inter

        for _, inter in self.interactions_regex.items():
            if inter.match(custom_id):
                return inter

        return None

    def add_listener(
        self,
        func: "Listener"
    ) -> "Listener":
        """
        Adds a listener to the bot.

        Parameters
        ----------
        func
            The listener to add to the bot.
        """
        self.listeners.setdefault(func.name, []).append(func)
        return func

    def remove_listener(
        self,
        func: "Listener"
    ) -> None:
        """
        Removes a listener from the bot.

        Parameters
        ----------
        func
            The listener to remove from the bot.
        """
        if bucket := self.listeners.get(func.name):
            try:
                bucket.remove(func)
            except ValueError:
                pass
            if not bucket:
                del self.listeners[func.name]

    def add_command(
        self,
        func: "Command"
    ) -> "Command":
        """
        Adds a command to the bot.

        Parameters
        ----------
        func
            The command to add to the bot.
        """
        key = (func.type, func.name)
        if self._commands.get(key, func) is not func:
            _log.warning(f"Command {func.name} was already registered, the new one replaces it")

        self._commands[key] = func
        return func

    def remove_command(
        self,
        func: "Command"
    ) -> None:
        """
        Removes a command from the bot.

        Parameters
        ----------
        func
            The command to remove from the bot.
        """
        key = (func.type, func.name)
        if self._commands.get(key) is func:
            del self._commands[key]

    def add_global_cmd_check(
        self,
        func: utils.NamedCallable
    ) -> utils.NamedCallable:
        """
        Add a check that will be run before every command.

        Buttons, selects and modals are not covered, use `@commands.check()` on their interaction.

        Parameters
        ----------
        func
            The function to add
        """
        self._global_cmd_checks.append((func, inspect.iscoroutinefunction(func)))

        return func

    def add_interaction(
        self,
        func: "Interaction"
    ) -> "Interaction":
        """
        Adds an interaction to the bot.

        Parameters
        ----------
        func
            The interaction to add to the bot.
        """
        if func.regex:
            self.interactions_regex[func.custom_id] = func
        else:
            self.interactions[func.custom_id] = func

        return func

    def remove_interaction(
        self,
        func: "Interaction"
    ) -> None:
        """
        Removes an interaction from the bot.

        Parameters
        ----------
        func
            The interaction to remove from the bot.
        """
        if func.regex:
            self.interactions_regex.pop(func.custom_id, None)
        else:
            self.interactions.pop(func.custom_id, None)
