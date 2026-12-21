import logging

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, NamedTuple

from . import utils
from .asset import Asset
from .embeds import Embed
from .file import File
from .flags import Permissions, UserFlags, GuildMemberFlags, MessageFlags
from .guild import Guild, PartialGuild
from .mentions import AllowedMentions
from .object import PartialBase, Snowflake
from .response import ResponseType
from .role import PartialRole, Role
from .user import (
    User, PartialUser, PrimaryGuild, AvatarDecoration,
    Nameplate, DisplayNameStyles, _NO_COLLECTIBLES
)
from .view import View

_log = logging.getLogger(__name__)
MISSING = utils.MISSING

if TYPE_CHECKING:
    from .channel import DMChannel, PartialChannel, Thread
    from .gateway.object import Presence
    from .http import DiscordAPI
    from .message import Message, Poll, SharedClientTheme
    from .sticker import PartialSticker

__all__ = (
    "Member",
    "PartialMember",
    "PartialThreadMember",
    "ThreadMember",
)


class PartialMember(PartialBase):
    """ Represents a partial member object. """

    __slots__ = (
        "_state",
        "guild_id",
        "presence",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        id: int,  # ruff: ignore[builtin-parameter-shadowing]
        guild_id: int,
    ):
        super().__init__(id=int(id))
        self._state = state

        self.guild_id: int = int(guild_id)
        """ The ID of the guild the member belongs to. """

        self.presence: "Presence | None" = None
        """ The presence of the member, if available. """

    def __repr__(self) -> str:
        return f"<PartialMember id={self.id} guild_id={self.guild_id}>"

    def __str__(self) -> str:
        return "PartialMember"

    @property
    def _user(self) -> "PartialUser | User":
        """ The (partial) user behind this member. """
        if (cache := self._state.cache) is not None and (cached := cache.get_user(self.id)) is not None:
            return cached

        return self._state.bot.get_partial_user(self.id)

    def _update_presence(self, obj: "Presence | None") -> None:
        self.presence = obj

    @property
    def guild(self) -> Guild | PartialGuild:
        """
        The guild of the member.

        If you are using gateway cache, it can return full object too
        """
        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    @property
    def default_avatar(self) -> Asset:
        """ Alias for `User.default_avatar`. """
        return self._user.default_avatar

    @property
    def display_avatar(self) -> Asset:
        """ The display avatar of the member. """
        return self.default_avatar

    async def fetch(self) -> "Member":
        """ Fetches the member from the API. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.guild_id}/members/{self.id}"
        )

        return self._state.bot.create_member_from_data(r.response, guild=self.guild)

    async def fetch_permissions(
        self,
        channel: Snowflake | int | None = None,
        *,
        implicit: bool = True
    ) -> Permissions:
        """
        Fetches the member permissions from the API, in the guild or in a channel if one is given.

        Shortcut for `PartialGuild.fetch_member_permissions` and `PartialChannel.fetch_member_permissions`.

        Parameters
        ----------
        channel
            The channel to fetch the permissions in, `None` fetches the guild permissions
        implicit
            Whether to apply implicit permission masking for missing `VIEW_CHANNEL` or voice/stage `CONNECT`.
            Only used when `channel` is given.

        Returns
        -------
            The member's permissions
        """
        if channel is None:
            return await self.guild.fetch_member_permissions(self.id)

        return await self._state.bot.get_partial_channel(
            int(channel), guild_id=self.guild_id
        ).fetch_member_permissions(self.id, implicit=implicit)

    async def send(
        self,
        content: str | MISSING | None = MISSING,
        *,
        channel_id: int | MISSING | None = MISSING,
        embed: Embed | MISSING | None = MISSING,
        embeds: list[Embed] | MISSING | None = MISSING,
        file: File | MISSING | None = MISSING,
        files: list[File] | MISSING | None = MISSING,
        view: View | MISSING | None = MISSING,
        tts: bool | None = False,
        type: ResponseType | int = 4,  # ruff: ignore[builtin-parameter-shadowing]
        flags: MessageFlags | MISSING | None = MISSING,
        allowed_mentions: AllowedMentions | None = None,
        poll: "Poll | MISSING | None" = MISSING,
        stickers: list["PartialSticker | Snowflake | int"] | MISSING | None = MISSING,
        nonce: int | str | MISSING | None = MISSING,
        enforce_nonce: bool = False,
        shared_client_theme: "SharedClientTheme | MISSING | None" = MISSING,
        delete_after: float | None = None
    ) -> "Message":
        """
        Send a message to the user.

        Parameters
        ----------
        content
            Content of the message
        channel_id
            Channel ID of the user, leave empty to create a DM
        embed
            Embed of the message
        embeds
            Embeds of the message
        file
            File of the message
        files
            Files of the message
        view
            Components to add to the message
        tts
            Whether the message should be sent as TTS
        type
            Type of the message
        flags
            Flags of the message
        allowed_mentions
            Allowed mentions of the message
        poll
            The poll to be sent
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
            The message sent
        """
        return await self._user.send(
            content,
            channel_id=channel_id,
            embed=embed,
            embeds=embeds,
            file=file,
            files=files,
            view=view,
            tts=tts,
            type=type,
            flags=flags,
            poll=poll,
            stickers=stickers,
            nonce=nonce,
            enforce_nonce=enforce_nonce,
            shared_client_theme=shared_client_theme,
            allowed_mentions=(
                allowed_mentions or
                self._state.bot._default_allowed_mentions
            ),
            delete_after=delete_after
        )

    async def create_dm(self) -> "DMChannel":
        """ Create a DM channel with the user. """
        return await self._user.create_dm()

    async def ban(
        self,
        *,
        reason: str | None = None,
        delete_message_days: int | None = 0,
        delete_message_seconds: int | None = 0,
    ) -> None:
        """
        Ban the user.

        Parameters
        ----------
        reason
            The reason for banning the user
        delete_message_days
            How many days of messages to delete
        delete_message_seconds
            How many seconds of messages to delete

        Raises
        ------
        ValueError
            - If delete_message_days and delete_message_seconds are both specified
            - If delete_message_days is not between 0 and 7
            - If delete_message_seconds is not between 0 and 604,800
        """
        await self.guild.ban(
            self.id,
            reason=reason,
            delete_message_days=delete_message_days,
            delete_message_seconds=delete_message_seconds
        )

    async def unban(
        self,
        *,
        reason: str | None = None
    ) -> None:
        """
        Unban the user.

        Parameters
        ----------
        reason
            The reason for unbanning the user
        """
        await self.guild.unban(self.id, reason=reason)

    async def kick(
        self,
        *,
        reason: str | None = None
    ) -> None:
        """
        Kick the user.

        Parameters
        ----------
        reason
            The reason for kicking the user
        """
        await self.guild.kick(self.id, reason=reason)

    async def edit(
        self,
        *,
        nick: str | MISSING | None = MISSING,
        roles: list[PartialRole | int] | MISSING | None = MISSING,
        mute: bool | MISSING | None = MISSING,
        deaf: bool | MISSING | None = MISSING,
        communication_disabled_until: timedelta | datetime | int | MISSING | None = MISSING,
        channel_id: int | MISSING | None = MISSING,
        banner: File | bytes | MISSING | None = MISSING,
        avatar: File | bytes | MISSING | None = MISSING,
        display_name: DisplayNameStyles | MISSING | None = MISSING,
        bio: str | MISSING | None = MISSING,
        reason: str | None = None,
    ) -> "Member":
        """
        Edit the member.

        Parameters
        ----------
        nick
            The new nickname of the member
        roles
            Roles to make the member have
        mute
            Whether to mute the member
        deaf
            Whether to deafen the member
        communication_disabled_until
            How long to disable communication for (timeout)
        channel_id
            The channel ID to move the member to
        reason
            The reason for editing the member
        banner
            The new guild banner for the bot (Application only).
        avatar
            The new avatar for the bot (Application only).
        bio
            The new bio for the bot (Application only).
        display_name
            The new display name style for the bot (Application only).

        Returns
        -------
            The edited member

        Raises
        ------
        TypeError
            - If communication_disabled_until is not timedelta, datetime, or int
        """
        payload = {}
        self_payload = {}
        me = self._state.bot.user.id == self.id

        if nick is not MISSING:
            if me:
                self_payload["nick"] = nick
            else:
                payload["nick"] = nick

        if isinstance(roles, list) and roles is not MISSING:
            payload["roles"] = [str(int(role)) for role in roles]
        if mute is not MISSING:
            payload["mute"] = mute
        if deaf is not MISSING:
            payload["deaf"] = deaf
        if channel_id is not MISSING:
            payload["channel_id"] = channel_id
        if communication_disabled_until is not MISSING:
            if communication_disabled_until is None:
                payload["communication_disabled_until"] = None
            else:
                parse_ts = utils.add_to_datetime(
                    communication_disabled_until
                )
                payload["communication_disabled_until"] = parse_ts.isoformat()

        if banner is not MISSING:
            self_payload["banner"] = (
                utils.bytes_to_base64(banner)
                if banner else None
            )
        if avatar is not MISSING:
            self_payload["avatar"] = (
                utils.bytes_to_base64(avatar)
                if avatar else None
            )
        if bio is not MISSING:
            self_payload["bio"] = bio

        if display_name is not MISSING:
            self_payload["display_name_font_id"] = None
            self_payload["display_name_effect_id"] = None
            self_payload["display_name_colors"] = None
            if isinstance(display_name, DisplayNameStyles):
                self_payload["display_name_font_id"] = int(display_name.font)
                self_payload["display_name_effect_id"] = int(display_name.effect)
                self_payload["display_name_colors"] = [int(c) for c in display_name.colours]

        if payload:
            if self_payload:
                self_parms_used = ", ".join(self_payload.keys())
                _log.warning(
                    f"Self parameters ({self_parms_used}) cannot be used combined "
                    "with guild parameters, skipping self ones"
                )
            r = await self._state.query(
                "PATCH",
                f"/guilds/{self.guild_id}/members/{self.id}",
                json=payload,
                reason=reason
            )
        elif self_payload:
            r = await self._state.query(
                "PATCH",
                f"/guilds/{self.guild_id}/members/@me",
                json=self_payload,
                reason=reason
            )
        else:
            raise ValueError("No parameters to edit were provided.")

        return self._state.bot.create_member_from_data(r.response, guild=self.guild)

    async def add_roles(
        self,
        *roles: PartialRole | int,
        reason: str | None = None
    ) -> None:
        """
        Add roles to someone.

        Parameters
        ----------
        *roles
            Roles to add to the member
        reason
            The reason for adding the roles
        """
        for role in roles:
            if isinstance(role, PartialRole):
                role = role.id

            await self._state.query(
                "PUT",
                f"/guilds/{self.guild_id}/members/{self.id}/roles/{int(role)}",
                res_method="text",
                reason=reason
            )

    async def remove_roles(
        self,
        *roles: PartialRole | int,
        reason: str | None = None
    ) -> None:
        """
        Remove roles from someone.

        Parameters
        ----------
        *roles
            Roles to remove from the member
        reason
            The reason for removing the roles
        """
        for role in roles:
            if isinstance(role, PartialRole):
                role = role.id

            await self._state.query(
                "DELETE",
                f"/guilds/{self.guild_id}/members/{self.id}/roles/{int(role)}",
                res_method="text",
                reason=reason
            )

    @property
    def mention(self) -> str:
        """ The mention of the member. """
        return f"<@!{self.id}>"


class _MemberExtra(NamedTuple):
    """ Raw values for the fields most members don't have set at all. """
    avatar: str | None
    banner: str | None
    avatar_decoration: dict | None
    name_style: dict | None
    nameplate: dict | None


