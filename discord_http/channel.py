# flake8: noqa: E731
import asyncio
import builtins
import itertools
import time

from collections import deque
from collections.abc import AsyncIterator, Callable, Generator, Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Self, overload, Literal

from . import utils
from .embeds import Embed
from .emoji import EmojiParser
from .errors import NotFound
from .enums import (
    ChannelType, ResponseType, VideoQualityType,
    SortOrderType, ForumLayoutType, PrivacyLevelType,
    InviteTargetType, PermissionType
)
from .file import File
from .flags import PermissionOverwrite, ChannelFlags, Permissions, MessageFlags
from .mentions import AllowedMentions
from .object import PartialBase, Snowflake
from .response import MessageResponse
from .view import View
from .webhook import Webhook, PartialWebhook

if TYPE_CHECKING:
    from .guild import Guild, PartialGuild, PartialScheduledEvent
    from .http import DiscordAPI, HTTPResponse
    from .invite import Invite
    from .member import Member
    from .member import ThreadMember
    from .message import PartialMessage, Message, MessagePin, Poll, SharedClientTheme
    from .sticker import PartialSticker
    from .user import PartialUser, User
    from .voice.client import VoiceClient

MISSING = utils.MISSING

__all__ = (
    "BaseChannel",
    "CategoryChannel",
    "DMChannel",
    "DirectoryChannel",
    "ForumChannel",
    "ForumTag",
    "ForumThread",
    "GroupDMChannel",
    "NewsChannel",
    "NewsThread",
    "PartialChannel",
    "PartialThread",
    "PrivateThread",
    "PublicThread",
    "StageChannel",
    "StageInstance",
    "StoreChannel",
    "TextChannel",
    "Thread",
    "Typing",
    "VoiceChannel",
    "VoiceRegion",
)


def _typing_done_callback(f: asyncio.Future) -> None:
    try:
        f.exception()
    except (asyncio.CancelledError, Exception):
        pass


class Typing:
    """ Helper class for the typing indicator. """

    __slots__ = (
        "_state",
        "channel",
        "loop",
        "task",
    )

    def __init__(self, *, state: "DiscordAPI", channel: "PartialChannel"):
        self._state = state

        self.task: asyncio.Task | None = None
        """ The task for the typing loop, if using `async with`. """

        self.loop: asyncio.AbstractEventLoop = state.bot.loop
        """ The event loop to use for the typing indicator. """

        self.channel: "PartialChannel" = channel
        """ The channel the typing indicator is for. """

    def __await__(self) -> Generator[None, None, None]:
        return self._send_typing().__await__()

    async def __aenter__(self) -> None:
        await self._send_typing()
        self.task = self.loop.create_task(
            self.do_typing_loop(),
            name=f"discord.http/typing:{self.channel.id}"
        )
        self.task.add_done_callback(_typing_done_callback)

    async def __aexit__(self, *args) -> None:  # ruff: ignore[unannotated-args]
        if self.task:
            self.task.cancel()

    async def _send_typing(self) -> None:
        await self._state.query(
            "POST",
            f"/channels/{self.channel.id}/typing",
            res_method="text"
        )

    async def do_typing_loop(self) -> None:
        """ Continuously sends the typing indicator every 8 seconds until cancelled. """
        try:
            while True:
                await asyncio.sleep(8)
                await self._send_typing()
        except asyncio.CancelledError:
            pass


