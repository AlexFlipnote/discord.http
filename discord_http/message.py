import asyncio
import re

from collections.abc import AsyncIterator, Callable, Sequence
from datetime import timedelta, datetime
from io import BytesIO
from typing import TYPE_CHECKING, NamedTuple, Self

from . import utils
from .colour import Colour
from .embeds import Embed
from .emoji import EmojiParser
from .enums import (
    BaseThemeType, IntegrationType, InteractionType,
    MessageReferenceType, MessageType, ReactionType
)
from .errors import HTTPException
from .file import File
from .flags import AttachmentFlags, MessageFlags
from .mentions import AllowedMentions
from .utils import Snowflake
from .response import MessageResponse
from .role import Role, PartialRole
from .sticker import PartialSticker
from .user import User, PartialUser, Application
from .view import View

if TYPE_CHECKING:
    from .channel import BaseChannel, PartialChannel, PublicThread, Thread
    from .guild import Guild, PartialGuild
    from .http import DiscordAPI, HTTPResponse
    from .member import Member
    from .webhook import PartialWebhook

MISSING = utils.MISSING

__all__ = (
    "Attachment",
    "JumpURL",
    "Message",
    "MessageActivity",
    "MessageCall",
    "MessageInteraction",
    "MessagePin",
    "MessageReaction",
    "MessageReference",
    "MessageSnapshot",
    "PartialMessage",
    "Poll",
    "PollAnswer",
    "RoleSubscriptionData",
    "SharedClientTheme",
    "WebhookMessage",
)


def _prettify_content(
    content: str,
    *,
    guild: "Guild | PartialGuild | None",
    users: dict[int, str],
    channels: dict[int, str]
) -> str:
    """
    Replaces mentions in the content with their names, used by `pretty_content`.

    Anything missing from `users` and `channels` is looked up in the guild cache,
    mentions that can not be resolved are left as-is.
    """
    roles: dict[int, str] = {}

    def _user(m: re.Match) -> str:
        user_id = int(m.group(1))
        if user_id not in users and guild:
            member = guild.get_member(user_id)
            if name := getattr(member, "display_name", None):
                users[user_id] = name
        return f"@{users[user_id]}" if user_id in users else m.group(0)

    def _role(m: re.Match) -> str:
        role_id = int(m.group(1))
        if role_id not in roles and guild:
            role = guild.get_role(role_id)
            if isinstance(role, Role):
                roles[role_id] = role.name
        return f"@{roles[role_id]}" if role_id in roles else m.group(0)

    def _channel(m: re.Match) -> str:
        channel_id = int(m.group(1))
        if channel_id not in channels and guild:
            channel = guild.get_channel(channel_id)
            if name := getattr(channel, "name", None):
                channels[channel_id] = name
        return f"#{channels[channel_id]}" if channel_id in channels else m.group(0)

    content = utils.re_mention.sub(_user, content)
    content = utils.re_role.sub(_role, content)
    content = utils.re_slash_command.sub(r"/\1", content)
    return utils.re_channel.sub(_channel, content)


class MessageInteraction(Snowflake):
    """ Represents a message interaction. """

    __slots__ = (
        "_raw_authorizing_integration_owners",
        "_raw_type",
        "_state",
        "interacted_message_id",
        "name",
        "original_response_message_id",
        "target_message_id",
        "target_user",
        "triggering_interaction_metadata",
        "user",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict
    ):
        super().__init__(id=int(data["id"]))
        self._state = state
        self._raw_type: int = data["type"]

        self.name: str | None = data.get("name")
        """ The name of the interaction, if available. """

        self.user: User = state.bot.create_user_from_data(data["user"])
        """ The user who triggered the interaction. """

        self._raw_authorizing_integration_owners: dict[str, str] = data.get("authorizing_integration_owners") or {}

        self.original_response_message_id: int | None = utils.get_int(data, "original_response_message_id")
        """ The ID of the original response message, only present on follow-up messages. """

        self.target_user: User | None = (
            state.bot.create_user_from_data(target_user)
            if (target_user := data.get("target_user")) else None
        )
        """ The user the command was run on, only present on user commands. """

        self.target_message_id: int | None = utils.get_int(data, "target_message_id")
        """ The ID of the message the command was run on, only present on message commands. """

        self.interacted_message_id: int | None = utils.get_int(data, "interacted_message_id")
        """ The ID of the message that contained the component, only present on component interactions. """

        self.triggering_interaction_metadata: MessageInteraction | None = (
            MessageInteraction(state=state, data=triggering)
            if (triggering := data.get("triggering_interaction_metadata")) else None
        )
        """ The interaction that opened the modal, only present on modal submit interactions. """

    def __repr__(self) -> str:
        return f"<MessageInteraction id={self.id} type={self.type}>"

    @property
    def type(self) -> InteractionType:
        """ The type of the interaction. """
        return InteractionType(self._raw_type)

    @property
    def authorizing_integration_owners(self) -> dict[IntegrationType, int]:
        """ The installation contexts that authorized the interaction, with the guild or user ID as value. """
        return {
            IntegrationType(int(k)): int(v)
            for k, v in self._raw_authorizing_integration_owners.items()
        }


class MessageReaction:
    """ Represents a reaction to a message. """

    __slots__ = (
        "_channel_id",
        "_message_id",
        "_state",
        "burst_colors",
        "burst_count",
        "burst_me",
        "count",
        "emoji",
        "me",
        "me_burst",
        "normal_count",
    )

    def __init__(self, *, state: "DiscordAPI", message: "Message", data: dict):
        self._state = state
        self._channel_id = message.channel_id
        self._message_id = message.id

        count_details: dict = data.get("count_details") or {}

        self.count: int = int(data["count"])
        """ The number of users that reacted with this emoji. """

        self.normal_count: int = count_details.get("normal", self.count)
        """ The number of users that reacted with this emoji in normal mode. """

        self.me: bool = data.get("me", False)
        """ Whether the bot has reacted with this emoji. """

        self.emoji: EmojiParser = EmojiParser.from_dict(data["emoji"])
        """ The emoji that was used for the reaction. """

        self.me_burst: bool = data.get("me_burst", False)
        """ Whether the bot has reacted with this emoji in burst mode. """

        self.burst_me: bool = data.get("burst_me", False)
        """ Whether the bot has reacted with this emoji in burst mode. """

        self.burst_count: int = count_details.get("burst", data.get("burst_count", 0))
        """ The number of users that reacted with this emoji in burst mode. """

        self.burst_colors: list[Colour] = [
            Colour.from_hex(g)
            for g in data.get("burst_colors") or ()
        ]
        """ The colors of the burst reaction. """

    def __repr__(self) -> str:
        return (
            f"<MessageReaction emoji={self.emoji} count={self.count}>"
        )

    async def add(self) -> None:
        """ Make the bot react with this emoji. """
        parsed = utils.quote_path(self.emoji.to_reaction())
        await self._state.query(
            "PUT",
            f"/channels/{self._channel_id}/messages/{self._message_id}/reactions/{parsed}/@me",
            res_method="text"
        )

    async def remove(self, *, user_id: int | None = None) -> None:
        """
        Remove the reaction from the message.

        Parameters
        ----------
        user_id
            User ID to remove the reaction from
            If none provided, it will remove the reaction from the bot
        """
        parsed = utils.quote_path(self.emoji.to_reaction())
        target = str(int(user_id)) if user_id is not None else "@me"
        url = (
            f"/channels/{self._channel_id}/messages/{self._message_id}"
            f"/reactions/{parsed}/{target}"
        )

        await self._state.query(
            "DELETE",
            url,
            res_method="text"
        )

    async def fetch_users(
        self,
        *,
        type: ReactionType | int = ReactionType.normal,  # ruff: ignore[builtin-parameter-shadowing]
        after: Snowflake | int | None = None,
        limit: int | None = 100
    ) -> AsyncIterator[User]:
        """
        Fetch users who reacted with this emoji.

        Parameters
        ----------
        type
            The type of reaction to fetch, by default ReactionType.normal
        after
            The ID of the last user to fetch, by default None
        limit
            The maximum number of users to fetch, by default 100

        Yields
        ------
            An async iterator of users who reacted with this emoji.

        Yields
        ------
            Users who reacted with this emoji.
        """
        async def _get_history(
            limit: int,
            **kwargs
        ) -> "HTTPResponse[dict]":
            params = {"limit": min(limit, 100), "type": int(type)}
            for key, value in kwargs.items():
                if value is None:
                    continue
                params[key] = int(value)

            return await self._state.query(
                "GET",
                f"/channels/{self._channel_id}/messages/"
                f"{self._message_id}/reactions/{utils.quote_path(self.emoji.to_reaction())}",
                params=params
            )

        async def _after_http(
            http_limit: int,
            after_id: int | None,
            limit: int | None
        ) -> tuple[dict, int | None, int | None]:
            r = await _get_history(http_limit, after=after_id, type=type)
            if r.response:
                if limit is not None:
                    limit -= len(r.response)
                after_id = r.response[-1]["id"]
            return r.response, after_id, limit

        if after:
            strategy, state = _after_http, utils.normalize_entity_id(after)
        else:
            strategy, state = _after_http, None

        while True:
            http_limit: int = 100 if limit is None else min(limit, 100)
            if http_limit <= 0:
                break

            strategy: Callable
            users, state, limit = await strategy(http_limit, state, limit)

            for u in users:
                yield self._state.bot.create_user_from_data(u)

            if len(users) < 100:
                break


