import asyncio
import copy
import hashlib
import logging
import orjson
import time

from collections import deque
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from typing import TYPE_CHECKING

from aiohttp import MultipartWriter, web
from aiohttp.http_exceptions import BadHttpMessage
from aiohttp.web_exceptions import (
    HTTPUnauthorized, HTTPBadRequest,
    HTTPInternalServerError, HTTPRequestEntityTooLarge
)

from . import utils
from .commands import Command, SubGroup
from .enums import InteractionType, CommandOptionType, IntegrationType
from .errors import CheckFailed, NotFound
from .response import BaseResponse, Ping, MessageResponse, EmptyResponse

if TYPE_CHECKING:
    from .client import Client
    from .context import Context

InteractionResult = BaseResponse | dict | web.Response
_INTERACTION_RESPONSE_TIMEOUT = 3.0
_BODY_READ_TIMEOUT = 5.0  # Discord hangs up after 3 seconds, anyone slower is not Discord
_WEBHOOK_EVENT_MEMORY = 900.0  # Discord retries an event for up to 10 minutes
_PING_TYPE = int(InteractionType.ping)  # Converted once, the enum is compared on every interaction

_log = logging.getLogger(__name__)

__all__ = (
    "DiscordHTTP",
)


def _drop_bad_http_message(record: logging.LogRecord) -> bool:
    """ Drops malformed HTTP from scanners, aiohttp rejects it before it reaches us. """
    return not (record.exc_info and isinstance(record.exc_info[1], BadHttpMessage))


