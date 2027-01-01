import asyncio
import os

from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, overload

from .. import utils
from ..audit import AuditLogEntry
from ..automod import AutoModRule
from ..channel import BaseChannel, PartialChannel, StageChannel, StageInstance, PartialThread
from ..emoji import Emoji, EmojiParser, PartialEmoji
from ..entitlements import Entitlements, Subscription
from ..enums import ChannelType
from ..guild import Guild, PartialGuild, ScheduledEvent, PartialScheduledEvent
from ..integrations import Integration, PartialIntegration
from ..invite import Invite, PartialInvite
from ..member import Member, PartialMember, PartialThreadMember
from ..message import Message, PartialMessage
from ..role import Role, PartialRole
from ..soundboard import PartialSoundboardSound, SoundboardSound
from ..sticker import Sticker, PartialSticker
from ..user import User, PartialUser
from ..voice import VoiceState, PartialVoiceState

from .enums import PollVoteActionType, PayloadType
from .flags import GatewayCacheFlags
from .object import (
    ChannelPinsUpdate, TypingStartEvent,
    Reaction, BulkDeletePayload, ThreadListSyncPayload,
    ThreadMembersUpdatePayload, Presence, AutomodExecution,
    PollVoteEvent, GuildJoinRequest, GuildApplicationCommandPermissions,
    GatewayRateLimited, ChannelInfo
)

if TYPE_CHECKING:
    from ..http import DiscordAPI
    from ..client import Client

__all__ = (
    "GuildMembersChunk",
    "Parser",
)

# Returned by a parser when nobody listens to the event. The shard only dispatches
# when a listener exists, so these never reach user code. Typed as Any to fit
# every parser's return type.
_NOT_DISPATCHED: Any = (None,)
_NOT_DISPATCHED_PAIR: Any = (None, None)


class GuildMembersChunk:
    """ Represents a chunk of guild members. """
    __slots__ = (
        "_state",
        "_waiters",
        "cache",
        "collect",
        "guild_id",
        "members",
        "nonce",
        "not_found",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        guild_id: int,
        cache: bool = False,
        collect: bool = True
    ):
        self._state = state

        self.nonce: str = os.urandom(16).hex()
        """ The nonce of the chunk request, used to identify the chunk request. """

        self.guild_id: int = guild_id
        """ The ID of the guild the chunk belongs to. """

        self.not_found: list[int] = []
        """ A list of user IDs that were not found in the chunk search. """

        self.members: list[Member] = []
        """ The members in the chunk. """

        self.cache: bool = cache
        """ Whether to cache the members in the chunk, defaults to `False`. """

        self.collect: bool = collect
        """ Whether to accumulate the parsed `Member` objects on `.members`, defaults to `True`. """

        self._waiters: list[asyncio.Future[list[Member]]] = []

    def __repr__(self) -> str:
        return (
            f"<GuildMembersChunk "
            f"not_found={len(self.not_found)} "
            f"members={len(self.members)}>"
        )

    @property
    def guild(self) -> "Guild | PartialGuild":
        """ The guild the chunk belongs to. """
        return self._state.cache.get_guild(self.guild_id) or self._state.bot.get_partial_guild(self.guild_id)

    @property
    def _cache_level(self) -> GatewayCacheFlags | None:
        return self._state.bot._gateway_cache

    def add_not_found(self, user_ids: list[int]) -> None:
        """ For any members not found in the chunk search. """
        self.not_found.extend(user_ids)

    def add_members(self, members: list[Member] | list[PartialMember]) -> None:
        """
        Add member to the chunk.

        However if cache is enabled, try to add them to the cache
        """
        if self.collect:
            # Partial members only arrive when `collect` is off, this just makes that explicit
            self.members.extend(m for m in members if isinstance(m, Member))

        if self.cache:
            if not self._cache_level:
                return

            guild = self._state.cache.get_guild(self.guild_id)
            if not guild:
                return

            if (
                GatewayCacheFlags.members not in self._cache_level and
                GatewayCacheFlags.partial_members not in self._cache_level
            ):
                return

            if GatewayCacheFlags.members in self._cache_level:
                for m in members:
                    if (
                        m.presence is None and
                        (old := guild._cache_members.get(m.id)) is not None
                    ):
                        m.presence = old.presence
                    guild._cache_members[m.id] = m

            elif GatewayCacheFlags.partial_members in self._cache_level:
                for m in members:
                    if (old := guild._cache_members.get(m.id)) is None:
                        guild._cache_members[m.id] = self._state.cache._to_partial_member(m)
                    elif m.presence is not None:
                        old._update_presence(m.presence)

    async def wait(self) -> list["Member"]:
        """ Waits for the chunk to be ready. """
        future = self._state.bot.loop.create_future()
        self._waiters.append(future)
        try:
            return await future
        finally:
            self._waiters.remove(future)

    def get_future(self) -> asyncio.Future[list[Member]]:
        """ Returns the future for the chunk. """
        future = self._state.bot.loop.create_future()
        self._waiters.append(future)
        return future

    def done(self) -> None:
        """ Mark the chunk as done. """
        for future in self._waiters:
            if not future.done():
                future.set_result(self.members)

    def fail(self, exc: BaseException) -> None:
        """ Fail the chunk request with an exception. """
        for future in self._waiters:
            if not future.done():
                future.set_exception(exc)