class JumpURL:
    """ Represents a jump URL to a message. """

    __slots__ = (
        "_state",
        "channel_id",
        "guild_id",
        "message_id",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        url: str | None = None,
        guild_id: int | None = None,
        channel_id: int | None = None,
        message_id: int | None = None
    ):
        self._state = state

        self.guild_id: int | None = int(guild_id) if guild_id else None
        """ The ID of the guild the message was sent in, if applicable. """

        self.channel_id: int | None = channel_id or None
        """ The ID of the channel the message was sent in. """

        self.message_id: int | None = message_id or None
        """ The ID of the message, if applicable. """

        if url:
            if any([guild_id, channel_id, message_id]):
                raise ValueError("Cannot provide both a URL and a guild_id, channel_id or message_id")

            parse_url: list[tuple[str, str, str | None]] | None = utils.re_jump_url.findall(url)
            if not parse_url:
                raise ValueError("Invalid jump URL provided")

            gid, cid, mid = parse_url[0]

            self.channel_id = int(cid)
            if gid != "@me":
                self.guild_id = int(gid)
            if mid:
                self.message_id = int(mid)

        if not self.channel_id:
            raise ValueError("Cannot create a JumpURL without a channel_id")

    def __repr__(self) -> str:
        return (
            f"<JumpURL guild_id={self.guild_id} channel_id={self.channel_id} "
            f"message_id={self.message_id}>"
        )

    def __str__(self) -> str:
        return self.url

    @property
    def guild(self) -> "Guild | PartialGuild | None":
        """ The guild the message was sent in. """
        if not self.guild_id:
            return None

        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    async def fetch_guild(self) -> "Guild":
        """ Returns the guild the message was sent in. """
        if not self.guild_id:
            raise ValueError("Cannot fetch a guild without a guild_id available")

        return await self.guild.fetch()

    @property
    def channel(self) -> "BaseChannel | PartialChannel | None":
        """
        The channel the message was sent in.

        If guild and channel cache is enabled, it can also return full channel object.
        """
        if not self.channel_id:
            return None

        if self.guild_id:
            cache = self._state.cache.get_channel_thread(
                guild_id=self.guild_id,
                channel_id=self.channel_id
            )

            if cache:
                return cache

        return self._state.bot.get_partial_channel(
            self.channel_id, guild_id=self.guild_id
        )

    async def fetch_channel(self) -> "BaseChannel":
        """ Returns the channel the message was sent in. """
        return await self.channel.fetch()

    @property
    def message(self) -> "PartialMessage | None":
        """ The message if a message_id is available. """
        if not self.channel_id or not self.message_id:
            return None

        return self._state.bot.get_partial_message(
            self.message_id, self.channel_id, self.guild_id
        )

    async def fetch_message(self) -> "Message":
        """ Returns the message if a message_id is available. """
        if not self.message_id:
            raise ValueError("Cannot fetch a message without a message_id available")

        return await self.message.fetch()

    @property
    def url(self) -> str:
        """ The jump URL. """
        if self.channel_id and self.message_id:
            return f"https://discord.com/channels/{self.guild_id or '@me'}/{self.channel_id}/{self.message_id}"
        return f"https://discord.com/channels/{self.guild_id or '@me'}/{self.channel_id}"


class PollAnswer:
    """ Represents an answer in a poll. """

    __slots__ = (
        "count",
        "emoji",
        "id",
        "me_voted",
        "text",
    )

    def __init__(
        self,
        *,
        id: int,  # ruff: ignore[builtin-parameter-shadowing]
        text: str | None = None,
        emoji: EmojiParser | str | None = None
    ):
        self.id: int = id
        """ The ID of the answer. """

        self.text: str | None = text
        """ The text of the answer, if available. """

        self.emoji: EmojiParser | None = EmojiParser(emoji) if isinstance(emoji, str) else emoji
        """ The emoji of the answer, if available. """

        if self.text is None and self.emoji is None:
            raise ValueError("Either text or emoji must be provided")

        # Data only available when fetching message data
        self.count: int = 0
        """ The number of votes for this answer. """

        self.me_voted: bool = False
        """ Whether the bot has voted for this answer. """

    def __repr__(self) -> str:
        return f"<PollAnswer id={self.id} count={self.count}>"

    def __int__(self) -> int:
        return self.id

    def __str__(self) -> str:
        return self.text or str(self.emoji)

    def to_dict(self) -> dict:
        """ Returns a dict representation of the poll answer. """
        data = {
            "answer_id": self.id,
            "poll_media": {}
        }

        if self.text:
            data["poll_media"]["text"] = self.text
        if isinstance(self.emoji, EmojiParser):
            data["poll_media"]["emoji"] = self.emoji.to_dict()

        return data

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        """ Creates a PollAnswer from a dict provided by Discord. """
        emoji = data["poll_media"].get("emoji", None)
        if emoji:
            emoji = EmojiParser.from_dict(emoji)

        return cls(
            id=data["answer_id"],
            text=data["poll_media"].get("text", None),
            emoji=emoji
        )


