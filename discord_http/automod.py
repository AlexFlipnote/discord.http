from typing import TYPE_CHECKING, Self, Any

from . import utils
from .channel import PartialChannel
from .enums import (
    AutoModRulePresetType, AutoModRuleTriggerType,
    AutoModRuleActionType, AutoModRuleEventType
)
from .object import PartialBase, Snowflake
from .role import PartialRole
from .user import PartialUser

if TYPE_CHECKING:
    from .guild import PartialGuild, Guild
    from .http import DiscordAPI

MISSING = utils.MISSING

__all__ = (
    "AutoModRule",
    "AutoModRuleAction",
    "AutoModRuleTriggers",
    "PartialAutoModRule",
)


class AutoModRuleTriggers:
    """ Represents the triggers for an auto moderation rule. """

    __slots__ = (
        "allow_list",
        "keyword_filter",
        "mention_raid_protection_enabled",
        "mention_total_limit",
        "presets",
        "regex_patterns",
    )

    def __init__(
        self,
        *,
        keyword_filter: list[str] | None = None,
        regex_patterns: list[str] | None = None,
        presets: list[AutoModRulePresetType] | None = None,
        allow_list: list[str] | None = None,
        mention_total_limit: int | None = None,
        mention_raid_protection_enabled: bool = False
    ):
        self.keyword_filter: list[str] | None = keyword_filter
        """ List of keywords to filter. """

        self.regex_patterns: list[str] | None = regex_patterns
        """ List of regex patterns to filter. """

        self.presets: list[AutoModRulePresetType] | None = presets
        """ List of auto moderation presets to filter. """

        self.allow_list: list[str] | None = allow_list
        """ List of keywords that are allowed and will not trigger the rule. """

        self.mention_total_limit: int | None = mention_total_limit
        """ How many unique mentions are allowed before trigger. """

        self.mention_raid_protection_enabled: bool = mention_raid_protection_enabled
        """ Whether this should apply for raids. """

    def __repr__(self) -> str:
        parts = []

        if self.keyword_filter:
            parts.append(f"keyword_filter={self.keyword_filter}")
        if self.regex_patterns:
            parts.append(f"regex_patterns={self.regex_patterns}")
        if self.presets:
            parts.append(f"presets={self.presets}")
        if self.allow_list:
            parts.append(f"allow_list={self.allow_list}")
        if self.mention_total_limit:
            parts.append(f"mention_total_limit={self.mention_total_limit}")
        if self.mention_raid_protection_enabled:
            parts.append("mention_raid_protection_enabled=True")

        return f"<AutoModTriggers {' '.join(parts)}>"

    def to_dict(self) -> dict:
        """ The auto moderation rule as a dictionary. """
        payload = {}

        if self.keyword_filter is not None:
            payload["keyword_filter"] = [str(g) for g in self.keyword_filter]
        if self.regex_patterns is not None:
            payload["regex_patterns"] = [str(g) for g in self.regex_patterns]
        if self.presets is not None:
            payload["presets"] = [int(g) for g in self.presets]
        if self.allow_list is not None:
            payload["allow_list"] = [str(g) for g in self.allow_list]
        if self.mention_total_limit is not None:
            payload["mention_total_limit"] = int(self.mention_total_limit)
        if self.mention_raid_protection_enabled is not None:
            payload["mention_raid_protection_enabled"] = self.mention_raid_protection_enabled

        return payload

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        """
        Create an auto moderation rule from a dictionary.

        Parameters
        ----------
        data
            The dictionary to create the auto moderation rule from

        Returns
        -------
            The auto moderation rule
        """
        return cls(
            keyword_filter=data.get("keyword_filter"),
            regex_patterns=data.get("regex_patterns"),
            presets=data.get("presets"),
            allow_list=data.get("allow_list"),
            mention_total_limit=data.get("mention_total_limit"),
            mention_raid_protection_enabled=data.get("mention_raid_protection_enabled", False)
        )


