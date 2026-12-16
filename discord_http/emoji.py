import re

from typing import TYPE_CHECKING, Self

from . import utils
from .asset import Asset
from .object import PartialBase, Snowflake
from .role import PartialRole

if TYPE_CHECKING:
    from .guild import Guild, PartialGuild
    from .http import DiscordAPI
    from .user import PartialUser

MISSING = utils.MISSING

__all__ = (
    "Emoji",
    "EmojiParser",
    "PartialEmoji",
)

_EMPTY_ROLES: tuple[int, ...] = ()


class EmojiParser:
    """
    Used to accept any input and convert to either a normal emoji or a Discord emoji automatically.

    It is used for things like reactions, forum, components, etc

    Examples
    --------
    - `EmojiParser("👍")`
    - `EmojiParser("<:name:1234567890>")`
    - `EmojiParser("1234567890")`
    """

    __slots__ = (
        "animated",
        "discord_emoji",
        "id",
        "name",
        "raw",
    )

    def __init__(self, emoji: str):
        self.raw: str = emoji
        """ The raw emoji string that was passed to the constructor. """

        self.id: int | None = None
        """ The ID of the emoji if it's a Discord emoji, otherwise None. """

        self.animated: bool = False
        """ Whether the emoji is animated or not. """

        self.discord_emoji: bool = False
        """ Whether the emoji is a Discord emoji or not. """

        is_custom: re.Match | None = utils.re_emoji.search(emoji)

        if is_custom:
            animated, name, id_ = is_custom.groups()
            self.discord_emoji = True
            self.animated = bool(animated)
            self.name: str = name
            """ The name of the emoji. If it's a Discord emoji, it will be the name of the emoji. """

            self.id = int(id_)

        elif emoji.isdigit():
            self.discord_emoji = True
            self.id = int(emoji)
            self.name: str = emoji

        else:
            self.name: str = emoji

    def __repr__(self) -> str:
        if self.discord_emoji:
            return f"<EmojiParser name='{self.name}' id={self.id}>"
        return f"<EmojiParser name='{self.name}'>"

    def __str__(self) -> str:
        return self.raw

    def __int__(self) -> int | None:
        if self.discord_emoji:
            return self.id
        return None

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        """
        Create an emoji from a dictionary.

        Parameters
        ----------
        data
            The dictionary to create the emoji from

        Returns
        -------
            The emoji
        """
        if data.get("id") is None:
            return cls(data["name"])

        return cls(
            f"<{'a' if data.get('animated') else ''}:"
            f"{data['name']}:{data['id']}>"
        )

    @property
    def url(self) -> str | None:
        """ The URL of the emoji if it's a Discord emoji. """
        if self.discord_emoji:
            return f"{Asset.BASE}/emojis/{self.id}.{'gif' if self.animated else 'png'}"
        return None

    def to_dict(self) -> dict:
        """ Returns a dict representation of the emoji. """
        if self.discord_emoji:
            # Include animated if it's a Discord emoji
            return {"id": self.id, "name": self.name, "animated": self.animated}
        return {"name": self.name, "id": None}

    def to_forum_dict(self) -> dict:
        """ Returns a dict representation of emoji to forum/media channel. """
        payload = {
            "emoji_name": self.name,
            "emoji_id": None
        }

        if self.discord_emoji:
            return {"emoji_name": None, "emoji_id": str(self.id)}

        return payload

    def to_reaction(self) -> str:
        """ Returns a string representation of the emoji. """
        if self.discord_emoji:
            return f"{self.name}:{self.id}"
        return self.name