class PartialChannel(PartialBase):
    """ Represents a partial channel object. """

    __slots__ = (
        "_raw_type",
        "_state",
        "guild_id",
        "parent_id",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        id: int,  # ruff: ignore[builtin-parameter-shadowing]
        guild_id: int | None = None,
        parent_id: int | None = None
    ):
        super().__init__(id=int(id))
        self._state = state

        self.guild_id: int | None = int(guild_id) if guild_id else None
        """ The ID of the guild the channel belongs to, if any. """

        self.parent_id: int | None = int(parent_id) if parent_id else None
        """ The ID of the parent channel or category, if any. """

        self._raw_type: int | None = None

    def __repr__(self) -> str:
        return f"<PartialChannel id={self.id}>"

    def __str__(self) -> str:
        return "PartialChannel"

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        if self._raw_type is not None:
            return ChannelType(self._raw_type)
        return ChannelType.unknown

    @property
    def mention(self) -> str:
        """ The channel's mention. """
        return f"<#{self.id}>"

    @property
    def guild(self) -> "Guild | PartialGuild | None":
        """
        The guild the channel belongs to (if available).

        If you are using gateway cache, it can return full object too
        """
        if not self.guild_id:
            return None

        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    @property
    def channel(self) -> "BaseChannel | CategoryChannel | PartialChannel | None":
        """
        The channel the thread is in.

        Only returns a full object if cache is enabled for guild and channel.
        """
        if self.guild_id:
            cache = self._state.cache.get_channel_thread(
                guild_id=self.guild_id,
                channel_id=self.id
            )

            if cache:
                return cache

        return self._state.bot.get_partial_channel(self.id, guild_id=self.guild_id)

    @property
    def parent(self) -> "BaseChannel | CategoryChannel | PartialChannel | None":
        """
        The parent channel of the thread or the parent category of the channel.

        Only returns a full object if cache is enabled for guild and channel.
        """
        if not self.parent_id:
            return None

        if self.guild_id:
            cache = self._state.cache.get_channel_thread(
                guild_id=self.guild_id,
                channel_id=self.parent_id
            )

            if cache:
                return cache

        return self._state.bot.get_partial_channel(self.parent_id, guild_id=self.guild_id)

    def permissions_for(self, member: "Member") -> Permissions:  # ruff: ignore[unused-method-parameter]
        """
        Returns the permissions for a member in the channel.

        However since this is Partial, it will always return Permissions.none()

        Parameters
        ----------
        member
            The member to get the permissions for.

        Returns
        -------
            The permissions for the member in the channel.
        """
        return Permissions.none()

    def get_partial_message(self, message_id: int) -> "PartialMessage":
        """
        Get a partial message object from the channel.

        Parameters
        ----------
        message_id
            The message ID to get the partial message from

        Returns
        -------
            The partial message object
        """
        return self._state.bot.get_partial_message(
            message_id, self.id, self.guild_id
        )

    async def fetch_message(self, message_id: int) -> "Message":
        """
        Fetch a message from the channel.

        Parameters
        ----------
        message_id
            The message ID to fetch

        Returns
        -------
            The message object
        """
        r = await self._state.query(
            "GET",
            f"/channels/{self.id}/messages/{int(message_id)}"
        )

        return self._state.bot.create_message_from_data(
            r.response, guild=self.guild
        )

    async def fetch_pins(
        self,
        *,
        before: datetime | None = None,
        limit: int | None = 50
    ) -> AsyncIterator["MessagePin"]:
        """
        Fetch the pinned messages for the channel in question, newest pin first.

        Parameters
        ----------
        before
            Get messages pinned before this timestamp
        limit
            The maximum amount of pins to fetch.
            `None` will fetch all pins.

        Yields
        ------
            The pinned message, along with when it was pinned
        """
        from .message import MessagePin  # Circular import

        while True:
            http_limit: int = 50 if limit is None else min(limit, 50)
            if http_limit <= 0:
                break

            params: dict[str, int | str] = {"limit": http_limit}
            if before is not None:
                params["before"] = before.isoformat()

            r = await self._state.query(
                "GET",
                f"/channels/{self.id}/messages/pins",
                params=params
            )

            for data in r.response["items"]:
                before = utils.parse_time(data["pinned_at"])
                yield MessagePin(
                    pinned_at=before,
                    message=self._state.bot.create_message_from_data(
                        data["message"], guild=self.guild
                    )
                )

            if limit is not None:
                limit -= len(r.response["items"])

            if not r.response["has_more"]:
                break

    async def follow_announcement_channel(
        self,
        source_channel_id: Snowflake | int,
        *,
        reason: str | None = None
    ) -> PartialWebhook:
        """
        Follow an announcement channel to send messages to the webhook.

        Parameters
        ----------
        source_channel_id
            The channel ID to follow
        reason
            The reason for following the announcement channel

        Returns
        -------
            The webhook created in this channel for the followed channel
        """
        r = await self._state.query(
            "POST",
            f"/channels/{int(source_channel_id)}/followers",
            json={"webhook_channel_id": str(self.id)},
            reason=reason
        )

        return self._state.bot.get_partial_webhook(
            int(r.response["webhook_id"])
        )

    async def fetch_invites(self) -> list["Invite"]:
        """ Fetch all the invites for the channel. """
        r = await self._state.query(
            "GET",
            f"/channels/{self.id}/invites"
        )

        return [
            self._state.bot.create_invite_from_data(data)
            for data in r.response
        ]

    async def fetch_archived_public_threads(
        self,
        *,
        before: datetime | None = None,
        limit: int | None = None
    ) -> list["PublicThread"]:
        """
        Fetch all archived public threads.

        Parameters
        ----------
        before
            Only fetch threads archived before this time
        limit
            The maximum amount of threads to fetch

        Returns
        -------
            The list of public threads
        """
        params = {}
        if before is not None:
            params["before"] = before.isoformat()
        if limit is not None:
            params["limit"] = int(limit)

        r = await self._state.query(
            "GET",
            f"/channels/{self.id}/threads/archived/public",
            params=params
        )

        return [
            self._state.bot.create_public_thread_from_data(data)
            for data in r.response["threads"]
        ]

    async def fetch_archived_private_threads(
        self,
        *,
        client: bool = False,
        before: datetime | None = None,
        limit: int | None = None
    ) -> list["PrivateThread"]:
        """
        Fetch all archived private threads.

        Parameters
        ----------
        client
            If it should fetch only where the client is a member of the thread
        before
            Only fetch threads archived before this time
        limit
            The maximum amount of threads to fetch

        Returns
        -------
            The list of private threads
        """
        path = f"/channels/{self.id}/threads/archived/private"
        if client:
            path = f"/channels/{self.id}/users/@me/threads/archived/private"

        params = {}
        if before is not None:
            # The joined endpoint paginates by thread ID instead of archive time
            params["before"] = (
                utils.normalize_entity_id(before)
                if client else before.isoformat()
            )
        if limit is not None:
            params["limit"] = int(limit)

        r = await self._state.query("GET", path, params=params)

        return [
            self._state.bot.create_private_thread_from_data(data)
            for data in r.response["threads"]
        ]

    async def create_invite(
        self,
        *,
        max_age: timedelta | int = 86400,  # 24 hours
        max_uses: int | None = 0,
        temporary: bool = False,
        unique: bool = False,
        target_type: InviteTargetType | int | None = None,
        target_user_id: Snowflake | int | None = None,
        target_application_id: Snowflake | int | None = None,
        user_ids: list[Snowflake | int] | None = None,
        role_ids: list[Snowflake | int] | None = None,
        reason: str | None = None,
    ) -> "Invite":
        """
        Create an invite for the channel.

        Parameters
        ----------
        max_age
            How long the invite should last
        max_uses
            The maximum amount of uses for the invite
        temporary
            If the invite should be temporary
        unique
            If the invite should be unique
        target_type
            The type of target for this voice channel invite
        target_user_id
            The ID of the user whose stream to display for this invite.
            (Requiresd if target_type is `InviteTargetType.stream`)
        target_application_id
            The ID of the embedded application to open for this invite.
            (Requiresd if target_type is `InviteTargetType.embedded_application`)
        user_ids
            The users to be able to use this invite.
            Any users not in this list, will see the invite as "invalid".
            Up to 1000 users are sent directly, anything above is uploaded
            as a CSV file and processed in the background by Discord.
        role_ids
            The roles to be able to use this invite
        reason
            The reason for creating the invite

        Returns
        -------
            The invite object
        """
        if isinstance(max_age, timedelta):
            max_age = int(max_age.total_seconds())

        multidata = utils.MultipartData()

        payload = {
            "max_age": max_age,
            "max_uses": max_uses,
            "temporary": temporary,
            "unique": unique
        }

        if target_type is not None:
            payload["target_type"] = int(target_type)
        if target_user_id is not None:
            payload["target_user_id"] = str(int(target_user_id))
        if target_application_id is not None:
            payload["target_application_id"] = str(int(target_application_id))
        if role_ids is not None:
            payload["role_ids"] = [str(int(role_id)) for role_id in role_ids]

        if user_ids is not None and len(user_ids) <= 1000:
            payload["target_user_ids"] = [str(int(user_id)) for user_id in user_ids]
        elif user_ids is not None:
            csv_content = "\n".join(str(int(user_id)) for user_id in user_ids)
            multidata.attach(
                "target_users_file",
                f"{csv_content}\n",
                filename="target_users_file.csv",
                content_type="text/csv"
            )

        multidata.attach("payload_json", payload)

        r = await self._state.query(
            "POST",
            f"/channels/{self.id}/invites",
            headers={"Content-Type": multidata.content_type},
            data=multidata.finish(),
            reason=reason
        )

        return self._state.bot.create_invite_from_data(r.response)

    async def connect(
        self,
        *,
        timeout: float = 30.0,
        reconnect: bool = True,
        reconnect_on_session_invalid: bool = False,
        self_deaf: bool = False,
        self_mute: bool = False
    ) -> "VoiceClient":
        """
        Connect to this voice channel.

        Parameters
        ----------
        timeout
            How long to wait, in seconds, for the voice handshake to complete.
        reconnect
            Whether to automatically reconnect if the voice connection drops.
        reconnect_on_session_invalid
            What to do when Discord invalidates the voice session (close code
            4006), which most commonly happens when the channel empties out and
            Discord tears down the DAVE/MLS session. By default (``False``) the
            bot disconnects; set to ``True`` to attempt a full reconnect instead.
        self_deaf
            Whether the bot should be self-deafened.
        self_mute
            Whether the bot should be self-muted.

        Returns
        -------
            The voice client for the connection.

        Raises
        ------
        TypeError
            If the channel is not a voice or stage channel.
        ValueError
            If the channel is not associated with a guild.
        NotImplementedError
            If the gateway is not available.
        RuntimeError
            If the bot is already connected to a voice channel in this guild.
        """
        if self.type not in (
            ChannelType.unknown,
            ChannelType.guild_voice,
            ChannelType.guild_stage_voice
        ):
            raise TypeError("Cannot connect to a non-voice channel")

        if not self.guild_id:
            raise ValueError("Cannot connect to a voice channel without a guild")

        client = self._state.bot

        if not client.gateway:
            raise NotImplementedError("gateway is not available")

        if client.get_voice_client(self.guild_id) is not None:
            raise RuntimeError("Already connected to a voice channel in this guild")

        from .voice.client import VoiceClient

        vc = VoiceClient(client, self)
        client._add_voice_client(self.guild_id, vc)
        try:
            await vc.connect(
                timeout=timeout,
                reconnect=reconnect,
                reconnect_on_session_invalid=reconnect_on_session_invalid,
                self_deaf=self_deaf,
                self_mute=self_mute
            )
        except BaseException:
            # Catch BaseException, not just Exception: a timeout or a cancelled
            # connect (asyncio.CancelledError is a BaseException on 3.11+) must
            # still remove the half-registered voice client, otherwise the stale
            # entry blocks future connect attempts in this guild. Disconnect too,
            # so the bot leaves the channel and the half-open socket can't
            # trigger a reconnect on its own later.
            try:
                await vc.disconnect(force=True)
            finally:
                client._remove_voice_client(self.guild_id)
            raise

        return vc

    async def send(
        self,
        content: str | MISSING | None = MISSING,
        *,
        embed: Embed | MISSING | None = MISSING,
        embeds: list[Embed] | MISSING | None = MISSING,
        file: File | MISSING | None = MISSING,
        files: list[File] | MISSING | None = MISSING,
        view: View | MISSING | None = MISSING,
        tts: bool | None = False,
        type: ResponseType | int = 4,  # ruff: ignore[builtin-parameter-shadowing]
        poll: "Poll | MISSING | None" = MISSING,
        flags: MessageFlags | MISSING | None = MISSING,
        allowed_mentions: AllowedMentions | None = None,
        stickers: list["PartialSticker | Snowflake | int"] | MISSING | None = MISSING,
        nonce: int | str | MISSING | None = MISSING,
        enforce_nonce: bool = False,
        shared_client_theme: "SharedClientTheme | MISSING | None" = MISSING,
        delete_after: float | None = None
    ) -> "Message":
        """
        Send a message to the channel.

        Parameters
        ----------
        content
            Cotnent of the message
        embed
            Includes an embed object
        embeds
            List of embed objects
        file
            A file object
        files
            A list of file objects
        view
            Send components to the message
        tts
            If the message should be sent as a TTS message
        type
            The type of response to the message
        allowed_mentions
            The allowed mentions for the message
        poll
            The poll to be sent
        flags
            Flags of the message
        stickers
            Stickers from the guild to send with the message, max 3
        nonce
            Nonce to verify the message was sent, max 25 characters
        enforce_nonce
            Whether the nonce should be enforced, returning the existing message if it was already sent
        shared_client_theme
            Client theme to share with the message
        delete_after
            How long to wait before deleting the message

        Returns
        -------
            The message object
        """
        payload = MessageResponse(
            content,
            embed=embed,
            embeds=embeds,
            file=file,
            files=files,
            view=view,
            tts=tts,
            type=type,
            poll=poll,
            flags=flags,
            stickers=stickers,
            nonce=nonce,
            enforce_nonce=enforce_nonce,
            shared_client_theme=shared_client_theme,
            allowed_mentions=(
                allowed_mentions or
                self._state.bot._default_allowed_mentions
            )
        )

        r = await self._state.query(
            "POST",
            f"/channels/{self.id}/messages",
            **payload.to_request()
        )

        msg = self._state.bot.create_message_from_data(r.response)

        if delete_after is not None:
            await msg.delete(delay=float(delete_after))
        return msg

    @classmethod
    def _resolve_channel_class(cls, channel_type: int) -> builtins.type["BaseChannel"]:
        """
        Resolves the channel class to be used based on the channel type.

        Parameters
        ----------
        channel_type
            The raw channel type from the API data

        Returns
        -------
            The channel class type
        """
        # A dict lookup on the raw int, every channel and thread parse goes through here
        return _CHANNEL_CLASSES.get(channel_type, BaseChannel)

    @classmethod
    def from_dict(
        cls,
        *,
        state: "DiscordAPI",
        data: dict,
        guild_id: int | None = None
    ) -> "BaseChannel":
        """
        Create a channel object from a dictionary.

        Requires the state to be set

        Parameters
        ----------
        state
            The state to use
        data
            Data provided by Discord API
        guild_id
            The ID of the guild the channel belongs to, if any

        Returns
        -------
            The channel object
        """
        target_cls = cls._resolve_channel_class(
            data.get("type", -1)
        )

        if guild_id is not None:
            data["guild_id"] = int(guild_id)

        return target_cls(state=state, data=data)

    async def fetch(self) -> "BaseChannel":
        """ Fetches the channel and returns the channel object. """
        r = await self._state.query(
            "GET",
            f"/channels/{self.id}"
        )

        return self.from_dict(
            state=self._state,
            data=r.response,
            guild_id=getattr(self, "guild_id", None)
        )

    async def edit(
        self,
        *,
        name: str | MISSING | None = MISSING,
        type: ChannelType | int | MISSING | None = MISSING,  # ruff: ignore[builtin-parameter-shadowing]
        position: int | MISSING | None = MISSING,
        topic: str | MISSING | None = MISSING,
        nsfw: bool | MISSING | None = MISSING,
        rate_limit_per_user: int | MISSING | None = MISSING,
        bitrate: int | MISSING | None = MISSING,
        user_limit: int | MISSING | None = MISSING,
        overwrites: list[PermissionOverwrite] | MISSING | None = MISSING,
        parent_id: Snowflake | int | MISSING | None = MISSING,
        rtc_region: str | MISSING | None = MISSING,
        video_quality_mode: VideoQualityType | int | MISSING | None = MISSING,
        default_auto_archive_duration: int | MISSING | None = MISSING,
        flags: ChannelFlags | MISSING | None = MISSING,
        available_tags: list["ForumTag"] | MISSING | None = MISSING,
        default_reaction_emoji: str | MISSING | None = MISSING,
        default_thread_rate_limit_per_user: int | MISSING | None = MISSING,
        default_sort_order: SortOrderType | int | MISSING | None = MISSING,
        default_forum_layout: ForumLayoutType | int | MISSING | None = MISSING,
        archived: bool | MISSING | None = MISSING,
        auto_archive_duration: int | MISSING | None = MISSING,
        locked: bool | MISSING | None = MISSING,
        invitable: bool | MISSING | None = MISSING,
        applied_tags: list["ForumTag | int"] | MISSING | None = MISSING,
        reason: str | None = None,
    ) -> "BaseChannel":
        """
        Edit the channel.

        Note that this method globaly edits any channel type.
        So be sure to use the correct parameters for the channel.

        Parameters
        ----------
        name
            New name of the channel (All)
        type
            The new type of the channel (Text, Announcement)
        position
            The new position of the channel (All)
        topic
            The new topic of the channel (Text, Announcement, Forum, Media)
        nsfw
            If the channel should be NSFW (Text, Voice, Announcement, Stage, Forum, Media)
        rate_limit_per_user
            How long the slowdown should be (Text, Voice, Stage, Forum, Media)
        bitrate
            The new bitrate of the channel (Voice, Stage)
        user_limit
            The new user limit of the channel (Voice, Stage)
        overwrites
            The new permission overwrites of the channel (All)
        parent_id
            The new parent ID of the channel (Text, Voice, Announcement, Stage, Forum, Media)
        rtc_region
            The new RTC region of the channel (Voice, Stage)
        video_quality_mode
            The new video quality mode of the channel (Voice, Stage)
        default_auto_archive_duration
            The new default auto archive duration of the channel (Text, Announcement, Forum, Media)
        flags
            The new flags of the channel (Forum, Media)
        available_tags
            The new available tags of the channel (Forum, Media)
        default_reaction_emoji
            The new default reaction emoji of the channel (Forum, Media)
        default_thread_rate_limit_per_user
            The new default thread rate limit per user of the channel (Text, Forum, Media)
        default_sort_order
            The new default sort order of the channel (Forum, Media)
        default_forum_layout
            The new default forum layout of the channel (Forum)
        archived
            If the thread should be archived (Thread, Forum)
        auto_archive_duration
            The new auto archive duration of the thread (Thread, Forum)
        locked
            If the thread should be locked (Thread, Forum)
        invitable
            If the thread should be invitable by everyone (Thread)
        applied_tags
            The new applied tags of the forum thread (Forum, Media)
        reason
            The reason for editing the channel (All)

        Returns
        -------
            The channel object
        """
        payload = {}

        if name is not MISSING:
            payload["name"] = str(name)

        if type is not MISSING:
            payload["type"] = int(type or 0)

        if position is not MISSING:
            payload["position"] = int(position or 0)

        if topic is not MISSING:
            payload["topic"] = topic

        if nsfw is not MISSING:
            payload["nsfw"] = bool(nsfw)

        if rate_limit_per_user is not MISSING:
            payload["rate_limit_per_user"] = int(
                rate_limit_per_user or 0
            )

        if bitrate is not MISSING:
            payload["bitrate"] = int(bitrate or 64000)

        if user_limit is not MISSING:
            payload["user_limit"] = int(user_limit or 0)

        if overwrites is not MISSING:
            if overwrites is None:
                payload["permission_overwrites"] = []
            else:
                payload["permission_overwrites"] = [
                    g.to_dict() for g in overwrites
                    if isinstance(g, PermissionOverwrite)
                ]

        if parent_id is not MISSING:
            if parent_id is None:
                payload["parent_id"] = None
            else:
                payload["parent_id"] = str(int(parent_id))

        if rtc_region is not MISSING:
            payload["rtc_region"] = rtc_region

        if video_quality_mode is not MISSING:
            payload["video_quality_mode"] = int(
                video_quality_mode or 1
            )

        if default_auto_archive_duration is not MISSING:
            payload["default_auto_archive_duration"] = int(
                default_auto_archive_duration or 4320
            )

        if flags is not MISSING:
            payload["flags"] = int(flags or 0)

        if available_tags is not MISSING:
            if available_tags is None:
                payload["available_tags"] = []
            else:
                payload["available_tags"] = [
                    g.to_dict() for g in available_tags
                    if isinstance(g, ForumTag)
                ]

        if default_reaction_emoji is not MISSING:
            if default_reaction_emoji is None:
                payload["default_reaction_emoji"] = None
            else:
                emoji = EmojiParser(default_reaction_emoji)
                payload["default_reaction_emoji"] = emoji.to_forum_dict()

        if default_thread_rate_limit_per_user is not MISSING:
            payload["default_thread_rate_limit_per_user"] = int(
                default_thread_rate_limit_per_user or 0
            )

        if default_sort_order is not MISSING:
            payload["default_sort_order"] = int(
                default_sort_order or 0
            )

        if default_forum_layout is not MISSING:
            payload["default_forum_layout"] = int(
                default_forum_layout or 0
            )

        if archived is not MISSING:
            payload["archived"] = bool(archived)

        if auto_archive_duration is not MISSING:
            payload["auto_archive_duration"] = int(
                auto_archive_duration or 4320
            )

        if locked is not MISSING:
            payload["locked"] = bool(locked)

        if invitable is not MISSING:
            payload["invitable"] = bool(invitable)

        if applied_tags is not MISSING:
            if applied_tags is None:
                payload["applied_tags"] = []
            else:
                payload["applied_tags"] = [
                    str(int(g))
                    for g in applied_tags
                ]

        r = await self._state.query(
            "PATCH",
            f"/channels/{self.id}",
            json=payload,
            reason=reason
        )

        return self.from_dict(
            state=self._state,
            data=r.response,
            guild_id=getattr(self, "guild_id", None)
        )

    def typing(self) -> Typing:
        """
        Makes the bot trigger the typing indicator.

        There are two ways you can use this:
        - Usual await call
        - Using `async with` to type as long as you need

        .. code-block:: python

            # Method 1
            await channel.typing()  # Stops after 10 seconds or message sent

            # Method 2
            async with channel.typing():
                asyncio.sleep(4)
        """
        return Typing(state=self._state, channel=self)

    async def set_permission(
        self,
        overwrite: PermissionOverwrite,
        *,
        reason: str | None = None
    ) -> None:
        """
        Set a permission overwrite for the channel.

        Parameters
        ----------
        overwrite
            The new overwrite permissions for the spesific role/user
        reason
            The reason for editing the overwrite
        """
        await self._state.query(
            "PUT",
            f"/channels/{self.id}/permissions/{int(overwrite.target.id)}",
            json=overwrite.to_dict(),
            res_method="text",
            reason=reason
        )

    async def delete_permission(
        self,
        id: Snowflake | int,  # ruff: ignore[builtin-parameter-shadowing]
        *,
        reason: str | None = None
    ) -> None:
        """
        Delete a permission overwrite for the channel.

        Parameters
        ----------
        id
            The ID of the overwrite
        reason
            The reason for deleting the overwrite
        """
        await self._state.query(
            "DELETE",
            f"/channels/{self.id}/permissions/{int(id)}",
            res_method="text",
            reason=reason
        )

    async def fetch_member_permissions(
        self,
        member: Snowflake | int,
        *,
        implicit: bool = True
    ) -> Permissions:
        """
        Fetches the computed permissions of a member in the channel.

        Includes their roles and member-specific overwrites, threads use the parent channel's overwrites.

        Parameters
        ----------
        member
            The member to fetch the permissions of
        implicit
            Whether to apply implicit permission masking for missing `VIEW_CHANNEL` or voice/stage `CONNECT`.
            Not applied by Discord when the target member is a bot.

        Returns
        -------
            The member's channel permissions
        """
        r = await self._state.query(
            "GET",
            f"/channels/{self.id}/permissions/member/{int(member)}",
            params={"implicit": "true" if implicit else "false"}
        )

        return Permissions(int(r.response["permissions"]))

    async def fetch_role_permissions(
        self,
        role: Snowflake | int,
        *,
        implicit: bool = True
    ) -> Permissions:
        """
        Fetches the permissions of a role together with `@everyone` in the channel, applying their overwrites.

        Other roles and member-specific overwrites are not included, threads use the parent channel's overwrites.

        Parameters
        ----------
        role
            The role to fetch the permissions of
        implicit
            Whether to apply implicit permission masking for missing `VIEW_CHANNEL` or voice/stage `CONNECT`

        Returns
        -------
            The role's channel permissions
        """
        r = await self._state.query(
            "GET",
            f"/channels/{self.id}/permissions/role/{int(role)}",
            params={"implicit": "true" if implicit else "false"}
        )

        return Permissions(int(r.response["permissions"]))

    async def delete(
        self,
        *,
        reason: str | None = None
    ) -> None:
        """
        Delete the channel.

        Parameters
        ----------
        reason
            The reason for deleting the channel
        """
        await self._state.query(
            "DELETE",
            f"/channels/{self.id}",
            reason=reason,
            res_method="text"
        )

    async def create_webhook(
        self,
        name: str,
        *,
        avatar: File | bytes | None = None,
        reason: str | None = None
    ) -> Webhook:
        """
        Create a webhook for the channel.

        Parameters
        ----------
        name
            The name of the webhook
        avatar
            The avatar of the webhook
        reason
            The reason for creating the webhook that appears in audit logs

        Returns
        -------
            The webhook object
        """
        payload = {"name": name}

        if avatar is not None:
            payload["avatar"] = utils.bytes_to_base64(avatar)

        r = await self._state.query(
            "POST",
            f"/channels/{self.id}/webhooks",
            json=payload,
            reason=reason,
        )

        return Webhook(state=self._state, data=r.response)

    async def create_forum_or_media(
        self,
        name: str,
        *,
        content: str | None = None,
        embed: Embed | None = None,
        embeds: list[Embed] | None = None,
        file: File | None = None,
        files: list[File] | None = None,
        allowed_mentions: AllowedMentions | None = None,
        view: View | None = None,
        auto_archive_duration: int | None = 4320,
        rate_limit_per_user: int | None = None,
        flags: MessageFlags | None = None,
        applied_tags: list["ForumTag | int"] | None = None,
        stickers: list["PartialSticker | Snowflake | int"] | None = None,
        reason: str | None = None
    ) -> "ForumThread":
        """
        Create a forum or media thread in the channel.

        Parameters
        ----------
        name
            The name of the thread
        content
            The content of the message
        embed
            Embed to be sent
        embeds
            List of embeds to be sent
        file
            File to be sent
        files
            List of files to be sent
        allowed_mentions
            The allowed mentions for the message
        view
            The view to be sent
        auto_archive_duration
            The duration in minutes to automatically archive the thread after recent activity
        rate_limit_per_user
            How long the slowdown should be
        flags
            Flags of the message
        applied_tags
            The tags to be applied to the thread
        stickers
            Stickers from the guild to send with the message, max 3
        reason
            The reason for creating the thread

        Returns
        -------
            The created thread
        """
        payload = {
            "name": name,
            "message": {}
        }

        if auto_archive_duration in (60, 1440, 4320, 10080):
            payload["auto_archive_duration"] = auto_archive_duration

        if rate_limit_per_user is not None:
            payload["rate_limit_per_user"] = int(rate_limit_per_user)

        if applied_tags is not None:
            payload["applied_tags"] = [
                str(int(g)) for g in applied_tags
            ]

        temp_msg = MessageResponse(
            embeds=embeds or ([embed] if embed else None),
            files=files or ([file] if file else None),
        )

        if content is not None:
            payload["message"]["content"] = str(content)

        if allowed_mentions is not None:
            payload["message"]["allowed_mentions"] = allowed_mentions.to_dict()

        if view is not None:
            payload["message"]["components"] = view.to_dict()

        if flags is not None:
            payload["message"]["flags"] = int(flags)

        if stickers is not None:
            payload["message"]["sticker_ids"] = [
                str(int(g)) for g in stickers
            ]

        if temp_msg.embeds is not MISSING:
            payload["message"]["embeds"] = [
                e.to_dict() for e in temp_msg.embeds
            ]

        if temp_msg.files is not None and temp_msg.files is not MISSING:
            multidata = utils.MultipartData()

            for i, file in enumerate(temp_msg.files):
                multidata.attach(
                    f"files[{i}]",
                    file,
                    filename=file.filename
                )

            multidata.attach("payload_json", payload)

            r = await self._state.query(
                "POST",
                f"/channels/{self.id}/threads",
                headers={"Content-Type": multidata.content_type},
                data=multidata.finish(),
                reason=reason
            )
        else:
            r = await self._state.query(
                "POST",
                f"/channels/{self.id}/threads",
                json=payload,
                reason=reason
            )

        return self._state.bot.create_forum_thread_from_data(r.response)

    async def create_thread(
        self,
        name: str,
        *,
        type: ChannelType | int = ChannelType.guild_private_thread,  # ruff: ignore[builtin-parameter-shadowing]
        auto_archive_duration: int | None = 4320,
        invitable: bool = True,
        rate_limit_per_user: timedelta | int | None = None,
        reason: str | None = None
    ) -> "PublicThread | PrivateThread | NewsThread":
        """
        Creates a thread in the channel.

        Parameters
        ----------
        name
            The name of the thread
        type
            The type of thread to create
        auto_archive_duration
            The duration in minutes to automatically archive the thread after recent activity
        invitable
            If the thread is invitable
        rate_limit_per_user
            How long the slowdown should be
        reason
            The reason for creating the thread

        Returns
        -------
            The thread object

        Raises
        ------
        ValueError
            - If the auto_archive_duration is not 60, 1440, 4320 or 10080
            - If the rate_limit_per_user is not between 0 and 21600 seconds
        """
        payload = {
            "name": name,
            "type": int(type),
            "invitable": invitable,
        }

        if auto_archive_duration not in (60, 1440, 4320, 10080):
            raise ValueError("auto_archive_duration must be 60, 1440, 4320 or 10080")

        if rate_limit_per_user is not None:
            if isinstance(rate_limit_per_user, timedelta):
                rate_limit_per_user = int(rate_limit_per_user.total_seconds())

            if rate_limit_per_user not in range(21601):
                raise ValueError("rate_limit_per_user must be between 0 and 21600 seconds")

            payload["rate_limit_per_user"] = rate_limit_per_user

        r = await self._state.query(
            "POST",
            f"/channels/{self.id}/threads",
            json=payload,
            reason=reason
        )

        match ChannelType(r.response["type"]):
            case ChannelType.guild_public_thread:
                class_ = PublicThread

            case ChannelType.guild_private_thread:
                class_ = PrivateThread

            case ChannelType.guild_news_thread:
                class_ = NewsThread

            case _:
                raise ValueError("Invalid thread type")

        return class_(
            state=self._state,
            data=r.response
        )

    async def fetch_history(
        self,
        *,
        before: "datetime | Message | Snowflake | int | None" = None,
        after: "datetime | Message | Snowflake | int | None" = None,
        around: "datetime | Message | Snowflake | int | None" = None,
        limit: int | None = 100,
        oldest_first: bool = False
    ) -> AsyncIterator["Message"]:
        """
        Fetch the channel's message history.

        Parameters
        ----------
        before
            Get messages before this message
        after
            Get messages after this message
        around
            Get messages around this message
        limit
            The maximum amount of messages to fetch.
            `None` will fetch all users.
        oldest_first
            Whether to fetch the oldest messages first

        Yields
        ------
            The message object
        """
        async def _get_history(limit: int, **kwargs) -> "HTTPResponse[dict]":
            params = {"limit": limit}
            for key, value in kwargs.items():
                if value is None:
                    continue
                params[key] = utils.normalize_entity_id(value)

            return await self._state.query(
                "GET",
                f"/channels/{self.id}/messages",
                params=params
            )

        async def _around_http(
            http_limit: int,
            around_id: int | None,
            limit: int | None
        ) -> tuple[dict, int | None, int | None]:
            r = await _get_history(limit=http_limit, around=around_id)

            if r.response and limit is not None:
                limit -= len(r.response)

            return r.response, None, limit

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

        # Default values
        predicate = None

        if around:
            if limit is None:
                raise ValueError("limit must be specified when using around")
            if limit > 100:
                raise ValueError("limit must be less than or equal to 100 when using around")

            strategy, state = _around_http, utils.normalize_entity_id(around)
        elif after:
            strategy, state = _after_http, utils.normalize_entity_id(after)
            if before:
                predicate = lambda x: int(x["id"]) < utils.normalize_entity_id(before)
        elif before:
            strategy, state = _before_http, utils.normalize_entity_id(before)
            if after:
                predicate = lambda x: int(x["id"]) > utils.normalize_entity_id(after)
        else:
            strategy, state = _before_http, None

        while True:
            http_limit: int = 100 if limit is None else min(limit, 100)
            if http_limit <= 0:
                break

            strategy: Callable
            messages, state, limit = await strategy(http_limit, state, limit)

            if oldest_first:
                messages = reversed(messages)
            if predicate:
                messages = filter(predicate, messages)

            i = 0
            for msg in messages:
                yield self._state.bot.create_message_from_data(
                    msg, guild=self.guild
                )
                i += 1

            if i < 100:
                break

    @overload
    async def bulk_delete_messages(
        self,
        *,
        check: Callable[["Message"], bool] | None = None,
        before: "datetime | Message | Snowflake | int | None" = None,
        after: "datetime | Message | Snowflake | int | None" = None,
        around: "datetime | Message | Snowflake | int | None" = None,
        message_ids: list["Message | Snowflake | int"],
        limit: int | None = 100,
        reason: str | None = None,
        return_messages: bool = False
    ) -> int:
        ...

    @overload
    async def bulk_delete_messages(
        self,
        *,
        check: Callable[["Message"], bool] | None = None,
        before: "datetime | Message | Snowflake | int | None" = None,
        after: "datetime | Message | Snowflake | int | None" = None,
        around: "datetime | Message | Snowflake | int | None" = None,
        message_ids: None = None,
        limit: int | None = 100,
        reason: str | None = None,
        return_messages: Literal[True]
    ) -> list["Message"]:
        ...

    @overload
    async def bulk_delete_messages(
        self,
        *,
        check: Callable[["Message"], bool] | None = None,
        before: "datetime | Message | Snowflake | int | None" = None,
        after: "datetime | Message | Snowflake | int | None" = None,
        around: "datetime | Message | Snowflake | int | None" = None,
        message_ids: None = None,
        limit: int | None = 100,
        reason: str | None = None,
        return_messages: Literal[False] = False
    ) -> int:
        ...

    async def bulk_delete_messages(
        self,
        *,
        check: Callable[["Message"], bool] | None = None,
        before: "datetime | Message | Snowflake | int | None" = None,
        after: "datetime | Message | Snowflake | int | None" = None,
        around: "datetime | Message | Snowflake | int | None" = None,
        message_ids: list["Message | Snowflake | int"] | None = None,
        limit: int | None = 100,
        reason: str | None = None,
        return_messages: bool = False
    ) -> list["Message"] | int:
        """
        Deletes messages in bulk.

        Parameters
        ----------
        check
            A function to check if the message should be deleted
        before
            The message before which to delete
        after
            The message after which to delete
        around
            The message around which to delete
        message_ids
            The message IDs to delete
        limit
            The maximum amount of messages to delete
        reason
            The reason for deleting the messages
        return_messages
            Whether to return the deleted messages or just the count of deleted messages

        Returns
        -------
            Returns a list of messages deleted if return_messages is True, otherwise returns the count of deleted messages.
        """
        async def _bulk_delete(messages: Sequence["Message | Snowflake | int"]) -> None:
            if len(messages) > 1:
                await self._state.query(
                    "POST",
                    f"/channels/{self.id}/messages/bulk-delete",
                    res_method="text",
                    json={"messages": [str(int(g)) for g in messages]},
                    reason=reason
                )
            else:
                await _single_delete(messages)

        async def _single_delete(messages: Sequence["Message | Snowflake | int"]) -> None:
            for g in messages:
                # `message_ids` can hold plain IDs, so delete through a partial by ID
                msg = self.get_partial_message(int(g))
                try:
                    await msg.delete()
                except NotFound as e:
                    if e.code == 10008:
                        continue
                    raise e

        if message_ids is not None:
            # Remove duplicates just in case
            message_ids = list(set(message_ids))
            for i in range(0, len(message_ids), 100):
                await _bulk_delete(message_ids[i:i + 100])
            return len(message_ids)

        count = 0
        total = 0
        minimum_time = int((time.time() - 14 * 24 * 60 * 60) * 1000 - 1420070400000) << 22
        strategy = _bulk_delete

        msg_collector: "deque[Message] | list[Message]" = (
            [] if return_messages else deque(maxlen=100)
        )

        def _tail(n: int) -> list["Message"]:
            # `msg_collector` is either a `list` (already sliceable directly) or a
            # `deque(maxlen=100)` (needs `list()` first, but that's at most 100 items)
            if isinstance(msg_collector, deque):
                return list(msg_collector)[-n:]
            return msg_collector[-n:]

        async for message in self.fetch_history(
            before=before,
            after=after,
            around=around,
            limit=limit
        ):
            if count == 100:
                await strategy(_tail(100))
                count = 0
                await asyncio.sleep(0.5)

            if check is not None and not check(message):
                continue

            if message.id < minimum_time:
                if count == 1:
                    await msg_collector[-1].delete()
                elif count >= 2:
                    await strategy(_tail(count))

                count = 0
                strategy = _single_delete

            count += 1
            total += 1
            msg_collector.append(message)

        if count != 0:
            await strategy(_tail(count))

        return list(msg_collector) if return_messages else total

    async def join_thread(self) -> None:
        """ Make the bot join a thread. """
        await self._state.query(
            "PUT",
            f"/channels/{self.id}/thread-members/@me",
            res_method="text"
        )

    async def leave_thread(self) -> None:
        """ Make the bot leave a thread. """
        await self._state.query(
            "DELETE",
            f"/channels/{self.id}/thread-members/@me",
            res_method="text"
        )

    async def add_thread_member(
        self,
        user_id: int
    ) -> None:
        """
        Add a thread member.

        Parameters
        ----------
        user_id
            The user ID to add
        """
        await self._state.query(
            "PUT",
            f"/channels/{self.id}/thread-members/{int(user_id)}",
            res_method="text"
        )

    async def remove_thread_member(
        self,
        user_id: int
    ) -> None:
        """
        Remove a thread member.

        Parameters
        ----------
        user_id
            The user ID to remove
        """
        await self._state.query(
            "DELETE",
            f"/channels/{self.id}/thread-members/{int(user_id)}",
            res_method="text"
        )

    async def fetch_thread_member(
        self,
        user_id: int
    ) -> "ThreadMember":
        """
        Fetch a thread member.

        Parameters
        ----------
        user_id
            The user ID to fetch

        Returns
        -------
            The thread member object
        """
        if not self.guild:
            raise ValueError("Cannot fetch thread member without guild_id")

        r = await self._state.query(
            "GET",
            f"/channels/{self.id}/thread-members/{int(user_id)}",
            params={"with_member": "true"}
        )

        return self._state.bot.create_thread_member_from_data(
            r.response, guild=self.guild
        )

    async def fetch_thread_members(
        self,
        *,
        after: Snowflake | int | None = None,
        limit: int = 100
    ) -> list["ThreadMember"]:
        """
        Fetch thread members.

        Parameters
        ----------
        after
            Only fetch thread members after this user ID
        limit
            The maximum amount of thread members to fetch (1-100)

        Returns
        -------
            The list of thread members
        """
        if not self.guild:
            raise ValueError("Cannot fetch thread member without guild_id")

        params = {"with_member": "true", "limit": int(limit)}
        if after is not None:
            params["after"] = int(after)

        r = await self._state.query(
            "GET",
            f"/channels/{self.id}/thread-members",
            params=params,
        )

        return [
            self._state.bot.create_thread_member_from_data(
                data, guild=self.guild
            )
            for data in r.response
        ]