class AutoModRuleAction:
    """ Represents an action for an auto moderation rule. """

    __slots__ = (
        "channel_id",
        "custom_message",
        "duration_seconds",
        "type",
    )

    def __init__(
        self,
        *,
        type: AutoModRuleActionType,  # ruff: ignore[builtin-parameter-shadowing]
        channel_id: Snowflake | int | None = None,
        duration_seconds: int | None = None,
        custom_message: str | None = None,
    ):
        self.type: AutoModRuleActionType = type
        """ The type of action to take when the auto moderation rule is triggered. """

        self.channel_id: Snowflake | int | None = channel_id
        """ The channel to send the alert message to if action type is send_alert_message. """

        self.duration_seconds: int | None = duration_seconds
        """ The timeout duration in seconds if action type is timeout. """

        self.custom_message: str | None = custom_message
        """ The message shown to the user if action type is block_message. """

        if self.duration_seconds is not None:
            # 4 Week limit, let's just handle it
            self.duration_seconds = min(self.duration_seconds, 2419200)

    def __repr__(self) -> str:
        output = f"<AutoModAction type={self.type}"
        if self.channel_id:
            output += f" channel_id={self.channel_id}"
        if self.duration_seconds:
            output += f" duration_seconds={self.duration_seconds}"
        if self.custom_message:
            output += f" custom_message={self.custom_message}"

        return f"{output}>"

    def to_dict(self) -> dict:
        """ The auto moderation rule action as a dictionary. """
        payload = {
            "type": int(self.type),
            "metadata": {}
        }

        if self.channel_id is not None:
            payload["metadata"]["channel_id"] = str(self.channel_id)

        if self.duration_seconds is not None:
            payload["metadata"]["duration_seconds"] = int(self.duration_seconds)

        if self.custom_message is not None:
            payload["metadata"]["custom_message"] = self.custom_message

        return payload

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        """
        Create an auto moderation rule action from a dictionary.

        Parameters
        ----------
        data
            The dictionary to create the auto moderation rule action from

        Returns
        -------
            The auto moderation rule action
        """
        metadata = data.get("metadata", {})
        return cls(
            type=AutoModRuleActionType(data["type"]),
            channel_id=utils.get_int(metadata, "channel_id"),
            duration_seconds=metadata.get("duration_seconds", None),
            custom_message=metadata.get("custom_message", None)
        )

    @classmethod
    def create_message(cls, message: str) -> Self:
        """
        Create an auto moderation rule action to block a message.

        Parameters
        ----------
        message
            The message to block

        Returns
        -------
            The auto moderation rule action
        """
        return cls(
            type=AutoModRuleActionType.block_message,
            custom_message=str(message)
        )

    @classmethod
    def create_alert_location(cls, channel: Snowflake | int) -> Self:
        """
        Create an auto moderation rule action to send an alert message.

        Parameters
        ----------
        channel
            The channel to send the alert message to

        Returns
        -------
            The auto moderation rule action
        """
        return cls(
            type=AutoModRuleActionType.send_alert_message,
            channel_id=int(channel)
        )

    @classmethod
    def create_timeout(cls, seconds: int) -> Self:
        """
        Create an auto moderation rule action to timeout a user.

        Parameters
        ----------
        seconds
            The number of seconds to timeout the user for

        Returns
        -------
            The auto moderation rule action
        """
        return cls(
            type=AutoModRuleActionType.timeout,
            duration_seconds=int(seconds)
        )