class PartialEmoji(PartialBase):
    """
    Represents a partial emoji.

    This is used when the emoji is not fully available, such as in reactions.
    """

    __slots__ = ("_state", "guild_id",)

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        id: int,  # ruff: ignore[builtin-parameter-shadowing]
        guild_id: int | None = None
    ):
        super().__init__(id=int(id))
        self._state = state

        self.guild_id: int | None = guild_id
        """ The ID of the guild the emoji belongs to, if any. """

    def __repr__(self) -> str:
        return f"<PartialEmoji id={self.id}>"

    def __str__(self) -> str:
        return "PartialEmoji"

    @property
    def guild(self) -> "Guild | PartialGuild | None":
        """ The guild of the member. """
        if not self.guild_id:
            return None

        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    @property
    def url(self) -> str:
        """
        `str`: Returns the URL of the emoji.

        It will always be PNG as it's a partial emoji.
        """
        return f"{Asset.BASE}/emojis/{self.id}.png"

    async def fetch(self) -> "Emoji":
        """
        `Emoji`: Fetches the emoji.

        If `guild_id` is not defined, it will fetch the emoji from the application.
        """
        if self.guild_id:
            r = await self._state.query(
                "GET",
                f"/guilds/{self.guild_id}/emojis/{self.id}"
            )

            return self._state.bot.create_emoji_from_data(
                r.response, guild=self.guild
            )

        r = await self._state.query(
            "GET",
            f"/applications/{self._state.bot.application_id}/emojis/{self.id}"
        )

        return self._state.bot.create_emoji_from_data(r.response)

    async def delete(
        self,
        *,
        reason: str | None = None
    ) -> None:
        """
        Deletes the emoji.

        If `guild_id` is not defined, it will delete the emoji from the application.

        Parameters
        ----------
        reason
            The reason for deleting the emoji.
        """
        if self.guild_id:
            await self._state.query(
                "DELETE",
                f"/guilds/{self.guild.id}/emojis/{self.id}",
                res_method="text",
                reason=reason
            )

        else:
            await self._state.query(
                "DELETE",
                f"/applications/{self._state.bot.application_id}/emojis/{self.id}",
                res_method="text"
            )

    async def edit(
        self,
        *,
        name: str | MISSING | None = MISSING,
        roles: list[PartialRole | int] | MISSING | None = MISSING,
        reason: str | None = None
    ) -> "Emoji":
        """
        Edits the emoji.

        Parameters
        ----------
        name
            The new name of the emoji.
        roles
            Roles that are allowed to use the emoji. (Only for guilds)
        reason
            The reason for editing the emoji. (Only for guilds)

        Returns
        -------
            The edited emoji.

        Raises
        ------
        ValueError
            Whenever guild_id is not defined
        """
        payload = {}

        if name is not MISSING:
            payload["name"] = name

        if isinstance(roles, list):
            payload["roles"] = [
                int(r) for r in roles
                if isinstance(r, Snowflake)
            ]

        if self.guild_id:
            r = await self._state.query(
                "PATCH",
                f"/guilds/{self.guild.id}/emojis/{self.id}",
                json=payload,
                reason=reason
            )

            return self._state.bot.create_emoji_from_data(
                r.response, guild=self.guild
            )

        if not payload.get("name"):
            raise ValueError(
                "name is required when guild_id for emoji is not defined"
            )

        r = await self._state.query(
            "PATCH",
            f"/applications/{self._state.bot.application_id}/emojis/{self.id}",
            json={"name": payload["name"]},
        )

        return self._state.bot.create_emoji_from_data(r.response)


class Emoji(PartialEmoji):
    """ Represents a Discord emoji. """
    __slots__ = (
        "_raw_roles",
        "animated",
        "available",
        "managed",
        "name",
        "require_colons",
        "user_id",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict,
        guild: "PartialGuild | None" = None,
    ):
        super().__init__(
            state=state,
            id=int(data["id"]),
            guild_id=guild.id if guild else None
        )

        self.name: str = data["name"]
        """ The name of the emoji. """

        self.animated: bool = data.get("animated", False)
        """ Whether the emoji is animated or not. """

        self.available: bool = data.get("available", True)
        """ Whether the emoji is available or not. """

        self.require_colons: bool = data.get("require_colons", True)
        """ Whether the emoji requires colons or not. """

        self.managed: bool = data.get("managed", False)
        """ Whether the emoji is managed by an integration or not. """

        self.user_id: int | None = None
        """ The ID of the user that created the emoji, if available. """

        raw_roles = data.get("roles")
        self._raw_roles: tuple[int, ...] = (
            tuple(map(int, raw_roles)) if raw_roles else _EMPTY_ROLES
        )

        self._from_data(data)

    @property
    def roles(self) -> list[PartialRole]:
        """ The roles that are allowed to use the emoji. (Only for guilds). """
        if not self.guild_id:
            return []

        return [
            self._state.bot.get_partial_role(r, guild_id=self.guild_id)
            for r in self._raw_roles
        ]

    def __repr__(self) -> str:
        return f"<Emoji id={self.id} name='{self.name}' animated={self.animated}>"

    def __str__(self) -> str:
        return f"<{'a' if self.animated else ''}:{self.name}:{self.id}>"

    def _from_data(self, data: dict) -> None:
        if user := data.get("user"):
            self.user_id = int(user["id"])

    @property
    def user(self) -> "PartialUser | None":
        """ The user that created the emoji, if available. """
        if not self.user_id:
            return None

        return self._state.bot.get_partial_user(self.user_id)

    @property
    def url(self) -> str:
        """ The URL of the emoji. """
        return f"{Asset.BASE}/emojis/{self.id}.{'gif' if self.animated else 'png'}"