class BaseChannel(PartialChannel):
    """ Represents a base channel object. """

    __slots__ = (
        "_raw_app_permissions",
        "_raw_flags",
        "_raw_overwrites",
        "last_message_id",
        "name",
        "nsfw",
        "position",
        "rate_limit_per_user",
        "topic",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict,
        guild_id: int | None = None
    ):
        resolved_guild_id = utils.get_int(data, "guild_id", default=guild_id)

        super().__init__(
            state=state,
            id=int(data["id"]),
            guild_id=resolved_guild_id
        )

        self.name: str | None = data.get("name")
        """ The name of the channel. """

        self.nsfw: bool = data.get("nsfw", False)
        """ Whether the channel is NSFW. """

        self.topic: str | None = data.get("topic")
        """ The topic of the channel. """

        self.position: int | None = utils.get_int(data, "position")
        """ The position of the channel in the guild. """

        self.last_message_id: int | None = utils.get_int(data, "last_message_id")
        """ The ID of the last message in the channel. """

        self.parent_id: int | None = utils.get_int(data, "parent_id")
        """ The ID of the parent channel (if any). """

        self.rate_limit_per_user: int = data.get("rate_limit_per_user") or 0
        """ The rate limit per user in seconds. """

        self._raw_flags: int = data.get("flags", 0)

        self._raw_app_permissions: int | None = (
            int(data["app_permissions"])
            if "app_permissions" in data else None
        )

        self._raw_type: int = data["type"]  # ty: ignore[incompatible-mutable-override]

        # Stored as compact int tuples (id, type, allow, deny)
        raw_overwrites = tuple(
            (int(g["id"]), int(g["type"]), int(g["allow"]), int(g["deny"]))
            for g in data.get("permission_overwrites", [])
        )
        self._raw_overwrites: tuple[tuple[int, int, int, int], ...] = (
            state.cache.intern_overwrites(resolved_guild_id, raw_overwrites)
        )

    def __repr__(self) -> str:
        return f"<Channel id={self.id} name='{self.name}'>"

    def __str__(self) -> str:
        return self.name or ""

    @property
    def permission_overwrites(self) -> list[PermissionOverwrite]:
        """ Shows the permission overwrites for the channel. """
        return [
            PermissionOverwrite(
                target=target_id,
                allow=Permissions(allow),
                deny=Permissions(deny),
                target_type=PermissionType(target_type)
            )
            for target_id, target_type, allow, deny in self._raw_overwrites
        ]

    @property
    def flags(self) -> ChannelFlags:
        """ The flags of the channel. """
        return ChannelFlags(self._raw_flags)

    @property
    def app_permissions(self) -> Permissions | None:
        """ The bot's permissions in this channel, only available on resolved channels from an interaction. """
        if self._raw_app_permissions is None:
            return None
        return Permissions(self._raw_app_permissions)

    @property
    def mention(self) -> str:
        """ The channel's mention. """
        return f"<#{self.id}>"

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType(self._raw_type)

    def is_obfuscated(self) -> bool:
        """
        Whether this channel's data is obfuscated because the bot lacks `VIEW_CHANNEL` access to it.

        Obfuscated channels have their `name` replaced with `"___hidden___"` and other
        sensitive fields nulled or reduced. Access is regained the moment the bot's
        permissions change, at which point a `CHANNEL_UPDATE` event delivers full data.
        """
        return ChannelFlags.obfuscated in self.flags

    def is_spoiler(self) -> bool:
        """ If a channel is marked as fulyl spoiler or not. """
        return ChannelFlags.is_spoiler_channel in self.flags

    def permissions_for(self, member: "Member") -> Permissions:
        """
        Returns the permissions for a member in the channel.

        Note that this only works if you are using Gateway with guild, role and channel cache.

        Parameters
        ----------
        member
            The member to get the permissions for.

        Returns
        -------
            The permissions for the member in the channel.
        """
        guild = self.guild

        if getattr(guild, "owner_id", None) == member.id:
            return Permissions.all()

        default_role = guild.default_role

        # Worked out on the raw ints, only the result is built into a Permissions object
        base: int = getattr(default_role, "_raw_permissions", 0)

        for r_id in member.role_ids:
            if (role := guild.get_role(r_id)) is None:
                continue
            base |= getattr(role, "_raw_permissions", 0)

        if base & Permissions.administrator.value:
            return Permissions.all()

        everyone_id = default_role.id

        everyone_ow: tuple[int, int] | None = None
        member_ow: tuple[int, int] | None = None
        allows, denies = 0, 0

        for target_id, target_type, allow, deny in self._raw_overwrites:
            if target_id == everyone_id:
                everyone_ow = (allow, deny)
            elif target_type == PermissionType.role.value and target_id in member.role_ids:
                allows |= allow
                denies |= deny
            elif (
                member_ow is None and
                target_type == PermissionType.member.value and
                target_id == member.id
            ):
                member_ow = (allow, deny)

        if everyone_ow:
            base = (base & ~everyone_ow[1]) | everyone_ow[0]

        base = (base & ~denies) | allows

        if member_ow:
            base = (base & ~member_ow[1]) | member_ow[0]

        if member.is_timed_out():
            # Timed out members keep at most these two, and only if they already had them
            base &= Permissions.view_channel.value | Permissions.read_message_history.value

        return Permissions(base)