class PartialAutoModRule(PartialBase):
    """ Represents a partial auto moderation rule, usually from an event. """

    __slots__ = (
        "_state",
        "guild_id",
    )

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
        """ The ID of the guild this automod rule is in. """

    def __repr__(self) -> str:
        return f"<PartialAutoModRule id={self.id}>"

    def __str__(self) -> str:
        return "PartialAutoModRule"

    @property
    def guild(self) -> "Guild | PartialGuild | None":
        """ The guild object this event is in. """
        if not self.guild_id:
            return None

        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    async def fetch(self) -> "AutoModRule":
        """ Fetches more information about the automod rule. """
        r = await self._state.query(
            "GET",
            f"/guilds/{self.guild_id}/auto-moderation/rules/{self.id}"
        )

        return AutoModRule(
            state=self._state,
            data=r.response
        )

    async def delete(self, *, reason: str | None = None) -> None:
        """
        Delete the automod rule.

        Parameters
        ----------
        reason
            Reason for deleting the automod
        """
        await self._state.query(
            "DELETE",
            f"/guilds/{self.guild_id}/auto-moderation/rules/{self.id}",
            reason=reason,
            res_method="text"
        )

    async def edit(
        self,
        *,
        name: str | MISSING | None = MISSING,
        event_type: AutoModRuleEventType | int | MISSING = MISSING,
        keyword_filter: list[str] | MISSING | None = MISSING,
        regex_patterns: list[str] | MISSING | None = MISSING,
        presets: list[AutoModRulePresetType] | MISSING | None = MISSING,
        allow_list: list[str] | MISSING | None = MISSING,
        mention_total_limit: int | MISSING | None = MISSING,
        mention_raid_protection_enabled: bool | MISSING = MISSING,
        alert_channel: Snowflake | int | MISSING | None = MISSING,
        timeout_seconds: int | MISSING | None = MISSING,
        message: str | MISSING | None = MISSING,
        enabled: bool | MISSING = MISSING,
        exempt_roles: list[Snowflake | int] | MISSING | None = MISSING,
        exempt_channels: list[Snowflake | int] | MISSING | None = MISSING,
        reason: str | None = None
    ) -> "AutoModRule":
        """
        Create an automod rule.

        Parameters
        ----------
        name
            Name of the automod
        event_type
            What type of event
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
            Reason for editing the automod

        Returns
        -------
            The automod that was just edited
        """
        payload: dict[str, Any] = {}

        if name is not MISSING:
            payload["name"] = str(name)
        if event_type is not MISSING:
            payload["event_type"] = int(event_type)

        if (
            alert_channel is not MISSING or
            timeout_seconds is not MISSING or
            message is not MISSING
        ):
            payload["actions"] = []

        if alert_channel is not MISSING:
            payload["actions"].append(
                AutoModRuleAction.create_alert_location(
                    int(alert_channel or -1)
                ).to_dict()
            )

        if timeout_seconds is not MISSING:
            payload["actions"].append(
                AutoModRuleAction.create_timeout(
                    int(timeout_seconds or -1)
                ).to_dict()
            )

        if message is not MISSING:
            payload["actions"].append(
                AutoModRuleAction.create_message(
                    str(message)
                ).to_dict()
            )

        if enabled is not MISSING:
            payload["enabled"] = bool(enabled)

        if isinstance(exempt_roles, list):
            payload["exempt_roles"] = [str(int(g)) for g in exempt_roles]

        if isinstance(exempt_channels, list):
            payload["exempt_channels"] = [str(int(g)) for g in exempt_channels]

        trigger_payload: dict[str, Any] = {
            k: v for k, v in {
                "keyword_filter": keyword_filter,
                "regex_patterns": regex_patterns,
                "presets": presets,
                "allow_list": allow_list,
                "mention_total_limit": mention_total_limit,
                "mention_raid_protection_enabled": mention_raid_protection_enabled
            }.items()
            if v is not MISSING
        }

        if trigger_payload:
            payload["trigger_metadata"] = AutoModRuleTriggers(
                **trigger_payload
            ).to_dict()

        r = await self._state.query(
            "PATCH",
            f"/guilds/{self.guild_id}/auto-moderation/rules/{self.id}",
            json=payload,
            reason=reason
        )

        return AutoModRule(
            state=self._state,
            data=r.response
        )


class AutoModRule(PartialAutoModRule):
    """ Represents an auto moderation rule in a guild. """

    __slots__ = (
        "_raw_exempt_channels",
        "_raw_exempt_roles",
        "actions",
        "creator_id",
        "enabled",
        "event_type",
        "name",
        "trigger_metadata",
        "trigger_type",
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
        """ The name of the automod rule. """

        self.creator_id: int = int(data["creator_id"])
        """ The ID of the user that created the automod rule. """

        self.event_type: AutoModRuleEventType = AutoModRuleEventType(data["event_type"])
        """ The type of event that triggers the automod rule. """

        self.trigger_type: AutoModRuleTriggerType = AutoModRuleTriggerType(data["trigger_type"])
        """ The type of trigger for the automod rule. """

        self.actions: list[AutoModRuleAction] = [
            AutoModRuleAction.from_dict(g)
            for g in data["actions"]
        ]
        """ The actions that the automod rule takes when triggered. """

        self.trigger_metadata: AutoModRuleTriggers | None = None
        """ The metadata for the trigger of the automod rule. """

        self.enabled: bool = data.get("enabled", False)
        """ Whether the automod rule is enabled or not. """

        self._raw_exempt_roles: list[int] = [int(g) for g in data.get("exempt_roles", [])]
        self._raw_exempt_channels: list[int] = [int(g) for g in data.get("exempt_channels", [])]

        self._from_data(data)

    def __repr__(self) -> str:
        return f"<AutoModRule id={self.id} name={self.name}>"

    def __str__(self) -> str:
        return self.name

    def _from_data(self, data: dict) -> None:
        if trigger_metadata := data.get("trigger_metadata"):
            self.trigger_metadata = AutoModRuleTriggers.from_dict(
                trigger_metadata
            )

    @property
    def creator(self) -> PartialUser:
        """ The user that created the automod rule in User object form. """
        return self._state.bot.get_partial_user(self.creator_id)

    @property
    def exempt_roles(self) -> list[PartialRole]:
        """ The roles that are exempt from the automod rule. """
        return [
            self._state.bot.get_partial_role(g, guild_id=self.guild_id)
            for g in self._raw_exempt_roles
        ]

    @property
    def exempt_channels(self) -> list[PartialChannel]:
        """ The channels that are exempt from the automod rule. """
        return [
            self._state.bot.get_partial_channel(g, guild_id=self.guild_id)
            for g in self._raw_exempt_channels
        ]