class Parser:
    """ The parser for the gateway events. """

    __slots__ = ("_chunk_requests", "bot",)

    def __init__(self, bot: "Client"):
        self.bot: "Client" = bot
        """ The bot/client instance that the parser belongs to. """

        self._chunk_requests: dict[int | str, GuildMembersChunk] = {}

    @overload
    def _get_guild_or_partial(self, guild_id: None) -> None:
        ...

    @overload
    def _get_guild_or_partial(self, guild_id: int) -> "PartialGuild | Guild":
        ...

    def _get_guild_or_partial(self, guild_id: int | None) -> "PartialGuild | Guild | None":
        if not guild_id:
            return None

        return (
            self.bot.cache.get_guild(guild_id) or
            self.bot.get_partial_guild(guild_id)
        )

    def _process_chunk_request(
        self,
        guild_id: int,
        nonce: str | None,
        members: list[Member] | list[PartialMember],
        completed: bool
    ) -> None:
        if nonce is None:
            return

        if (
            (req := self._chunk_requests.get(nonce)) is None or
            req.guild_id != guild_id
        ):
            return

        req.add_members(members)
        if completed:
            req.done()
            del self._chunk_requests[nonce]

    def _get_channel_or_partial(
        self,
        channel_id: int,
        guild_id: int | None = None,
        *,
        guild: "PartialGuild | Guild | None" = None
    ) -> "BaseChannel | PartialChannel":
        if not guild_id:
            return self.bot.get_partial_channel(channel_id)

        guild = guild or self._get_guild_or_partial(guild_id)
        return guild.get_channel(channel_id) or self.bot.get_partial_channel(channel_id, guild_id=guild_id)

    @overload
    def _get_user_or_partial(
        self,
        user_id: int,
        guild_id: None,
        *,
        guild: "PartialGuild | Guild | None" = ...
    ) -> "PartialUser | User":
        ...

    @overload
    def _get_user_or_partial(
        self,
        user_id: int,
        guild_id: int,
        *,
        guild: "PartialGuild | Guild | None" = ...
    ) -> "Member | PartialMember":
        ...

    def _get_user_or_partial(
        self,
        user_id: int,
        guild_id: int | None,
        *,
        guild: "PartialGuild | Guild | None" = None
    ) -> "PartialUser | User | Member | PartialMember":
        if not guild_id:
            return self.bot.get_partial_user(user_id)

        guild = guild or self._get_guild_or_partial(guild_id)
        return guild.get_member(user_id) or self.bot.get_partial_member(user_id, guild.id)

    def _get_role_or_partial(
        self,
        role_id: int,
        guild_id: int
    ) -> "Role | PartialRole":
        if cache := self.bot.cache.get_guild(guild_id):
            return cache.get_role(role_id) or self.bot.get_partial_role(role_id, guild_id)

        return self.bot.get_partial_role(role_id, guild_id)

    def _guild(self, data: dict, *, populate_cache: bool = True) -> Guild:
        return self.bot.create_guild_from_data(
            data, populate_cache=populate_cache
        )

    def guild_create(
        self,
        data: dict,
        *,
        event_name: str = "guild_create"
    ) -> tuple[Guild | PartialGuild]:
        """
        Create a guild.

        Parameters
        ----------
        data
            The data to create the guild from
        event_name
            The event the guild will be dispatched as, used to check for listeners

        Returns
        -------
            The created guild
        """
        guild_id = int(data["id"])
        cache = self.bot.cache
        cache_flags = cache.cache_flags

        guild: "Guild | PartialGuild"
        if cache_flags is not None and GatewayCacheFlags.guilds in cache_flags:
            guild = self._guild(data, populate_cache=False)
        elif cache_flags is not None and GatewayCacheFlags.partial_guilds in cache_flags:
            guild = self.bot.get_partial_guild(guild_id)
        else:
            guild = self._guild(
                data,
                populate_cache=self.bot.has_any_dispatch(event_name)
            )

        if cache_guild := cache.add_guild(guild_id, guild):
            cache.reset_guild_pools(guild_id)
            cache_guild._populate_internal_cache(data)

            for g in data.get("stage_instances", []):
                if isinstance(channel := cache_guild.get_channel(int(g["channel_id"])), StageChannel):
                    channel._stage_instance = StageInstance(state=self.bot.state, data=g)

        return (cache_guild or guild,)

    def guild_update(self, data: dict) -> tuple[Guild]:
        """
        Update a guild.

        Parameters
        ----------
        data
            The data to update the guild from

        Returns
        -------
            The updated guild
        """
        guild_id = int(data["id"])
        cache = self.bot.cache

        if isinstance(cached := cache.get_guild(guild_id), Guild):
            cache.update_guild(guild_id, data)
            return (cached,)

        if not self.bot.has_any_dispatch("guild_update"):
            return _NOT_DISPATCHED

        return (self._guild(data),)

    def guild_delete(self, data: dict) -> tuple[Guild | PartialGuild]:
        """
        Delete a guild.

        Parameters
        ----------
        data
            The data to delete the guild from

        Returns
        -------
            The deleted guild
        """
        guild = self._get_guild_or_partial(int(data["id"]))
        self.bot.cache.remove_guild(guild.id)
        return (guild,)

    def _entitlement(self, data: dict) -> Entitlements:
        return self.bot.create_entitlements_from_data(data)

    def entitlement_create(self, data: dict) -> tuple[Entitlements]:
        """
        Create a new entitlement.

        Parameters
        ----------
        data
            The data to create the entitlement from

        Returns
        -------
            The created entitlement
        """
        return (self._entitlement(data),)

    def entitlement_update(self, data: dict) -> tuple[Entitlements]:
        """
        Update an entitlement.

        Parameters
        ----------
        data
            The data to update the entitlement from

        Returns
        -------
            The updated entitlement
        """
        return (self._entitlement(data),)

    def entitlement_delete(self, data: dict) -> tuple[Entitlements]:
        """
        Delete an entitlement.

        Parameters
        ----------
        data
            The data to delete the entitlement from

        Returns
        -------
            The deleted entitlement
        """
        return (self._entitlement(data),)

    def _subscription(self, data: dict) -> Subscription:
        return Subscription(
            state=self.bot.state,
            data=data,
        )

    def subscription_create(self, data: dict) -> tuple[Subscription]:
        """
        Create a new subscription.

        Parameters
        ----------
        data
            The data to create the subscription from

        Returns
        -------
            The created subscription
        """
        return (self._subscription(data),)

    def subscription_update(self, data: dict) -> tuple[Subscription]:
        """
        Update a subscription.

        Parameters
        ----------
        data
            The data to update the subscription from

        Returns
        -------
            The updated subscription
        """
        return (self._subscription(data),)

    def subscription_delete(self, data: dict) -> tuple[Subscription]:
        """
        Delete a subscription.

        Parameters
        ----------
        data
            The data to delete the subscription from

        Returns
        -------
            The deleted subscription
        """
        return (self._subscription(data),)

    def application_command_permissions_update(
        self, data: dict
    ) -> tuple[GuildApplicationCommandPermissions]:
        """
        Update the permissions of an application command in a guild.

        Parameters
        ----------
        data
            The data to update the command permissions from

        Returns
        -------
            The updated command permissions
        """
        return (
            GuildApplicationCommandPermissions(
                state=self.bot.state,
                data=data,
            ),
        )

    def user_update(self, data: dict) -> tuple[User]:
        """
        Update the current bot's user.

        Parameters
        ----------
        data
            The data to update the user from

        Returns
        -------
            The updated user
        """
        user = self.bot.create_user_from_data(data)

        if self.bot.application:
            self.bot.application.bot = user

        return (user,)

    def guild_members_chunk(self, data: dict) -> tuple[GuildMembersChunk]:
        """
        Chunk of guild members.

        Parameters
        ----------
        data
            The data to chunk the guild members from

        Returns
        -------
            The chunk of guild members
        """
        guild_id = int(data["guild_id"])
        nonce = data.get("nonce")
        completed = data.get("chunk_index", 0) + 1 == data.get("chunk_count", 1)
        has_listener = self.bot.has_any_dispatch("guild_members_chunk")

        req = self._chunk_requests.get(nonce) if nonce is not None else None
        if req is not None and req.guild_id != guild_id:
            req = None

        if not has_listener and (req is None or not req.collect):
            cache = self.bot.cache
            cache_flags = cache.cache_flags
            caches_full = cache_flags is not None and GatewayCacheFlags.members in cache_flags
            caches_partial = cache_flags is not None and GatewayCacheFlags.partial_members in cache_flags

            if (
                req is None or
                not req.cache or
                not (caches_full or caches_partial) or
                cache.get_guild(guild_id) is None
            ):
                self._process_chunk_request(guild_id, nonce, [], completed)
                return _NOT_DISPATCHED

            if not caches_full:
                partial_members = [
                    self.bot.get_partial_member(int(g["user"]["id"]), guild_id)
                    for g in data.get("members", [])
                ]
                self._apply_chunk_presences(partial_members, data)
                self._process_chunk_request(guild_id, nonce, partial_members, completed)
                return _NOT_DISPATCHED

        guild = self._get_guild_or_partial(guild_id)

        members = [
            self.bot.create_member_from_data(g, guild=guild)
            for g in data.get("members", [])
        ]

        self._apply_chunk_presences(members, data)
        self._process_chunk_request(guild_id, nonce, members, completed)

        if not has_listener:
            return _NOT_DISPATCHED

        dispatch_raw = GuildMembersChunk(
            state=self.bot.state,
            guild_id=guild_id,
        )

        dispatch_raw.add_members(members)

        return (dispatch_raw,)

    def _apply_chunk_presences(
        self,
        members: "list[Member] | list[PartialMember]",
        data: dict
    ) -> None:
        if not members or not (presences := data.get("presences")):
            return

        self.bot.cache._apply_presences({m.id: m for m in members}, presences)

    def rate_limited(self, data: dict) -> tuple[GatewayRateLimited]:
        """
        Handle being rate limited on a gateway opcode.

        If this was caused by a pending `Request Guild Members` (opcode 8) call,
        the matching chunk request (if any) is failed immediately instead of
        being left to time out.

        Parameters
        ----------
        data
            The data about the rate limit

        Returns
        -------
            The rate limit notice
        """
        payload = GatewayRateLimited(
            opcode=data["opcode"],
            retry_after=data["retry_after"],
            meta=data.get("meta", {}),
        )

        if payload.opcode == int(PayloadType.request_guild_members):
            nonce = payload.meta.get("nonce")
            if nonce and (req := self._chunk_requests.pop(nonce, None)) is not None:
                req.fail(RuntimeError(
                    "Rate limited while requesting guild members "
                    f"(retry after {payload.retry_after}s)"
                ))

        return (payload,)

    def guild_available(self, data: dict) -> tuple[Guild | PartialGuild]:
        """
        Guild is available.

        Also attempt to create the guild if cache enabled and
        it was not previously there.

        Parameters
        ----------
        data
            The data to create the guild from

        Returns
        -------
            The created guild
        """
        # In case it came available after boot, this also
        # returns the cached guild if it exists
        return self.guild_create(data, event_name="guild_available")

    def guild_unavailable(self, data: dict) -> tuple[Guild | PartialGuild]:
        """
        Guild is unavailable.

        Parameters
        ----------
        data
            The data given by Discord when the guild is unavailable

        Returns
        -------
            The guild that was unavailable
        """
        guild = self._get_guild_or_partial(int(data["id"]))

        return (guild,)

    def guild_member_add(self, data: dict) -> tuple[Guild | PartialGuild, Member]:
        """
        Guild member added.

        Parameters
        ----------
        data
            The member data

        Returns
        -------
            The guild and member that was added
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))
        member = self.bot.create_member_from_data(data, guild=guild)

        self.bot.cache.add_member(member)

        return (guild, member)

    def guild_member_update(self, data: dict) -> tuple[Guild | PartialGuild, Member]:
        """
        Guild member updated.

        Parameters
        ----------
        data
            The member data

        Returns
        -------
            The guild and member that was updated
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))

        # A cached member is refreshed in place, instead of building a new one only to replace it
        existing = guild.get_member(int(data["user"]["id"]))
        if isinstance(existing, Member):
            existing._update_from_data(data)
            return (guild, existing)

        member = self.bot.create_member_from_data(data, guild=guild)

        self.bot.cache.update_member(member)

        return (guild, member)

    def guild_member_remove(self, data: dict) -> tuple[
        Guild | PartialGuild,
        Member | PartialMember | User
    ]:
        """
        Guild member removed.

        Parameters
        ----------
        data
            Data about member removed

        Returns
        -------
            The guild and member that was removed
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))
        member = self.bot.cache.remove_member(guild.id, int(data["user"]["id"]))

        return (
            guild,
            member or self.bot.create_user_from_data(data["user"])
        )

    def guild_ban_add(self, data: dict) -> tuple[Guild | PartialGuild, User]:
        """
        Guild ban added.

        Parameters
        ----------
        data
            The data of banned user

        Returns
        -------
            The guild and user that was banned
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))

        return (
            guild,
            self.bot.create_user_from_data(data["user"])
        )

    def guild_ban_remove(self, data: dict) -> tuple[Guild | PartialGuild, User]:
        """
        Guild ban removed.

        Parameters
        ----------
        data
            Data about the user that was unbanned

        Returns
        -------
            The guild and user that was unbanned
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))

        return (
            guild,
            self.bot.create_user_from_data(data["user"])
        )

    def guild_emojis_update(
        self,
        data: dict
    ) -> tuple[Guild | PartialGuild, Sequence[Emoji | PartialEmoji], list[Emoji]]:
        """
        Emojis updated.

        Parameters
        ----------
        data
            The data of the emojis

        Returns
        -------
            The guild and the emojis that were updated
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))

        emojis_after = [
            self.bot.create_emoji_from_data(e, guild=guild)
            for e in data["emojis"]
        ]

        emojis_before = emojis_after

        if (
            self.bot.cache.cache_flags and
            (
                GatewayCacheFlags.guilds in self.bot.cache.cache_flags or
                GatewayCacheFlags.partial_guilds in self.bot.cache.cache_flags
            ) and
            GatewayCacheFlags.emojis in self.bot.cache.cache_flags
        ):
            emojis_before = self.bot.cache.get_guild(guild.id).emojis

        self.bot.cache.update_emojis(guild_id=guild.id, emojis=emojis_after)

        return (
            guild,
            emojis_before,
            emojis_after
        )

    def guild_stickers_update(
        self,
        data: dict
    ) -> tuple[Guild | PartialGuild, Sequence[Sticker | PartialSticker], list[Sticker]]:
        """
        Guild stickers update event.

        Parameters
        ----------
        data
            The data received from the event.

        Returns
        -------
            The tuple of before and after stickers.
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))

        stickers_after = [
            self.bot.create_sticker_from_data(e, guild=guild)
            for e in data["stickers"]
        ]

        stickers_before = stickers_after

        if (
            self.bot.cache.cache_flags and
            (
                GatewayCacheFlags.guilds in self.bot.cache.cache_flags or
                GatewayCacheFlags.partial_guilds in self.bot.cache.cache_flags
            ) and
            GatewayCacheFlags.stickers in self.bot.cache.cache_flags
        ):
            stickers_before = self.bot.cache.get_guild(guild.id).stickers

        self.bot.cache.update_stickers(guild_id=guild.id, stickers=stickers_after)

        return (
            guild,
            stickers_before,
            stickers_after
        )

    def guild_soundboard_sound_create(self, data: dict) -> tuple[SoundboardSound]:
        """
        Guild soundboard sound create event.

        Parameters
        ----------
        data
            The data received from the event.

        Returns
        -------
            The soundboard sound.
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))

        return (
            self.bot.create_soundboard_sound_from_data(data, guild=guild),
        )

    def guild_soundboard_sound_update(self, data: dict) -> tuple[SoundboardSound]:
        """
        Guild soundboard sound update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The soundboard sound.
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))

        return (
            self.bot.create_soundboard_sound_from_data(data, guild=guild),
        )

    def guild_soundboard_sound_delete(self, data: dict) -> tuple[PartialSoundboardSound]:
        """
        Guild soundboard sound delete event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The soundboard sound.
        """
        return (
            self.bot.get_partial_soundboard_sound(
                int(data["sound_id"]), guild_id=int(data["guild_id"])
            ),
        )

    def guild_soundboard_sounds_update(self, data: dict) -> tuple[PartialGuild, list[SoundboardSound]]:
        """
        Guild soundboard sounds update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The tuple of the guild and the sounds.
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))

        return (
            guild,
            [
                self.bot.create_soundboard_sound_from_data(e, guild=guild)
                for e in data["soundboard_sounds"]
            ]
        )

    def soundboard_sounds(self, data: dict) -> tuple[PartialGuild, list[SoundboardSound]]:
        """
        Soundboard sounds event, sent in response to `Shard.request_soundboard_sounds`.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The tuple of the guild and the sounds.
        """
        return self.guild_soundboard_sounds_update(data)

    def guild_audit_log_entry_create(self, data: dict) -> tuple[AuditLogEntry]:
        """
        Guild audit log entry create event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The audit log entry.
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))

        return (
            self.bot.create_audit_log_entry_from_data(data, guild=guild),
        )

    # NOTE: These are not documented in Discord API......
    # Need to play around and figure them out, UPDATE is what I got so far
    def guild_join_request_create(self, _data: dict) -> tuple[None]:
        """
        Guild join request create event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            Unknown for now
        """
        return (None,)

    def guild_join_request_update(self, data: dict) -> tuple[GuildJoinRequest]:
        """
        Guild join request update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The guild join request.
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))

        return (
            GuildJoinRequest(
                state=self.bot.state,
                data=data,
                guild=guild
            ),
        )

    def guild_join_request_delete(self, _data: dict) -> tuple[None]:
        """
        Guild join request delete event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            Unknown for now
        """
        return (None,)

    def _channel(self, data: dict) -> BaseChannel:
        return BaseChannel.from_dict(
            state=self.bot.state,
            data=data,
        )

    def _partial_channel(self, data: dict) -> PartialChannel:
        channel = PartialChannel.from_dict(
            state=self.bot.state,
            data=data,
        )

        if data.get("parent_id"):
            channel.parent_id = int(data["parent_id"])
        if data.get("type"):
            channel._raw_type = int(data["type"])

        return channel

    def channel_create(self, data: dict) -> tuple[BaseChannel]:
        """
        Channel create event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The channel.
        """
        channel = self._channel(data)
        self.bot.cache.add_channel(channel)
        return (channel,)

    def channel_update(self, data: dict) -> tuple[BaseChannel]:
        """
        Channel update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The channel.
        """
        channel = self._channel(data)
        self.bot.cache.add_channel(channel)
        return (channel,)

    def channel_delete(self, data: dict) -> tuple[BaseChannel]:
        """
        Channel delete event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The channel.
        """
        channel = self._channel(data)
        self.bot.cache.remove_channel(channel)
        return (channel,)

    def channel_pins_update(self, data: dict) -> tuple[ChannelPinsUpdate]:
        """
        Channel pins update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The channel pins update.
        """
        guild_id: int | None = utils.get_int(data, "guild_id")
        channel_id: int = int(data["channel_id"])
        last_pin_timestamp: datetime | None = (
            utils.parse_time(last_pin_timestamp_raw)
            if (last_pin_timestamp_raw := data.get("last_pin_timestamp")) else None
        )

        return (
            ChannelPinsUpdate(
                channel=self._get_channel_or_partial(channel_id, guild_id),
                last_pin_timestamp=last_pin_timestamp,
                guild=self._get_guild_or_partial(guild_id)
            ),
        )

    def voice_channel_status_update(self, data: dict) -> tuple[
        Guild | PartialGuild | None,
        BaseChannel | PartialChannel,
        str | None
    ]:
        """
        Voice channel status update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The guild the channel is in, the voice channel whose
            status changed, and the new status (`None` if cleared).
        """
        guild_id: int | None = utils.get_int(data, "guild_id")
        channel_id: int = int(data["id"])

        return (
            self._get_guild_or_partial(guild_id),
            self._get_channel_or_partial(channel_id, guild_id),
            data.get("status")
        )

    def channel_info(self, data: dict) -> tuple[
        Guild | PartialGuild,
        list[ChannelInfo]
    ]:
        """
        Channel info event, sent in response to `Shard.request_channel_info`.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The guild and the ephemeral data of its channels.
        """
        guild_id: int = int(data["guild_id"])
        guild = self._get_guild_or_partial(guild_id)

        return (
            guild,
            [
                ChannelInfo(
                    channel=self._get_channel_or_partial(int(g["id"]), guild_id, guild=guild),
                    status=g.get("status"),
                    voice_start_time=(
                        utils.parse_time(g["voice_start_time"])
                        if g.get("voice_start_time") else None
                    )
                )
                for g in data.get("channels", [])
            ]
        )

    def voice_channel_start_time_update(self, data: dict) -> tuple[
        Guild | PartialGuild | None,
        BaseChannel | PartialChannel,
        datetime | None
    ]:
        """
        Voice channel start time update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The guild the channel is in, the voice channel whose
            start time changed, and the new start time (`None` if no active session).
        """
        guild_id: int | None = utils.get_int(data, "guild_id")
        channel_id: int = int(data["id"])
        start_time: datetime | None = (
            utils.parse_time(start_time_raw)
            if (start_time_raw := data.get("voice_start_time")) else None
        )

        return (
            self._get_guild_or_partial(guild_id),
            self._get_channel_or_partial(channel_id, guild_id),
            start_time,
        )

    def thread_create(self, data: dict) -> tuple[BaseChannel]:
        """
        Thread create event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The thread.
        """
        channel = self._channel(data)
        self.bot.cache.add_thread(channel)
        return (channel,)

    def thread_update(self, data: dict) -> tuple[BaseChannel]:
        """
        Thread update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The thread.
        """
        channel = self._channel(data)

        # Only active threads are kept in cache, Discord never sends a delete for archived ones
        if getattr(channel, "archived", False):
            self.bot.cache.remove_thread(channel)
        else:
            self.bot.cache.add_thread(channel)

        return (channel,)

    def thread_delete(self, data: dict) -> tuple[PartialThread]:
        """
        Thread delete event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The thread.
        """
        thread = PartialThread(
            state=self.bot.state,
            id=int(data["id"]),
            guild_id=int(data["guild_id"]),
            parent_id=int(data["parent_id"]),
            type=ChannelType(data["type"])
        )

        self.bot.cache.remove_thread(thread)
        return (thread,)

    def thread_list_sync(self, data: dict) -> tuple[ThreadListSyncPayload]:
        """
        Thread list sync event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The thread list sync payload.
        """
        payload = ThreadListSyncPayload(state=self.bot.state, data=data)

        # Missing means the whole guild, an empty list means no channels, not confusing at all
        self.bot.cache.sync_threads(
            payload.guild_id,
            data["threads"],
            channel_ids=payload.channel_ids if data.get("channel_ids") is not None else None
        )

        return (payload,)

    def thread_member_update(self, data: dict) -> tuple[PartialThreadMember]:
        """
        Thread member update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The thread member.
        """
        return (
            self.bot.create_partial_thread_member_from_data(
                data, guild_id=int(data["guild_id"])
            ),
        )

    def thread_members_update(self, data: dict) -> tuple[ThreadMembersUpdatePayload]:
        """
        Thread members update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The thread members update payload.
        """
        return (ThreadMembersUpdatePayload(state=self.bot.state, data=data),)

    def _message(self, data: dict) -> Message:
        guild_id = int(data["guild_id"]) if "guild_id" in data else None

        return self.bot.create_message_from_data(
            data,
            guild=(
                self._get_guild_or_partial(guild_id)
                if guild_id else None
            )
        )

    def message_create(self, data: dict) -> tuple[Message]:
        """
        Message create event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The message.
        """
        if not self.bot.has_any_dispatch("message_create"):
            return _NOT_DISPATCHED

        return (self._message(data),)

    def message_update(self, data: dict) -> tuple[Message]:
        """
        Message update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The message.
        """
        if not self.bot.has_any_dispatch("message_update"):
            return _NOT_DISPATCHED

        return (self._message(data),)

    def message_delete(self, data: dict) -> tuple[PartialMessage]:
        """
        Message delete event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The message.
        """
        if not self.bot.has_any_dispatch("message_delete"):
            return _NOT_DISPATCHED

        return (
            self.bot.get_partial_message(
                message_id=int(data["id"]),
                channel_id=int(data["channel_id"]),
                guild_id=utils.get_int(data, "guild_id"),
            ),
        )

    def message_delete_bulk(self, data: dict) -> tuple[BulkDeletePayload]:
        """
        Message delete bulk event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The bulk delete payload.

        Raises
        ------
        ValueError
            If the guild id is not provided by Discord.
        """
        if not self.bot.has_any_dispatch("message_delete_bulk"):
            return _NOT_DISPATCHED

        if (guild := self._get_guild_or_partial(utils.get_int(data, "guild_id"))) is None:
            raise ValueError("guild_id somehow was not provided by Discord")

        channel = self._get_channel_or_partial(
            int(data["channel_id"]),
            guild_id=guild.id
        )

        return (
            BulkDeletePayload(
                state=self.bot.state,
                data=data,
                guild=guild,
                channel=channel
            ),
        )

    def message_reaction_add(self, data: dict) -> tuple[Reaction]:
        """
        Message reaction add event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The reaction.
        """
        if not self.bot.has_any_dispatch("message_reaction_add"):
            return _NOT_DISPATCHED

        return (
            Reaction(
                state=self.bot.state,
                data=data
            ),
        )

    def message_reaction_remove(self, data: dict) -> tuple[Reaction]:
        """
        Message reaction remove event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The reaction.
        """
        if not self.bot.has_any_dispatch("message_reaction_remove"):
            return _NOT_DISPATCHED

        return (
            Reaction(
                state=self.bot.state,
                data=data
            ),
        )

    def message_reaction_remove_all(self, data: dict) -> tuple[PartialMessage]:
        """
        Message reaction remove all event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The message.
        """
        if not self.bot.has_any_dispatch("message_reaction_remove_all"):
            return _NOT_DISPATCHED

        return (
            self.bot.get_partial_message(
                int(data["message_id"]),
                int(data["channel_id"]),
                utils.get_int(data, "guild_id")
            ),
        )

    def message_reaction_remove_emoji(self, data: dict) -> tuple[PartialMessage, EmojiParser]:
        """
        Message reaction remove emoji event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The message and the emoji.
        """
        if not self.bot.has_any_dispatch("message_reaction_remove_emoji"):
            return _NOT_DISPATCHED_PAIR

        message = self.bot.get_partial_message(
            int(data["message_id"]),
            int(data["channel_id"]),
            utils.get_int(data, "guild_id")
        )

        return (
            message,
            EmojiParser.from_dict(data["emoji"])
        )

    def guild_role_create(self, data: dict) -> tuple[Role]:
        """
        Guild role create event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The role.
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))

        role = self.bot.create_role_from_data(data["role"], guild=guild)

        self.bot.cache.add_role(role)
        return (role,)

    def guild_role_update(self, data: dict) -> tuple[Role]:
        """
        Guild role update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The role.
        """
        guild = self._get_guild_or_partial(int(data["guild_id"]))

        role = self.bot.create_role_from_data(data["role"], guild=guild)

        self.bot.cache.add_role(role)
        return (role,)

    def guild_role_delete(self, data: dict) -> tuple[PartialRole]:
        """
        Guild role delete event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The role.
        """
        role = self._get_role_or_partial(
            role_id=int(data["role_id"]),
            guild_id=int(data["guild_id"])
        )

        self.bot.cache.remove_role(role)
        return (role,)

    def invite_create(self, data: dict) -> tuple[Invite]:
        """
        Invite create event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The invite.
        """
        return (self.bot.create_invite_from_data(data),)

    def invite_delete(self, data: dict) -> tuple[PartialInvite]:
        """
        Invite delete event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The invite.
        """
        return (
            self.bot.get_partial_invite(
                data["code"],
                channel_id=int(data["channel_id"]),
                guild_id=utils.get_int(data, "guild_id")
            ),
        )

    def voice_server_update(self, data: dict) -> tuple[dict]:
        """
        Voice server update event.

        Parameters
        ----------
        data:
            Data received from the event.

        Returns
        -------
            The raw voice server update payload.
        """
        return (data,)

    def voice_state_update(self, data: dict) -> tuple[
        VoiceState | PartialVoiceState | None,
        VoiceState
    ]:
        """
        Voice state update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The voice state and the voice state.
        """
        cache_flags = self.bot.cache.cache_flags
        if (
            not self.bot.has_any_dispatch("voice_state_update") and
            not (
                cache_flags and (
                    GatewayCacheFlags.voice_states in cache_flags or
                    GatewayCacheFlags.partial_voice_states in cache_flags
                )
            )
        ):
            return _NOT_DISPATCHED_PAIR

        guild = None

        if data.get("guild_id") is not None:
            guild = self._get_guild_or_partial(int(data["guild_id"]))

        before_vs = (
            guild.get_member_voice_state(int(data["user_id"]))
            if guild is not None else None
        )

        vs = VoiceState(
            state=self.bot.state,
            data=data
        )

        self.bot.cache.update_voice_state(vs)

        return (before_vs, vs)

    def typing_start(self, data: dict) -> tuple[TypingStartEvent]:
        """
        Typing start event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The typing start event.
        """
        if not self.bot.has_any_dispatch("typing_start"):
            return _NOT_DISPATCHED

        guild_id: int | None = utils.get_int(data, "guild_id")
        channel_id: int = int(data["channel_id"])
        user_id: int = int(data["user_id"])
        timestamp: datetime = utils.parse_time(data["timestamp"])
        guild = self._get_guild_or_partial(guild_id)

        return (
            TypingStartEvent(
                guild=guild,
                channel=self._get_channel_or_partial(channel_id, guild_id, guild=guild),
                user=self._get_user_or_partial(user_id, guild_id, guild=guild),
                timestamp=timestamp
            ),
        )

    def stage_instance_create(self, data: dict) -> tuple[StageInstance]:
        """
        Stage instance create event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The stage instance.
        """
        guild = self.bot.cache.get_guild(int(data["guild_id"]))
        stage_instance = StageInstance(
            state=self.bot.state,
            data=data,
        )

        if guild and isinstance(channel := guild.get_channel(int(data["channel_id"])), StageChannel):
            channel._stage_instance = stage_instance

        return (stage_instance,)

    def stage_instance_update(self, data: dict) -> tuple[StageInstance]:
        """
        Stage instance update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The stage instance.
        """
        guild = self.bot.cache.get_guild(int(data["guild_id"]))
        stage_instance = StageInstance(
            state=self.bot.state,
            data=data,
        )

        if guild and isinstance(channel := guild.get_channel(int(data["channel_id"])), StageChannel):
            channel._stage_instance = stage_instance

        return (stage_instance,)

    def stage_instance_delete(self, data: dict) -> tuple[StageInstance]:
        """
        Stage instance delete event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The stage instance.
        """
        guild = self.bot.cache.get_guild(int(data["guild_id"]))
        stage_instance = StageInstance(
            state=self.bot.state,
            data=data,
        )

        if guild and isinstance(channel := guild.get_channel(int(data["channel_id"])), StageChannel):
            channel._stage_instance = None

        return (stage_instance,)

    def integration_create(self, data: dict) -> tuple[Integration]:
        """
        Integration create event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The integration.

        Raises
        ------
        ValueError
            If the guild id is not provided by Discord.
        """
        if (guild := self._get_guild_or_partial(int(data.pop("guild_id")))) is None:
            raise ValueError("guild_id somehow was not provided by Discord")

        return (
            self.bot.create_integration_from_data(data, guild=guild),
        )

    def integration_update(self, data: dict) -> tuple[Integration]:
        """
        Integration update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The integration.
        """
        return self.integration_create(data)

    def integration_delete(self, data: dict) -> tuple[PartialIntegration]:
        """
        Integration delete event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The integration.

        Raises
        ------
        ValueError
            If the guild id is not provided by Discord.
        """
        guild_id = int(data["guild_id"]) if "guild_id" in data else None
        if guild_id is None:
            raise ValueError("guild_id somehow was not provided by Discord")

        return (
            PartialIntegration(
                state=self.bot.state,
                id=int(data["id"]),
                guild_id=guild_id,
                application_id=utils.get_int(data, "application_id")
            ),
        )

    def webhooks_update(self, data: dict) -> tuple["PartialChannel"]:
        """
        Webhooks update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The channel.
        """
        return (
            self._get_channel_or_partial(
                int(data["channel_id"]),
                int(data["guild_id"])
            ),
        )

    def presence_update(self, data: dict) -> tuple[Presence]:
        """
        Presence update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The presence.
        """
        cache = self.bot.cache
        has_listener = self.bot.has_any_dispatch("presence_update")
        cache_flags = cache.cache_flags
        if not has_listener and not (cache_flags and GatewayCacheFlags.presences in cache_flags):
            return _NOT_DISPATCHED

        guild_id = int(data["guild_id"])
        user_id = int(data["user"]["id"])

        if not has_listener:
            if (
                (guild := cache.get_guild(guild_id)) is None or
                (member := guild.get_member(user_id)) is None
            ):
                return _NOT_DISPATCHED

            member._update_presence(Presence(
                state=self.bot.state,
                data=data,
                user_id=user_id,
                guild_id=guild_id
            ))
            return _NOT_DISPATCHED

        p = Presence(
            state=self.bot.state,
            data=data,
            user_id=user_id,
            guild_id=guild_id
        )

        cache.update_presence(p)

        return (p,)

    def guild_integrations_update(self, data: dict) -> tuple["PartialGuild | Guild"]:
        """
        Guild integrations update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The guild.
        """
        return (
            # guild_id is always provided
            self._get_guild_or_partial(
                int(data["guild_id"])
            ),
        )

    def guild_scheduled_event_create(self, data: dict) -> tuple[ScheduledEvent]:
        """
        Guild scheduled event create event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The scheduled event.
        """
        return (
            ScheduledEvent(
                state=self.bot.state,
                data=data
            ),
        )

    def guild_scheduled_event_update(self, data: dict) -> tuple[ScheduledEvent]:
        """
        Guild scheduled event update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The scheduled event.
        """
        return (
            ScheduledEvent(
                state=self.bot.state,
                data=data
            ),
        )

    def guild_scheduled_event_delete(self, data: dict) -> tuple[ScheduledEvent]:
        """
        Guild scheduled event delete event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The scheduled event.
        """
        return (
            ScheduledEvent(
                state=self.bot.state,
                data=data
            ),
        )

    def guild_scheduled_event_user_add(self, data: dict) -> tuple[
        PartialScheduledEvent,
        Member | PartialMember
    ]:
        """
        Guild scheduled event user add event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The scheduled event and the member.
        """
        user = self._get_user_or_partial(
            int(data["user_id"]),
            int(data["guild_id"])
        )

        return (
            self.bot.get_partial_scheduled_event(
                int(data["guild_scheduled_event_id"]), int(data["guild_id"])
            ),
            user
        )

    def guild_scheduled_event_user_remove(self, data: dict) -> tuple[
        PartialScheduledEvent,
        Member | PartialMember
    ]:
        """
        Guild scheduled event user remove event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The scheduled event and the member.
        """
        user = self._get_user_or_partial(
            int(data["user_id"]),
            int(data["guild_id"])
        )

        return (
            self.bot.get_partial_scheduled_event(
                int(data["guild_scheduled_event_id"]), int(data["guild_id"])
            ),
            user
        )

    def auto_moderation_rule_create(self, data: dict) -> tuple[AutoModRule]:
        """
        Auto moderation rule create event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The auto moderation rule.
        """
        return (
            AutoModRule(
                state=self.bot.state,
                data=data
            ),
        )

    def auto_moderation_rule_update(self, data: dict) -> tuple[AutoModRule]:
        """
        Auto moderation rule update event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The auto moderation rule.
        """
        return (
            AutoModRule(
                state=self.bot.state,
                data=data
            ),
        )

    def auto_moderation_rule_delete(self, data: dict) -> tuple[AutoModRule]:
        """
        Auto moderation rule delete event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The auto moderation rule.
        """
        return (
            AutoModRule(
                state=self.bot.state,
                data=data
            ),
        )

    def auto_moderation_action_execution(self, data: dict) -> tuple[AutomodExecution]:
        """
        Auto moderation action execution event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The automod execution.
        """
        channel = None

        guild = self._get_guild_or_partial(
            int(data["guild_id"])
        )

        user = self._get_user_or_partial(
            int(data["user_id"]),
            int(data["guild_id"])
        )

        if data.get("channel_id") is not None:
            channel = self._get_channel_or_partial(
                int(data["channel_id"]),
                int(data["guild_id"])
            )
        return (
            AutomodExecution(
                state=self.bot.state,
                guild=guild,
                channel=channel,
                user=user,
                data=data
            ),
        )

    def _message_poll_vote(
        self,
        data: dict,
        type: PollVoteActionType  # ruff: ignore[builtin-parameter-shadowing]
    ) -> PollVoteEvent:
        guild = None
        user = self.bot.get_partial_user(int(data["user_id"]))

        if data.get("guild_id") is not None:
            guild = self._get_guild_or_partial(
                int(data["guild_id"])
            )

            user = self._get_user_or_partial(
                int(data["user_id"]),
                int(data["guild_id"])
            )

        channel = self._get_channel_or_partial(
            int(data["channel_id"]),
            utils.get_int(data, "guild_id")
        )

        return PollVoteEvent(
            state=self.bot.state,
            user=user,
            channel=channel,
            guild=guild,
            type=type,
            data=data
        )

    def message_poll_vote_add(self, data: dict) -> tuple[PollVoteEvent]:
        """
        Message poll vote add event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The poll vote event.
        """
        return (
            self._message_poll_vote(
                data=data,
                type=PollVoteActionType.add,
            ),
        )

    def message_poll_vote_remove(self, data: dict) -> tuple[PollVoteEvent]:
        """
        Message poll vote remove event.

        Parameters
        ----------
        data
            Data received from the event.

        Returns
        -------
            The poll vote event.
        """
        return (
            self._message_poll_vote(
                data=data,
                type=PollVoteActionType.remove,
            ),
        )