class TextChannel(BaseChannel):
    """ Represents a text channel. """

    __slots__ = (
        "default_auto_archive_duration",
        "default_thread_rate_limit_per_user",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

        self.default_auto_archive_duration: int | None = data.get("default_auto_archive_duration")
        """ The default auto archive duration in minutes for newly created threads, if set. """

        self.default_thread_rate_limit_per_user: int = data.get("default_thread_rate_limit_per_user") or 0
        """ The initial rate limit per user in seconds for newly created threads. """

    def __repr__(self) -> str:
        return f"<TextChannel id={self.id} name='{self.name}'>"

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        if self._raw_type == 0:
            return ChannelType.guild_text
        return ChannelType.guild_news


class DMChannel(BaseChannel):
    """ Represents a Direct Message channel. """

    __slots__ = (
        "last_pin_timestamp",
        "user",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

        self.name: str | None = None
        """ The name of the channel (usually the user's name). """

        self.user: "User | None" = None
        """ The user in the DM channel. """

        self.last_pin_timestamp: datetime | None = None
        """ The time of the last pinned message in the DM channel, if any. """

        self._from_data(data)

    def __repr__(self) -> str:
        return f"<DMChannel id={self.id} name='{self.user}'>"

    def _from_data(self, data: dict) -> None:
        if recipients := data.get("recipients"):
            self.user = self._state.bot.create_user_from_data(recipients[0])
            self.name = self.user.name

        if last_pin_timestamp := data.get("last_pin_timestamp"):
            self.last_pin_timestamp = utils.parse_time(last_pin_timestamp)

    @property
    def last_message(self) -> "PartialMessage | None":
        """ The last message in the DM channel, if any. """
        if not self.last_message_id:
            return None

        return self._state.bot.get_partial_message(
            self.last_message_id, self.id
        )

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.dm

    @property
    def mention(self) -> str:
        """ The channel's mention. """
        return f"<@{self.id}>"

    async def edit(self, *args, **kwargs) -> None:  # ruff: ignore[unannotated-args, unused-method-parameter]  # ty: ignore[incompatible-method-override]
        """
        Only here to prevent errors.

        Raises
        ------
        TypeError
            If you try to edit a DM channel
        """
        raise TypeError("Cannot edit a DM channel")


class StoreChannel(BaseChannel):
    """ Represents a store channel. """

    __slots__ = ()

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

    def __repr__(self) -> str:
        return f"<StoreChannel id={self.id} name='{self.name}'>"

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.guild_store


class GroupDMChannel(BaseChannel):
    """ Represents a group DM channel. """

    __slots__ = (
        "application_id",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

        self.application_id: int | None = utils.get_int(data, "application_id")
        """ The ID of the application that created the group DM, if any. """

    def __repr__(self) -> str:
        return f"<GroupDMChannel id={self.id} name='{self.name}'>"

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.group_dm


class DirectoryChannel(BaseChannel):
    """ Represents a directory channel. """

    __slots__ = ()

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

    def __repr__(self) -> str:
        return f"<DirectoryChannel id={self.id} name='{self.name}'>"

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.guild_directory


class CategoryChannel(BaseChannel):
    """ Represents a category channel. """

    __slots__ = ()

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

    def __repr__(self) -> str:
        return f"<CategoryChannel id={self.id} name='{self.name}'>"

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.guild_category

    @property
    def channels(self) -> list["BaseChannel | PartialChannel"]:
        """
        A list of channels in this category.

        This will only return channels that are in the same guild as the category.
        """
        guild = self._state.cache.get_guild(self.guild_id)
        if not guild:
            return []

        channels: list["BaseChannel | PartialChannel"] = [
            g for g in guild._cache_channels.values()
            if g.parent_id == self.id
        ]

        voice_types = [
            ChannelType.guild_voice,
            ChannelType.guild_stage_voice
        ]

        return sorted(
            channels,
            key=lambda x: (
                1 if x.type in voice_types else 0,
                getattr(x, "position", 0)
            )
        )

    async def create_text_channel(
        self,
        name: str,
        **kwargs
    ) -> TextChannel:
        """
        Create a text channel in the category.

        Parameters
        ----------
        name
            The name of the channel
        topic
            The topic of the channel
        rate_limit_per_user
            The rate limit per user of the channel
        overwrites
            The permission overwrites of the category
        parent_id
            The Category ID where the channel will be placed
        nsfw
            Whether the channel is NSFW or not
        reason
            The reason for creating the text channel
        **kwargs
            Keyword arguments to pass to the channel, look above

        Returns
        -------
            The channel object
        """
        return await self.guild.create_text_channel(
            name=name,
            parent_id=self.id,
            **kwargs
        )

    async def create_voice_channel(
        self,
        name: str,
        **kwargs
    ) -> "VoiceChannel":
        """
        Create a voice channel to category.

        Parameters
        ----------
        name
            The name of the channel
        bitrate
            The bitrate of the channel
        user_limit
            The user limit of the channel
        rate_limit_per_user
            The rate limit per user of the channel
        overwrites
            The permission overwrites of the category
        position
            The position of the channel
        parent_id
            The Category ID where the channel will be placed
        nsfw
            Whether the channel is NSFW or not
        reason
            The reason for creating the voice channel
        **kwargs
            Keyword arguments to pass to the channel, look above

        Returns
        -------
            The channel object
        """
        return await self.guild.create_voice_channel(
            name=name,
            parent_id=self.id,
            **kwargs
        )

    async def create_stage_channel(
        self,
        name: str,
        **kwargs
    ) -> "StageChannel":
        """
        Create a stage channel.

        Parameters
        ----------
        name
            The name of the channel
        bitrate
            The bitrate of the channel
        user_limit
            The user limit of the channel
        overwrites
            The permission overwrites of the category
        position
            The position of the channel
        video_quality_mode
            The video quality mode of the channel
        parent_id
            The Category ID where the channel will be placed
        reason
            The reason for creating the stage channel
        **kwargs
            Keyword arguments to pass to the channel, look above

        Returns
        -------
            The created channel
        """
        return await self.guild.create_stage_channel(
            name=name,
            parent_id=self.id,
            **kwargs
        )


class NewsChannel(BaseChannel):
    """ Represents a news channel. """

    __slots__ = ()

    def __init__(self, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

    def __repr__(self) -> str:
        return f"<NewsChannel id={self.id} name='{self.name}'>"

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.guild_news


# Thread channels
class PartialThread(PartialChannel):
    """ Represents a partial thread channel object. """

    __slots__ = ()

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        id: int,  # ruff: ignore[builtin-parameter-shadowing]
        guild_id: int,
        parent_id: int,
        type: ChannelType | int  # ruff: ignore[builtin-parameter-shadowing]
    ):
        super().__init__(state=state, id=int(id), guild_id=int(guild_id))

        self.parent_id: int = int(parent_id)  # ty: ignore[incompatible-mutable-override]
        """ The ID of the parent channel. """

        self._raw_type: ChannelType = ChannelType(int(type))  # ty: ignore[incompatible-attribute-override]

    def __repr__(self) -> str:
        return f"<PartialThread id={self.id} type={self.type}>"

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return self._raw_type


class PublicThread(BaseChannel):
    """ Represents a public thread channel object. """

    __slots__ = (
        "_raw_timestamps",
        "applied_tags",
        "archived",
        "auto_archive_duration",
        "invitable",
        "locked",
        "member_count",
        "message_count",
        "newly_created",
        "owner_id",
        "total_message_sent",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

        self.name: str = data["name"]  # ty: ignore[incompatible-mutable-override]
        """ The name of the thread. """

        # Counts are always JSON integers, unlike IDs which are sent as strings
        self.message_count: int = data.get("message_count") or 0
        """ The number of messages in the thread. """

        self.member_count: int = data.get("member_count") or 0
        """ The number of members in the thread. """

        self.total_message_sent: int = data.get("total_message_sent") or 0
        """ The total number of messages sent in the thread. """

        metadata: dict = data.get("thread_metadata", {})

        self.locked: bool = metadata.get("locked", False)
        """ Whether the thread is locked. """

        self.archived: bool = metadata.get("archived", False)
        """ Whether the thread is archived. """

        self.auto_archive_duration: int = metadata.get("auto_archive_duration", 60)
        """ The duration in minutes to automatically archive the thread after recent activity. """

        self.invitable: bool = metadata.get("invitable", True)
        """ Whether non-moderators can add other non-moderators to the thread, only for private threads. """

        # archive_timestamp, create_timestamp
        self._raw_timestamps: int = utils.pack_timestamps(
            metadata.get("archive_timestamp"),
            metadata.get("create_timestamp")
        )

        self.applied_tags: tuple[int, ...] = tuple(map(int, data.get("applied_tags", ())))
        """ The IDs of the tags applied to the thread, only for forum and media threads. """

        self.newly_created: bool = data.get("newly_created", False)
        """ Whether the thread was newly created. """

        self.owner_id: int | None = utils.get_int(data, "owner_id")
        """ The ID of the user who owns the thread. """

    def __repr__(self) -> str:
        return f"<PublicThread id={self.id} name='{self.name}'>"

    @property
    def archive_timestamp(self) -> datetime | None:
        """ The time the thread's archive status was last changed. """
        return utils.unpack_timestamp(self._raw_timestamps, 0)

    @property
    def create_timestamp(self) -> datetime | None:
        """ The time the thread was created, only available for threads created after 2022-01-09. """
        return utils.unpack_timestamp(self._raw_timestamps, 1)

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.guild_public_thread

    @property
    def channel_id(self) -> int:
        """ The ID of the channel (alias of `id`). """
        return self.id

    @property
    def guild(self) -> "Guild | PartialGuild | None":
        """ A partial guild object. """
        if not self.guild_id:
            return None

        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    @property
    def owner(self) -> "PartialUser | None":
        """ A partial user object. """
        if not self.owner_id:
            return None

        return self._state.bot.get_partial_user(self.owner_id)

    @property
    def last_message(self) -> "PartialMessage | None":
        """ A partial message object if the last message ID is available. """
        if not self.last_message_id:
            return None

        return self._state.bot.get_partial_message(
            self.last_message_id, self.channel_id, self.guild_id
        )


class ForumTag:
    """ Represents a forum tag object. """

    __slots__ = (
        "emoji_id",
        "emoji_name",
        "id",
        "moderated",
        "name",
    )

    def __init__(self, *, data: dict):
        self.id: int | None = utils.get_int(data, "id")
        """ The ID of the tag. """

        self.name: str = data["name"]
        """ The name of the tag. """

        self.moderated: bool = data.get("moderated", False)
        """ Whether the tag is moderated. """

        self.emoji_id: int | None = utils.get_int(data, "emoji_id")
        """ The emoji ID of the tag. """

        self.emoji_name: str | None = data.get("emoji_name")
        """ The emoji name of the tag. """

    def __repr__(self) -> str:
        return f"<ForumTag id={self.id} name='{self.name}'>"

    def __str__(self) -> str:
        return self.name

    def __int__(self) -> int:
        return int(self.id or -1)

    @classmethod
    def create(
        cls,
        name: str | None = None,
        *,
        emoji_id: int | None = None,
        emoji_name: str | None = None,
        moderated: bool = False
    ) -> "ForumTag":
        """
        Create a forum tag, used for editing available_tags.

        Parameters
        ----------
        name
            The name of the tag
        emoji_id
            The emoji ID of the tag
        emoji_name
            The emoji name of the tag
        moderated
            If the tag is moderated

        Returns
        -------
            The tag object
        """
        if emoji_id and emoji_name:
            raise ValueError(
                "Cannot have both emoji_id and "
                "emoji_name defined for a tag."
            )

        return cls(data={
            "name": name or "New Tag",
            "emoji_id": emoji_id,
            "emoji_name": emoji_name,
            "moderated": moderated
        })

    def to_dict(self) -> dict:
        """ The forum tag as a dictionary. """
        payload = {
            "name": self.name,
            "moderated": self.moderated,
        }

        if self.id:
            payload["id"] = str(self.id)
        if self.emoji_id:
            payload["emoji_id"] = str(self.emoji_id)
        if self.emoji_name:
            payload["emoji_name"] = self.emoji_name

        return payload

    @classmethod
    def from_data(cls, *, data: dict) -> Self:
        """
        Create a forum tag from a dictionary.

        Parameters
        ----------
        data
            The dictionary to create the forum tag from

        Returns
        -------
            The forum tag
        """
        self = cls.__new__(cls)
        self.name = data["name"]
        self.id = int(data["id"])
        self.moderated = data.get("moderated", False)

        self.emoji_id = utils.get_int(data, "emoji_id")
        self.emoji_name = data.get("emoji_name")

        return self

    @classmethod
    def _from_compact(
        cls,
        id_: int | None,
        name: str,
        moderated: bool,
        emoji_id: int | None,
        emoji_name: str | None
    ) -> Self:
        """ Build a tag from the compact tuple form `ForumChannel` caches it as. """
        self = cls.__new__(cls)
        self.id = id_
        self.name = name
        self.moderated = moderated
        self.emoji_id = emoji_id
        self.emoji_name = emoji_name
        return self


class ForumChannel(PublicThread):
    """ Represents a forum channel object. """

    __slots__ = (
        "_raw_tags",
        "default_auto_archive_duration",
        "default_forum_layout",
        "default_reaction_emoji",
        "default_sort_order",
        "default_thread_rate_limit_per_user",
    )

    def __init__(self, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)
        self.default_reaction_emoji: EmojiParser | None = None
        """ The default reaction emoji for the forum channel. """

        self.default_auto_archive_duration: int | None = data.get("default_auto_archive_duration")
        """ The default auto archive duration in minutes for newly created threads, if set. """

        self.default_thread_rate_limit_per_user: int = data.get("default_thread_rate_limit_per_user") or 0
        """ The initial rate limit per user in seconds for newly created threads. """

        self.default_sort_order: SortOrderType | None = None
        """ The default sort order of posts, `None` if not set by a channel admin. """

        self.default_forum_layout: ForumLayoutType = ForumLayoutType(
            data.get("default_forum_layout") or 0
        )
        """ The default layout used to display posts. """

        self._raw_tags: tuple[tuple[int | None, str, bool, int | None, str | None], ...] = tuple(
            (
                utils.get_int(g, "id"),
                g["name"],
                g.get("moderated", False),
                utils.get_int(g, "emoji_id"),
                g.get("emoji_name"),
            )
            for g in data.get("available_tags", [])
        )

        self._from_data(data)

    def __repr__(self) -> str:
        return f"<ForumChannel id={self.id} name='{self.name}'>"

    def _from_data(self, data: dict) -> None:
        if default_reaction_emoji := data.get("default_reaction_emoji"):
            target = (
                default_reaction_emoji.get("emoji_id", None) or
                default_reaction_emoji.get("emoji_name", None)
            )

            if target:
                self.default_reaction_emoji = EmojiParser(target)

        if (default_sort_order := data.get("default_sort_order")) is not None:
            self.default_sort_order = SortOrderType(default_sort_order)

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.guild_forum

    @property
    def tags(self) -> list[ForumTag]:
        """ The available tags for the forum channel. """
        return list(itertools.starmap(ForumTag._from_compact, self._raw_tags))


class ForumThread(PublicThread):
    """ Represents a thread in a forum channel. """

    __slots__ = ("message",)

    def __init__(self, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)
        self._from_data(data)

    def __repr__(self) -> str:
        return f"<ForumThread id={self.id} name='{self.name}'>"

    def __str__(self) -> str:
        return self.name

    def _from_data(self, data: dict) -> None:
        self.message: "Message" = self._state.bot.create_message_from_data(
            data["message"], guild=self.guild
        )

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.guild_public_thread


class NewsThread(PublicThread):
    """ Represents a news thread. """

    __slots__ = ()

    def __init__(self, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

    def __repr__(self) -> str:
        return f"<NewsThread id={self.id} name='{self.name}'>"

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.guild_news_thread


class PrivateThread(PublicThread):
    """ Represents a private thread. """

    __slots__ = ()

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.guild_private_thread


class Thread(PublicThread):
    """ Represents a thread channel. """

    __slots__ = ()

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        if self._raw_type == 11:
            return ChannelType.guild_public_thread
        return ChannelType.guild_private_thread


# Voice channels

class VoiceRegion:
    """ Represents a voice region object. """

    __slots__ = (
        "custom",
        "deprecated",
        "id",
        "name",
        "optimal",
    )

    def __init__(self, *, data: dict):
        self.id: str = data["id"]
        """ The ID of the voice region. """

        self.name: str = data["name"]
        """ The name of the voice region. """

        self.custom: bool = data["custom"]
        """ Whether the voice region is custom. """

        self.deprecated: bool = data["deprecated"]
        """ Whether the voice region is deprecated. """

        self.optimal: bool = data["optimal"]
        """ Whether the voice region is optimal for the current user. """

    def __str__(self) -> str:
        return self.name

    def __repr__(self) -> str:
        return f"<VoiceRegion id='{self.id}' name='{self.name}'>"


class VoiceChannel(BaseChannel):
    """ Represents a voice channel object. """

    __slots__ = (
        "bitrate",
        "rtc_region",
        "user_limit",
        "video_quality_mode",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

        self.bitrate: int = int(data["bitrate"])
        """ The bitrate of the voice channel in bits per second. """

        self.user_limit: int = int(data["user_limit"])
        """ The user limit of the voice channel. """

        self.rtc_region: str | None = data.get("rtc_region")
        """ The RTC region of the voice channel, if set. """

        self.video_quality_mode: VideoQualityType = VideoQualityType(
            data.get("video_quality_mode", 1)
        )
        """ The camera video quality mode of the voice channel. """

    def __repr__(self) -> str:
        return f"<VoiceChannel id={self.id} name='{self.name}'>"

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.guild_voice

    async def set_voice_status(
        self,
        status: str | None,
        *,
        reason: str | None = None
    ) -> None:
        """
        Set the status of the voice channel.

        Requires the `SET_VOICE_CHANNEL_STATUS` permission. If the bot is not
        connected to the voice channel, `MANAGE_CHANNELS` is also required.

        Parameters
        ----------
        status
            The new status of the voice channel, up to 500 characters. Use `None` to clear it.
        reason
            The reason for setting the voice channel status

        Raises
        ------
        ValueError
            The status exceeds 500 characters
        """
        if status is not None and len(status) > 500:
            raise ValueError("status must not exceed 500 characters")

        await self._state.query(
            "PUT",
            f"/channels/{self.id}/voice-status",
            json={"status": status},
            res_method="text",
            reason=reason
        )


class StageInstance(PartialBase):
    """
    Represents a stage instance for a stage channel.

    This holds information about a live stage.
    """

    __slots__ = (
        "_state",
        "channel_id",
        "guild_id",
        "guild_scheduled_event_id",
        "privacy_level",
        "topic",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict,
    ) -> None:
        super().__init__(id=int(data["id"]))

        self._state: "DiscordAPI" = state

        self.channel_id: int = int(data["channel_id"])
        """ The ID of the stage channel. """

        self.guild_id: int = int(data["guild_id"])
        """ The associated guild ID of the stage channel. """

        self.topic: str = data["topic"]
        """ The topic of the stage instance. """

        self.privacy_level: PrivacyLevelType = PrivacyLevelType(data["privacy_level"])
        """ The privacy level of the stage instance. """

        self.guild_scheduled_event_id: int | None = utils.get_int(data, "guild_scheduled_event_id")
        """ The guild scheduled event ID associated with this stage instance. """

    def __repr__(self) -> str:
        return f"<StageInstance id={self.id!r} topic={self.topic!r}>"

    @property
    def guild(self) -> "Guild | PartialGuild | None":
        """ The guild this stage instance belongs to, or `None` if unknown. """
        if not self.guild_id:
            return None

        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    @property
    def channel(self) -> "PartialChannel | StageChannel":
        """ The stage channel this instance is associated with. """
        return self.guild.get_channel(self.channel_id) or (
            self._state.bot.get_partial_channel(self.channel_id)
        )

    @property
    def scheduled_event(self) -> "PartialScheduledEvent | None":
        """ The scheduled event linked to this stage instance, if any. """
        if not self.guild_scheduled_event_id:
            return None

        return self._state.bot.get_partial_scheduled_event(
            self.guild_scheduled_event_id, self.guild_id
        )

    async def edit(
        self,
        *,
        topic: str | MISSING = MISSING,
        privacy_level: PrivacyLevelType | MISSING = MISSING,
        reason: str | None = None
    ) -> Self:
        """
        Edit this stage instance.

        Parameters
        ----------
        topic
            The new topic of this stage instance.
        privacy_level
            The new privacy level of this stage instance.
        reason
            The reason for editing the stage instance.

        Returns
        -------
            The edited stage instance
        """
        payload = {}

        if topic is not MISSING:
            payload["topic"] = str(topic)

        if privacy_level is not MISSING:
            payload["privacy_level"] = int(privacy_level)

        r = await self._state.query(
            "PATCH",
            f"/stage-instances/{self.id}",
            json=payload,
            reason=reason
        )

        return self.__class__(
            state=self._state,
            data=r.response,
        )

    async def delete(self, *, reason: str | None = None) -> None:
        """
        Delete this stage instance.

        Parameters
        ----------
        reason
            The reason for deleting the stage instance
        """
        await self._state.query(
            "DELETE",
            f"/stage-instances/{self.id}",
            res_method="text",
            reason=reason
        )


class StageChannel(VoiceChannel):
    """ Represents a stage channel object. """

    __slots__ = ("_stage_instance",)

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(state=state, data=data)

        self._stage_instance: StageInstance | None = None

    def __repr__(self) -> str:
        return f"<StageChannel id={self.id} name='{self.name}'>"

    @property
    def type(self) -> ChannelType:
        """ The channel's type. """
        return ChannelType.guild_stage_voice

    @property
    def stage_instance(self) -> StageInstance | None:
        """ The stage instance for this channel, if available and cached. """
        return self._stage_instance

    async def fetch_stage_instance(self) -> StageInstance:
        """ Fetch the stage instance associated with this stage channel. """
        r = await self._state.query(
            "GET",
            f"/stage-instances/{self.id}"
        )

        return StageInstance(
            state=self._state,
            data=r.response,
        )

    async def create_stage_instance(
        self,
        *,
        topic: str,
        privacy_level: PrivacyLevelType | MISSING = MISSING,
        send_start_notification: bool | MISSING = MISSING,
        guild_scheduled_event: Snowflake | int | MISSING = MISSING,
        reason: str | None = None
    ) -> StageInstance:
        """
        Create a stage instance.

        Parameters
        ----------
        topic
            The topic of the stage instance
        privacy_level
            The privacy level of the stage instance.
            Defaults to `PrivacyLevelType.guild_only`
        send_start_notification
            Whether to notify @everyone that the stage instance has started.
        guild_scheduled_event
            The guild scheduled event to associate with this stage instance.
        reason
            The reason for creating the stage instance

        Returns
        -------
            The created stage instance
        """
        payload = {
            "channel_id": self.id,
            "topic": topic,
        }

        if privacy_level is not MISSING:
            payload["privacy_level"] = int(privacy_level)

        if send_start_notification is not MISSING:
            payload["send_start_notification"] = send_start_notification

        if guild_scheduled_event is not MISSING:
            payload["guild_scheduled_event_id"] = utils.normalize_entity_id(guild_scheduled_event)

        r = await self._state.query(
            "POST",
            "/stage-instances",
            json=payload,
            reason=reason
        )

        self._stage_instance = StageInstance(
            state=self._state,
            data=r.response,
        )
        return self._stage_instance


# Defined last, as it needs every channel class above
_CHANNEL_CLASSES: dict[int, type[BaseChannel]] = {
    int(ChannelType.guild_text): TextChannel,
    int(ChannelType.guild_news): TextChannel,
    int(ChannelType.guild_voice): VoiceChannel,
    int(ChannelType.guild_category): CategoryChannel,
    int(ChannelType.guild_news_thread): NewsThread,
    int(ChannelType.guild_public_thread): PublicThread,
    int(ChannelType.guild_private_thread): PrivateThread,
    int(ChannelType.guild_stage_voice): StageChannel,
    int(ChannelType.guild_forum): ForumChannel,
}
