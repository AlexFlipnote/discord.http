import asyncio
import sys

from base64 import b64encode
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, NamedTuple, ClassVar, Literal, Any, get_args

from . import utils
from .asset import Asset
from .automod import (
    AutoModRule, PartialAutoModRule,
    AutoModRuleAction, AutoModRuleTriggers
)
from .colour import Colour, Color
from .enums import (
    ChannelType, VerificationLevel,
    DefaultNotificationLevel, ContentFilterLevel,
    ScheduledEventEntityType, PrivacyLevelType,
    ScheduledEventStatusType, VideoQualityType, AuditLogType,
    AutoModRuleEventType, AutoModRuleTriggerType, AutoModRulePresetType,
    NSFWLevel, PremiumTier, MFALevel,
    ScheduledEventRecurrenceFrequency, ScheduledEventRecurrenceWeekday,
    ScheduledEventRecurrenceMonth, OnboardingMode, OnboardingPromptType
)
from .channel import BaseChannel, PartialChannel
from .emoji import Emoji, PartialEmoji, EmojiParser
from .file import File
from .flags import Permissions, SystemChannelFlags, PermissionOverwrite
from .utils import Snowflake
from .role import Role, PartialRole
from .message import Message
from .soundboard import SoundboardSound, PartialSoundboardSound
from .sticker import Sticker, PartialSticker
from .voice import VoiceState, PartialVoiceState
from .webhook import Webhook

if TYPE_CHECKING:
    from .audit import AuditLogEntry
    from .channel import (
        TextChannel, VoiceChannel,
        CategoryChannel, PublicThread,
        VoiceRegion, StageChannel, PrivateThread
    )
    from .http import DiscordAPI, HTTPResponse
    from .integrations import Integration
    from .invite import Invite
    from .member import PartialMember, Member
    from .user import User

MISSING = utils.MISSING

__all__ = (
    "BanEntry",
    "Guild",
    "GuildChannelPosition",
    "GuildIncidentsData",
    "GuildOnboarding",
    "GuildPreview",
    "GuildTemplate",
    "GuildVanityURL",
    "GuildWidget",
    "GuildWidgetChannel",
    "GuildWidgetMember",
    "GuildWidgetSettings",
    "OnboardingPrompt",
    "OnboardingPromptOption",
    "PartialGuild",
    "PartialGuildTemplate",
    "PartialScheduledEvent",
    "ScheduledEvent",
    "ScheduledEventRecurrenceRule",
    "ScheduledEventRecurrenceRuleNWeekday",
    "WelcomeScreen",
    "WelcomeScreenChannel",
)

SearchSortByType = Literal["timestamp", "relevance"]
SearchSortOrderType = Literal["asc", "desc"]
SearchAuthorType = Literal[
    "user", "bot", "webhook",
    "-user", "-bot", "-webhook"
]

SearchHasType = Literal[
    "image", "sound", "video", "file", "sticker", "embed", "link", "poll", "snapshot",
    "-image", "-sound", "-video", "-file", "-sticker", "-embed", "-link", "-poll", "-snapshot"
]

SearchEmbedType = Literal[
    "image", "video", "gif", "sound", "article"
]


def _by_id(objects: Iterable[Any]) -> dict[int, Any]:
    """ Key objects by their own ID, parsing it again from the payload would store every ID twice. """
    return {obj.id: obj for obj in objects}


@dataclass
class _GuildLimits:
    bitrate: int
    emojis: int
    filesize: int
    soundboards: int
    stickers: int


class BanEntry(NamedTuple):
    """ Represents a ban entry for a guild member. """
    user: "User"
    reason: str | None


class GuildIncidentsData(NamedTuple):
    """ Represents the security incident actions taken on a guild. """
    invites_disabled_until: datetime | None
    dms_disabled_until: datetime | None
    dm_spam_detected_at: datetime | None
    raid_detected_at: datetime | None

    @classmethod
    def _from_data(cls, data: dict) -> "GuildIncidentsData":
        return cls(
            invites_disabled_until=(
                utils.parse_time(data["invites_disabled_until"])
                if data.get("invites_disabled_until") else None
            ),
            dms_disabled_until=(
                utils.parse_time(data["dms_disabled_until"])
                if data.get("dms_disabled_until") else None
            ),
            dm_spam_detected_at=(
                utils.parse_time(data["dm_spam_detected_at"])
                if data.get("dm_spam_detected_at") else None
            ),
            raid_detected_at=(
                utils.parse_time(data["raid_detected_at"])
                if data.get("raid_detected_at") else None
            ),
        )


class GuildVanityURL(NamedTuple):
    """ Represents the vanity URL of a guild. """
    code: str | None
    uses: int


class GuildChannelPosition(NamedTuple):
    """ Represents a channel position change, used by `PartialGuild.edit_channel_positions`. """
    channel: Snowflake | int
    position: int | None = None
    parent_id: Snowflake | int | MISSING | None = MISSING
    lock_permissions: bool | None = None

    def to_dict(self) -> dict:
        """ Turns the channel position change into a payload for the API. """
        payload: dict[str, Any] = {
            "id": str(utils.normalize_entity_id(self.channel))
        }

        if self.position is not None:
            payload["position"] = int(self.position)

        if self.parent_id is not MISSING:
            payload["parent_id"] = (
                str(utils.normalize_entity_id(self.parent_id))
                if self.parent_id is not None else None
            )

        if self.lock_permissions is not None:
            payload["lock_permissions"] = bool(self.lock_permissions)

        return payload


class ScheduledEventRecurrenceRuleNWeekday(NamedTuple):
    """ Represents a specific weekday within a specific week for a scheduled event recurrence rule. """
    n: int
    day: ScheduledEventRecurrenceWeekday


class ScheduledEventRecurrenceRule(NamedTuple):
    """ Represents the recurrence rule of a scheduled event. """
    start: datetime
    frequency: ScheduledEventRecurrenceFrequency
    interval: int
    end: datetime | None = None
    by_weekday: list[ScheduledEventRecurrenceWeekday] | None = None
    by_n_weekday: list[ScheduledEventRecurrenceRuleNWeekday] | None = None
    by_month: list[ScheduledEventRecurrenceMonth] | None = None
    by_month_day: list[int] | None = None
    by_year_day: list[int] | None = None
    count: int | None = None

    @classmethod
    def _from_data(cls, data: dict) -> "ScheduledEventRecurrenceRule":
        return cls(
            start=utils.parse_time(data["start"]),
            frequency=ScheduledEventRecurrenceFrequency(data["frequency"]),
            interval=data["interval"],
            end=utils.parse_time(data["end"]) if data.get("end") else None,
            by_weekday=(
                [ScheduledEventRecurrenceWeekday(g) for g in data["by_weekday"]]
                if data.get("by_weekday") is not None else None
            ),
            by_n_weekday=(
                [
                    ScheduledEventRecurrenceRuleNWeekday(
                        n=g["n"],
                        day=ScheduledEventRecurrenceWeekday(g["day"])
                    )
                    for g in data["by_n_weekday"]
                ]
                if data.get("by_n_weekday") is not None else None
            ),
            by_month=(
                [ScheduledEventRecurrenceMonth(g) for g in data["by_month"]]
                if data.get("by_month") is not None else None
            ),
            by_month_day=data.get("by_month_day"),
            by_year_day=data.get("by_year_day"),
            count=data.get("count"),
        )

    def to_dict(self) -> dict:
        """
        Turns the recurrence rule into a payload for the API.

        Only the fields that can be set externally are included,
        as the rest are only ever provided by Discord.
        """
        payload: dict[str, Any] = {
            "start": utils.add_to_datetime(self.start).isoformat(),
            "frequency": int(self.frequency),
            "interval": self.interval,
        }

        if self.by_weekday is not None:
            payload["by_weekday"] = [int(g) for g in self.by_weekday]

        if self.by_n_weekday is not None:
            payload["by_n_weekday"] = [
                {"n": g.n, "day": int(g.day)}
                for g in self.by_n_weekday
            ]

        if self.by_month is not None:
            payload["by_month"] = [int(g) for g in self.by_month]

        if self.by_month_day is not None:
            payload["by_month_day"] = self.by_month_day

        return payload


class WelcomeScreenChannel:
    """ Represents a channel shown in a guild's welcome screen. """

    __slots__ = (
        "_state",
        "channel_id",
        "description",
        "emoji_id",
        "emoji_name",
        "guild_id",
    )

    def __init__(self, *, state: "DiscordAPI", guild_id: int, data: dict):
        self._state = state

        self.description: str = data["description"]
        """ The description shown next to the channel. """

        self.emoji_id: int | None = utils.get_int(data, "emoji_id")
        """ The ID of the custom emoji shown next to the channel, if any. """

        self.emoji_name: str | None = data.get("emoji_name")
        """ The unicode emoji shown next to the channel, if any. """

        self.guild_id: int = guild_id
        """ The guild_id that the welcome screen belongs to. """

        self._from_data(data=data)

    def __repr__(self) -> str:
        return f"<WelcomeScreenChannel channel={self.channel} description='{self.description}'>"

    def _from_data(self, data: dict) -> None:
        self.channel_id: int = int(data["channel_id"])

    @property
    def emoji(self) -> "PartialEmoji | None":
        """ The partial custom emoji shown next to the channel, if any. """
        if not self.emoji_id:
            return None

        return self._state.bot.get_partial_emoji(self.emoji_id, guild_id=self.guild_id)

    @property
    def channel(self) -> "PartialChannel":
        """ The channel shown in the welcome screen. """
        return self._state.bot.get_partial_channel(self.channel_id, guild_id=self.guild_id)

    def to_dict(self) -> dict:
        """ Returns a dict representation of the welcome screen channel. """
        return {
            "channel_id": str(self.channel_id),
            "description": self.description,
            "emoji_id": str(self.emoji_id) if self.emoji_id else None,
            "emoji_name": self.emoji_name,
        }


class WelcomeScreen:
    """ Represents a guild's welcome screen. """

    __slots__ = (
        "description",
        "welcome_channels",
    )

    def __init__(self, *, state: "DiscordAPI", guild_id: int, data: dict):
        self.description: str | None = data.get("description")
        """ The description of the welcome screen, if any. """

        self.welcome_channels: list[WelcomeScreenChannel] = [
            WelcomeScreenChannel(state=state, guild_id=guild_id, data=g)
            for g in data.get("welcome_channels", [])
        ]
        """ The channels shown in the welcome screen. """

    def __repr__(self) -> str:
        return f"<WelcomeScreen description='{self.description}'>"


class GuildWidgetSettings:
    """ Represents a guild's widget settings. """

    __slots__ = (
        "_state",
        "channel_id",
        "enabled",
        "guild_id",
    )

    def __init__(self, *, state: "DiscordAPI", guild_id: int, data: dict):
        self._state = state

        self.channel_id: int | None = None
        """ The ID of the channel the widget invite points to, if any. """

        self.enabled: bool = data["enabled"]
        """ Whether the widget is enabled. """

        self.guild_id: int = guild_id
        """ The ID of the guild this widget belongs to. """

        self._from_data(data)

    def __repr__(self) -> str:
        return f"<GuildWidgetSettings enabled={self.enabled} channel={self.channel}>"

    @property
    def channel(self) -> "PartialChannel | None":
        """ The channel the widget invite points to, if any. """
        if not self.channel_id:
            return None

        return self._state.bot.get_partial_channel(self.channel_id, guild_id=self.guild_id)

    def _from_data(self, data: dict) -> None:
        self.channel_id = utils.get_int(data, "channel_id")


class GuildWidgetChannel:
    """ Represents a channel shown in a guild's widget. """

    __slots__ = (
        "_state",
        "channel_id",
        "guild_id",
        "name",
        "position",
    )

    def __init__(self, *, state: "DiscordAPI", guild_id: int, data: dict):
        self._state = state

        self.name: str = data["name"]
        """ The name of the channel. """

        self.position: int = data["position"]
        """ The position of the channel. """

        self.guild_id: int = guild_id
        """ The guild_id of the widget. """

        self._from_data(data)

    def __repr__(self) -> str:
        return f"<GuildWidgetChannel channel={self.channel} name='{self.name}'>"

    @property
    def channel(self) -> "PartialChannel":
        """ The channel shown in the widget. """
        return self._state.bot.get_partial_channel(self.channel_id, guild_id=self.guild_id)

    def _from_data(self, data: dict) -> None:
        self.channel_id: int = int(data["id"])


class GuildWidgetMember(NamedTuple):
    """ Represents an anonymized member shown in a guild's widget. This does not correspond to a real user. """
    id: int
    username: str
    status: str
    avatar_url: str