class Poll:
    """ Represents a poll in a message. """

    __slots__ = (
        "allow_multiselect",
        "answers",
        "duration",
        "expiry",
        "is_finalized",
        "layout_type",
        "text",
    )

    def __init__(
        self,
        *,
        text: str,
        allow_multiselect: bool = False,
        duration: timedelta | int | None = None
    ):
        self.text: str | None = text
        """ The question text of the poll. """

        self.allow_multiselect: bool = allow_multiselect
        """ Whether the poll allows multiple answers to be selected. """

        self.answers: list[PollAnswer] = []
        """ The list of answers in the poll. """

        self.duration: int | None = None
        """ The duration of the poll in hours, if applicable. """

        if duration is not None:
            if isinstance(duration, timedelta):
                duration = int(duration.total_seconds())
            self.duration = duration

            if self.duration > timedelta(days=7).total_seconds():
                raise ValueError("Duration cannot be more than 7 days")

            # Convert to hours int
            self.duration = int(self.duration / 3600)

        self.layout_type: int = 1  # This is the only layout type available
        """ The layout type of the poll, currently only 1 is available. """

        # Data only available when fetching message data
        self.expiry: datetime | None = None
        """ The expiry time of the poll, if applicable. """

        self.is_finalized: bool = False
        """ Whether the poll is finalized or not. """

    def __repr__(self) -> str:
        return f"<Poll text='{self.text}' answers={self.answers}>"

    def __str__(self) -> str:
        return self.text or ""

    def __len__(self) -> int:
        return len(self.answers)

    def add_answer(
        self,
        *,
        text: str | None = None,
        emoji: EmojiParser | str | None = None
    ) -> PollAnswer:
        """
        Add an answer to the poll.

        Parameters
        ----------
        text
            The text of the answer
        emoji
            The emoji of the answer
        """
        if not text and not emoji:
            raise ValueError("Either text or emoji must be provided")

        answer = PollAnswer(
            id=len(self.answers) + 1,
            text=text,
            emoji=emoji
        )

        self.answers.append(answer)

        return answer

    def remove_answer(
        self,
        answer_id: PollAnswer | int
    ) -> None:
        """
        Remove an answer from the poll.

        Parameters
        ----------
        answer_id
            The ID to the answer to remove

        Raises
        ------
        ValueError
            - If the answer ID does not exist
            - If the answer is not a PollAnswer or integer
        """
        try:
            self.answers.pop(int(answer_id) - 1)
        except IndexError:
            raise ValueError("Answer ID does not exist")
        except ValueError:
            raise ValueError("Answer must be an PollAnswer or integer")

        # Make sure IDs are in order
        for i, a in enumerate(self.answers, start=1):
            a.id = i

    def to_dict(self) -> dict:
        """ The poll as a dictionary. """
        return {
            "question": {"text": self.text},
            "answers": [a.to_dict() for a in self.answers],
            "duration": self.duration,
            "allow_multiselect": self.allow_multiselect,
            "layout_type": self.layout_type
        }

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        """ Create a poll from a dictionary. """
        poll = cls(
            text=data["question"]["text"],
            allow_multiselect=data["allow_multiselect"],
        )

        poll.answers = [PollAnswer.from_dict(a) for a in data["answers"]]

        if data.get("expiry"):
            poll.expiry = utils.parse_time(data["expiry"])

        results = data.get("results", {})
        poll.is_finalized = results.get("is_finalized", False)

        for g in results.get("answer_counts", []):
            find_answer = next(
                (a for a in poll.answers if a.id == g["id"]),
                None
            )

            if not find_answer:
                continue

            find_answer.count = g["count"]
            find_answer.me_voted = g["me_voted"]

        return poll