class DiscordHTTP(web.Application):
    """
    Serves as the fundamental HTTP server for Discord Interactions.

    We recommend to not touch this class, unless you know what you're doing
    """

    signature_max_age: float | None = 300.0
    """
    How far the signed timestamp of a request may be from the local clock, in seconds.

    A request older than this is refused even with a valid signature, so a
    captured request can't be sent again later. The default leaves plenty of
    room for a drifting system clock, `None` turns the check off.
    """

    max_body_size: int = 2 * 1024 * 1024
    """
    The largest request body accepted from Discord, in bytes.

    Only used for interactions and webhook events, paths you add yourself
    keep the limit of the aiohttp application.
    """

    def __init__(self, *, client: "Client"):
        self.bot: "Client" = client
        """ The bot instance that is using this HTTP server. """

        self.debug_events: bool = self.bot.debug_events
        """ Whether to dispatch debug events for interactions received, defaults to False. """

        self.host: str | None = None
        """ The host the HTTP server listens on, `None` until it is started. """

        self.port: int | None = None
        """ The port the HTTP server listens on, `None` until it is started. """

        self.interaction_path: str = "/"
        """ The path interactions are received on, always starting with a slash. """

        super().__init__(client_max_size=10 * 1024 * 1024)

        # Static values
        self.verify_key: Ed25519PublicKey | None = None
        """ The verify key used to validate incoming requests, if not set, it will try to fetch from the bot's public key. """

        if self.bot.public_key:
            self.verify_key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(self.bot.public_key))

        self._endpoint_url_noticed: bool = False

        # Interactions already handled, kept for as long as their signature stays valid
        self._seen_interactions: set[int] = set()
        self._seen_interactions_expiry: deque[tuple[float, int]] = deque()
        self._stale_warned_at: float | None = None
        self._oversized_warned_at: float | None = None

        self._seen_webhook_events: dict[bytes, float] = {}

        # Silence aiohttp access logs
        logging.getLogger("aiohttp.server").setLevel(logging.ERROR)
        logging.getLogger("aiohttp.access").setLevel(logging.ERROR)
        logging.getLogger("aiohttp.server").addFilter(_drop_bad_http_message)

    async def _validate_request(self, request: web.Request, *, check_age: bool = False) -> None:
        """
        Used to validate requests sent by Discord Webhooks.

        This should NOT be modified, unless you know what you're doing

        Parameters
        ----------
        request
            The incoming request
        check_age
            Whether to refuse a request signed more than `signature_max_age` away from now
        """
        if not self.verify_key:
            # Probably has not cached yet, but check again
            if not self.bot.public_key:
                _log.warning("Public key is not set, cannot validate incoming requests")
                raise HTTPUnauthorized(text="invalid public key, cannot verify request")

            # Feed the public key
            _log.debug("Saved public key from bot to cache for request verification")
            self.verify_key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(self.bot.public_key))

        signature: str = request.headers.get("X-Signature-Ed25519", "")
        timestamp: str = request.headers.get("X-Signature-Timestamp", "")

        # Checked before the body is read, there is no point buffering megabytes
        # for a request that can't be verified anyway
        if len(signature) != 128 or not timestamp.isascii() or not timestamp.isdigit():
            raise HTTPUnauthorized(text="invalid request signature")

        if (request.content_length or 0) > self.max_body_size:
            self._warn_oversized()
            raise HTTPRequestEntityTooLarge(self.max_body_size)

        # Chunked bodies never say how big they are, and aiohttp has no public way to limit one request
        request._client_max_size = self.max_body_size

        try:
            async with asyncio.timeout(_BODY_READ_TIMEOUT):
                data = await request.read()
            self.verify_key.verify(
                bytes.fromhex(signature),
                timestamp.encode() + data
            )
        except InvalidSignature:
            # Discord sends a bad one on purpose when you save the endpoint URL, and randomly after that
            if request.headers.get("User-Agent", "").startswith("Discord-Interactions/"):
                _log.debug("Rejected invalid signature, probably Discord testing the endpoint URL")
            raise HTTPUnauthorized(text="invalid request signature")
        except HTTPRequestEntityTooLarge:
            self._warn_oversized()
            raise
        except Exception as e:
            _log.debug("Failed to read request body for signature verification", exc_info=e)
            raise HTTPBadRequest(text="invalid request body")

        # After the signature, so only requests Discord really signed count here
        if check_age and self.signature_max_age is not None:
            drift = time.time() - int(timestamp)
            if abs(drift) > self.signature_max_age:
                now = time.monotonic()
                if self._stale_warned_at is None or now - self._stale_warned_at > 300:
                    self._stale_warned_at = now
                    _log.warning(
                        f"Refused an interaction signed {drift:.0f}s away from the local clock. "
                        "If every interaction is refused, check the system clock (NTP)"
                    )
                raise HTTPUnauthorized(text="request timestamp is too old")

    def _warn_oversized(self) -> None:
        """ Warns about a refused body, only now and then since anyone can send one. """
        now = time.monotonic()
        if self._oversized_warned_at is None or now - self._oversized_warned_at > 300:
            self._oversized_warned_at = now
            _log.warning(
                f"Refused a request with a body over {self.max_body_size:,} bytes. "
                "If it came from Discord, raise max_body_size on the backend"
            )

    def _is_repeated_event(self, body: bytes) -> bool:
        """
        Whether a webhook event was already received, remembers it if not.

        Discord sends an event again when our answer was late or got lost.

        Parameters
        ----------
        body
            The verified body of the request

        Returns
        -------
            Whether the event was already received
        """
        now = time.monotonic()
        for digest, expires in list(self._seen_webhook_events.items()):
            if expires > now:
                break
            del self._seen_webhook_events[digest]

        # Not the signature, a retry might be signed again
        digest = hashlib.blake2b(body, digest_size=16).digest()
        if digest in self._seen_webhook_events:
            return True

        self._seen_webhook_events[digest] = now + _WEBHOOK_EVENT_MEMORY
        return False

    def _reject_replay(self, data: dict) -> None:
        """
        Refuse an interaction that was already received.

        Discord sends every interaction once, a second copy with a valid
        signature is the first one captured and sent again.

        Parameters
        ----------
        data
            The verified interaction payload
        """
        if self.signature_max_age is None:
            return

        raw_id = data.get("id")
        if not isinstance(raw_id, str) or not raw_id.isdigit():
            return

        # Stored as int, it takes less memory
        interaction_id = int(raw_id)

        now = time.monotonic()
        expiry = self._seen_interactions_expiry
        while expiry and expiry[0][0] <= now:
            self._seen_interactions.discard(expiry.popleft()[1])

        if interaction_id in self._seen_interactions:
            _log.debug(f"Rejecting interaction {interaction_id}, it was already received")
            raise HTTPUnauthorized(text="interaction was already received")

        # Past this point the timestamp check refuses it on its own
        self._seen_interactions.add(interaction_id)
        expiry.append((now + 2 * self.signature_max_age, interaction_id))

    def _dig_subcommand(
        self,
        cmd: Command | SubGroup | None,
        data: dict
    ) -> tuple[Command | None, list[dict]]:
        """ Used to dig through subcommands to execute correct command/autocomplete. """
        data_options: list[dict] = data["data"].get("options", [])

        while isinstance(cmd, SubGroup):
            find_next_step = next((
                g for g in data_options
                if g.get("type") in (
                    int(CommandOptionType.sub_command),
                    int(CommandOptionType.sub_command_group)
                )
            ), None)

            if not find_next_step:
                raise HTTPBadRequest(text="invalid command")

            if not (cmd := cmd.subcommands.get(find_next_step["name"], None)):
                _log.warning(
                    f"Unhandled subcommand: {find_next_step['name']} "
                    "(not found in local command list)"
                )
                raise HTTPBadRequest(text="command not found")

            data_options = find_next_step.get("options", [])

        return cmd, data_options

    def _handle_ack_ping(
        self,
        ctx: "Context",
        data: dict
    ) -> web.Response:
        """ Used to handle ACK ping. """
        ping = Ping(state=self.bot.state, data=data)

        if self.bot.has_any_dispatch("ping"):
            self.bot.dispatch("ping", ping)

        _log.debug(f"Discord Interactions ACK received ({ping.id})")

        if (
            not self._endpoint_url_noticed and
            self.bot.application and
            not self.bot.application.interactions_endpoint_url
        ):
            # Booted without an endpoint URL, so this ping is Discord verifying a newly saved one
            self._endpoint_url_noticed = True
            _log.info("Interactions endpoint URL detected, restart the bot to run in HTTP mode")

        return self.jsonify(ctx.response.pong())

    async def _run_before_invoke(self, ctx: "Context") -> bool:
        if self.bot._before_invoke is None:
            return True

        func, is_coro = self.bot._before_invoke
        result = await func(ctx) if is_coro else func(ctx)

        if result is not True:
            raise CheckFailed("Global before invoke failed.")

        return True

    async def _run_after_invoke(self, ctx: "Context") -> None:
        if self.bot._after_invoke is None:
            return

        async def _run_background() -> None:
            if self.bot._after_invoke is None:
                return  # This was added only to make linter happy

            func, is_coro = self.bot._after_invoke
            await func(ctx) if is_coro else func(ctx)

        self.bot._create_interaction_task(
            _run_background(),
            name=f"discord.http/global-after-invoke:{int(time.time())}"
        )

    def _handle_error(self, ctx: "Context", e: Exception, label: str) -> BaseResponse | None:
        """
        Reports an error raised while handling an interaction, and finds what to tell the user.

        Parameters
        ----------
        ctx
            The context of the interaction
        e
            The exception that was raised
        label
            What was running, used in the log

        Returns
        -------
            The message to show the user, `None` if there is nothing to show
        """
        has_listener = self.bot.has_any_dispatch("interaction_error")
        if has_listener:
            self.bot.dispatch("interaction_error", ctx, e)

        response = None
        if ctx.type != InteractionType.application_command_autocomplete:
            try:
                response = self.error_messages(ctx, e)
            except Exception as error:
                _log.error(f"Error in error_messages for {label}", exc_info=error)

        if not isinstance(response, BaseResponse):
            response = None

        if not has_listener:
            if response and isinstance(e, CheckFailed):
                # The user was already told why, no need to scream about every cooldown
                _log.debug(f"Refused {label}: {e}")
            else:
                _log.error(f"Error while running {label}", exc_info=e)

        return response

    async def _handle_application_command(
        self,
        ctx: "Context",
        data: dict
    ) -> "InteractionResult":
        """ Used to handle application commands. """
        _log.debug("Received slash command, processing...")

        command_name = data["data"]["name"]
        cmd = self.bot._commands.get((data["data"].get("type", 1), command_name), None)

        if not cmd:
            _log.warning(f"Unhandled command: {command_name}")
            return self.jsonify({"error": "command not found"}, status=404)

        cmd, _ = self._dig_subcommand(cmd, data)
        ctx.command = cmd

        try:
            await self._run_before_invoke(ctx)
            await self.bot._run_global_checks(ctx)

            payload = await cmd._make_context_and_run(context=ctx)

            await self._run_after_invoke(ctx)

            return payload

        except Exception as e:
            if send_error := self._handle_error(ctx, e, f"command {getattr(cmd, 'name', None)}"):
                return send_error

            raise HTTPInternalServerError()

    async def _handle_interaction(
        self,
        ctx: "Context",
        data: dict
    ) -> "InteractionResult":
        """ Used to handle interactions. """
        _log.debug("Received interaction, processing...")
        custom_id = data["data"]["custom_id"]

        try:
            await self._run_before_invoke(ctx)

            local_view = None

            if ctx.custom_id:
                local_view = self.bot._view_storage.get(ctx.custom_id, None)

            if local_view is None and ctx.message:
                local_view = self.bot._view_storage.get(ctx.message.id, None)

                if not local_view and ctx.message.interaction:
                    local_view = self.bot._view_storage.get(ctx.message.interaction.id, None)

                # Found through the message alone, so it may be waiting on something
                # other than what was just used, a different button for example
                if local_view is not None and not local_view.accepts(ctx):
                    local_view = None

            if local_view:
                with ctx.benchmark.measure("view"):
                    payload = await local_view.callback(ctx)

                if payload is None:
                    if local_view.is_timeout() and ctx.type == InteractionType.message_component:
                        # Nobody is waiting on this view anymore, silently acknowledge the click
                        payload = ctx.response.defer()
                    else:
                        # The waiting code got the Context back and will respond via the callback endpoint
                        payload = EmptyResponse()

                return payload

            intreact = self.bot.find_interaction(custom_id)

            if not intreact:
                _log.debug(f"Unhandled interaction received (custom_id: {custom_id})")
                return self.jsonify({"error": "interaction not found"}, status=404)

            payload = await intreact.run(ctx)
            await self._run_after_invoke(ctx)
            return payload

        except Exception as e:
            if send_error := self._handle_error(ctx, e, f"interaction {custom_id}"):
                return send_error

            return self.jsonify({"error": "internal server error"}, status=500)

    async def _handle_autocomplete(
        self,
        ctx: "Context",
        data: dict
    ) -> "InteractionResult":
        """ Used to handle autocomplete interactions. """
        _log.debug("Received autocomplete interaction, processing...")

        command_name = data.get("data", {}).get("name", None)
        cmd = self.bot._commands.get((data.get("data", {}).get("type", 1), command_name), None)

        if not cmd:
            _log.warning(f"Unhandled autocomplete received (name: {command_name})")
            return self.jsonify({"error": "command not found"}, status=404)

        cmd, data_options = self._dig_subcommand(cmd, data)

        try:
            find_focused = next((x for x in data_options if x.get("focused", False)), None)
            if not find_focused:
                _log.warning("Failed to find focused option in autocomplete")
                return self.jsonify({"error": "focused option not found"}, status=400)

            return await cmd.run_autocomplete(ctx, find_focused["name"], find_focused["value"])

        except Exception as e:
            self._handle_error(ctx, e, f"autocomplete {getattr(cmd, 'name', None)}")
            raise HTTPInternalServerError()

    async def _index_interactions_endpoint(self, request: web.Request) -> web.Response:
        """
        The main function to handle all HTTP requests sent by Discord.

        Please do not touch this function, unless you know what you're doing
        """
        received_at = time.perf_counter()

        # Validate signature
        await self._validate_request(request, check_age=True)

        try:
            data = orjson.loads(await request.read())
        except Exception:
            return self.jsonify({"error": "invalid json"}, status=400)

        if not isinstance(data, dict):
            return self.jsonify({"error": "invalid json"}, status=400)

        self._reject_replay(data)

        if self.debug_events and self.bot.has_any_dispatch("raw_interaction"):
            self.bot.dispatch("raw_interaction", copy.deepcopy(data))

        context = self.bot._context(self.bot, data)
        context.benchmark._received(received_at)

        if data.get("type") == _PING_TYPE:
            return self._handle_ack_ping(context, data)

        result: "InteractionResult | None" = await self._run_interaction(context, data)
        if result is None:
            return self.jsonify({"error": "invalid request body"}, status=400)

        elapsed = time.perf_counter() - received_at
        if elapsed > _INTERACTION_RESPONSE_TIMEOUT and not isinstance(result, EmptyResponse):
            self._warn_too_slow(data, elapsed)

        response: web.Response = self._to_http_response(result)
        self._attach_tracking(response, context)
        return response

    @staticmethod
    def _interaction_label(data: dict) -> str:
        """
        A short name for an interaction, like `command settings language`.

        Parameters
        ----------
        data
            The raw interaction payload

        Returns
        -------
            The name to use in logs
        """
        inner: dict = data.get("data") or {}
        if "name" not in inner:
            return f"interaction {inner.get('custom_id')}"

        names: list[str] = [inner["name"]]
        options: list[dict] = inner.get("options") or []
        while options and options[0].get("type") in (
            int(CommandOptionType.sub_command),
            int(CommandOptionType.sub_command_group)
        ):
            names.append(options[0]["name"])
            options = options[0].get("options") or []

        is_autocomplete = data.get("type") == int(InteractionType.application_command_autocomplete)
        return f"{'autocomplete' if is_autocomplete else 'command'} {' '.join(names)}"

    def _warn_too_slow(self, data: dict, elapsed: float) -> None:
        """
        Warns that Discord already gave up on an interaction, since nothing else shows it.

        Parameters
        ----------
        data
            The raw interaction payload
        elapsed
            How many seconds it took to get a response
        """
        advice = (
            "Autocomplete can't be deferred, so it has to be faster"
            if data.get("type") == int(InteractionType.application_command_autocomplete) else
            "Return ctx.response.defer(call_after=...) and do the slow part in there"
        )
        _log.warning(
            f"The {self._interaction_label(data)} took {elapsed:.2f}s to respond, "
            f"but Discord only waits {_INTERACTION_RESPONSE_TIMEOUT:.0f}s. {advice}"
        )

    async def _run_interaction(
        self,
        context: "Context",
        data: dict
    ) -> "InteractionResult | None":
        """
        Runs an interaction, no matter if it arrived over HTTP or the gateway.

        Parameters
        ----------
        context
            The context of the interaction
        data
            The raw interaction payload

        Returns
        -------
            What to respond to Discord with, `None` if the interaction type is not handled
        """
        raw_type: int = data.get("type", -1)
        data_type: InteractionType = InteractionType(raw_type)

        match data_type:
            case InteractionType.application_command:
                return await self._handle_application_command(context, data)

            case InteractionType.message_component | InteractionType.modal_submit:
                return await self._handle_interaction(context, data)

            case InteractionType.application_command_autocomplete:
                return await self._handle_autocomplete(context, data)

            case _:
                _log.debug(f"Unhandled interaction received (type: {raw_type})")
                return None

    def _to_http_response(self, result: "InteractionResult") -> web.Response:
        """
        Converts the result of an interaction to the HTTP response sent back to Discord.

        Parameters
        ----------
        result
            What to respond to Discord with

        Returns
        -------
            The HTTP response to send back
        """
        # Most common first, checking against aiohttp's `web.Response` is several times slower
        if isinstance(result, BaseResponse):
            return self.multipart_response(result)
        if isinstance(result, dict):
            return self.jsonify(result)
        return result

    async def handle_gateway_interaction(self, data: dict, *, replayed: bool = False) -> None:
        """
        Handles an interaction received over the gateway, used when the application has no interactions endpoint URL.

        It runs the exact same way as an HTTP interaction, but the response is
        sent to Discord's callback endpoint instead of being the HTTP response body.

        Parameters
        ----------
        data
            The raw interaction payload from `INTERACTION_CREATE`
        replayed
            Whether the interaction was replayed by Discord after a resume,
            expired ones are skipped instead of running the command
        """
        received_at = time.perf_counter()

        if self.debug_events and self.bot.has_any_dispatch("raw_interaction"):
            self.bot.dispatch("raw_interaction", copy.deepcopy(data))

        interaction_id: int = int(data["id"])
        age: float = self._interaction_age(interaction_id)

        # Only replays are checked, so a drifting system clock never drops live interactions
        if replayed and age > _INTERACTION_RESPONSE_TIMEOUT:
            _log.warning(
                f"Skipped gateway interaction, it was {age:.2f}s old "
                f"and Discord only accepts a response within {_INTERACTION_RESPONSE_TIMEOUT:.0f}s"
            )
            return

        _log.debug(f"Received gateway interaction, {age:.2f}s after Discord created it")
        context: "Context" = self.bot._context(self.bot, data)
        context.benchmark._received(received_at)

        try:
            result: "InteractionResult | None" = await self._run_interaction(context, data)
            await self._send_gateway_response(context, result)

        except NotFound as e:
            # Discord forgets an interaction 3 seconds after creating it, unless it was responded to
            _log.warning(
                f"Gateway interaction could not be responded to, it was "
                f"{self._interaction_age(interaction_id):.2f}s old "
                f"(Discord only waits {_INTERACTION_RESPONSE_TIMEOUT:.0f}s): {e.text}"
            )

        except web.HTTPException as e:
            # Raised by the shared handlers for the HTTP transport, Discord gets no response here
            _log.warning(f"Gateway interaction was not responded to ({e.text})")

        except Exception as e:
            _log.error("Error while handling gateway interaction", exc_info=e)

        finally:
            # Same as `_attach_tracking`, lets `call_after` know the response went out
            if context._response_sent_event is not None:
                context._response_sent_event.set()

    @staticmethod
    def _interaction_age(interaction_id: int) -> float:
        """
        How many seconds ago Discord created the interaction, based on its snowflake ID.

        Parameters
        ----------
        interaction_id
            The ID of the interaction

        Returns
        -------
            The age of the interaction in seconds
        """
        # Straight from the snowflake, skips building a datetime on every interaction
        return time.time() - ((interaction_id >> 22) + utils.DISCORD_EPOCH) / 1000

    async def _send_gateway_response(
        self,
        context: "Context",
        result: "InteractionResult | None"
    ) -> None:
        """
        Sends the result of a gateway interaction to Discord's callback endpoint.

        Parameters
        ----------
        context
            The context of the interaction
        result
            What to respond to Discord with
        """
        if result is None or isinstance(result, EmptyResponse):
            return

        path: str = f"/interactions/{context.id}/{context._followup_token}/callback"

        if isinstance(result, BaseResponse):
            if self._is_multipart(result):
                multidata = result.to_multipart()
                await self.bot.state.query(
                    "POST",
                    path,
                    data=multidata,
                    headers={"Content-Type": self._multipart_content_type(result, multidata)},
                    res_method="text"
                )
            else:
                await self.bot.state.query(
                    "POST",
                    path,
                    json=result.to_dict(),
                    res_method="text"
                )

        elif isinstance(result, dict):
            await self.bot.state.query(
                "POST",
                path,
                json=result,
                res_method="text"
            )

        else:
            # Error responses meant for the HTTP transport, nothing to send Discord here
            _log.debug(f"Gateway interaction was not responded to (status: {result.status})")
            return

        context.benchmark.mark("response_sent")

    async def _index_webhook_events_endpoint(self, request: web.Request) -> web.Response:
        """
        The main function to handle all Webhook Events sent by Discord.

        Please do not touch this function, unless you know what you're doing
        """
        # Validate signature
        await self._validate_request(request)

        body = await request.read()
        try:
            data = orjson.loads(body)
        except Exception:
            return self.jsonify({"error": "invalid json"}, status=400)

        if not isinstance(data, dict):
            return self.jsonify({"error": "invalid json"}, status=400)

        if self._is_repeated_event(body):
            _log.debug("Ignoring a webhook event that was already received")
            return web.Response(status=204, content_type="application/json")

        if self.debug_events and self.bot.has_any_dispatch("raw_webhook_event"):
            self.bot.dispatch("raw_webhook_event", copy.deepcopy(data))

        if data.get("type") == 0:
            # PING, used by Discord to verify the webhook events URL is active.
            # Discord requires a valid Content-Type on this response to consider it verified.
            return web.Response(status=204, content_type="application/json")

        event = data.get("event") or {}
        event_type = event.get("type")
        event_data = event.get("data") or {}

        try:
            match event_type:
                case "APPLICATION_AUTHORIZED":
                    if self.bot.has_any_dispatch("application_authorized"):
                        self.bot.dispatch(
                            "application_authorized",
                            event_data["scopes"],
                            self.bot.create_user_from_data(event_data["user"]),
                            (
                                self.bot.create_guild_from_data(event_data["guild"])
                                if event_data.get("guild") else None
                            ),
                            (
                                IntegrationType(event_data["integration_type"])
                                if "integration_type" in event_data else None
                            ),
                        )

                case "APPLICATION_DEAUTHORIZED":
                    if self.bot.has_any_dispatch("application_deauthorized"):
                        self.bot.dispatch(
                            "application_deauthorized",
                            self.bot.create_user_from_data(event_data["user"]),
                        )

                case "ENTITLEMENT_CREATE" | "ENTITLEMENT_UPDATE" | "ENTITLEMENT_DELETE":
                    dispatch_name = event_type.lower()
                    if self.bot.has_any_dispatch(dispatch_name):
                        self.bot.dispatch(
                            dispatch_name,
                            self.bot.create_entitlements_from_data(event_data)
                        )

                case _:
                    # Everything else (quests, Social SDK lobby/DM events, etc.) is
                    # not available to bots, so it's only surfaced via raw_webhook_event
                    _log.debug(f"Unhandled webhook event received (type: {event_type})")
        except Exception as e:
            # Discord disables the Webhook Events URL after too many failed/erroring
            # deliveries, so a single malformed/unexpected payload must never propagate.
            _log.error(f"Error while handling webhook event (type: {event_type})", exc_info=e)

        return web.Response(status=204, content_type="application/json")

    def _attach_tracking(self, response: web.Response, context: "Context") -> None:
        """
        Patches `write_eof` on a response to know when its bytes are flushed.

        Marks `response_sent` on the benchmark, and lets a waiting `call_after`
        run as soon as the HTTP response is actually sent to Discord.

        Parameters
        ----------
        response
            The aiohttp response to patch
        context
            The context of the interaction the response belongs to
        """
        original_write_eof = response.write_eof

        async def _tracked(data: bytes = b"") -> None:
            try:
                await original_write_eof(data)
                context.benchmark.mark("response_sent")
            finally:
                # Set even if the write failed, so `call_after` is never left waiting
                if context._response_sent_event is not None:
                    context._response_sent_event.set()
                # Drops the closure that keeps `response` alive through its own patched method.
                response.__dict__.pop("write_eof", None)

        response.write_eof = _tracked

    def error_messages(self, ctx: "Context", e: Exception) -> MessageResponse | None:
        """
        Used to return error messages to Discord.

        By default, it will only cover CheckFailed errors.
        You can overwrite this function to return your own error messages.

        Used for commands, components and modals, so `ctx.command` can be `None`.

        Parameters
        ----------
        ctx
            The context of the interaction
        e
            The exception that was raised

        Returns
        -------
            The message response provided by the library error handler
        """
        if isinstance(e, CheckFailed):
            return ctx.response.send_message(content=str(e), ephemeral=True)
        return None

    async def index_ping(
        self,
        _request: web.Request
    ) -> web.Response:
        """
        Used to ping the interaction url, to check if it's working.

        You can overwrite this function to return your own data as well.
        Remember that it must return `dict`
        """
        if not self.bot.is_ready():
            return self.jsonify({"error": "bot is not ready yet"}, status=503)

        uptime = self.bot.uptime
        booted_at = utils.utcnow() - uptime

        return self.jsonify({
            "@me": {
                "id": self.bot.user.id,
                "username": self.bot.user.name,
                "discriminator": self.bot.user.discriminator,
                "created_at": str(self.bot.user.created_at.isoformat()),
            },
            "uptime": {
                "datetime": str(booted_at.astimezone().isoformat()),
                "timedelta": str(uptime),
                "unix": int(booted_at.timestamp()),
            }
        })

    def jsonify(
        self,
        data: dict | list,
        *,
        status: int = 200
    ) -> web.Response:
        """
        Respond with JSON data in a standardized way using orjson.

        Serves as the replacement for aiohttp's built-in json response.

        Parameters
        ----------
        data
            The data to respond with
        status
            The status code to respond with

        Returns
        -------
            The response object
        """
        return web.Response(
            body=orjson.dumps(data),
            headers={"Content-Type": "application/json"},
            status=status
        )

    @staticmethod
    def _is_multipart(body: BaseResponse) -> bool:
        """
        Whether the response has to be sent as multipart data, like when it has files.

        Parameters
        ----------
        body
            The response to check

        Returns
        -------
            Whether the response is sent as multipart data
        """
        return (
            (isinstance(body, MessageResponse) and body.files is not utils.MISSING and bool(body.files)) or
            type(body).to_dict is BaseResponse.to_dict
        )

    @staticmethod
    def _multipart_content_type(body: BaseResponse, multidata: bytes | MultipartWriter) -> str:
        """
        The content type of a multipart body.

        Parameters
        ----------
        body
            The response the data was built from
        multidata
            The data that is about to be sent

        Returns
        -------
            The content type, with the boundary that the data uses
        """
        return multidata.content_type if isinstance(multidata, MultipartWriter) else body.content_type

    def multipart_response(
        self,
        body: BaseResponse | None,
        *,
        status: int = 200
    ) -> web.Response:
        """
        Respond to an interaction in a standardized way.

        Parameters
        ----------
        body
            The body to respond with
        status
            The status code to respond with

        Returns
        -------
            The response object
        """
        if body is None:
            raise ValueError("body cannot be None")

        if isinstance(body, EmptyResponse):
            return web.Response(status=202)

        if DiscordHTTP._is_multipart(body):
            multidata = body.to_multipart()
            return web.Response(
                body=multidata,
                headers={"Content-Type": DiscordHTTP._multipart_content_type(body, multidata)},
                status=status
            )

        return web.Response(
            body=orjson.dumps(body.to_dict()),
            headers={"Content-Type": "application/json"},
            status=status
        )

    def start(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 8080
    ) -> None:
        """
        Start the HTTP server.

        Parameters
        ----------
        host
            Host to use, if not provided, it will use `127.0.0.1`
        port
            Port to use, if not provided, it will use `8080`
        """
        int_path = str(self.bot.interaction_path)
        if not int_path.startswith("/"):
            _log.warning(
                "Interaction path should start with a slash ( / ), adding it automatically"
            )
            int_path = f"/{int_path}"

        self.host, self.port, self.interaction_path = host, port, int_path

        if not self.bot.disable_default_get_path:
            self.router.add_get(int_path, self.index_ping)

        self.router.add_post(int_path, self._index_interactions_endpoint)

        if self.bot.webhook_events_path:
            events_path = str(self.bot.webhook_events_path)
            if not events_path.startswith("/"):
                _log.warning(
                    "Webhook events path should start with a slash ( / ), adding it automatically"
                )
                events_path = f"/{events_path}"

            self.router.add_post(events_path, self._index_webhook_events_endpoint)

        try:
            web.run_app(
                self,
                host=host,
                port=port,
                print=lambda *_, **__: None,
                loop=self.bot.loop,
                backlog=self.bot.max_pending_connections,
                shutdown_timeout=max(self.bot.shutdown_timeout / 2, 0.01)
            )
        except KeyboardInterrupt:
            pass