class GuildWidget:
    """ Represents a guild's public widget. """

    __slots__ = (
        "channels",
        "id",
        "instant_invite",
        "members",
        "name",
        "presence_count",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        self.id: int = int(data["id"])
        """ The ID of the guild. """

        self.name: str = data["name"]
        """ The name of the guild. """

        self.instant_invite: str | None = data.get("instant_invite")
        """ The instant invite for the guild's widget channel, if any. """

        self.channels: list[GuildWidgetChannel] = [
            GuildWidgetChannel(state=state, guild_id=self.id, data=g)
            for g in data.get("channels", [])
        ]
        """ The voice/stage channels accessible by @everyone. """

        self.members: list[GuildWidgetMember] = [
            GuildWidgetMember(
                id=int(g["id"]),
                username=g["username"],
                status=g["status"],
                avatar_url=g["avatar_url"],
            )
            for g in data.get("members", [])
        ]
        """ The anonymized members currently visible in the widget (up to 100). """

        self.presence_count: int = data.get("presence_count", 0)
        """ The number of online members in the guild. """

    def __repr__(self) -> str:
        return f"<GuildWidget id={self.id} name='{self.name}'>"

    def __str__(self) -> str:
        return self.name


class GuildPreview(Snowflake):
    """ Represents a preview of a guild, including ones the bot may not be in. """

    __slots__ = (
        "_raw_discovery_splash",
        "_raw_icon",
        "_raw_splash",
        "_state",
        "approximate_member_count",
        "approximate_presence_count",
        "description",
        "emojis",
        "features",
        "name",
        "stickers",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(id=int(data["id"]))
        self._state = state

        self.name: str = data["name"]
        """ The name of the guild. """

        self._raw_icon: str | None = data.get("icon")
        self._raw_splash: str | None = data.get("splash")
        self._raw_discovery_splash: str | None = data.get("discovery_splash")

        self.features: list[str] = [sys.intern(f) for f in data.get("features", [])]
        """ The features of the guild. """

        self.approximate_member_count: int = data.get("approximate_member_count", 0)
        """ The approximate number of members in the guild. """

        self.approximate_presence_count: int = data.get("approximate_presence_count", 0)
        """ The approximate number of online members in the guild. """

        self.description: str | None = data.get("description")
        """ The description of the guild, if any. """

        guild_ref = state.bot.get_partial_guild(self.id)

        self.emojis: list[Emoji] = [
            state.bot.create_emoji_from_data(g, guild=guild_ref)
            for g in data.get("emojis", [])
        ]
        """ The custom emojis of the guild. """

        self.stickers: list[Sticker] = [
            state.bot.create_sticker_from_data(g, guild=guild_ref)
            for g in data.get("stickers", [])
        ]
        """ The custom stickers of the guild. """

    def __repr__(self) -> str:
        return f"<GuildPreview id={self.id} name='{self.name}'>"

    def __str__(self) -> str:
        return self.name

    @property
    def icon(self) -> Asset | None:
        """ The guild's icon. """
        if self._raw_icon is None:
            return None
        return Asset._from_guild_image(self._state, self.id, self._raw_icon, path="icons")

    @property
    def splash(self) -> Asset | None:
        """ The guild's invite splash. """
        if self._raw_splash is None:
            return None
        return Asset._from_guild_image(self._state, self.id, self._raw_splash, path="splashes")

    @property
    def discovery_splash(self) -> Asset | None:
        """ The guild's discovery splash. """
        if self._raw_discovery_splash is None:
            return None
        return Asset._from_guild_image(
            self._state, self.id, self._raw_discovery_splash, path="discovery-splashes"
        )


class OnboardingPromptOption(Snowflake):
    """ Represents an option within a guild onboarding prompt. """

    __slots__ = (
        "_state",
        "channel_ids",
        "description",
        "emoji",
        "role_ids",
        "title",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(id=int(data["id"]))
        self._state = state

        self.title: str = data["title"]
        """ The title of the option. """

        self.description: str | None = data.get("description")
        """ The description of the option, if any. """

        self.channel_ids: list[int] = [int(g) for g in data.get("channel_ids", [])]
        """ The channel IDs a member is added to when this option is selected. """

        self.role_ids: list[int] = [int(g) for g in data.get("role_ids", [])]
        """ The role IDs assigned to a member when this option is selected. """

        self.emoji: EmojiParser | None = None
        """ The emoji associated with the prompt option. """

        self._from_data(data)

    def __repr__(self) -> str:
        return f"<OnboardingPromptOption id={self.id} title='{self.title}'>"

    def __str__(self) -> str:
        return self.title

    def _from_data(self, data: dict) -> None:
        emoji = data.get("emoji") or {}

        if emoji_name := (data.get("emoji_name") or emoji.get("name")):
            self.emoji = EmojiParser.from_dict({
                "name": emoji_name,
                "id": utils.get_int(data, "emoji_id") or utils.get_int(emoji, "id"),
                "animated": bool(data.get("emoji_animated", emoji.get("animated", False)))
            })

    def to_dict(self) -> dict:
        """ Returns a dict representation of the option, for creating/editing. """
        payload: dict[str, Any] = {
            "title": self.title,
            "channel_ids": [str(g) for g in self.channel_ids],
            "role_ids": [str(g) for g in self.role_ids],
            "emoji_id": str(self.emoji.id) if self.emoji and self.emoji.id is not None else None,
            "emoji_name": self.emoji.name if self.emoji else None,
            "emoji_animated": self.emoji.animated if self.emoji else False
        }

        if self.id is not None:
            payload["id"] = str(self.id)
        if self.description is not None:
            payload["description"] = self.description

        return payload


class OnboardingPrompt(Snowflake):
    """ Represents a prompt within a guild's onboarding flow. """

    __slots__ = (
        "_state",
        "in_onboarding",
        "options",
        "required",
        "single_select",
        "title",
        "type",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(id=int(data["id"]))
        self._state = state

        self.title: str = data["title"]
        """ The title of the prompt. """

        self.options: list[OnboardingPromptOption] = [
            OnboardingPromptOption(state=self._state, data=g)
            for g in data.get("options", [])
        ]
        """ The options available within the prompt. """

        self.type: OnboardingPromptType = OnboardingPromptType(data.get("type", 0))
        """ The type of the prompt. """

        self.single_select: bool = data.get("single_select", True)
        """ Whether users are limited to selecting one option for the prompt. """

        self.required: bool = data.get("required", True)
        """ Whether the prompt is required before a user completes onboarding. """

        self.in_onboarding: bool = data.get("in_onboarding", True)
        """ Whether the prompt is present in the onboarding flow, rather than only the Channels & Roles tab. """

    def __repr__(self) -> str:
        return f"<OnboardingPrompt id={self.id} title='{self.title}'>"

    def __str__(self) -> str:
        return self.title

    def to_dict(self) -> dict:
        """ Returns a dict representation of the prompt, for creating/editing. """
        payload: dict[str, Any] = {
            "title": self.title,
            "options": [g.to_dict() for g in self.options],
            "type": int(self.type),
            "single_select": self.single_select,
            "required": self.required,
            "in_onboarding": self.in_onboarding,
        }

        if self.id is not None:
            payload["id"] = str(self.id)

        return payload


class GuildOnboarding:
    """ Represents a guild's onboarding configuration. """

    __slots__ = (
        "_state",
        "default_channel_ids",
        "enabled",
        "guild_id",
        "mode",
        "prompts",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        self._state = state

        self.guild_id: int = int(data["guild_id"])
        """ The ID of the guild this onboarding is part of. """

        self.prompts: list[OnboardingPrompt] = [
            OnboardingPrompt(state=self._state, data=g)
            for g in data.get("prompts", [])
        ]
        """ The prompts shown during onboarding and in the Channels & Roles tab. """

        self.default_channel_ids: list[int] = [
            int(g) for g in data.get("default_channel_ids", [])
        ]
        """ The channel IDs that members get opted into automatically. """

        self.enabled: bool = data.get("enabled", False)
        """ Whether onboarding is enabled in the guild. """

        self.mode: OnboardingMode = OnboardingMode(data.get("mode", 0))
        """ The constraint mode used for onboarding. """

    def __repr__(self) -> str:
        return f"<GuildOnboarding guild_id={self.guild_id} enabled={self.enabled}>"


class PartialGuildTemplate:
    """ Represents a partial guild template object. """

    __slots__ = ("_state", "code", "guild_id")

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        code: str,
        guild_id: int | None = None
    ):
        self._state = state

        self.code: str = code
        """ The code of the template. """

        self.guild_id: int | None = guild_id
        """ The ID of the guild the template belongs to, if known. """

    def __repr__(self) -> str:
        return f"<PartialGuildTemplate code='{self.code}'>"

    def __str__(self) -> str:
        return self.code

    async def fetch(self) -> "GuildTemplate":
        """ Fetches the guild template. """
        r = await self._state.query(
            "GET",
            f"/guilds/templates/{utils.quote_path(self.code)}"
        )

        return GuildTemplate(state=self._state, data=r.response)

    async def sync(self) -> "GuildTemplate":
        """ Syncs the template to the guild's current state. """
        if not self.guild_id:
            raise ValueError("Cannot sync a template without a guild_id")

        r = await self._state.query(
            "PUT",
            f"/guilds/{self.guild_id}/templates/{utils.quote_path(self.code)}"
        )

        return GuildTemplate(state=self._state, data=r.response)

    async def edit(
        self,
        *,
        name: str | MISSING | None = MISSING,
        description: str | MISSING | None = MISSING,
    ) -> "GuildTemplate":
        """
        Edits the template's metadata.

        Parameters
        ----------
        name
            New name of the template
        description
            New description of the template

        Returns
        -------
            The edited template
        """
        if not self.guild_id:
            raise ValueError("Cannot edit a template without a guild_id")

        payload = {}

        if name is not MISSING:
            payload["name"] = name
        if description is not MISSING:
            payload["description"] = description

        r = await self._state.query(
            "PATCH",
            f"/guilds/{self.guild_id}/templates/{utils.quote_path(self.code)}",
            json=payload
        )

        return GuildTemplate(state=self._state, data=r.response)

    async def delete(self) -> None:
        """ Deletes the template. """
        if not self.guild_id:
            raise ValueError("Cannot delete a template without a guild_id")

        await self._state.query(
            "DELETE",
            f"/guilds/{self.guild_id}/templates/{utils.quote_path(self.code)}",
            res_method="text"
        )


class GuildTemplate(PartialGuildTemplate):
    """ Represents a guild template object. """

    __slots__ = (
        "created_at",
        "creator",
        "creator_id",
        "description",
        "is_dirty",
        "name",
        "serialized_source_guild",
        "source_guild_id",
        "updated_at",
        "usage_count",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        super().__init__(
            state=state,
            code=data["code"],
            guild_id=int(data["source_guild_id"])
        )

        self.name: str = data["name"]
        """ The name of the template. """

        self.description: str | None = data.get("description")
        """ The description of the template, if any. """

        self.usage_count: int = data.get("usage_count", 0)
        """ The number of times this template has been used. """

        self.creator_id: int = int(data["creator_id"])
        """ The ID of the user who created the template. """

        self.source_guild_id: int = int(data["source_guild_id"])
        """ The ID of the guild this template is based on. """

        self.serialized_source_guild: dict = data.get("serialized_source_guild", {})
        """
        The raw guild snapshot this template contains.

        This is not a real `Guild` object, placeholder IDs in it are given as plain integers.
        """

        self.is_dirty: bool = bool(data.get("is_dirty"))
        """ Whether the template has unsynced changes. """

        self.created_at: datetime = utils.parse_time(data["created_at"])
        """ The time the template was created. """

        self.updated_at: datetime = utils.parse_time(data["updated_at"])
        """ The time the template was last synced to the source guild. """

        self.creator: "User" = self._state.bot.create_user_from_data(data["creator"])
        """ The user who created the template. """

    def __repr__(self) -> str:
        return f"<GuildTemplate code='{self.code}' name='{self.name}'>"

    def __str__(self) -> str:
        return self.name

    @property
    def source_guild(self) -> "Guild | PartialGuild":
        """ The guild this template is based on. """
        if cache := self._state.cache.get_guild(self.source_guild_id):
            return cache
        return self._state.bot.get_partial_guild(self.source_guild_id)


class PartialScheduledEvent(Snowflake):
    """ Represents a partial scheduled event in a guild. """
    __slots__ = ("_state", "guild_id",)

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        id: int,  # ruff: ignore[builtin-parameter-shadowing]
        guild_id: int
    ):
        super().__init__(id=int(id))
        self._state = state

        self.guild_id: int = guild_id
        """ The ID of the guild the scheduled event belongs to. """

    def __repr__(self) -> str:
        return f"<PartialScheduledEvent id={self.id}>"

    def __str__(self) -> str:
        return "PartialScheduledEvent"

    @property
    def guild(self) -> "Guild | PartialGuild":
        """ The guild object this event is in. """
        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    @property
    def url(self) -> str:
        """ The URL of the event. """
        return f"https://discord.com/events/{self.guild_id}/{self.id}"

    async def fetch(self) -> "ScheduledEvent":
        """ Fetches more information about the event. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.guild_id}/scheduled-events/{self.id}"
        )

        return ScheduledEvent(
            state=self._state,
            data=r.response
        )

    async def delete(self, *, reason: str | None = None) -> None:
        """ Delete the event (the bot must own the event). """
        await self._state.query(
            "DELETE",
            f"/guilds/{self.guild_id}/scheduled-events/{self.id}",
            res_method="text",
            reason=reason
        )

    async def edit(
        self,
        *,
        name: str | MISSING | None = MISSING,
        description: str | MISSING | None = MISSING,
        channel: "PartialChannel | int | MISSING | None" = MISSING,
        external_location: str | MISSING | None = MISSING,
        privacy_level: PrivacyLevelType | MISSING | None = MISSING,
        entity_type: ScheduledEventEntityType | MISSING | None = MISSING,
        status: ScheduledEventStatusType | MISSING | None = MISSING,
        start_time: datetime | timedelta | int | MISSING | None = MISSING,
        end_time: datetime | timedelta | int | MISSING | None = MISSING,
        image: File | bytes | MISSING | None = MISSING,
        recurrence_rule: "ScheduledEventRecurrenceRule | MISSING | None" = MISSING,
        reason: str | None = None
    ) -> "ScheduledEvent":
        """
        Edit the event.

        Parameters
        ----------
        name
            New name of the event
        description
            New description of the event
        channel
            New channel of the event
        external_location
            New external location of the event
        privacy_level
            New privacy level of the event
        entity_type
            New entity type of the event
        status
            New status of the event
        start_time
            New start time of the event
        end_time
            New end time of the event (only for external events)
        image
            New image of the event
        recurrence_rule
            New recurrence rule of the event, if any
        reason
            The reason for editing the event

        Returns
        -------
            The edited event

        Raises
        ------
        ValueError
            If the start_time is None
        """
        payload = {}

        if name is not MISSING:
            payload["name"] = name

        if description is not MISSING:
            payload["description"] = description

        if channel is not MISSING:
            payload["channel_id"] = str(int(channel)) if channel else None

        if external_location is not MISSING:
            if external_location is None:
                payload["entity_metadata"] = None
            else:
                payload["entity_metadata"] = {
                    "location": external_location
                }

        if privacy_level is not MISSING:
            payload["privacy_level"] = int(
                privacy_level or
                PrivacyLevelType.guild_only
            )

        if entity_type is not MISSING:
            payload["entity_type"] = int(
                entity_type or
                ScheduledEventEntityType.voice
            )

        if status is not MISSING:
            payload["status"] = int(
                status or
                ScheduledEventStatusType.scheduled
            )

        if start_time is not MISSING:
            if start_time is None:
                raise ValueError("start_time cannot be None")
            payload["scheduled_start_time"] = utils.add_to_datetime(start_time).isoformat()

        if end_time is not MISSING:
            if end_time is None:
                payload["scheduled_end_time"] = None
            else:
                payload["scheduled_end_time"] = utils.add_to_datetime(end_time).isoformat()

        if image is not MISSING:
            if image is None:
                payload["image"] = None
            else:
                payload["image"] = utils.bytes_to_base64(image)

        if recurrence_rule is not MISSING:
            payload["recurrence_rule"] = (
                recurrence_rule.to_dict()
                if recurrence_rule else None
            )

        r = await self._state.query(
            "PATCH",
            f"/guilds/{self.guild_id}/scheduled-events/{self.id}",
            json=payload,
            reason=reason
        )

        return ScheduledEvent(
            state=self._state,
            data=r.response,
        )

    async def fetch_users(
        self,
        *,
        limit: int = 100,
        with_member: bool = False,
        before: "datetime | Snowflake | int | None" = None,
        after: "datetime | Snowflake | int | None" = None,
    ) -> list["User | Member"]:
        """
        Fetches the users interested in the event.

        Parameters
        ----------
        limit
            The maximum amount of users to fetch (1-100)
        with_member
            Whether to include guild member data for each user, if available
        before
            Consider only users before given user ID
        after
            Consider only users after given user ID

        Returns
        -------
            The users interested in the event
        """
        params: dict[str, int | str] = {"limit": limit}

        if with_member:
            params["with_member"] = "true"
        if before is not None:
            params["before"] = str(utils.normalize_entity_id(before))
        if after is not None:
            params["after"] = str(utils.normalize_entity_id(after))

        r = await self._state.query(
            "GET",
            f"/guilds/{self.guild_id}/scheduled-events/{self.id}/users",
            params=params
        )

        guild = self.guild
        results = []

        for g in r.response:
            user = self._state.bot.create_user_from_data(g["user"])

            member = None
            if g.get("member"):
                member_data = g["member"]
                member_data["user"] = g["user"]
                member = self._state.bot.create_member_from_data(
                    member_data, guild=guild
                )

            results.append(member or user)

        return results


class ScheduledEvent(PartialScheduledEvent):
    """ Represents a scheduled event in a guild. """
    __slots__ = (
        "channel_id",
        "creator",
        "description",
        "end_time",
        "entity_type",
        "image",
        "name",
        "privacy_level",
        "recurrence_rule",
        "start_time",
        "status",
        "user_count",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict
    ):
        super().__init__(
            state=state,
            id=int(data["id"]),
            guild_id=int(data["guild_id"])
        )

        self.name: str = data["name"]
        """ The name of the scheduled event. """

        self.description: str | None = data.get("description")
        """ The description of the scheduled event. """

        self.user_count: int | None = utils.get_int(data, "user_count")
        """ The number of users interested in the event (only for guild events). """

        self.privacy_level: PrivacyLevelType = PrivacyLevelType(data["privacy_level"])
        """ The privacy level of the event. """

        self.status: ScheduledEventStatusType = ScheduledEventStatusType(data["status"])
        """ The status of the event. """

        self.entity_type: ScheduledEventEntityType = ScheduledEventEntityType(data["entity_type"])
        """ The entity type of the event. """

        self.channel_id: int | None = None
        """ The ID of the channel the event is in, if applicable. """

        self.creator: "User | None" = None
        """ The creator of the event, if applicable. """

        self.start_time: datetime = utils.parse_time(data["scheduled_start_time"])
        """ The time the event starts at. """

        self.end_time: datetime | None = None
        """ The time the event ends at, if applicable. """

        self.recurrence_rule: ScheduledEventRecurrenceRule | None = None
        """ The recurrence rule of the event, if any. """

        self.image: Asset | None = data.get("image")
        """ The cover image of the event, if any. """

        self._from_data(data)

    def __repr__(self) -> str:
        return f"<ScheduledEvent id={self.id} name='{self.name}'>"

    def __str__(self) -> str:
        return self.name

    @property
    def channel(self) -> "PartialChannel | None":
        """ The channel the event is in, if applicable. """
        if not self.channel_id:
            return None

        return self._state.bot.get_partial_channel(self.channel_id, guild_id=self.guild_id)

    def _from_data(self, data: dict) -> None:
        if image := data.get("image"):
            self.image = Asset._from_scheduled_event_cover_image(
                self._state, self.id, image
            )

        if creator := data.get("creator"):
            self.creator = self._state.bot.create_user_from_data(creator)

        if scheduled_end_time := data.get("scheduled_end_time"):
            self.end_time = utils.parse_time(scheduled_end_time)

        if channel_id := data.get("channel_id"):
            self.channel_id = int(channel_id)

        if recurrence_rule := data.get("recurrence_rule"):
            self.recurrence_rule = ScheduledEventRecurrenceRule._from_data(recurrence_rule)


class PartialGuild(Snowflake):
    """ Represents a partial guild object. """

    __slots__ = (
        "_cache_channels",
        "_cache_emojis",
        "_cache_members",
        "_cache_roles",
        "_cache_soundboard_sounds",
        "_cache_stickers",
        "_cache_threads",
        "_cache_voice_states",
        "_state",
        "member_count",
        "unavailable",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        id: int  # ruff: ignore[builtin-parameter-shadowing]
    ):
        super().__init__(id=int(id))
        self._state = state

        self.unavailable: bool = False
        """
        Whether the guild is unavailable or not.
        This can be true during outages or when the bot is not a member of the guild.
        """

        self.member_count: int | None = None
        """ The number of members in the guild, if available. """

        self._cache_members: dict[int, "Member | PartialMember"] = {}
        self._cache_channels: dict[int, "BaseChannel | PartialChannel"] = {}
        self._cache_threads: dict[int, "PublicThread | PrivateThread | PartialChannel"] = {}
        self._cache_roles: dict[int, "Role | PartialRole"] = {}
        self._cache_emojis: dict[int, "Emoji | PartialEmoji"] = {}
        self._cache_soundboard_sounds: dict[int, "SoundboardSound | PartialSoundboardSound"] = {}
        self._cache_stickers: dict[int, "Sticker | PartialSticker"] = {}
        self._cache_voice_states: dict[int, "VoiceState | PartialVoiceState"] = {}

    def __repr__(self) -> str:
        return f"<PartialGuild id={self.id}>"

    def __str__(self) -> str:
        return "PartialGuild"

    def _populate_internal_cache(self, data: dict) -> None:
        if (flags := self._state.bot._gateway_cache) is None:
            return

        from .gateway.flags import GatewayCacheFlags  # Circular import
        guild_id = self.id

        if "channels" in data:
            if GatewayCacheFlags.channels in flags:
                self._cache_channels = _by_id(
                    BaseChannel.from_dict(
                        state=self._state,
                        data=g,
                        guild_id=guild_id
                    )
                    for g in data["channels"]
                )
            elif GatewayCacheFlags.partial_channels in flags:
                self._cache_channels = _by_id(
                    self._state.bot.get_partial_channel(
                        int(g["id"]),
                        guild_id=guild_id,
                        parent_id=utils.get_int(g, "parent_id")
                    )
                    for g in data["channels"]
                )

        if "members" in data:
            if GatewayCacheFlags.members in flags:
                create_member = self._state.bot.create_member_from_data
                self._cache_members = {}
                for g in data["members"]:
                    member = create_member(g, guild=self)
                    self._cache_members[member.id] = member
            elif GatewayCacheFlags.partial_members in flags:
                self._cache_members = _by_id(
                    self._state.bot.get_partial_member(
                        g["user"]["id"],
                        guild_id=guild_id
                    )
                    for g in data["members"]
                )
            else:
                # Still cache the only member which is the bot
                cache = self._state.bot.cache
                self._cache_members = {}
                for g in data["members"]:
                    if int(g["user"]["id"]) != self._state.bot.user.id:
                        continue
                    member = self._state.bot.create_member_from_data(g, guild=self)
                    cache._dedupe_user(member)
                    self._cache_members[member.id] = member

        if GatewayCacheFlags.presences in flags and (presences := data.get("presences")):
            self._state.bot.cache._apply_presences(self._cache_members, presences)

        if "roles" in data:
            if GatewayCacheFlags.roles in flags:
                self._cache_roles = _by_id(
                    self._state.bot.create_role_from_data(g, guild=self)
                    for g in data["roles"]
                )
            elif GatewayCacheFlags.partial_roles in flags:
                self._cache_roles = _by_id(
                    self._state.bot.get_partial_role(
                        int(g["id"]), guild_id
                    )
                    for g in data["roles"]
                )
            else:
                self._cache_roles = {}

        if "emojis" in data:
            if GatewayCacheFlags.emojis in flags:
                self._cache_emojis = _by_id(
                    self._state.bot.create_emoji_from_data(g, guild=self)
                    for g in data["emojis"]
                )
            elif GatewayCacheFlags.partial_emojis in flags:
                self._cache_emojis = _by_id(
                    self._state.bot.get_partial_emoji(
                        int(g["id"]), guild_id=guild_id
                    )
                    for g in data["emojis"]
                )
            else:
                self._cache_emojis = {}

        if "stickers" in data:
            if GatewayCacheFlags.stickers in flags:
                self._cache_stickers = _by_id(
                    self._state.bot.create_sticker_from_data(g, guild=self)
                    for g in data["stickers"]
                )
            elif GatewayCacheFlags.partial_stickers in flags:
                self._cache_stickers = _by_id(
                    self._state.bot.get_partial_sticker(
                        int(g["id"]), guild_id=guild_id
                    )
                    for g in data["stickers"]
                )
            else:
                self._cache_stickers = {}

        if "threads" in data:
            if GatewayCacheFlags.threads in flags:
                self._cache_threads = _by_id(
                    BaseChannel.from_dict(
                        state=self._state,
                        data=g,
                        guild_id=guild_id
                    )
                    for g in data["threads"]
                )
            elif GatewayCacheFlags.partial_threads in flags:
                self._cache_threads = _by_id(
                    self._state.bot.get_partial_channel(
                        int(g["id"]),
                        guild_id=guild_id,
                        parent_id=utils.get_int(g, "parent_id")
                    )
                    for g in data["threads"]
                )
            else:
                self._cache_threads = {}

        if "voice_states" in data:
            if GatewayCacheFlags.voice_states in flags:
                self._cache_voice_states = _by_id(
                    VoiceState(
                        state=self._state,
                        data=g,
                        guild_id=guild_id
                    )
                    for g in data["voice_states"]
                )

                if GatewayCacheFlags.members in flags:
                    from .member import Member  # Circular import
                    for user_id, vs in self._cache_voice_states.items():
                        if (
                            isinstance(vs, VoiceState) and
                            isinstance(self._cache_members.get(user_id), Member)
                        ):
                            vs._member_data = None

            elif GatewayCacheFlags.partial_voice_states in flags:
                self._cache_voice_states = _by_id(
                    self._state.bot.get_partial_voice_state(
                        int(g["user_id"]),
                        guild_id=guild_id,
                        channel_id=int(g["channel_id"])
                    )
                    for g in data["voice_states"]
                )
            else:
                self._cache_voice_states = {}

    @property
    def large(self) -> bool:
        """ Whether the guild is considered large. """
        if self.member_count is not None:
            return self.member_count >= 250
        return len(self._cache_members) >= 250

    @property
    def chunked(self) -> bool:
        """ Whether the guild is chunked or not. """
        if (count := self.member_count) is None:
            return False
        return count == len(self._cache_members)

    @property
    def me(self) -> "Member | PartialMember | None":
        """
        The bot's member object.

        Only useable if you are using gateway and caching
        """
        if member := self.get_member(self._state.bot.user.id):
            return member

        return self.get_partial_member(self._state.bot.user.id)

    def get_member(self, member_id: int) -> "Member | PartialMember | None":
        """
        Returns the member from cache if it exists.

        Parameters
        ----------
        member_id
            The ID of the member to get.

        Returns
        -------
            The member with the given ID, if it exists.
        """
        return self._cache_members.get(member_id, None)

    def get_channel(self, channel_id: int) -> "BaseChannel | PartialChannel | None":
        """
        Returns the channel from cache if it exists.

        Parameters
        ----------
        channel_id
            The ID of the channel to get.

        Returns
        -------
            The channel with the given ID, if it exists.
        """
        return self._cache_channels.get(channel_id, None)

    def get_thread(self, thread_id: int) -> "BaseChannel | PartialChannel | None":
        """
        Returns the thread from cache if it exists.

        Parameters
        ----------
        thread_id
            The ID of the thread to get.

        Returns
        -------
            The thread with the given ID, if it exists.
        """
        return self._cache_threads.get(thread_id, None)

    def get_voice_states(self) -> list["VoiceState | PartialVoiceState"]:
        """ Returns the voice state of the guild. """
        return list(self._cache_voice_states.values())

    def get_channel_voice_states(
        self,
        channel_id: int
    ) -> list["VoiceState | PartialVoiceState"]:
        """
        Returns the voice state of a channel.

        Parameters
        ----------
        channel_id
            The ID of the channel to get the voice state of.

        Returns
        -------
            The voice state of the channel
        """
        return [
            state
            for state in self._cache_voice_states.values()
            if state.channel_id == channel_id
        ]

    def get_member_voice_state(
        self,
        member_id: int
    ) -> "VoiceState | PartialVoiceState | None":
        """
        Returns the voice state of a member from cache if it exists.

        Parameters
        ----------
        member_id
            The ID of the member to get the voice state of.

        Returns
        -------
            The voice state of the member, if it exists.
        """
        return self._cache_voice_states.get(member_id, None)

    def get_role(self, role_id: int) -> "Role | PartialRole | None":
        """
        Returns the role from cache if it exists.

        Parameters
        ----------
        role_id
            The ID of the role to get.

        Returns
        -------
            The role with the given ID, if it exists.
        """
        return self._cache_roles.get(role_id, None)

    def get_soundboard_sound(
        self,
        sound_id: int
    ) -> "SoundboardSound | PartialSoundboardSound | None":
        """
        Returns the soundboard sound from cache if it exists.

        Parameters
        ----------
        sound_id
            The ID of the soundboard sound to get.

        Returns
        -------
            The soundboard sound with the given ID, if it exists.
        """
        return self._cache_soundboard_sounds.get(sound_id, None)

    @property
    def members(self) -> list["Member | PartialMember"]:
        """ A list of all the members in the guild if they are cached. """
        return list(self._cache_members.values())

    @property
    def channels(self) -> list["BaseChannel | PartialChannel"]:
        """ A list of all the channels in the guild if they are cached. """
        return list(self._cache_channels.values())

    @property
    def threads(self) -> list["BaseChannel | PartialChannel"]:
        """ A list of all the threads in the guild if they are cached. """
        return list(self._cache_threads.values())

    @property
    def roles(self) -> list["Role | PartialRole"]:
        """ A list of all the roles in the guild if they are cached or if the guild was fetched. """
        return list(self._cache_roles.values())

    @property
    def emojis(self) -> list["Emoji | PartialEmoji"]:
        """ A list of all the emojis in the guild if they are cached. """
        return list(self._cache_emojis.values())

    @property
    def soundboard_sounds(self) -> list["SoundboardSound | PartialSoundboardSound"]:
        """ A list of all the soundboard sounds in the guild if they are cached. """
        return list(self._cache_soundboard_sounds.values())

    @property
    def stickers(self) -> list["Sticker | PartialSticker"]:
        """ A list of all the stickers in the guild if they are cached. """
        return list(self._cache_stickers.values())

    @property
    def text_channels(self) -> list["TextChannel"]:
        """ A list of all the text channels in the guild if they are cached. """
        from .channel import TextChannel  # Circular import

        return [
            channel
            for channel in self._cache_channels.values()
            if isinstance(channel, TextChannel) and (
                channel.type == ChannelType.guild_text or
                channel.type == ChannelType.guild_news
            )
        ]

    @property
    def voice_channels(self) -> list["VoiceChannel"]:
        """ A list of all the voice channels in the guild if they are cached. """
        from .channel import VoiceChannel  # Circular import

        return [
            channel
            for channel in self._cache_channels.values()
            if isinstance(channel, VoiceChannel) and channel.type == ChannelType.guild_voice
        ]

    @property
    def categories(self) -> list["CategoryChannel"]:
        """ A list of all the category channels in the guild if they are cached. """
        from .channel import CategoryChannel  # Circular import

        return [
            channel
            for channel in self._cache_channels.values()
            if isinstance(channel, CategoryChannel) and channel.type == ChannelType.guild_category
        ]

    @property
    def default_role(self) -> PartialRole:
        """ The default role, but as a partial role object. """
        return self._state.bot.get_partial_role(self.id, self.id)

    async def leave(self) -> None:
        """ Leave the guild. """
        await self._state.query(
            "DELETE",
            f"/users/@me/guilds/{self.id}",
            res_method="text"
        )

    async def fetch(self, *, with_counts: bool = False) -> "Guild":
        """
        Fetches more information about the guild.

        Parameters
        ----------
        with_counts
            Whether to include `approximate_member_count` and `approximate_presence_count` or not

        Returns
        -------
            The guild object
        """
        params = {}
        if with_counts:
            params["with_counts"] = "true"

        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}",
            params=params
        )

        return self._state.bot.create_guild_from_data(r.response)

    async def fetch_preview(self) -> "GuildPreview":
        """ Fetches a preview of the guild, including for guilds the bot may not be in if discoverable. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/preview"
        )

        return GuildPreview(state=self._state, data=r.response)

    async def edit_incident_actions(
        self,
        *,
        invites_disabled_until: datetime | timedelta | int | MISSING | None = MISSING,
        dms_disabled_until: datetime | timedelta | int | MISSING | None = MISSING,
    ) -> "GuildIncidentsData":
        """
        Edits the guild's security incident actions.

        Requires the `MANAGE_GUILD` permission.

        Parameters
        ----------
        invites_disabled_until
            When invites should be re-enabled, or `None` to re-enable them immediately.
            Can only be up to 24 hours in the future.
        dms_disabled_until
            When direct messages should be re-enabled, or `None` to re-enable them immediately.
            Can only be up to 24 hours in the future.

        Returns
        -------
            The updated security incident actions
        """
        payload: dict[str, Any] = {}

        if invites_disabled_until is not MISSING:
            payload["invites_disabled_until"] = (
                utils.add_to_datetime(invites_disabled_until).isoformat()
                if invites_disabled_until else None
            )

        if dms_disabled_until is not MISSING:
            payload["dms_disabled_until"] = (
                utils.add_to_datetime(dms_disabled_until).isoformat()
                if dms_disabled_until else None
            )

        r = await self._state.query(
            "PUT",
            f"/guilds/{self.id}/incident-actions",
            json=payload
        )

        return GuildIncidentsData._from_data(r.response)

    async def fetch_templates(self) -> list["GuildTemplate"]:
        """ Fetches the templates for the guild. Requires the `MANAGE_GUILD` permission. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/templates"
        )

        return [
            GuildTemplate(state=self._state, data=g)
            for g in r.response
        ]

    async def create_template(
        self,
        name: str,
        *,
        description: str | None = None
    ) -> "GuildTemplate":
        """
        Creates a template based on the guild's current state.

        Requires the `MANAGE_GUILD` permission.

        Parameters
        ----------
        name
            The name of the template (1-100 characters)
        description
            The description of the template, if any (0-120 characters)

        Returns
        -------
            The created template
        """
        payload = {"name": name}
        if description is not None:
            payload["description"] = description

        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/templates",
            json=payload
        )

        return GuildTemplate(state=self._state, data=r.response)

    def get_partial_template(self, code: str) -> "PartialGuildTemplate":
        """ Creates a partial template object under this guild, without fetching it. """
        return PartialGuildTemplate(
            state=self._state,
            code=code,
            guild_id=self.id
        )

    async def fetch_welcome_screen(self) -> "WelcomeScreen":
        """ Fetches the guild's welcome screen. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/welcome-screen"
        )

        return WelcomeScreen(state=self._state, guild_id=self.id, data=r.response)

    async def edit_welcome_screen(
        self,
        *,
        enabled: bool | MISSING | None = MISSING,
        description: str | MISSING | None = MISSING,
        welcome_channels: list["WelcomeScreenChannel"] | MISSING | None = MISSING,
        reason: str | None = None
    ) -> "WelcomeScreen":
        """
        Edits the guild's welcome screen.

        Requires the `MANAGE_GUILD` permission.

        Parameters
        ----------
        enabled
            Whether the welcome screen is enabled
        description
            New description of the welcome screen
        welcome_channels
            New channels shown in the welcome screen (max 5)
        reason
            The reason for editing the welcome screen

        Returns
        -------
            The edited welcome screen
        """
        payload: dict[str, Any] = {}

        if enabled is not MISSING:
            payload["enabled"] = enabled
        if description is not MISSING:
            payload["description"] = description
        if welcome_channels is not MISSING:
            payload["welcome_channels"] = [
                g.to_dict() for g in (welcome_channels or [])
            ]

        r = await self._state.query(
            "PATCH",
            f"/guilds/{self.id}/welcome-screen",
            json=payload,
            reason=reason
        )

        return WelcomeScreen(state=self._state, guild_id=self.id, data=r.response)

    async def fetch_widget_settings(self) -> "GuildWidgetSettings":
        """ Fetches the guild's widget settings. Requires the `MANAGE_GUILD` permission. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/widget"
        )

        return GuildWidgetSettings(state=self._state, guild_id=self.id, data=r.response)

    async def edit_widget(
        self,
        *,
        enabled: bool | MISSING | None = MISSING,
        channel: "BaseChannel | PartialChannel | int | MISSING | None" = MISSING,
        reason: str | None = None
    ) -> "GuildWidgetSettings":
        """
        Edits the guild's widget settings.

        Requires the `MANAGE_GUILD` permission.

        Parameters
        ----------
        enabled
            Whether the widget should be enabled
        channel
            The channel the widget invite should point to
        reason
            The reason for editing the widget

        Returns
        -------
            The edited widget settings
        """
        payload: dict[str, Any] = {}

        if enabled is not MISSING:
            payload["enabled"] = enabled
        if channel is not MISSING:
            payload["channel_id"] = str(int(channel)) if channel else None

        r = await self._state.query(
            "PATCH",
            f"/guilds/{self.id}/widget",
            json=payload,
            reason=reason
        )

        return GuildWidgetSettings(state=self._state, guild_id=self.id, data=r.response)

    async def fetch_widget(self) -> "GuildWidget":
        """ Fetches the guild's public widget. Requires no permissions or authentication. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/widget.json"
        )

        return GuildWidget(state=self._state, data=r.response)

    def widget_image_url(self, *, style: str = "shield") -> str:
        """
        Returns the URL for the guild's widget image (PNG).

        Requires no permissions or authentication to access.

        Parameters
        ----------
        style
            The style of the widget image (`shield`, `banner1`, `banner2`, `banner3`, or `banner4`)

        Returns
        -------
            The URL for the widget image
        """
        return f"{self._state.base_url}/guilds/{self.id}/widget.png?style={style}"

    async def fetch_onboarding(self) -> "GuildOnboarding":
        """ Fetches the guild's onboarding configuration. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/onboarding"
        )

        return GuildOnboarding(state=self._state, data=r.response)

    async def edit_onboarding(
        self,
        *,
        prompts: list["OnboardingPrompt"] | MISSING | None = MISSING,
        default_channel_ids: list[Snowflake | int] | MISSING | None = MISSING,
        enabled: bool | MISSING | None = MISSING,
        mode: OnboardingMode | int | MISSING | None = MISSING,
        reason: str | None = None
    ) -> "GuildOnboarding":
        """
        Edits the guild's onboarding configuration.

        Requires the `MANAGE_GUILD` and `MANAGE_ROLES` permissions.

        Parameters
        ----------
        prompts
            New prompts shown during onboarding and in the Channels & Roles tab
        default_channel_ids
            New channel IDs that members get opted into automatically
        enabled
            Whether onboarding should be enabled
        mode
            New constraint mode used for onboarding
        reason
            The reason for editing the onboarding configuration

        Returns
        -------
            The edited onboarding configuration
        """
        payload: dict[str, Any] = {}

        if prompts is not MISSING:
            payload["prompts"] = [g.to_dict() for g in (prompts or [])]
        if default_channel_ids is not MISSING:
            payload["default_channel_ids"] = [
                str(int(g)) for g in (default_channel_ids or [])
            ]
        if enabled is not MISSING:
            payload["enabled"] = bool(enabled)
        if mode is not MISSING:
            payload["mode"] = int(mode or OnboardingMode.onboarding_default)

        r = await self._state.query(
            "PUT",
            f"/guilds/{self.id}/onboarding",
            json=payload,
            reason=reason
        )

        return GuildOnboarding(state=self._state, data=r.response)

    def get_partial_automod_rule(self, automod_id: int) -> PartialAutoModRule:
        """ Returns a partial automod rule object. """
        return self._state.bot.get_partial_automod_rule(automod_id, self.id)

    async def search_messages(
        self,
        *,
        query: str | None = None,
        limit: int | None = 25,
        offset: int = 0,
        max_id: "Snowflake | int | None" = None,
        min_id: "Snowflake | int | None" = None,
        slop: int | None = None,
        channel_id: "list[Snowflake | int] | Snowflake | int | None" = None,
        author_type: list[SearchAuthorType] | SearchAuthorType | None = None,
        author_id: "list[Snowflake | int] | Snowflake | int | None" = None,
        mentions: "list[Snowflake | int] | Snowflake | int | None" = None,
        mentions_role_id: "list[Snowflake | int] | Snowflake | int | None" = None,
        mention_everyone: bool | None = None,
        replied_to_user_id: "list[Snowflake | int] | Snowflake | int | None" = None,
        replied_to_message_id: "list[Snowflake | int] | Snowflake | int | None" = None,
        pinned: bool | None = None,
        has: list[SearchHasType] | SearchHasType | None = None,
        embed_type: list[SearchEmbedType] | SearchEmbedType | None = None,
        embed_provider: list[str] | str | None = None,
        link_hostname: list[str] | str | None = None,
        attachment_filename: list[str] | str | None = None,
        attachment_extension: list[str] | str | None = None,
        sort_by: SearchSortByType = "timestamp",
        sort_order: SearchSortOrderType = "desc",
        include_nsfw: bool | None = None,
    ) -> AsyncIterator[Message]:
        """
        Search for messages within the guild.

        Parameters
        ----------
        query
            The content to search for (max 1024 characters).
        limit
            The maximum amount of messages to yield.
        offset
            Number of messages to skip (max 9975).
        max_id
            Get messages before this message ID.
        min_id
            Get messages after this message ID.
        slop
            The max number of words to skip between matching tokens in the search (default 2, max 100).
        channel_id
            Filter messages by these channels (max 500).
        author_type
            Filter messages by author type (e.g. 'user', 'bot', 'webhook'). Negate with '-'.
        author_id
            Filter messages by these authors (max 100).
        mentions
            Filter messages that mention these users (max 100).
        mentions_role_id
            Filter messages that mention these roles (max 100).
        mention_everyone
            Filter messages that do or do not mention @everyone.
        replied_to_user_id
            Filter messages that reply to these users (max 100).
        replied_to_message_id
            Filter messages that reply to these messages (max 100).
        pinned
            Filter messages by whether they are or are not pinned.
        has
            Filter messages by whether or not they have specific things (e.g. 'image', 'embed').
        embed_type
            Filter messages by embed type (e.g. 'image', 'video').
        embed_provider
            Filter messages by embed provider (case-sensitive, e.g. 'Tenor') (max 100).
        link_hostname
            Filter messages by link hostname (e.g. 'discord.com') (max 100).
        attachment_filename
            Filter messages by attachment filename (max 100).
        attachment_extension
            Filter messages by attachment extension (e.g. 'txt') (max 100).
        sort_by
            The sorting algorithm to use ("timestamp" or "relevance").
        sort_order
            The direction to sort ("asc" or "desc").
        include_nsfw
            Whether to include results from age-restricted channels (default False).

        Yields
        ------
            The message object matching the search.
        """
        base_params: dict = {
            "sort_by": sort_by,
            "sort_order": sort_order
        }

        def _listify(
            val: "list | Snowflake | str | int",
            _type: str,
            *,
            literal_type: Any | None = None  # ruff: ignore[any-type]
        ) -> list[str]:
            if not isinstance(val, (list, tuple, set)):
                val = [val]

            result = []
            for v in val:
                item = str(int(v)) if _type == "int" else str(v)

                if literal_type is not None:
                    valid_options = get_args(literal_type)
                    if item not in valid_options:
                        raise ValueError(f"Invalid option '{item}'. Valid options are: {', '.join(valid_options)}")

                result.append(item)

            return result

        # String / Int parameters
        if query is not None:
            base_params["query"] = query
        if min_id is not None:
            base_params["min_id"] = str(int(min_id))
        if max_id is not None:
            base_params["max_id"] = str(int(max_id))
        if slop is not None:
            base_params["slop"] = min(100, max(0, slop))

        # Boolean parameters
        if mention_everyone is not None:
            base_params["mention_everyone"] = "true" if mention_everyone else "false"
        if pinned is not None:
            base_params["pinned"] = "true" if pinned else "false"
        if include_nsfw is not None:
            base_params["include_nsfw"] = "true" if include_nsfw else "false"

        # Array parameters
        if channel_id is not None:
            base_params["channel_id"] = _listify(channel_id, "int")
        if author_type is not None:
            base_params["author_type"] = _listify(author_type, "str", literal_type=SearchAuthorType)
        if author_id is not None:
            base_params["author_id"] = _listify(author_id, "int")
        if mentions is not None:
            base_params["mentions"] = _listify(mentions, "int")
        if mentions_role_id is not None:
            base_params["mentions_role_id"] = _listify(mentions_role_id, "int")
        if replied_to_user_id is not None:
            base_params["replied_to_user_id"] = _listify(replied_to_user_id, "int")
        if replied_to_message_id is not None:
            base_params["replied_to_message_id"] = _listify(replied_to_message_id, "int")
        if has is not None:
            base_params["has"] = _listify(has, "str", literal_type=SearchHasType)
        if embed_type is not None:
            base_params["embed_type"] = _listify(embed_type, "str", literal_type=SearchEmbedType)
        if embed_provider is not None:
            base_params["embed_provider"] = _listify(embed_provider, "str")
        if link_hostname is not None:
            base_params["link_hostname"] = _listify(link_hostname, "str")
        if attachment_filename is not None:
            base_params["attachment_filename"] = _listify(attachment_filename, "str")
        if attachment_extension is not None:
            base_params["attachment_extension"] = _listify(attachment_extension, "str")

        yielded = 0
        current_offset = offset

        while True:
            fetch_limit = 25
            if limit is not None:
                fetch_limit = min(25, limit - yielded)
                if fetch_limit <= 0:
                    break

            if current_offset > 9975:
                break

            params = base_params.copy()
            params["limit"] = fetch_limit
            params["offset"] = current_offset

            r = await self._state.query(
                "GET",
                f"/guilds/{self.id}/messages/search",
                params=params
            )

            if r.status == 202:
                retry_after = r.response.get("retry_after", 2)
                await asyncio.sleep(retry_after if retry_after > 0 else 1)
                continue

            if not (messages := r.response.get("messages", [])):
                break

            for msg_group in messages:
                if not msg_group:
                    continue

                target_msg = msg_group[0]

                yield self._state.bot.create_message_from_data(
                    target_msg,
                    guild=self
                )

                yielded += 1
                if limit is not None and yielded >= limit:
                    break

            if len(messages) < fetch_limit:
                break

            current_offset += fetch_limit

    async def fetch_automod_rule(self, automod_id: int) -> AutoModRule:
        """ Fetches a automod rule from the guild. """
        automod = self.get_partial_automod_rule(automod_id)
        return await automod.fetch()

    async def fetch_automod_rules(self) -> list[AutoModRule]:
        """ Fetches all the automod rules in the guild. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/auto-moderation/rules"
        )

        return [
            AutoModRule(
                state=self._state,
                data=data
            )
            for data in r.response
        ]

    async def create_automod_rule(
        self,
        name: str,
        *,
        event_type: AutoModRuleEventType | int,
        trigger_type: AutoModRuleTriggerType | int,
        keyword_filter: list[str] | None = None,
        regex_patterns: list[str] | None = None,
        presets: list[AutoModRulePresetType] | None = None,
        allow_list: list[str] | None = None,
        mention_total_limit: int | None = None,
        mention_raid_protection_enabled: bool = False,
        alert_channel: Snowflake | int | None = None,
        timeout_seconds: int | None = None,
        message: str | None = None,
        enabled: bool = True,
        exempt_roles: list[Snowflake | int] | None = None,
        exempt_channels: list[Snowflake | int] | None = None,
        reason: str | None = None,
    ) -> AutoModRule:
        """
        Create an automod rule.

        Parameters
        ----------
        name
            Name of the automod
        event_type
            What type of event
        trigger_type
            What should make it get triggered
        keyword_filter
            Keywords to filter
        regex_patterns
            Keywords in regex pattern to filter
        presets
            Automod presets to include
        allow_list
            List of keywords that are allowed
        mention_total_limit
            How many unique mentions allowed before trigger
        mention_raid_protection_enabled
            If this should apply for raids
        alert_channel
            Where the action should be logged
        timeout_seconds
            How many seconds the user in question should be timed out
        message
            What message the user gets when action is taken
        enabled
            If the automod should be enabled or not
        exempt_roles
            Which roles are allowed to bypass
        exempt_channels
            Which channels are allowed to bypass
        reason
            Reason for creating the automod

        Returns
        -------
            The automod that was just created
        """
        payload = {
            "name": str(name),
            "event_type": int(event_type),
            "trigger_type": int(trigger_type),
            "enabled": bool(enabled),
            "actions": []
        }

        if alert_channel is not None:
            payload["actions"].append(
                AutoModRuleAction.create_alert_location(
                    int(alert_channel)
                ).to_dict()
            )

        if timeout_seconds is not None:
            payload["actions"].append(
                AutoModRuleAction.create_timeout(
                    int(timeout_seconds)
                ).to_dict()
            )

        if message is not None:
            payload["actions"].append(
                AutoModRuleAction.create_message(
                    str(message)
                ).to_dict()
            )

        if exempt_roles is not None:
            payload["exempt_roles"] = [str(int(g)) for g in exempt_roles]

        if exempt_channels is not None:
            payload["exempt_channels"] = [str(int(g)) for g in exempt_channels]

        if any([
            keyword_filter,
            regex_patterns,
            presets,
            allow_list,
            mention_total_limit,
            mention_raid_protection_enabled
        ]):
            payload["trigger_metadata"] = AutoModRuleTriggers(
                keyword_filter=keyword_filter,
                regex_patterns=regex_patterns,
                presets=presets,
                allow_list=allow_list,
                mention_total_limit=mention_total_limit,
                mention_raid_protection_enabled=mention_raid_protection_enabled
            ).to_dict()

        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/auto-moderation/rules",
            json=payload,
            reason=reason
        )

        return AutoModRule(
            state=self._state,
            data=r.response
        )

    async def fetch_roles(self) -> list[Role]:
        """ Fetches all the roles in the guild. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/roles"
        )

        return [
            self._state.bot.create_role_from_data(data, guild=self)
            for data in r.response
        ]

    async def fetch_role_member_counts(self) -> dict[int, int]:
        """
        Fetches the amount of members that have each role in the guild.

        The `@everyone` role is not included.
        """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/roles/member-counts"
        )

        return {
            int(role_id): count
            for role_id, count in r.response.items()
        }

    async def fetch_member_permissions(self, member: Snowflake | int) -> Permissions:
        """
        Fetches the computed guild permissions of a member, combining their roles with `@everyone`.

        Parameters
        ----------
        member
            The member to fetch the permissions of

        Returns
        -------
            The member's guild permissions
        """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/permissions/member/{int(member)}"
        )

        return Permissions(int(r.response["permissions"]))

    async def fetch_role_permissions(self, role: Snowflake | int) -> Permissions:
        """
        Fetches the combined guild permissions of a role and `@everyone`.

        Other roles and member-specific restrictions are not included.

        Parameters
        ----------
        role
            The role to fetch the permissions of

        Returns
        -------
            The role's guild permissions
        """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/permissions/role/{int(role)}"
        )

        return Permissions(int(r.response["permissions"]))

    async def fetch_stickers(self) -> list[Sticker]:
        """ Fetches all the stickers in the guild. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/stickers"
        )

        return [
            self._state.bot.create_sticker_from_data(data, guild=self)
            for data in r.response
        ]

    async def fetch_scheduled_events_list(self) -> list[ScheduledEvent]:
        """ Fetches all the scheduled events in the guild. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/scheduled-events?with_user_count=true"
        )

        return [
            ScheduledEvent(
                state=self._state,
                data=data
            )
            for data in r.response
        ]

    async def fetch_emojis(self) -> list[Emoji]:
        """ Fetches all the emojis in the guild. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/emojis"
        )

        return [
            self._state.bot.create_emoji_from_data(data, guild=self)
            for data in r.response
        ]

    async def fetch_soundboard_sounds(self) -> list[SoundboardSound]:
        """ Fetches all the soundboard sounds in the guild. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/soundboard-sounds"
        )

        return [
            self._state.bot.create_soundboard_sound_from_data(data, guild=self)
            for data in r.response["items"]
        ]

    async def fetch_ban(self, user: Snowflake | int) -> BanEntry:
        """
        Fetches a user's ban of the guild.

        Parameters
        ----------
        user
            The user to fetch the ban of

        Returns
        -------
            Ban entry that was found
        """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/bans/{int(user)}"
        )

        return BanEntry(
            user=self._state.bot.create_user_from_data(r.response["user"]),
            reason=r.response["reason"]
        )

    async def fetch_bans(
        self,
        *,
        before: Snowflake | int | None = None,
        after: Snowflake | int | None = None,
        limit: int | None = 1000,
    ) -> AsyncIterator["BanEntry"]:
        """
        Fetch the bans of the guild.

        Parameters
        ----------
        before
            Consider only users before given user id
        after
            Consider only users after given user id
        limit
            The maximum amount of messages to fetch.
            `None` will fetch all users.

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
                f"/guilds/{self.id}/bans",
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
                after_id = int(r.response[0]["user"]["id"])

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
                before_id = int(r.response[-1]["user"]["id"])

            return r.response, before_id, limit

        if after:
            strategy, state = _after_http, utils.normalize_entity_id(after)
        elif before:
            strategy, state = _before_http, utils.normalize_entity_id(before)
        else:
            strategy, state = _before_http, None

        while True:
            http_limit: int = 1000 if limit is None else min(limit, 1000)
            if http_limit <= 0:
                break

            strategy: Callable
            bans, state, limit = await strategy(http_limit, state, limit)

            i = 0
            for b in bans:
                yield BanEntry(
                    user=self._state.bot.create_user_from_data(b["user"]),
                    reason=b["reason"]
                )
                i += 1

            if i < 1000:
                break

    async def create_role(
        self,
        name: str,
        *,
        permissions: Permissions | None = None,
        color: tuple[Colour | int, ...] | Colour | Color | int | None = None,
        colour: tuple[Colour | int, ...] | Colour | Color | int | None = None,
        unicode_emoji: str | None = None,
        icon: File | bytes | None = None,
        hoist: bool = False,
        mentionable: bool = False,
        reason: str | None = None
    ) -> Role:
        """
        Create a role.

        Parameters
        ----------
        name
            The name of the role
        permissions
            The permissions of the role
        color
            Alias for colour
        colour
            The colour of the role.
            If tuple is provided, it switches to the new gradient role colours.
            The third value must be one of the following:
            - 16761760
            - 11127295
            - 16759788
        hoist
            Whether the role should be hoisted
        mentionable
            Whether the role should be mentionable
        unicode_emoji
            The unicode emoji of the role
        icon
            The icon of the role
        reason
            The reason for creating the role

        Returns
        -------
            The created role
        """
        payload = {
            "name": name,
            "hoist": hoist,
            "mentionable": mentionable
        }

        colour = color if color is not None else colour
        if colour is not None:
            if isinstance(colour, tuple):
                payload["colors"] = {}
                names = ["primary_color", "secondary_color", "tertiary_color"]
                for i, c in enumerate(colour[:3]):
                    payload["colors"][names[i]] = int(c)

                # Just to make sure Discord API does not break
                # And making default get value the valid one to not change if not provided
                if payload["colors"].get("tertiary_color", 16761760) not in (11127295, 16759788, 16761760):
                    # Discord does not allow anything else, might change later
                    payload["colors"]["tertiary_color"] = 16761760

            elif isinstance(colour, int | Colour):
                payload["color"] = int(colour)

            else:
                raise TypeError(f"colour must be an int or Colour, not {type(colour)}")

        if unicode_emoji is not None:
            payload["unicode_emoji"] = unicode_emoji
        if icon is not None:
            payload["icon"] = utils.bytes_to_base64(icon)

        if unicode_emoji and icon:
            raise ValueError("Cannot set both unicode_emoji and icon")

        if permissions:
            payload["permissions"] = int(permissions)

        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/roles",
            json=payload,
            reason=reason
        )

        return self._state.bot.create_role_from_data(
            r.response, guild=self
        )

    async def create_scheduled_event(
        self,
        name: str,
        *,
        start_time: datetime | timedelta | int,
        end_time: datetime | timedelta | int | None = None,
        channel: "PartialChannel | int | None" = None,
        description: str | None = None,
        privacy_level: PrivacyLevelType | None = None,
        entity_type: ScheduledEventEntityType | None = None,
        external_location: str | None = None,
        image: File | bytes | None = None,
        recurrence_rule: "ScheduledEventRecurrenceRule | None" = None,
        reason: str | None = None
    ) -> "ScheduledEvent":
        """
        Create a scheduled event.

        Parameters
        ----------
        name
            The name of the event
        start_time
            The start time of the event
        end_time
            The end time of the event
        channel
            The channel of the event
        description
            The description of the event
        privacy_level
            The privacy level of the event (default is guild_only)
        entity_type
            The entity type of the event (default is voice)
        external_location
            The external location of the event
        image
            The image of the event
        recurrence_rule
            The recurrence rule of the event, to make it a recurring event
        reason
            The reason for creating the event

        Returns
        -------
            The created event
        """
        if entity_type is ScheduledEventEntityType.external:
            if end_time is None:
                raise ValueError("end_time cannot be None for external events")
            if not external_location:
                raise ValueError("external_location cannot be None for external events")
            if channel:
                raise ValueError("channel cannot be set for external events")

        payload = {
            "name": name,
            "privacy_level": int(
                privacy_level or
                PrivacyLevelType.guild_only
            ),
            "scheduled_start_time": utils.add_to_datetime(start_time).isoformat(),
            "channel_id": str(int(channel)) if channel else None,
            "entity_type": int(
                entity_type or
                ScheduledEventEntityType.voice
            )
        }

        if description is not None:
            payload["description"] = str(description)

        if end_time is not None:
            payload["scheduled_end_time"] = utils.add_to_datetime(end_time).isoformat()

        if external_location is not None:
            payload["entity_metadata"] = {
                "location": str(external_location)
            }

        if image is not None:
            payload["image"] = utils.bytes_to_base64(image)

        if recurrence_rule is not None:
            payload["recurrence_rule"] = recurrence_rule.to_dict()

        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/scheduled-events",
            json=payload,
            reason=reason
        )

        return ScheduledEvent(
            state=self._state,
            data=r.response
        )

    async def create_category(
        self,
        name: str,
        *,
        overwrites: list[PermissionOverwrite] | None = None,
        position: int | None = None,
        reason: str | None = None
    ) -> "CategoryChannel":
        """
        Create a category channel.

        Parameters
        ----------
        name
            The name of the category
        overwrites
            The permission overwrites of the category
        position
            The position of the category
        reason
            The reason for creating the category

        Returns
        -------
            The created category
        """
        payload = {
            "name": name,
            "type": int(ChannelType.guild_category)
        }

        if overwrites:
            payload["permission_overwrites"] = [
                g.to_dict() for g in overwrites
                if isinstance(g, PermissionOverwrite)
            ]

        if position is not None:
            payload["position"] = int(position)

        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/channels",
            json=payload,
            reason=reason
        )

        from .channel import CategoryChannel  # Circular import
        return CategoryChannel(
            state=self._state,
            data=r.response
        )

    async def create_text_channel(
        self,
        name: str,
        *,
        topic: str | None = None,
        position: int | None = None,
        rate_limit_per_user: int | None = None,
        overwrites: list[PermissionOverwrite] | None = None,
        parent_id: Snowflake | int | None = None,
        nsfw: bool | None = None,
        reason: str | None = None
    ) -> "TextChannel":
        """
        Create a text channel.

        Parameters
        ----------
        name
            The name of the channel
        topic
            The topic of the channel
        position
            The position of the channel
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

        Returns
        -------
            The created channel
        """
        payload = {
            "name": name,
            "type": int(ChannelType.guild_text)
        }

        if topic is not None:
            payload["topic"] = topic
        if rate_limit_per_user is not None:
            payload["rate_limit_per_user"] = (
                int(rate_limit_per_user)
                if isinstance(rate_limit_per_user, int)
                else None
            )
        if overwrites:
            payload["permission_overwrites"] = [
                g.to_dict() for g in overwrites
                if isinstance(g, PermissionOverwrite)
            ]
        if parent_id is not None:
            payload["parent_id"] = str(int(parent_id))
        if nsfw is not None:
            payload["nsfw"] = bool(nsfw)
        if position is not None:
            payload["position"] = int(position)

        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/channels",
            json=payload,
            reason=reason
        )

        from .channel import TextChannel  # Circular import
        return TextChannel(
            state=self._state,
            data=r.response
        )

    async def create_voice_channel(
        self,
        name: str,
        *,
        bitrate: int | None = None,
        user_limit: int | None = None,
        rate_limit_per_user: int | None = None,
        overwrites: list[PermissionOverwrite] | None = None,
        position: int | None = None,
        video_quality_mode: VideoQualityType | int | None = None,
        parent_id: Snowflake | int | None = None,
        nsfw: bool | None = None,
        reason: str | None = None
    ) -> "VoiceChannel":
        """
        Create a voice channel.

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
        video_quality_mode
            The video quality mode of the channel
        parent_id
            The Category ID where the channel will be placed
        nsfw
            Whether the channel is NSFW or not
        reason
            The reason for creating the voice channel

        Returns
        -------
            The created channel
        """
        payload = {
            "name": name,
            "type": int(ChannelType.guild_voice)
        }

        if bitrate is not None:
            payload["bitrate"] = int(bitrate)
        if user_limit is not None:
            payload["user_limit"] = int(user_limit)
        if rate_limit_per_user is not None:
            payload["rate_limit_per_user"] = int(rate_limit_per_user)
        if overwrites:
            payload["permission_overwrites"] = [
                g.to_dict() for g in overwrites
                if isinstance(g, PermissionOverwrite)
            ]
        if video_quality_mode is not None:
            payload["video_quality_mode"] = int(video_quality_mode)
        if position is not None:
            payload["position"] = int(position)
        if parent_id is not None:
            payload["parent_id"] = str(int(parent_id))
        if nsfw is not None:
            payload["nsfw"] = bool(nsfw)

        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/channels",
            json=payload,
            reason=reason
        )

        from .channel import VoiceChannel  # Circular import
        return VoiceChannel(
            state=self._state,
            data=r.response
        )

    async def create_stage_channel(
        self,
        name: str,
        *,
        bitrate: int | None = None,
        user_limit: int | None = None,
        overwrites: list[PermissionOverwrite] | None = None,
        position: int | None = None,
        parent_id: Snowflake | int | None = None,
        video_quality_mode: VideoQualityType | int | None = None,
        reason: str | None = None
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

        Returns
        -------
            The created channel
        """
        payload = {
            "name": name,
            "type": int(ChannelType.guild_stage_voice)
        }

        if bitrate is not None:
            payload["bitrate"] = int(bitrate)
        if user_limit is not None:
            payload["user_limit"] = int(user_limit)
        if overwrites:
            payload["permission_overwrites"] = [
                g.to_dict() for g in overwrites
                if isinstance(g, PermissionOverwrite)
            ]
        if position is not None:
            payload["position"] = int(position)
        if video_quality_mode is not None:
            payload["video_quality_mode"] = int(video_quality_mode)
        if parent_id is not None:
            payload["parent_id"] = str(int(parent_id))

        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/channels",
            json=payload,
            reason=reason
        )

        from .channel import StageChannel  # Circular import
        return StageChannel(
            state=self._state,
            data=r.response
        )

    async def create_emoji(
        self,
        name: str,
        *,
        image: File | bytes,
        reason: str | None = None
    ) -> Emoji:
        """
        Create an emoji.

        Parameters
        ----------
        name
            Name of the emoji
        image
            File object to create an emoji from
        reason
            The reason for creating the emoji

        Returns
        -------
            The created emoji
        """
        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/emojis",
            reason=reason,
            json={
                "name": name,
                "image": utils.bytes_to_base64(image)
            }
        )

        return self._state.bot.create_emoji_from_data(
            r.response, guild=self
        )

    async def create_soundboard_sound(
        self,
        name: str,
        *,
        sound: File | bytes,
        volume: float | None = None,
        emoji_id: str | None = None,
        emoji_name: str | None = None,
        reason: str | None = None
    ) -> SoundboardSound:
        """
        Create a soundboard sound.

        Parameters
        ----------
        name
            Name of the soundboard sound
        sound
            File object to create a soundboard sound from
        volume
            The volume of the soundboard sound, from 0 to 1
        emoji_name
            The unicode emoji of the soundboard sound
        emoji_id
            The ID of the custom emoji of the soundboard sound
        reason
            The reason for creating the soundboard sound

        Returns
        -------
            The created soundboard sound

        Raises
        ------
        ValueError
            If both `emoji_name` and `emoji_id` are set
        """
        mime_type = None
        if isinstance(sound, File):
            mime_type = "audio/mpeg" if sound.filename.endswith(".mp3") else None
            sound = sound.data.read()

        if not mime_type:
            mime_type = utils.mime_type_audio(sound)

        payload: dict[str, str | float] = {
            "name": name,
            "sound": f"data:{mime_type};base64,{b64encode(sound).decode('ascii')}"
        }

        if volume is not None:
            payload["volume"] = volume
        if emoji_name is not None:
            payload["emoji_name"] = emoji_name
        if emoji_id is not None:
            payload["emoji_id"] = emoji_id

        if (
            emoji_name is not None and
            emoji_id is not None
        ):
            raise ValueError("Cannot set both emoji_name and emoji_id")

        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/soundboard-sounds",
            reason=reason,
            json=payload
        )

        return self._state.bot.create_soundboard_sound_from_data(
            r.response, guild=self
        )

    async def create_sticker(
        self,
        name: str,
        *,
        description: str,
        emoji: str,
        file: File,
        reason: str | None = None
    ) -> Sticker:
        """
        Create a sticker.

        Parameters
        ----------
        name
            Name of the sticker
        description
            Description of the sticker
        emoji
            Emoji that represents the sticker
        file
            File object to create a sticker from
        reason
            The reason for creating the sticker

        Returns
        -------
            The created sticker
        """
        bytes_ = file.data.read(16)
        try:
            mime_type = utils.mime_type_image(bytes_)
        except ValueError:
            mime_type = "application/octet-stream"
        finally:
            file.reset()

        multidata = utils.MultipartData()
        multidata.attach("name", str(name))
        multidata.attach("description", str(description))
        multidata.attach("tags", utils.unicode_name(emoji))

        multidata.attach(
            "file",
            file,
            filename=file.filename,
            content_type=mime_type
        )

        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/stickers",
            headers={"Content-Type": multidata.content_type},
            data=multidata.finish(),
            reason=reason
        )

        return self._state.bot.create_sticker_from_data(r.response, guild=self)

    async def fetch_guild_prune_count(
        self,
        *,
        days: int | None = 7,
        include_roles: list[Snowflake | int] | None = None
    ) -> int:
        """
        Fetch the amount of members that would be pruned.

        Parameters
        ----------
        days
            How many days of inactivity to prune for
        include_roles
            Which roles to include in the prune

        Returns
        -------
            The amount of members that would be pruned
        """
        roles = [str(int(r)) for r in include_roles or []]

        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/prune",
            params={
                "days": days,
                "include_roles": ",".join(roles)
            }
        )

        return int(r.response["pruned"])

    async def begin_guild_prune(
        self,
        *,
        days: int | None = 7,
        compute_prune_count: bool = True,
        include_roles: list[Snowflake | int] | None = None,
        reason: str | None = None
    ) -> int | None:
        """
        Begin a guild prune.

        Parameters
        ----------
        days
            How many days of inactivity to prune for
        compute_prune_count
            Whether to return the amount of members that would be pruned
        include_roles
            Which roles to include in the prune
        reason
            The reason for beginning the prune

        Returns
        -------
            The amount of members that were pruned
        """
        payload = {
            "days": days,
            "compute_prune_count": compute_prune_count
        }

        roles = [str(int(r)) for r in include_roles or []]

        payload["include_roles"] = roles or None

        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/prune",
            json=payload,
            reason=reason
        )

        try:
            return int(r.response["pruned"])
        except (KeyError, TypeError):
            return None

    def get_partial_scheduled_event(
        self,
        id: int  # ruff: ignore[builtin-parameter-shadowing]
    ) -> PartialScheduledEvent:
        """
        Creates a partial scheduled event object.

        Parameters
        ----------
        id
            The ID of the scheduled event.

        Returns
        -------
            The partial scheduled event object.
        """
        return self._state.bot.get_partial_scheduled_event(id, self.id)

    async def fetch_scheduled_event(
        self,
        id: int  # ruff: ignore[builtin-parameter-shadowing]
    ) -> ScheduledEvent:
        """
        Fetches a scheduled event object.

        Parameters
        ----------
        id
            The ID of the scheduled event.

        Returns
        -------
            The scheduled event object.
        """
        event = self.get_partial_scheduled_event(id)
        return await event.fetch()

    def get_partial_role(self, role_id: int) -> PartialRole:
        """
        Get a partial role object.

        Parameters
        ----------
        role_id
            The ID of the role

        Returns
        -------
            The partial role object
        """
        return self._state.bot.get_partial_role(role_id, self.id)

    def get_partial_channel(
        self,
        channel_id: int,
        *,
        parent_id: int | None = None
    ) -> "PartialChannel":
        """
        Get a partial channel object.

        Parameters
        ----------
        channel_id
            The ID of the channel
        parent_id
            The ID of the parent channel or category, if any

        Returns
        -------
            The partial channel object
        """
        return self._state.bot.get_partial_channel(
            channel_id,
            guild_id=self.id,
            parent_id=parent_id
        )

    async def fetch_channel(self, channel_id: int) -> "BaseChannel":
        """
        Fetch a channel from the guild.

        Parameters
        ----------
        channel_id
            The ID of the channel

        Returns
        -------
            The channel object
        """
        channel = self.get_partial_channel(channel_id)
        return await channel.fetch()

    def get_partial_emoji(self, emoji_id: int) -> PartialEmoji:
        """
        Get a partial emoji object.

        Parameters
        ----------
        emoji_id
            The ID of the emoji

        Returns
        -------
            The partial emoji object
        """
        return self._state.bot.get_partial_emoji(emoji_id, guild_id=self.id)

    def get_partial_soundboard_sound(self, sound_id: int) -> PartialSoundboardSound:
        """
        Get a partial soundboard sound object.

        Parameters
        ----------
        sound_id
            The ID of the sound

        Returns
        -------
            The partial soundboard sound object
        """
        return self._state.bot.get_partial_soundboard_sound(sound_id, guild_id=self.id)

    async def fetch_soundboard_sound(self, sound_id: int) -> SoundboardSound:
        """ Fetches a soundboard sound from the guild. """
        sound = self.get_partial_soundboard_sound(sound_id)
        return await sound.fetch()

    async def fetch_emoji(self, emoji_id: int) -> Emoji:
        """ Fetches an emoji from the guild. """
        emoji = self.get_partial_emoji(emoji_id)
        return await emoji.fetch()

    def get_partial_sticker(self, sticker_id: int) -> PartialSticker:
        """
        Get a partial sticker object.

        Parameters
        ----------
        sticker_id
            The ID of the sticker

        Returns
        -------
            The partial sticker object
        """
        return self._state.bot.get_partial_sticker(sticker_id, guild_id=self.id)

    async def fetch_sticker(self, sticker_id: int) -> Sticker:
        """
        Fetch a sticker from the guild.

        Parameters
        ----------
        sticker_id
            The ID of the sticker

        Returns
        -------
            The sticker object
        """
        sticker = self.get_partial_sticker(sticker_id)
        return await sticker.fetch()

    def get_partial_member(self, member_id: int) -> "PartialMember":
        """
        Get a partial member object.

        Parameters
        ----------
        member_id
            The ID of the member

        Returns
        -------
            The partial member object
        """
        return self._state.bot.get_partial_member(member_id, self.id)

    async def fetch_member(self, member_id: int) -> "Member":
        """
        Fetch a member from the guild.

        Parameters
        ----------
        member_id
            The ID of the member

        Returns
        -------
            The member object
        """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/members/{int(member_id)}"
        )

        return self._state.bot.create_member_from_data(r.response, guild=self)

    async def fetch_public_threads(self) -> list["PublicThread"]:
        """ Fetches all the public threads in the guild. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/threads/active"
        )

        return [
            self._state.bot.create_public_thread_from_data(data)
            for data in r.response["threads"]
        ]

    async def fetch_members(
        self,
        *,
        limit: int | None = 1000,
        after: Snowflake | int | None = None
    ) -> AsyncIterator["Member"]:
        """
        Fetches all the members in the guild.

        Parameters
        ----------
        limit
            The maximum amount of members to return
        after
            The member to start after

        Yields
        ------
            The members in the guild
        """
        while True:
            http_limit = 1000 if limit is None else min(limit, 1000)
            if http_limit <= 0:
                break

            after_id = after or 0
            if isinstance(after, Snowflake):
                after_id = after.id

            data = await self._state.query(
                "GET",
                f"/guilds/{self.id}/members?limit={http_limit}&after={int(after_id)}",
            )

            if not data.response:
                return

            if len(data.response) < 1000:
                limit = 0

            after = int(data.response[-1]["user"]["id"])

            for member_data in data.response:
                yield self._state.bot.create_member_from_data(
                    member_data, guild=self
                )

    async def fetch_regions(self) -> list["VoiceRegion"]:
        """ Fetches all the voice regions for the guild. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/regions"
        )

        return [
            VoiceRegion(data=data)
            for data in r.response
        ]

    async def fetch_invites(self) -> list["Invite"]:
        """ Fetches all the invites for the guild. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/invites"
        )

        return [
            self._state.bot.create_invite_from_data(data)
            for data in r.response
        ]

    async def fetch_vanity_url(self) -> GuildVanityURL:
        """
        Fetches the vanity URL code of the guild and how many times it has been used.

        Requires the `MANAGE_GUILD` permission.
        """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/vanity-url"
        )

        return GuildVanityURL(
            code=r.response.get("code"),
            uses=r.response.get("uses", 0)
        )

    async def fetch_webhooks(self) -> list[Webhook]:
        """
        Fetches all the webhooks in the guild.

        Requires the `MANAGE_WEBHOOKS` permission.
        """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/webhooks"
        )

        return [
            Webhook(state=self._state, data=data)
            for data in r.response
        ]

    def _ban_delete_time_converter(
        self,
        delete_message_days: int | None = 0,
        delete_message_seconds: int | None = 0,
    ) -> int:
        delete_seconds = 0

        if delete_message_days and delete_message_seconds:
            raise ValueError("Cannot specify both delete_message_days and delete_message_seconds")

        if delete_message_days:
            if delete_message_days not in range(8):
                raise ValueError("delete_message_days must be between 0 and 7")
            delete_seconds = int(timedelta(days=delete_message_days).total_seconds())

        if delete_message_seconds:
            if delete_message_seconds not in range(604801):
                raise ValueError("delete_message_seconds must be between 0 and 604,800")
            delete_seconds = delete_message_seconds

        return delete_seconds

    async def bulk_ban(
        self,
        *members: "Member | PartialMember | int",
        delete_message_days: int | None = 0,
        delete_message_seconds: int | None = 0,
        reason: str | None = None,
    ) -> list["PartialMember"]:
        """
        Ban multiple members from the server.

        Parameters
        ----------
        *members
            The members to ban
        delete_message_days
            How many days of messages to delete
        delete_message_seconds
            How many seconds of messages to delete
        reason
            The reason for banning the members

        Returns
        -------
            The banned members
        """
        payload: dict[str, list[str] | int] = {
            # To avoid duplicate IDs, we use set()
            "user_ids": list(set([str(int(g)) for g in members]))
        }

        if not payload["user_ids"]:
            raise ValueError("Cannot ban an empty list of members")

        if len(payload["user_ids"]) > 200:
            raise ValueError("Cannot ban more than 200 members at once")

        if delete_message_days or delete_message_seconds:
            payload["delete_message_seconds"] = self._ban_delete_time_converter(
                delete_message_days=delete_message_days,
                delete_message_seconds=delete_message_seconds
            )

        r = await self._state.query(
            "POST",
            f"/guilds/{self.id}/bulk-ban",
            reason=reason,
            json=payload
        )

        if not (banned_users := r.response.get("banned_users", [])):
            return []

        return [
            self.get_partial_member(int(g))
            for g in banned_users
        ]

    async def ban(
        self,
        member: "Member | PartialMember | int",
        *,
        delete_message_days: int | None = 0,
        delete_message_seconds: int | None = 0,
        reason: str | None = None,
    ) -> None:
        """
        Ban a member from the server.

        Parameters
        ----------
        member
            The member to ban
        reason
            The reason for banning the member
        delete_message_days
            How many days of messages to delete
        delete_message_seconds
            How many seconds of messages to delete
        """
        payload = {}
        if delete_message_days or delete_message_seconds:
            payload["delete_message_seconds"] = self._ban_delete_time_converter(
                delete_message_days=delete_message_days,
                delete_message_seconds=delete_message_seconds
            )

        await self._state.query(
            "PUT",
            f"/guilds/{self.id}/bans/{int(member)}",
            json=payload,
            res_method="text",
            reason=reason
        )

    async def unban(
        self,
        member: "Member | PartialMember | int",
        *,
        reason: str | None = None
    ) -> None:
        """
        Unban a member from the server.

        Parameters
        ----------
        member
            The member to unban
        reason
            The reason for unbanning the member
        """
        await self._state.query(
            "DELETE",
            f"/guilds/{self.id}/bans/{int(member)}",
            reason=reason,
            res_method="text"
        )

    async def kick(
        self,
        member: "Member | PartialMember | int",
        *,
        reason: str | None = None
    ) -> None:
        """
        Kick a member from the server.

        Parameters
        ----------
        member
            The member to kick
        reason
            The reason for kicking the member
        """
        await self._state.query(
            "DELETE",
            f"/guilds/{self.id}/members/{int(member)}",
            reason=reason,
            res_method="text"
        )

    async def fetch_channels(self) -> list["BaseChannel"]:
        """ Fetches all the channels in the guild. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/channels"
        )

        return [
            PartialChannel.from_dict(
                state=self._state,
                data=data
            )
            for data in r.response
        ]

    async def edit_channel_positions(
        self,
        *positions: GuildChannelPosition
    ) -> None:
        """
        Edits the positions of multiple channels in the guild.

        Requires the `MANAGE_CHANNELS` permission, and `MANAGE_ROLES` if `lock_permissions` is used.
        Only one channel per request can have its `parent_id` changed.

        Parameters
        ----------
        positions
            The channel position changes to apply

        Raises
        ------
        ValueError
            No channel positions were provided
        """
        if not positions:
            raise ValueError("At least one channel position must be provided")

        await self._state.query(
            "PATCH",
            f"/guilds/{self.id}/channels",
            json=[g.to_dict() for g in positions],
            res_method="text"
        )

    async def fetch_audit_logs(
        self,
        *,
        before: "datetime | AuditLogEntry | Snowflake | int | None" = None,
        after: "datetime | AuditLogEntry | Snowflake | int | None" = None,
        user: Snowflake | int | None = None,
        action: AuditLogType | None = None,
        limit: int | None = 100,
    ) -> AsyncIterator["AuditLogEntry"]:
        """
        Fetches the audit logs for the guild.

        Parameters
        ----------
        before
            Consider only entries before given entry
        after
            Consider only entries after given entry
        user
            Consider only entries made by given user
        action
            Consider only entries with given action
        limit
            The maximum amount of messages to fetch.

        Yields
        ------
            The audit logs for the guild
        """
        async def _get_history(limit: int, **kwargs) -> "HTTPResponse[dict]":
            params = {"limit": limit}
            for key, value in kwargs.items():
                if value is None:
                    continue
                params[key] = utils.normalize_entity_id(value)

            return await self._state.query(
                "GET",
                f"/guilds/{self.id}/audit-logs",
                params=params
            )

        async def _after_http(
            http_limit: int,
            after_id: int | None,
            limit: int | None,
            **kwargs
        ) -> tuple[dict, int | None, int | None]:
            r = await _get_history(limit=http_limit, after=after_id, **kwargs)

            if data_ := r.response.get("audit_log_entries", []):
                if limit is not None:
                    limit -= len(data_)
                after_id = int(data_[0]["id"])

            return r.response, after_id, limit

        async def _before_http(
            http_limit: int,
            before_id: int | None,
            limit: int | None,
            **kwargs
        ) -> tuple[dict, int | None, int | None]:
            r = await _get_history(limit=http_limit, before=before_id, **kwargs)

            if data_ := r.response.get("audit_log_entries", []):
                if limit is not None:
                    limit -= len(data_)
                before_id = int(data_[-1]["id"])

            return r.response, before_id, limit

        if after:
            strategy, state = _after_http, utils.normalize_entity_id(after)
        elif before:
            strategy, state = _before_http, utils.normalize_entity_id(before)
        else:
            strategy, state = _before_http, None

        search_kwargs = {}

        if user is not None:
            search_kwargs["user_id"] = utils.normalize_entity_id(user)
        if action is not None:
            search_kwargs["action_type"] = int(action)

        while True:
            http_limit: int = 100 if limit is None else min(limit, 100)
            if http_limit <= 0:
                break

            strategy: Callable
            data, state, limit = await strategy(http_limit, state, limit, **search_kwargs)

            users = {
                int(g["id"]): self._state.bot.create_user_from_data(g)
                for g in data.get("users", [])
            }

            i = 0
            for entry in data["audit_log_entries"]:
                yield self._state.bot.create_audit_log_entry_from_data(
                    entry, guild=self, users=users
                )
                i += 1

            if i < 100:
                break

    async def search_members(
        self,
        query: str,
        *,
        limit: int | None = 100
    ) -> list["Member"]:
        """
        Search for members in the guild.

        Parameters
        ----------
        query
            The query to search for
        limit
            The maximum amount of members to return

        Returns
        -------
            The members that matched the query

        Raises
        ------
        ValueError
            If the limit is not between 1 and 1000
        """
        if limit not in range(1, 1001):
            raise ValueError("Limit must be between 1 and 1000")

        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/members/search",
            params={
                "query": query,
                "limit": limit
            }
        )

        return [
            self._state.bot.create_member_from_data(m, guild=self)
            for m in r.response
        ]

    async def fetch_integrations(self) -> list["Integration"]:
        """
        Fetches the integrations for the guild.

        This requires the `MANAGE_GUILD` permission.
        """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.id}/integrations"
        )

        return [
            self._state.bot.create_integration_from_data(data, guild=self)
            for data in r.response
        ]

    async def delete(self) -> None:
        """ Delete the guild (the bot must own the server). """
        await self._state.query(
            "DELETE",
            f"/guilds/{self.id}",
            res_method="text"
        )

    async def edit(
        self,
        *,
        name: str | MISSING | None = MISSING,
        verification_level: VerificationLevel | MISSING | None = MISSING,
        default_message_notifications: DefaultNotificationLevel | MISSING | None = MISSING,
        explicit_content_filter: ContentFilterLevel | MISSING | None = MISSING,
        afk_channel_id: "VoiceChannel | PartialChannel | int | MISSING | None" = MISSING,
        afk_timeout: int | MISSING | None = MISSING,
        icon: File | bytes | MISSING | None = MISSING,
        owner_id: "Member | PartialMember | int | MISSING | None" = MISSING,
        splash: File | bytes | MISSING | None = MISSING,
        discovery_splash: File | MISSING | None = MISSING,
        banner: File | bytes | MISSING | None = MISSING,
        system_channel_id: "TextChannel | PartialChannel | int | MISSING | None" = MISSING,
        system_channel_flags: SystemChannelFlags | MISSING | None = MISSING,
        rules_channel_id: "TextChannel | PartialChannel | int | MISSING | None" = MISSING,
        public_updates_channel_id: "TextChannel | PartialChannel | int | MISSING | None" = MISSING,
        preferred_locale: str | MISSING | None = MISSING,
        description: str | MISSING | None = MISSING,
        features: list[str] | MISSING | None = MISSING,
        premium_progress_bar_enabled: bool | MISSING | None = MISSING,
        safety_alerts_channel_id: "TextChannel | PartialChannel | int | MISSING | None" = MISSING,
        reason: str | None = None
    ) -> "PartialGuild":
        """
        Edit the guild.

        Parameters
        ----------
        name
            New name of the guild
        verification_level
            Verification level of the guild
        default_message_notifications
            Default message notification level of the guild
        explicit_content_filter
            Explicit content filter level of the guild
        afk_channel_id
            AFK channel of the guild
        afk_timeout
            AFK timeout of the guild
        icon
            Icon of the guild
        owner_id
            Owner of the guild
        splash
            Splash of the guild
        discovery_splash
            Discovery splash of the guild
        banner
            Banner of the guild
        system_channel_id
            System channel of the guild
        system_channel_flags
            System channel flags of the guild
        rules_channel_id
            Rules channel of the guild
        public_updates_channel_id
            Public updates channel of the guild
        preferred_locale
            Preferred locale of the guild
        description
            Description of the guild
        features
            Features of the guild
        premium_progress_bar_enabled
            Whether the premium progress bar is enabled
        safety_alerts_channel_id
            Safety alerts channel of the guild
        reason
            The reason for editing the guild

        Returns
        -------
            The edited guild
        """
        payload = {}

        if name is not MISSING:
            payload["name"] = name
        if verification_level is not MISSING:
            payload["verification_level"] = int(verification_level or 0)
        if default_message_notifications is not MISSING:
            payload["default_message_notifications"] = int(default_message_notifications or 0)
        if explicit_content_filter is not MISSING:
            payload["explicit_content_filter"] = int(explicit_content_filter or 0)
        if afk_channel_id is not MISSING:
            payload["afk_channel_id"] = str(int(afk_channel_id)) if afk_channel_id else None
        if afk_timeout is not MISSING:
            payload["afk_timeout"] = int(afk_timeout or 0)
        if icon is not MISSING:
            payload["icon"] = utils.bytes_to_base64(icon) if icon else None
        if owner_id is not MISSING:
            payload["owner_id"] = str(int(owner_id)) if owner_id else None
        if splash is not MISSING:
            payload["splash"] = (
                utils.bytes_to_base64(splash)
                if splash else None
            )
        if discovery_splash is not MISSING:
            payload["discovery_splash"] = (
                utils.bytes_to_base64(discovery_splash)
                if discovery_splash else None
            )
        if banner is not MISSING:
            payload["banner"] = (
                utils.bytes_to_base64(banner)
                if banner else None
            )
        if system_channel_id is not MISSING:
            payload["system_channel_id"] = (
                str(int(system_channel_id))
                if system_channel_id else None
            )
        if system_channel_flags is not MISSING:
            payload["system_channel_flags"] = (
                int(system_channel_flags)
                if system_channel_flags else None
            )
        if rules_channel_id is not MISSING:
            payload["rules_channel_id"] = (
                str(int(rules_channel_id))
                if rules_channel_id else None
            )
        if public_updates_channel_id is not MISSING:
            payload["public_updates_channel_id"] = (
                str(int(public_updates_channel_id))
                if public_updates_channel_id else None
            )
        if preferred_locale is not MISSING:
            payload["preferred_locale"] = str(preferred_locale)
        if description is not MISSING:
            payload["description"] = str(description)
        if features is not MISSING:
            payload["features"] = features
        if premium_progress_bar_enabled is not MISSING:
            payload["premium_progress_bar_enabled"] = bool(premium_progress_bar_enabled)
        if safety_alerts_channel_id is not MISSING:
            payload["safety_alerts_channel_id"] = (
                str(int(safety_alerts_channel_id))
                if safety_alerts_channel_id else None
            )

        r = await self._state.query(
            "PATCH",
            f"/guilds/{self.id}",
            json=payload,
            reason=reason
        )

        return self._state.bot.create_guild_from_data(r.response)


class Guild(PartialGuild):
    """ Represents a guild (server) in Discord. """

    __slots__ = (
        "_raw_banner",
        "_raw_discovery_splash",
        "_raw_icon",
        "_raw_splash",
        "afk_channel_id",
        "afk_timeout",
        "application_id",
        "approximate_member_count",
        "approximate_presence_count",
        "default_message_notifications",
        "description",
        "explicit_content_filter",
        "features",
        "incidents_data",
        "latest_onboarding_question_id",
        "max_members",
        "max_stage_video_channel_users",
        "max_video_channel_users",
        "mfa_level",
        "name",
        "nsfw",
        "nsfw_level",
        "owner_id",
        "preferred_locale",
        "premium_progress_bar_enabled",
        "premium_subscription_count",
        "premium_tier",
        "public_updates_channel_id",
        "region",
        "rules_channel_id",
        "safety_alerts_channel_id",
        "system_channel_flags",
        "system_channel_id",
        "vanity_url_code",
        "verification_level",
        "welcome_screen",
        "widget_channel_id",
        "widget_enabled",
    )

    _GUILD_LIMITS: ClassVar[dict[int, _GuildLimits]] = {
        0: _GuildLimits(emojis=50, stickers=5, bitrate=96_000, filesize=20_971_520, soundboards=8),
        1: _GuildLimits(emojis=100, stickers=15, bitrate=128_000, filesize=20_971_520, soundboards=24),
        2: _GuildLimits(emojis=150, stickers=30, bitrate=256_000, filesize=52_428_800, soundboards=36),
        3: _GuildLimits(emojis=250, stickers=60, bitrate=384_000, filesize=104_857_600, soundboards=48),
    }

    def __init__(self, *, state: "DiscordAPI", data: dict, populate_cache: bool = True):
        super().__init__(state=state, id=int(data["id"]))

        self.afk_channel_id: int | None = utils.get_int(data, "afk_channel_id")
        """ The ID of the AFK channel, if any. """

        self.afk_timeout: int = data.get("afk_timeout", 0)
        """ The AFK timeout in seconds. """

        self.application_id: int | None = utils.get_int(data, "application_id")
        """ The ID of the application that created the guild, if bot-created. """

        self.approximate_member_count: int | None = data.get("approximate_member_count")
        """ The approximate number of members in the guild, only available when fetched with `with_counts`. """

        self.approximate_presence_count: int | None = data.get("approximate_presence_count")
        """ The approximate number of non-offline members in the guild, only available when fetched with `with_counts`. """

        self.default_message_notifications: int = data.get("default_message_notifications", 0)
        """ The default message notification level of the guild. """

        self.description: str | None = data.get("description")
        """ The description of the guild. """

        self._raw_icon: str | None = data.get("icon")
        self._raw_banner: str | None = data.get("banner")
        self._raw_splash: str | None = data.get("splash")
        self._raw_discovery_splash: str | None = data.get("discovery_splash")

        self.explicit_content_filter: int = data.get("explicit_content_filter", 0)
        """ The explicit content filter level of the guild. """

        self.features: tuple[str, ...] = state.cache.intern_features(data.get("features"))
        """ The features of the guild. """

        self.latest_onboarding_question_id: int | None = utils.get_int(data, "latest_onboarding_question_id")
        """ The ID of the latest onboarding question, if any. """

        self.max_members: int = data.get("max_members", 0)
        """ The maximum number of members in the guild. """

        self.max_stage_video_channel_users: int = data.get("max_stage_video_channel_users", 0)
        """ The maximum number of users in a stage video channel. """

        self.max_video_channel_users: int = data.get("max_video_channel_users", 0)
        """ The maximum number of users in a video channel. """

        self.mfa_level: MFALevel = MFALevel(data.get("mfa_level", 0))
        """ The MFA level of the guild. """

        self.name: str = data["name"]
        """ The name of the guild. """

        self.nsfw: bool = data.get("nsfw", False)
        """ Whether the guild is marked as NSFW. """

        self.nsfw_level: NSFWLevel = NSFWLevel(data.get("nsfw_level", 0))
        """ The NSFW level of the guild. """

        self.owner_id: int | None = utils.get_int(data, "owner_id")
        """ The ID of the owner of the guild, if any. """

        self.preferred_locale: str | None = (
            sys.intern(locale) if (locale := data.get("preferred_locale")) else None
        )
        """ The preferred locale of the guild. """

        self.premium_progress_bar_enabled: bool = data.get("premium_progress_bar_enabled", False)
        """ Whether the premium progress bar is enabled. """

        self.premium_subscription_count: int = data.get("premium_subscription_count", 0)
        """ The number of premium subscriptions in the guild. """

        self.premium_tier: PremiumTier = PremiumTier(data.get("premium_tier", 0))
        """ The premium tier of the guild. """

        self.public_updates_channel_id: int | None = utils.get_int(data, "public_updates_channel_id")
        """ The ID of the public updates channel, if any. """

        self.region: str | None = sys.intern(region) if (region := data.get("region")) else None
        """ The voice region of the guild, if any. """

        self.rules_channel_id: int | None = utils.get_int(data, "rules_channel_id")
        """ The ID of the rules channel, if any. """

        self.safety_alerts_channel_id: int | None = utils.get_int(data, "safety_alerts_channel_id")
        """ The ID of the safety alerts channel, if any. """

        self.system_channel_flags: int = data.get("system_channel_flags", 0)
        """ The system channel flags of the guild. """

        self.system_channel_id: int | None = utils.get_int(data, "system_channel_id")
        """ The ID of the system channel, if any. """

        self.vanity_url_code: str | None = data.get("vanity_url_code")
        """ The vanity URL code of the guild, if any. """

        self.verification_level: VerificationLevel = VerificationLevel(data.get("verification_level", 0))
        """ The verification level of the guild. """

        self.widget_channel_id: int | None = utils.get_int(data, "widget_channel_id")
        """ The ID of the widget channel, if any. """

        self.widget_enabled: bool = data.get("widget_enabled", False)
        """ Whether the widget is enabled for the guild. """

        self.incidents_data: GuildIncidentsData | None = None
        """ The security incident actions taken on the guild, if any. """

        self.welcome_screen: WelcomeScreen | None = None
        """ The welcome screen of the guild, if it's a Community guild and this was returned in an Invite's guild object. """

        self._from_data(data, populate_cache=populate_cache)

    def __str__(self) -> str:
        return self.name

    def __repr__(self) -> str:
        return f"<Guild id={self.id} name='{self.name}'>"

    def _from_data(self, data: dict, *, populate_cache: bool = True) -> None:
        if populate_cache:
            self._cache_roles = {
                int(g["id"]): self._state.bot.create_role_from_data(g, guild=self)
                for g in data.get("roles", [])
            }

            self._cache_emojis = {
                int(g["id"]): self._state.bot.create_emoji_from_data(g, guild=self)
                for g in data.get("emojis", [])
            }

            self._cache_stickers = {
                int(g["id"]): self._state.bot.create_sticker_from_data(g, guild=self)
                for g in data.get("stickers", [])
            }

        if incidents_data := data.get("incidents_data"):
            self.incidents_data = GuildIncidentsData._from_data(incidents_data)

        if welcome_screen := data.get("welcome_screen"):
            self.welcome_screen = WelcomeScreen(
                state=self._state,
                guild_id=self.id,
                data=welcome_screen
            )

        if member_count := data.get("member_count"):
            self.member_count = member_count

    def _update(self, data: dict) -> None:
        """ Update the guild from the data. """
        self._raw_icon = data.get("icon")
        self._raw_banner = data.get("banner")
        self._raw_splash = data.get("splash")
        self._raw_discovery_splash = data.get("discovery_splash")

        self.afk_channel_id: int | None = utils.get_int(data, "afk_channel_id")
        self.afk_timeout: int = data.get("afk_timeout", 0)
        self.application_id: int | None = utils.get_int(data, "application_id")
        self.approximate_member_count: int | None = data.get("approximate_member_count")
        self.approximate_presence_count: int | None = data.get("approximate_presence_count")
        self.default_message_notifications: int = data.get("default_message_notifications", 0)
        self.description: str | None = data.get("description")
        self.explicit_content_filter: int = data.get("explicit_content_filter", 0)
        self.features: tuple[str, ...] = self._state.cache.intern_features(data.get("features"))

        self.incidents_data: GuildIncidentsData | None = None
        if incidents_data := data.get("incidents_data"):
            self.incidents_data = GuildIncidentsData._from_data(incidents_data)

        self.latest_onboarding_question_id: int | None = utils.get_int(data, "latest_onboarding_question_id")
        self.max_members: int = data.get("max_members", 0)
        self.max_stage_video_channel_users: int = data.get("max_stage_video_channel_users", 0)
        self.max_video_channel_users: int = data.get("max_video_channel_users", 0)
        self.mfa_level: MFALevel = MFALevel(data.get("mfa_level", 0))
        self.name: str = data["name"]
        self.nsfw: bool = data.get("nsfw", False)
        self.nsfw_level: NSFWLevel = NSFWLevel(data.get("nsfw_level", 0))
        self.owner_id: int | None = utils.get_int(data, "owner_id")
        self.preferred_locale: str | None = (
            sys.intern(locale) if (locale := data.get("preferred_locale")) else None
        )
        self.premium_progress_bar_enabled: bool = data.get("premium_progress_bar_enabled", False)
        self.premium_subscription_count: int = data.get("premium_subscription_count", 0)
        self.premium_tier: PremiumTier = PremiumTier(data.get("premium_tier", 0))
        self.public_updates_channel_id: int | None = utils.get_int(data, "public_updates_channel_id")
        self.region: str | None = sys.intern(region) if (region := data.get("region")) else None
        self.rules_channel_id: int | None = utils.get_int(data, "rules_channel_id")
        self.safety_alerts_channel_id: int | None = utils.get_int(data, "safety_alerts_channel_id")
        self.system_channel_flags: int = data.get("system_channel_flags", 0)
        self.system_channel_id: int | None = utils.get_int(data, "system_channel_id")
        self.vanity_url_code: str | None = data.get("vanity_url_code")
        self.verification_level: VerificationLevel = VerificationLevel(data.get("verification_level", 0))
        self.welcome_screen: WelcomeScreen | None = (
            WelcomeScreen(state=self._state, guild_id=self.id, data=data["welcome_screen"])
            if data.get("welcome_screen") else None
        )
        self.widget_channel_id: int | None = utils.get_int(data, "widget_channel_id")
        self.widget_enabled: bool = data.get("widget_enabled", False)

    @property
    def owner(self) -> "Member | PartialMember | None":
        """ The owner of the guild, if any. """
        if not self.owner_id:
            return None

        return self.get_member(self.owner_id) or self.get_partial_member(self.owner_id)

    @property
    def afk_channel(self) -> "BaseChannel | PartialChannel | None":
        """ The AFK channel of the guild, if any. """
        if not self.afk_channel_id:
            return None

        return self.get_channel(self.afk_channel_id) or self.get_partial_channel(self.afk_channel_id)

    @property
    def system_channel(self) -> "BaseChannel | PartialChannel | None":
        """ The system channel of the guild, if any. """
        if not self.system_channel_id:
            return None

        return self.get_channel(self.system_channel_id) or self.get_partial_channel(self.system_channel_id)

    @property
    def rules_channel(self) -> "BaseChannel | PartialChannel | None":
        """ The rules channel of the guild, if any. """
        if not self.rules_channel_id:
            return None

        return self.get_channel(self.rules_channel_id) or self.get_partial_channel(self.rules_channel_id)

    @property
    def public_updates_channel(self) -> "BaseChannel | PartialChannel | None":
        """ The public updates channel of the guild, if any. """
        if not self.public_updates_channel_id:
            return None

        return (
            self.get_channel(self.public_updates_channel_id) or
            self.get_partial_channel(self.public_updates_channel_id)
        )

    @property
    def safety_alerts_channel(self) -> "BaseChannel | PartialChannel | None":
        """ The safety alerts channel of the guild, if any. """
        if not self.safety_alerts_channel_id:
            return None

        return (
            self.get_channel(self.safety_alerts_channel_id) or
            self.get_partial_channel(self.safety_alerts_channel_id)
        )

    @property
    def widget_channel(self) -> "BaseChannel | PartialChannel | None":
        """ The widget channel of the guild, if any. """
        if not self.widget_channel_id:
            return None

        return self.get_channel(self.widget_channel_id) or self.get_partial_channel(self.widget_channel_id)

    @property
    def emojis_limit(self) -> int:
        """ The maximum amount of emojis the guild can have. """
        return max(
            200 if "MORE_EMOJI" in self.features else 50,
            self._GUILD_LIMITS[int(self.premium_tier)].emojis
        )

    @property
    def stickers_limit(self) -> int:
        """ The maximum amount of stickers the guild can have. """
        return max(
            60 if "MORE_STICKERS" in self.features else 0,
            self._GUILD_LIMITS[int(self.premium_tier)].stickers
        )

    @property
    def bitrate_limit(self) -> int:
        """ The maximum bitrate the guild can have. """
        return max(
            self._GUILD_LIMITS[1].bitrate if "VIP_REGIONS" in self.features else 96_000,
            self._GUILD_LIMITS[int(self.premium_tier)].bitrate
        )

    @property
    def filesize_limit(self) -> int:
        """ The maximum filesize the guild can have. """
        return self._GUILD_LIMITS[int(self.premium_tier)].filesize

    @property
    def icon(self) -> Asset | None:
        """ The guild's icon. """
        if self._raw_icon is None:
            return None
        return Asset._from_guild_image(self._state, self.id, self._raw_icon, path="icons")

    @property
    def banner(self) -> Asset | None:
        """ The guild's banner. """
        if self._raw_banner is None:
            return None
        return Asset._from_guild_image(self._state, self.id, self._raw_banner, path="banners")

    @property
    def splash(self) -> Asset | None:
        """ The guild's invite splash. """
        if self._raw_splash is None:
            return None
        return Asset._from_guild_image(self._state, self.id, self._raw_splash, path="splashes")

    @property
    def discovery_splash(self) -> Asset | None:
        """ The guild's discovery splash, only present for guilds with the DISCOVERABLE feature. """
        if self._raw_discovery_splash is None:
            return None
        return Asset._from_guild_image(self._state, self.id, self._raw_discovery_splash, path="discovery-splashes")

    @property
    def default_role(self) -> Role:
        """ The guild's default role, which is always provided. """
        role = self.get_role(self.id)
        if not role:
            raise ValueError("The default Guild role was somehow not found...?")
        return role

    @property
    def premium_subscriber_role(self) -> Role | None:
        """ The guild's premium subscriber role if available. """
        return next(
            (
                r for r in self._cache_roles.values()
                if isinstance(r, Role) and r.is_premium_subscriber()
            ),
            None
        )

    @property
    def self_role(self) -> Role | None:
        """ The guild's bot role if available. """
        return next(
            (
                r for r in self._cache_roles.values()
                if isinstance(r, Role) and
                r.bot_id and
                r.bot_id == self._state.bot.application_id
            ),
            None
        )

    def get_role(self, role_id: int) -> Role | None:
        """
        Get a role from the guild.

        This simply returns the role from the role list in this object if it exists

        Parameters
        ----------
        role_id
            The ID of the role to get

        Returns
        -------
            The role with the given ID, if it exists.
        """
        role = self._cache_roles.get(role_id)
        return role if isinstance(role, Role) else None

    def get_role_by_name(self, role_name: str) -> Role | None:
        """
        Gets the first role with the specified name.

        Parameters
        ----------
        role_name
            The name of the role to get (case sensitive)

        Returns
        -------
            The role with the given name, if it exists.
        """
        return next((
            r for r in self._cache_roles.values()
            if isinstance(r, Role) and
            r.name == role_name
        ), None)

    def get_member_top_role(self, member: "Member") -> Role | None:
        """
        Get the top role of a member, because Discord API does not order roles.

        Parameters
        ----------
        member
            The member to get the top role of

        Returns
        -------
            The top role of the member
        """
        role_ids = member.role_ids
        if not role_ids:
            return None

        top_role: Role | None = None

        for r_id in role_ids:
            r = self._cache_roles.get(r_id)
            if (
                isinstance(r, Role) and
                (top_role is None or r.position > top_role.position)
            ):
                top_role = r

        return top_role