class Member(PartialMember):
    """ Represents a member of a guild. """

    __slots__ = (
        "_extra",
        "_raw_flags",
        "_raw_permissions",
        "_raw_timestamps",
        "_user",
        "nick",
        "pending",
        "role_ids",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        guild: Guild | PartialGuild,
        data: dict
    ):
        real_user = state.bot.create_user_from_data(data["user"])

        super().__init__(
            state=state,
            id=real_user.id,
            guild_id=guild.id,
        )

        self._user: User = real_user

        self._raw_permissions: int | None = utils.get_int(data, "permissions")

        self.role_ids: tuple[int, ...] = state.cache.intern_role_ids(guild.id, data["roles"])
        """ The role IDs of the member. """

        self._raw_flags: int = data["flags"]

        self.pending: bool = data.get("pending", False)
        """ Whether the member is pending or not. """

        self.nick: str | None = data.get("nick")
        """ The nickname of the member, if available. """

        self._from_data(data)

    def __repr__(self) -> str:
        return (
            f"<Member id={self.id} name='{self.name}' "
            f"global_name='{self._user.global_name}'>"
        )

    def __str__(self) -> str:
        return str(self._user)

    def _from_data(self, data: dict) -> None:
        get = data.get  # Tiny speed boost by defining somehow

        self._raw_timestamps: int = utils.pack_timestamps(
            get("joined_at") or None,
            get("premium_since") or None,
            get("communication_disabled_until") or None
        )

        # Checked as a plain tuple first, most members have none of these
        extra = (
            get("avatar"),
            get("banner"),
            get("avatar_decoration_data"),
            get("display_name_styles"),
            (get("collectibles") or _NO_COLLECTIBLES).get("nameplate"),
        )
        self._extra: _MemberExtra | None = _MemberExtra._make(extra) if any(extra) else None

    def _update_from_data(self, data: dict) -> None:
        """
        Refreshes the member in place from new data, used when a cached member is updated.

        Parameters
        ----------
        data
            The raw member data, including the user
        """
        self._user = self._state.bot.create_user_from_data(data["user"])
        self._raw_permissions = utils.get_int(data, "permissions")
        self.role_ids = self._state.cache.intern_role_ids(self.guild_id, data["roles"])
        self._raw_flags = data["flags"]
        self.pending = data.get("pending", False)
        self.nick = data.get("nick")
        self._from_data(data)

    @property
    def flags(self) -> GuildMemberFlags:
        """ The flags of the member. """
        return GuildMemberFlags(self._raw_flags)

    @property
    def avatar(self) -> Asset | None:
        """ The avatar of the member, if available. """
        avatar = self._extra.avatar if self._extra else None
        if not avatar:
            return None
        return Asset._from_guild_avatar(
            self._state, self.guild_id, self.id, avatar
        )

    @property
    def banner(self) -> Asset | None:
        """ The banner of the member, if available. """
        banner = self._extra.banner if self._extra else None
        if not banner:
            return None
        return Asset._from_guild_banner(
            self._state, self.guild_id, self.id, banner
        )

    @property
    def avatar_decoration(self) -> AvatarDecoration | None:
        """ The avatar decoration of the member, if available. """
        avatar_decoration = self._extra.avatar_decoration if self._extra else None
        if not avatar_decoration:
            return None
        return AvatarDecoration(self._state, avatar_decoration)

    @property
    def joined_at(self) -> datetime | None:
        """ The time the member joined the guild, if None, Discord failed to provide data. """
        return utils.unpack_timestamp(self._raw_timestamps, 0)

    @joined_at.setter
    def joined_at(self, value: datetime | None) -> None:
        self._raw_timestamps = utils.repack_timestamp(self._raw_timestamps, 0, value)

    @property
    def premium_since(self) -> datetime | None:
        """ The time the member started boosting the guild, if available. """
        return utils.unpack_timestamp(self._raw_timestamps, 1)

    @property
    def communication_disabled_until(self) -> datetime | None:
        """ The time until the member is communication disabled (timeout). """
        return utils.unpack_timestamp(self._raw_timestamps, 2)

    @property
    def name_style(self) -> DisplayNameStyles | None:
        """ The display name style of the member, if any. """
        name_style = self._extra.name_style if self._extra else None
        if not name_style:
            return None
        return DisplayNameStyles(data=name_style)

    @property
    def nameplate(self) -> Nameplate | None:
        """ The nameplate of the member, if available. """
        nameplate = self._extra.nameplate if self._extra else None
        if not nameplate:
            return None
        return Nameplate(state=self._state, data=nameplate)

    @property
    def roles(self) -> list[Role | PartialRole]:
        """ The roles of the member. """
        guild = self.guild
        return [
            guild.get_role(r_id) or
            self._state.bot.get_partial_role(r_id, guild_id=guild.id)
            for r_id in self.role_ids
        ]

    def is_default_avatar(self) -> bool:
        """ Alias for `User.is_default_avatar()`. """
        return self._user.is_default_avatar()

    def get_role(
        self,
        role: Snowflake | int
    ) -> PartialRole | None:
        """
        Get a role from the member.

        Parameters
        ----------
        role
            The role to get. Can either be a role object or the Role ID

        Returns
        -------
            The role if found, else None
        """
        if (role_id := int(role)) not in self.role_ids:
            return None

        guild = self.guild
        return guild.get_role(role_id) or self._state.bot.get_partial_role(role_id, guild_id=guild.id)

    def is_timed_out(self) -> bool:
        """ Returns whether the member is timed out or not. """
        if self.communication_disabled_until is None:
            return False
        return utils.utcnow() < self.communication_disabled_until

    @property
    def guild_permissions(self) -> Permissions:
        """
        The guild permissions of the member.

        This is only available if you are using gateway with guild cache.
        """
        guild = self.guild
        if getattr(guild, "owner_id", None) == self.id:
            return Permissions.all()

        base = Permissions.none()

        for r_id in self.role_ids:
            g_role = guild.get_role(r_id)
            if isinstance(g_role, Role):
                base |= g_role.permissions

        if Permissions.administrator in base:
            return Permissions.all()

        if self.is_timed_out():
            timeout_perm = (
                Permissions.view_channel |
                Permissions.read_message_history
            )

            if Permissions.view_channel not in base:
                timeout_perm &= ~Permissions.view_channel
            if Permissions.read_message_history not in base:
                timeout_perm &= ~Permissions.read_message_history

            base = timeout_perm

        return base

    @property
    def resolved_permissions(self) -> Permissions:
        """
        `Permissions` Returns permissions from an interaction.

        Will always be `Permissions.none()` if used in `Member.fetch()`
        """
        if self._raw_permissions is None:
            return Permissions(0)
        return Permissions(self._raw_permissions)

    def has_permissions(self, *args: str) -> bool:
        """
        Check if a member has a permission.

        Will be False if used in `Member.fetch()` every time

        Parameters
        ----------
        *args
            Permissions to check

        Returns
        -------
            Whether the member has the permission(s)
        """
        resolved = self.resolved_permissions
        if Permissions.administrator in resolved:
            return True

        return Permissions.from_names(*args) in resolved

    @property
    def name(self) -> str:
        """ The username of the member. """
        return self._user.name

    @property
    def bot(self) -> bool:
        """ Whether the member is a bot. """
        return self._user.bot

    @property
    def system(self) -> bool:
        """ Whether the member is a system user. """
        return self._user.system

    @property
    def discriminator(self) -> str | None:
        """ Gives the discriminator of the member if available. """
        return self._user.discriminator

    @property
    def public_flags(self) -> UserFlags:
        """ The public flags of the member. """
        return self._user.public_flags or UserFlags(0)

    @property
    def display_avatar_decoration(self) -> AvatarDecoration | None:
        """ The display avatar decoration of the member. """
        return self.avatar_decoration or self._user.avatar_decoration

    @property
    def global_avatar_decoration(self) -> AvatarDecoration | None:
        """ Shortcut for `User.avatar_decoration`. """
        return self._user.avatar_decoration

    @property
    def global_name(self) -> str | None:
        """ Gives the global display name of a member if available. """
        return self._user.global_name

    @property
    def primary_guild(self) -> PrimaryGuild | None:
        """ The primary guild of the member, if available. Shortcut for `User.primary_guild`. """
        return self._user.primary_guild

    @property
    def global_avatar(self) -> Asset | None:
        """ Shortcut for `User.avatar`. """
        return self._user.avatar

    @property
    def global_banner(self) -> Asset | None:
        """ Shortcut for `User.banner`. """
        return self._user.banner

    @property
    def global_nameplate(self) -> Nameplate | None:
        """ Shortcut for `User.nameplate`. """
        return self._user.nameplate

    @property
    def display_name(self) -> str:
        """ The display name of the member. """
        return self.nick or self.global_name or self.name

    @property
    def display_name_style(self) -> DisplayNameStyles | None:
        """ The currently displayed name style of the member. """
        return self.name_style or self._user.name_style

    @property
    def display_nameplate(self) -> Nameplate | None:
        """ The currently displayed nameplate of the member. """
        return self.nameplate or self.global_nameplate

    @property
    def display_banner(self) -> Asset | None:
        """ The display banner of the member. """
        return (
            self.banner or
            self.global_banner
        )

    @property
    def display_avatar(self) -> Asset:
        """ The display avatar of the member. """
        return (
            self.avatar or
            self.global_avatar or
            self.default_avatar
        )

    @property
    def top_role(self) -> PartialRole | Role | None:
        """
        The top role of the member.

        Only usable if you are using gateway and caching
        """
        guild = self.guild
        if not isinstance(guild, Guild):
            return None
        return guild.get_member_top_role(self)