class MessageReference:
    """ Represents a reference to a message. """

    __slots__ = (
        "_raw_type",
        "_state",
        "channel_id",
        "fail_if_not_exists",
        "guild_id",
        "message_id",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        self._state = state
        self._raw_type: int = data["type"]

        self.guild_id: int | None = utils.get_int(data, "guild_id")
        """ The ID of the guild the message was sent in, if applicable. """

        self.channel_id: int | None = utils.get_int(data, "channel_id")
        """ The ID of the channel the message was sent in. """

        self.message_id: int | None = utils.get_int(data, "message_id")
        """ The ID of the message, if applicable. """

        self.fail_if_not_exists: bool = data.get("fail_if_not_exists", True)
        """ Whether sending fails if the message no longer exists, instead of sending without the reference. """

    def __repr__(self) -> str:
        return (
            f"<MessageReference guild_id={self.guild_id} channel_id={self.channel_id} "
            f"message_id={self.message_id}>"
        )

    @property
    def type(self) -> MessageReferenceType:
        """ The type of the message reference. """
        return MessageReferenceType(self._raw_type)

    @property
    def jump_url(self) -> JumpURL:
        """ The jump URL of the message. """
        return JumpURL(
            state=self._state,
            url=f"https://discord.com/channels/{self.guild_id or '@me'}/{self.channel_id}/{self.message_id}"
        )

    @property
    def guild(self) -> "Guild | PartialGuild | None":
        """ The guild the message was sent in. """
        if not self.guild_id:
            return None

        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    @property
    def channel(self) -> "PartialChannel | None":
        """ The channel the message was sent in. """
        if not self.channel_id:
            return None

        if self.guild_id:
            cache = self._state.cache.get_channel_thread(
                guild_id=self.guild_id,
                channel_id=self.channel_id
            )

            if cache:
                return cache

        return self._state.bot.get_partial_channel(
            self.channel_id, guild_id=self.guild_id
        )

    @property
    def message(self) -> "PartialMessage | None":
        """ The message if a message_id and channel_id is available. """
        if not self.channel_id or not self.message_id:
            return None

        return self._state.bot.get_partial_message(
            self.message_id, self.channel_id, self.guild_id
        )

    def to_dict(self) -> dict:
        """ Returns the message reference as a dictionary. """
        payload = {}

        if self.guild_id:
            payload["guild_id"] = self.guild_id
        if self.channel_id:
            payload["channel_id"] = self.channel_id
        if self.message_id:
            payload["message_id"] = self.message_id
        payload["type"] = int(self.type)
        if not self.fail_if_not_exists:
            payload["fail_if_not_exists"] = False

        return payload


class RoleSubscriptionData(NamedTuple):
    """ Represents the role subscription data of a message. """
    role_subscription_listing_id: int
    tier_name: str
    total_months_subscribed: int
    is_renewal: bool


class MessageCall(NamedTuple):
    """ Represents the call data of a message. """
    participants: list[PartialUser]
    ended_timestamp: datetime | None


class MessagePin(NamedTuple):
    """ Represents a pinned message in a channel. """
    pinned_at: datetime
    message: "Message"


class MessageActivity(NamedTuple):
    """ Represents the Rich Presence activity of a message. """
    type: int
    party_id: str | None


class _MessageExtra(NamedTuple):
    """ Raw values for the fields most messages don't have set at all. """
    position: int | None
    activity: dict | None
    application: dict | None
    shared_client_theme: dict | None
    thread: dict | None
    mention_channels: list[dict] | None


_EMPTY_MESSAGE_EXTRA = (None,) * len(_MessageExtra._fields)


class SharedClientTheme:
    """ Represents a custom client theme shared via a message. """

    __slots__ = (
        "base_mix",
        "base_theme",
        "colors",
        "gradient_angle",
    )

    def __init__(
        self,
        *,
        colors: list[Colour | int | str],
        gradient_angle: int = 0,
        base_mix: int = 100,
        base_theme: BaseThemeType | int | None = None
    ):
        self.colors: list[Colour] = [
            Colour.from_hex(g) if isinstance(g, str) else Colour(int(g))
            for g in colors
        ]
        """ The colors of the theme. """

        self.gradient_angle: int = gradient_angle
        """ The direction of the theme colors, between 0 and 360. """

        self.base_mix: int = base_mix
        """ The intensity of the theme colors, between 0 and 100. """

        self.base_theme: BaseThemeType | None = (
            BaseThemeType(int(base_theme))
            if base_theme is not None else None
        )
        """ The base mode of the theme, if any. """

        if len(self.colors) > 5:
            raise ValueError("Cannot have more than 5 colors")
        if self.gradient_angle not in range(361):
            raise ValueError("gradient_angle must be between 0 and 360")
        if self.base_mix not in range(101):
            raise ValueError("base_mix must be between 0 and 100")

    def __repr__(self) -> str:
        return f"<SharedClientTheme colors={self.colors} base_theme={self.base_theme}>"

    def to_dict(self) -> dict:
        """ The shared client theme as a dictionary. """
        data = {
            "colors": [f"{int(g):06X}" for g in self.colors],
            "gradient_angle": self.gradient_angle,
            "base_mix": self.base_mix
        }

        if self.base_theme is not None:
            data["base_theme"] = int(self.base_theme)

        return data

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        """ Creates a SharedClientTheme from a dict provided by Discord. """
        self = cls.__new__(cls)

        self.colors = [Colour.from_hex(g) for g in data.get("colors") or ()]
        self.gradient_angle = data.get("gradient_angle", 0)
        self.base_mix = data.get("base_mix", 0)
        self.base_theme = (
            BaseThemeType(base_theme)
            if (base_theme := data.get("base_theme")) is not None else None
        )

        return self


class Attachment:
    """ Represents an attachment in a message. """

    __slots__ = (
        "_raw_flags",
        "_state",
        "application",
        "clip_created_at",
        "clip_participants",
        "content_type",
        "description",
        "duration_secs",
        "ephemeral",
        "filename",
        "height",
        "id",
        "placeholder",
        "placeholder_version",
        "proxy_url",
        "size",
        "title",
        "url",
        "waveform",
        "width",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        self._state = state

        self.id: int = int(data["id"])
        """ The ID of the attachment. """

        self.filename: str = data["filename"]
        """ The name of the file. """

        self.size: int = int(data["size"])
        """ The size of the file in bytes. """

        self.url: str = data["url"]
        """ The URL to the attachment. """

        self.proxy_url: str = data["proxy_url"]
        """ The proxied URL to the attachment. """

        self.ephemeral: bool = data.get("ephemeral", False)
        """ Whether the attachment is ephemeral or not. """

        self._raw_flags: int = data.get("flags", 0)

        self.content_type: str | None = data.get("content_type")
        """ The content type of the attachment, if available. """

        self.title: str | None = data.get("title")
        """ The title of the attachment, if available. """

        self.description: str | None = data.get("description")
        """ The description of the attachment, if available. """

        self.height: int | None = data.get("height")
        """ The height of the attachment, if applicable. """

        self.width: int | None = data.get("width")
        """ The width of the attachment, if applicable. """

        self.duration_secs: float | None = data.get("duration_secs")
        """ The duration of the attachment in seconds, if applicable. """

        self.waveform: str | None = data.get("waveform")
        """ The waveform of the attachment, if applicable. """

        self.placeholder: str | None = data.get("placeholder")
        """ The thumbhash placeholder of the attachment, if applicable. """

        self.placeholder_version: int | None = data.get("placeholder_version")
        """ The version of the placeholder, if applicable. """

        self.clip_created_at: datetime | None = (
            utils.parse_time(clip_created_at)
            if (clip_created_at := data.get("clip_created_at")) else None
        )
        """ The time the clip was created, if the attachment is a clip. """

        self.clip_participants: list[User] = [
            self._state.bot.create_user_from_data(g)
            for g in data.get("clip_participants") or ()
        ]
        """ The users participating in the clip, if the attachment is a clip. """

        self.application: Application | None = (
            self._state.bot.create_application_from_data(application)
            if (application := data.get("application")) else None
        )
        """ The application that created the clip, if applicable. """

    def __str__(self) -> str:
        return self.filename or ""

    def __int__(self) -> int:
        return self.id

    def __repr__(self) -> str:
        return (
            f"<Attachment id={self.id} filename='{self.filename}' "
            f"url='{self.url}'>"
        )

    @property
    def flags(self) -> AttachmentFlags:
        """ The flags of the attachment. """
        return AttachmentFlags(self._raw_flags)

    def is_spoiler(self) -> bool:
        """ Whether the attachment is a spoiler or not. """
        return (
            AttachmentFlags.is_spoiler in self.flags or
            self.filename.startswith("SPOILER_")
        )

    @utils.deprecated("Outdated method of checking, use `Message.is_voice_message()` instead.")
    def is_voice_message(self) -> bool:
        """ Whether this attachment is a voice message. """
        return self.duration_secs is not None and "voice-message" in self.url

    async def fetch(self, *, use_cached: bool = False) -> bytes:
        """
        Fetches the file from the attachment URL and returns it as bytes.

        Parameters
        ----------
        use_cached
            Whether to use the cached URL or not, defaults to `False`

        Returns
        -------
            The attachment as bytes

        Raises
        ------
        HTTPException
            If the request returned anything other than 2XX
        """
        r = await self._state.http.request(
            "GET",
            self._fetch_url(use_cached),
            res_method="read"
        )

        if r.status not in range(200, 300):
            raise HTTPException(r)

        return r.response

    def _fetch_url(self, use_cached: bool) -> str:
        """ The URL the attachment is downloaded from. """
        return self.proxy_url if use_cached else self.url

    async def save(
        self,
        path: str,
        *,
        use_cached: bool = False
    ) -> int:
        """
        Fetches the file from the attachment URL and saves it locally to the path.

        Parameters
        ----------
        path
            Path to save the file to, which includes the filename and extension.
            Example:
        use_cached
            Whether to use the cached URL or not, defaults to `False`

        Returns
        -------
            The amount of bytes written to the file
        """
        return await self._state.http.download(self._fetch_url(use_cached), path)

    async def to_file(
        self,
        *,
        filename: str | MISSING | None = MISSING,
        spoiler: bool = False
    ) -> File:
        """
        Convert the attachment to a sendable File object for Message.send().

        Parameters
        ----------
        filename
            Filename for the file, if empty, the attachment's filename will be used
        spoiler
            Weather the file should be marked as a spoiler or not, defaults to `False`

        Returns
        -------
            The attachment as a File object
        """
        if filename is MISSING:
            filename = self.filename

        data = await self.fetch()

        return File(
            data=BytesIO(data),
            filename=str(filename),
            spoiler=spoiler,
            description=self.description
        )

    def to_dict(self) -> dict:
        """ The attachment as a dictionary. """
        data = {
            "id": self.id,
            "filename": self.filename,
            "size": self.size,
            "url": self.url,
            "proxy_url": self.proxy_url,
            "spoiler": self.is_spoiler(),
            "flags": int(self.flags)
        }

        if self.title is not None:
            data["title"] = self.title
        if self.description is not None:
            data["description"] = self.description
        if self.height:
            data["height"] = self.height
        if self.width:
            data["width"] = self.width
        if self.content_type:
            data["content_type"] = self.content_type
        if self.duration_secs:
            data["duration_secs"] = self.duration_secs
        if self.waveform:
            data["waveform"] = self.waveform

        return data


class PartialMessage(Snowflake):
    """ Represents a partial message object. """

    __slots__ = (
        "_state",
        "channel_id",
        "guild_id",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        id: int,  # ruff: ignore[builtin-parameter-shadowing]
        channel_id: int,
        guild_id: int | None = None
    ):
        super().__init__(id=int(id))
        self._state = state

        self.channel_id: int = int(channel_id)
        """ The ID of the channel the message was sent in. """

        self.guild_id: int | None = int(guild_id) if guild_id else None
        """ The ID of the guild the message was sent in, if applicable. """

    def __repr__(self) -> str:
        return f"<PartialMessage id={self.id}>"

    def __str__(self) -> str:
        return "PartialMessage"

    @property
    def channel(self) -> "BaseChannel | PartialChannel":
        """ The channel the message was sent in. """
        if self.guild_id:
            cache = self._state.cache.get_channel_thread(
                guild_id=self.guild_id,
                channel_id=self.channel_id
            )

            if cache:
                return cache

        return self._state.bot.get_partial_channel(
            self.channel_id, guild_id=self.guild_id
        )

    @property
    def guild(self) -> "Guild | PartialGuild | None":
        """ The guild the message was sent in. """
        if not self.guild_id:
            return None

        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    @property
    def jump_url(self) -> JumpURL:
        """ The jump URL of the message, uses @me if the guild is unknown. """
        return JumpURL(
            state=self._state,
            url=f"https://discord.com/channels/{self.guild_id or '@me'}/{self.channel_id}/{self.id}"
        )

    async def fetch(self) -> "Message":
        """ Returns the message object. """
        r = await self._state.query(
            "GET",
            f"/channels/{self.channel.id}/messages/{self.id}"
        )

        return self._state.bot.create_message_from_data(
            r.response,
            guild=self.channel.guild
        )

    async def delete(
        self,
        *,
        delay: float | None = None,
        reason: str | None = None
    ) -> None:
        """
        Delete the message.

        Parameters
        ----------
        delay
            How many seconds it should wait in background to delete
        reason
            Reason for deleting the message
            (Only applies when deleting messages not made by yourself)
        """
        async def _delete() -> None:
            await self._state.query(
                "DELETE",
                f"/channels/{self.channel.id}/messages/{self.id}",
                reason=reason,
                res_method="text"
            )

        async def _delete_after(d: float) -> None:
            await asyncio.sleep(d)
            try:
                await _delete()
            except HTTPException:
                pass

        if delay is not None:
            task = self._state.bot.loop.create_task(
                _delete_after(delay),
                name=f"discord.http/delete_message_after/{self.id}"
            )
            self._state.bot._background_tasks.add(task)
            task.add_done_callback(self._state.bot._cleanup_task)
            return

        await _delete()

    async def expire_poll(self) -> "Message":
        """
        Immediately end the poll, then returns new Message object.

        This can only be done if you created it
        """
        r = await self._state.query(
            "POST",
            f"/channels/{self.channel_id}/polls/{self.id}/expire"
        )

        return self._state.bot.create_message_from_data(r.response, guild=self.guild)

    async def fetch_poll_voters(
        self,
        answer: PollAnswer | int,
        after: Snowflake | int | None = None,
        limit: int | None = 100,
    ) -> AsyncIterator["User"]:
        """
        Fetch the users who voted for this answer.

        Parameters
        ----------
        answer
            The answer to fetch the voters from
        after
            The user ID to start fetching from
        limit
            The amount of users to fetch, defaults to 100.
            `None` will fetch all users.

        Yields
        ------
            User object of people who voted
        """
        answer_id = answer
        if isinstance(answer, PollAnswer):
            answer_id = answer.id

        async def _get_history(limit: int, **kwargs) -> "HTTPResponse[dict]":
            params = {"limit": min(limit, 100)}
            for key, value in kwargs.items():
                if value is None:
                    continue
                params[key] = int(value)

            return await self._state.query(
                "GET",
                f"/channels/{self.channel_id}/polls/"
                f"{self.id}/answers/{int(answer_id)}",
                params=params
            )

        async def _after_http(
            http_limit: int,
            after_id: int | None,
            limit: int | None
        ) -> tuple[dict, int | None, int | None]:
            r = await _get_history(http_limit, after=after_id)
            if r.response:
                if limit is not None:
                    limit -= len(r.response["users"])
                after_id = r.response["users"][-1]["id"]
            return r.response, after_id, limit

        if after:
            strategy, state = _after_http, utils.normalize_entity_id(after)
        else:
            strategy, state = _after_http, None

        while True:
            http_limit: int = 100 if limit is None else min(limit, 100)
            if http_limit <= 0:
                break

            strategy: Callable
            users, state, limit = await strategy(http_limit, state, limit)

            for u in users["users"]:
                yield self._state.bot.create_user_from_data(u)

            if len(users["users"]) < 100:
                break

    async def edit(
        self,
        *,
        content: str | MISSING | None = MISSING,
        embed: Embed | MISSING | None = MISSING,
        embeds: list[Embed] | MISSING | None = MISSING,
        view: View | MISSING | None = MISSING,
        attachment: File | Attachment | Snowflake | MISSING | None = MISSING,
        attachments: Sequence[File | Attachment | Snowflake] | MISSING | None = MISSING,
        allowed_mentions: AllowedMentions | MISSING | None = MISSING,
        flags: MessageFlags | MISSING | None = MISSING
    ) -> "Message":
        """
        Edit the message.

        Attachments that are not in `attachments` are removed, so include the ones to keep:

        .. code-block:: python

            await msg.edit(attachments=[*msg.attachments, File("cat.png")])

        Parameters
        ----------
        content
            Content of the message
        embed
            Embed of the message
        embeds
            Embeds of the message
        view
            Components of the message
        attachment
            The only attachment the message should have, either a new file or an existing attachment
        attachments
            All attachments the message should have, both new files and existing attachments to keep
        allowed_mentions
            Allowed mentions of the message, `None` uses the default of the bot
        flags
            Flags of the message, left unchanged if not provided

        Returns
        -------
            The edited message
        """
        payload = MessageResponse(
            content=content,
            embed=embed,
            embeds=embeds,
            view=view,
            attachment=attachment,
            attachments=attachments,
            flags=flags,
            allowed_mentions=(
                self._state.bot._default_allowed_mentions
                if allowed_mentions is None else allowed_mentions
            ),
        )

        r = await self._state.query(
            "PATCH",
            f"/channels/{self.channel.id}/messages/{self.id}",
            **payload.to_request()
        )

        return self._state.bot.create_message_from_data(
            r.response,
            guild=self.channel.guild
        )

    async def publish(self) -> "Message":
        """ Crosspost the message to another channel. """
        r = await self._state.query(
            "POST",
            f"/channels/{self.channel.id}/messages/{self.id}/crosspost",
            res_method="json"
        )

        return self._state.bot.create_message_from_data(
            r.response,
            guild=self.channel.guild
        )

    async def forward(
        self,
        *,
        channel_id: Snowflake | int
    ) -> "Message":
        """
        Forwards the message to another channel.

        This does not accept any normal message parameters, only channel ID.

        Parameters
        ----------
        channel_id
            Channel ID to forward the message to

        Returns
        -------
            The message object
        """
        payload = MessageResponse(
            message_reference=MessageReference(
                state=self._state,
                data={
                    "type": int(MessageReferenceType.forward),
                    "channel_id": self.channel_id,
                    "message_id": self.id,
                }
            )
        )

        r = await self._state.query(
            "POST",
            f"/channels/{int(channel_id)}/messages",
            **payload.to_request()
        )

        # Might land in another guild, so ours would be a wild guess
        return self._state.bot.create_message_from_data(
            r.response, guild=getattr(channel_id, "guild", None)
        )

    async def reply(
        self,
        content: str | MISSING | None = MISSING,
        *,
        embed: Embed | MISSING | None = MISSING,
        embeds: list[Embed] | MISSING | None = MISSING,
        file: File | MISSING | None = MISSING,
        files: list[File] | MISSING | None = MISSING,
        view: View | MISSING | None = MISSING,
        tts: bool | None = False,
        flags: MessageFlags | MISSING | None = MISSING,
        allowed_mentions: AllowedMentions | None = None,
        stickers: list[PartialSticker | Snowflake | int] | MISSING | None = MISSING,
        nonce: int | str | MISSING | None = MISSING,
        enforce_nonce: bool = False,
        shared_client_theme: SharedClientTheme | MISSING | None = MISSING,
        fail_if_not_exists: bool = True,
        delete_after: float | None = None
    ) -> "Message":
        """
        Sends a reply to a message in a channel.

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
        stickers
            Stickers from the guild to send with the message, max 3
        nonce
            Nonce to verify the message was sent, max 25 characters
        enforce_nonce
            Whether the nonce should be enforced, returning the existing message if it was already sent
        shared_client_theme
            Client theme to share with the message
        fail_if_not_exists
            Whether to raise an error if the message was deleted, `False` sends a normal message instead
        delete_after
            If provided, the message will be deleted after the given number of seconds
        flags
            Message flags to send with the message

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
            flags=flags,
            stickers=stickers,
            nonce=nonce,
            enforce_nonce=enforce_nonce,
            shared_client_theme=shared_client_theme,
            allowed_mentions=(
                allowed_mentions or
                self._state.bot._default_allowed_mentions
            ),
            message_reference=MessageReference(
                state=self._state,
                data={
                    "type": int(MessageReferenceType.default),
                    "channel_id": self.channel_id,
                    "message_id": self.id,
                    "fail_if_not_exists": fail_if_not_exists,
                }
            )
        )

        r = await self._state.query(
            "POST",
            f"/channels/{self.channel_id}/messages",
            **payload.to_request()
        )

        msg = self._state.bot.create_message_from_data(r.response, guild=self.guild)

        if delete_after is not None:
            await msg.delete(delay=float(delete_after))

        return msg

    async def pin(self, *, reason: str | None = None) -> None:
        """
        Pin the message.

        Parameters
        ----------
        reason
            Reason for pinning the message
        """
        await self._state.query(
            "PUT",
            f"/channels/{self.channel.id}/messages/pins/{self.id}",
            res_method="text",
            reason=reason
        )

    async def unpin(self, *, reason: str | None = None) -> None:
        """
        Unpin the message.

        Parameters
        ----------
        reason
            Reason for unpinning the message
        """
        await self._state.query(
            "DELETE",
            f"/channels/{self.channel.id}/messages/pins/{self.id}",
            res_method="text",
            reason=reason
        )

    async def add_reaction(self, emoji: str) -> None:
        """
        Add a reaction to the message.

        Parameters
        ----------
        emoji
            Emoji to add to the message
        """
        parsed = utils.quote_path(EmojiParser(emoji).to_reaction())
        await self._state.query(
            "PUT",
            f"/channels/{self.channel.id}/messages/{self.id}/reactions/{parsed}/@me",
            res_method="text"
        )

    async def remove_reaction(
        self,
        emoji: str,
        *,
        user_id: int | None = None
    ) -> None:
        """
        Remove a reaction from the message.

        Parameters
        ----------
        emoji
            Emoji to remove from the message
        user_id
            User ID to remove the reaction from
        """
        parsed = utils.quote_path(EmojiParser(emoji).to_reaction())
        target = str(int(user_id)) if user_id is not None else "@me"
        url = f"/channels/{self.channel.id}/messages/{self.id}/reactions/{parsed}/{target}"

        await self._state.query(
            "DELETE",
            url,
            res_method="text"
        )

    async def remove_all_reactions(self) -> None:
        """ Remove all reactions from the message. """
        await self._state.query(
            "DELETE",
            f"/channels/{self.channel.id}/messages/{self.id}/reactions",
            res_method="text"
        )

    async def create_public_thread(
        self,
        name: str,
        *,
        auto_archive_duration: int | None = 60,
        rate_limit_per_user: timedelta | int | None = None,
        reason: str | None = None
    ) -> "PublicThread":
        """
        Create a public thread from the message.

        Parameters
        ----------
        name
            Name of the thread
        auto_archive_duration
            Duration in minutes to automatically archive the thread after recent activity,
        rate_limit_per_user
            A per-user rate limit for this thread (0-21600 seconds, default 0)
        reason
            Reason for creating the thread

        Returns
        -------
            The created thread

        Raises
        ------
        ValueError
            - If `auto_archive_duration` is not 60, 1440, 4320 or 10080
            - If `rate_limit_per_user` is not between 0 and 21600 seconds
        """
        payload = {
            "name": name,
            "auto_archive_duration": auto_archive_duration,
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
            f"/channels/{self.channel.id}/messages/{self.id}/threads",
            json=payload,
            reason=reason
        )

        return self._state.bot.create_public_thread_from_data(r.response)


class MessageSnapshot:
    """ Represents a snapshot of a message, used for message forwarding. """

    __slots__ = (
        "_state",
        "attachments",
        "content",
        "edited_timestamp",
        "embeds",
        "guild_id",
        "mentions",
        "stickers",
        "timestamp",
        "type",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict,
        guild_id: int | None = None
    ):
        self._state = state

        self.guild_id: int | None = guild_id
        """ The ID of the guild the original message was sent in, if known. """

        self.type: MessageType = MessageType(0)
        """ The type of the message. """

        self.content: str = ""
        """ The content of the message. """

        self.timestamp: datetime | None = None
        """ The timestamp of the message, if available. """

        self.edited_timestamp: datetime | None = None
        """ The timestamp of when the message was last edited, if available. """

        self.embeds: list[Embed] = []
        """ The embeds of the message. """

        self.attachments: list[Attachment] = []
        """ The attachments of the message. """

        self.stickers: list[PartialSticker] = []
        """ The stickers of the message. """

        self.mentions: list["User"] = []
        """ The users mentioned in the message. """

        self._from_data(data)

    def __repr__(self) -> str:
        return f"<MessageSnapshot type={self.type} guild_id={self.guild_id}>"

    def __str__(self) -> str:
        return self.content or ""

    @property
    def guild(self) -> "Guild | PartialGuild | None":
        """ The guild the original message was sent in, if known. """
        if not self.guild_id:
            return None

        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    @property
    def pretty_content(self) -> str:
        """
        Same as content, but mentions are parsed if possible.

        User, role and channel mentions are replaced with their names,
        slash command mentions with `/command`,
        mentions that can not be resolved are left as-is.
        Roles and channels can only be resolved if the original guild is cached.
        """
        if not self.content:
            return self.content

        return _prettify_content(
            self.content,
            guild=self.guild,
            users={u.id: u.display_name for u in self.mentions},
            channels={}
        )

    @property
    def escaped_content(self) -> str:
        """ Same as content, but with markdown characters escaped, showing the message as it was written. """
        return utils.escape_markdown(self.content)

    def _from_data(self, data: dict) -> None:
        message = data.get("message", {})

        if mentions := message.get("mentions", None):
            self.mentions = [
                self._state.bot.create_user_from_data(m)
                for m in mentions
            ]

        self.type = MessageType(message.get("type", 0))
        self.content = message.get("content", "")

        if edited_timestamp := message.get("edited_timestamp", None):
            self.edited_timestamp = utils.parse_time(edited_timestamp)

        if timestamp := message.get("timestamp", None):
            self.timestamp = utils.parse_time(timestamp)

        if embeds := message.get("embeds", None):
            self.embeds = [
                Embed.from_dict(embed)
                for embed in embeds
            ]

        if attachments := message.get("attachments", None):
            self.attachments = [
                Attachment(state=self._state, data=a)
                for a in attachments
            ]

        if sticker_items := message.get("sticker_items", None):
            self.stickers = [
                PartialSticker(state=self._state, id=int(s["id"]), name=s["name"], format_type=s["format_type"])
                for s in sticker_items
            ]


class Message(PartialMessage):
    """ Represents a message object. """

    __slots__ = (
        "_extra",
        "_raw_components",
        "_raw_flags",
        "_raw_mention_roles",
        "application_id",
        "attachments",
        "author",
        "call",
        "content",
        "edited_timestamp",
        "embeds",
        "interaction",
        "mention_everyone",
        "mentions",
        "nonce",
        "pinned",
        "poll",
        "reactions",
        "reference",
        "resolved_forward",
        "resolved_reply",
        "role_subscription_data",
        "stickers",
        "tts",
        "type",
        "webhook_id",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict,
        guild: "PartialGuild | None" = None
    ):
        super().__init__(
            state=state,
            id=int(data["id"]),
            channel_id=int(data["channel_id"]),
            guild_id=guild.id if guild else None
        )

        self.type: MessageType = MessageType(data["type"])
        """ The type of the message. """

        self.content: str = data.get("content", "")
        """ The content of the message. """

        self.author: "User | Member"
        """ The author of the message. """

        self.pinned: bool = data.get("pinned", False)
        """ Whether the message is pinned or not. """

        self.mention_everyone: bool = data.get("mention_everyone", False)
        """ Whether the message mentions everyone or not. """

        self.tts: bool = data.get("tts", False)
        """ Whether the message is a TTS message or not. """

        self.nonce: int | str | None = data.get("nonce")
        """ The nonce used to verify the message was sent, if any. """

        self.webhook_id: int | None = utils.get_int(data, "webhook_id")
        """ The ID of the webhook that sent the message, if any. """

        self.application_id: int | None = utils.get_int(data, "application_id")
        """ The ID of the application, if the message is an interaction or sent by an application-owned webhook. """

        self._raw_flags: int = data.get("flags", 0)
        self._raw_mention_roles: tuple[int, ...] | None = (
            tuple(map(int, mention_roles))
            if (mention_roles := data.get("mention_roles")) is not None else None
        )

        # Checked as a plain tuple first, most messages have none of these
        extra = (
            data.get("position"),
            data.get("activity"),
            data.get("application"),
            data.get("shared_client_theme"),
            data.get("thread"),
            data.get("mention_channels"),
        )
        self._extra: _MessageExtra | None = (
            _MessageExtra._make(extra) if extra != _EMPTY_MESSAGE_EXTRA else None
        )

        self.poll: Poll | None = None
        """ The poll associated with the message, if any. """

        self.embeds: list[Embed] = [
            Embed.from_dict(embed)
            for embed in data.get("embeds") or ()
        ]
        """ The embeds of the message. """

        self.attachments: list[Attachment] = [
            Attachment(state=state, data=a)
            for a in data.get("attachments") or ()
        ]
        """ The attachments of the message. """

        self.stickers: list[PartialSticker] = [
            PartialSticker(state=state, id=int(s["id"]), name=s["name"], format_type=s["format_type"])
            for s in data.get("sticker_items") or ()
        ]
        """ The stickers of the message. """

        self.reactions: list[MessageReaction] = [
            MessageReaction(state=state, message=self, data=g)
            for g in data.get("reactions") or ()
        ]
        """ The reactions to the message. """

        self.mentions: list["Member | User"] = []
        """ The mentions in the message. """

        # Only built into a View when read, most messages with components are never inspected
        self._raw_components: list[dict] | None = None

        self.edited_timestamp: datetime | None = None
        """ The timestamp of when the message was last edited, if available. """

        self.reference: MessageReference | None = None
        """ The reference to another message, if any. """

        self.resolved_reply: Message | None = None
        """ The resolved reply to the message, if any. """

        self.resolved_forward: list[MessageSnapshot] = []
        """ The resolved forward messages, if any. """

        self.interaction: MessageInteraction | None = None
        """ The interaction associated with the message, if any. """

        self.role_subscription_data: RoleSubscriptionData | None = None
        """ The role subscription data of the message, if any. """

        self.call: MessageCall | None = None
        """ The call associated with the message, if any. """

        self._from_data(data)

    def __repr__(self) -> str:
        return f"<Message id={self.id} author={self.author}>"

    def __str__(self) -> str:
        return self.content or ""

    def _get_cached_member(self, guild: "Guild | PartialGuild | None", user_id: int) -> "Member | None":
        """ Returns the full member from the guild cache, if cached. """
        if guild is None:
            return None

        from .member import Member  # Circular import

        member = guild.get_member(user_id)
        return member if isinstance(member, Member) else None

    def _from_data(self, data: dict) -> None:
        if components := data.get("components"):
            self._raw_components = components

        if message_reference := data.get("message_reference"):
            self.reference = MessageReference(
                state=self._state,
                data=message_reference
            )

        if referenced_message := data.get("referenced_message"):
            self.resolved_reply = self._state.bot.create_message_from_data(
                referenced_message,
                guild=self.guild
            )

        if interaction_metadata := data.get("interaction_metadata"):
            self.interaction = MessageInteraction(
                state=self._state,
                data=interaction_metadata
            )

        for m in data.get("message_snapshots") or ():
            self.resolved_forward.append(
                MessageSnapshot(
                    state=self._state,
                    data=m,
                    guild_id=self.reference.guild_id if self.reference else None
                )
            )

        if poll := data.get("poll"):
            self.poll = Poll.from_dict(poll)

        if edited_timestamp := data.get("edited_timestamp"):
            self.edited_timestamp = utils.parse_time(edited_timestamp)

        if rsd := data.get("role_subscription_data"):
            self.role_subscription_data = RoleSubscriptionData(
                role_subscription_listing_id=int(rsd["role_subscription_listing_id"]),
                tier_name=rsd["tier_name"],
                total_months_subscribed=rsd["total_months_subscribed"],
                is_renewal=rsd["is_renewal"],
            )

        if call := data.get("call"):
            self.call = MessageCall(
                participants=[
                    self._state.bot.get_partial_user(int(g))
                    for g in call.get("participants") or ()
                ],
                ended_timestamp=(
                    utils.parse_time(call["ended_timestamp"])
                    if call.get("ended_timestamp") else None
                ),
            )

        mentions = data.get("mentions")
        member = data.get("member")
        guild = self.guild if (member or mentions) and self.guild_id else None

        if member and guild is not None:
            author = data["author"]
            self.author = (
                self._get_cached_member(guild, int(author["id"])) or
                self._state.bot.create_member_from_data(
                    {**member, "user": author},
                    guild=guild
                )
            )
        else:
            self.author = self._state.bot.create_user_from_data(data["author"])

        if mentions:
            for m in mentions:
                if m.get("member", None) and guild is not None:
                    mention_member = (
                        self._get_cached_member(guild, int(m["id"])) or
                        self._state.bot.create_member_from_data(
                            {**m["member"], "user": m},
                            guild=guild
                        )
                    )
                    self.mentions.append(mention_member)

                else:
                    mention_user = self._state.bot.create_user_from_data(m)
                    self.mentions.append(mention_user)

    @property
    def pretty_content(self) -> str:
        """
        Same as content, but mentions are parsed if possible.

        User, role and channel mentions are replaced with their names,
        slash command mentions with `/command`,
        mentions that can not be resolved are left as-is.
        """
        if not self.content:
            return self.content

        # Only pinged mentions are listed by Discord, so the rest falls back to cache
        channels = (
            {int(g["id"]): g["name"] for g in self._extra.mention_channels}
            if self._extra and self._extra.mention_channels else {}
        )

        return _prettify_content(
            self.content,
            guild=self.guild if self.guild_id else None,
            users={u.id: u.display_name for u in self.mentions},
            channels=channels
        )

    @property
    def escaped_content(self) -> str:
        """ Same as content, but with markdown characters escaped, showing the message as it was written. """
        return utils.escape_markdown(self.content)

    @property
    def view(self) -> View | None:
        """ The components of the message, if any. """
        if not self._raw_components:
            return None
        return View.from_dict(
            state=self._state,
            data={"components": self._raw_components}
        )

    @property
    def flags(self) -> MessageFlags:
        """ The flags of the message. """
        return MessageFlags(self._raw_flags)

    @property
    def thread(self) -> "Thread | None":
        """ The thread that was started from this message, if any. """
        thread = self._extra.thread if self._extra else None
        if not thread:
            return None

        return self._state.bot.create_thread_from_data(thread)

    @property
    def position(self) -> int | None:
        """ The approximate position of the message in a thread, if any. """
        return self._extra.position if self._extra else None

    @property
    def activity(self) -> MessageActivity | None:
        """ The Rich Presence activity of the message, if any. """
        activity = self._extra.activity if self._extra else None
        if not activity:
            return None

        return MessageActivity(
            type=activity["type"],
            party_id=activity.get("party_id"),
        )

    @property
    def application(self) -> Application | None:
        """ The Rich Presence application of the message, if any. """
        application = self._extra.application if self._extra else None
        if not application:
            return None

        return self._state.bot.create_application_from_data(application)

    @property
    def shared_client_theme(self) -> SharedClientTheme | None:
        """ The client theme shared via the message, if any. """
        theme = self._extra.shared_client_theme if self._extra else None
        if not theme:
            return None

        return SharedClientTheme.from_dict(theme)

    @property
    def emojis(self) -> list[EmojiParser]:
        """ The emojis in the message. """
        return [
            EmojiParser(f"<{e[0]}:{e[1]}:{e[2]}>")
            for e in utils.re_emoji.findall(self.content)
        ]

    @property
    def role_mentions(self) -> list[Role | PartialRole]:
        """
        The role mentions in the message.

        Can return full role object if guild and role cache is enabled
        """
        if not self.guild_id:
            return []

        guild = self.guild
        role_ids = (
            self._raw_mention_roles
            if self._raw_mention_roles is not None
            else utils.re_role.findall(self.content)
        )

        return [
            guild.get_role(int(role_id)) or
            self._state.bot.get_partial_role(int(role_id), guild_id=self.guild_id)
            for role_id in role_ids
        ]

    @property
    def channel_mentions(self) -> list["BaseChannel | PartialChannel"]:
        """
        The channel mentions in the message.

        Can return full channel object if guild and channel cache is enabled
        """
        if self._extra and self._extra.mention_channels:
            # Only sent on crossposts, where the channels are from another guild
            return [
                self._state.cache.get_channel_thread(
                    guild_id=int(g["guild_id"]),
                    channel_id=int(g["id"])
                ) or
                self._state.bot.get_partial_channel(int(g["id"]), guild_id=int(g["guild_id"]))
                for g in self._extra.mention_channels
            ]

        guild = self.guild if self.guild_id else None

        return [
            (guild.get_channel(int(channel_id)) if guild else None) or
            self._state.bot.get_partial_channel(int(channel_id), guild_id=self.guild_id)
            for channel_id in utils.re_channel.findall(self.content)
        ]

    @property
    def jump_urls(self) -> list[JumpURL]:
        """ The jump URLs in the message. """
        return [
            JumpURL(
                state=self._state,
                guild_id=int(gid) if gid != "@me" else None,
                channel_id=int(cid),
                message_id=int(mid) if mid else None
            )
            for gid, cid, mid in utils.re_jump_url.findall(self.content)
        ]

    def is_system(self) -> bool:
        """ Returns whether the message is a system message. """
        return self.type not in (
            MessageType.default,
            MessageType.reply,
            MessageType.chat_input_command,
            MessageType.context_menu_command,
            MessageType.thread_starter_message
        )

    def is_voice_message(self) -> bool:
        """ Whether this message is a voice message. """
        return MessageFlags.is_voice_message in self.flags


class WebhookMessage(Message):
    """ Represents a message sent by a webhook. """

    __slots__ = ("thread_id", "token")

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict,
        application_id: int,
        token: str,
        thread_id: int | None = None,
        guild: "PartialGuild | None" = None
    ):
        super().__init__(state=state, data=data, guild=guild)
        self.application_id: int = int(application_id)  # ty: ignore[incompatible-mutable-override]
        """ The ID of the application that created the webhook. """

        self.token: str = token
        """ The token of the webhook, used for editing and deleting the message. """

        self.thread_id: int | None = thread_id
        """ The ID of the thread the message was sent to with the webhook, if any. """

    @property
    def _webhook(self) -> "PartialWebhook":
        """ The webhook that sent the message. """
        return self._state.bot.get_partial_webhook(self.application_id, webhook_token=self.token)

    async def edit(
        self,
        *,
        content: str | MISSING | None = MISSING,
        embed: Embed | MISSING | None = MISSING,
        embeds: list[Embed] | MISSING | None = MISSING,
        attachment: File | Attachment | Snowflake | MISSING | None = MISSING,
        attachments: Sequence[File | Attachment | Snowflake] | MISSING | None = MISSING,
        view: View | MISSING | None = MISSING,
        flags: MessageFlags | MISSING | None = MISSING,
        allowed_mentions: AllowedMentions | MISSING | None = MISSING
    ) -> "WebhookMessage":
        """
        Edit the webhook message.

        Parameters
        ----------
        content
            Content of the message
        embed
            Embed of the message
        embeds
            Embeds of the message
        attachment
            The only attachment the message should have, either a new file or an existing attachment
        attachments
            All attachments the message should have, both new files and existing attachments to keep
        view
            Components of the message
        allowed_mentions
            Allowed mentions of the message, `None` uses the default of the bot
        flags
            Flags of the message, left unchanged if not provided

        Returns
        -------
            The edited message
        """
        msg = await self._webhook.edit_message(
            self.id,
            content=content,
            embed=embed,
            embeds=embeds,
            view=view,
            attachment=attachment,
            attachments=attachments,
            flags=flags,
            allowed_mentions=allowed_mentions,
            thread_id=self.thread_id,
        )

        # The webhook only knows its ID and token, not where it lives
        msg.guild_id = self.guild_id
        return msg

    async def delete(
        self,
        *,
        delay: float | None = None,
        reason: str | None = None
    ) -> None:
        """
        Delete the webhook message.

        Parameters
        ----------
        delay
            How many seconds it should wait in background to delete.
        reason
            Reason for deleting the message.
        """
        async def _delete() -> None:
            await self._webhook.delete_message(
                self.id,
                thread_id=self.thread_id,
                reason=reason
            )

        async def _delete_after(d: float) -> None:
            await asyncio.sleep(d)
            try:
                await _delete()
            except HTTPException:
                pass

        if delay is not None:
            task = self._state.bot.loop.create_task(
                _delete_after(delay),
                name=f"discord.http/delete_webhook_message_after/{self.id}"
            )
            self._state.bot._background_tasks.add(task)
            task.add_done_callback(self._state.bot._cleanup_task)
            return

        await _delete()