class PartialThreadMember(PartialMember):
    """ Represents a partial thread member object. """

    __slots__ = (
        "flags",
        "join_timestamp",
        "thread_id",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict,
        guild_id: int,
    ) -> None:
        super().__init__(
            state=state,
            id=int(data["user_id"]),
            guild_id=guild_id,
        )
        self.thread_id: int = int(data["id"])
        """ The ID of the thread the member is in. """

        self.join_timestamp: datetime = utils.parse_time(data["join_timestamp"])
        """ The time the member joined the thread. """

        self.flags: int = data["flags"]
        """ The flags of the member in the thread. """

    @property
    def thread(self) -> "PartialChannel | Thread":
        """ The thread the member is in. """
        return (
            self.guild.get_channel(self.thread_id) or
            self.guild.get_partial_channel(self.thread_id)
        )


class ThreadMember(Member):
    """ Represents a member of a thread. """

    __slots__ = (
        "_thread_flags",
        "join_timestamp",
        "thread_id",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        guild: "PartialGuild",
        data: dict
    ) -> None:
        super().__init__(
            state=state,
            guild=guild,
            data=data["member"]
        )

        self.thread_id: int = int(data["id"])
        """ The ID of the thread the member is in. """

        self.join_timestamp: datetime = utils.parse_time(data["join_timestamp"])
        """ The time the member joined the thread. """

        self._thread_flags: int = data["flags"]

    @property
    def flags(self) -> int:  # ty: ignore[incompatible-property-override]
        """ The flags of the member in the thread. """
        return self._thread_flags

    @property
    def thread(self) -> "PartialChannel | Thread":
        """ The thread the member is in. """
        return (
            self.guild.get_channel(self.thread_id) or
            self.guild.get_partial_channel(self.thread_id)
        )
