from typing import TYPE_CHECKING

from . import utils
from .asset import Asset
from .enums import StickerType, StickerFormatType
from .object import PartialBase

if TYPE_CHECKING:
    from .guild import Guild, PartialGuild
    from .http import DiscordAPI

MISSING = utils.MISSING

__all__ = (
    "PartialSticker",
    "Sticker",
    "StickerPack",
)


class PartialSticker(PartialBase):
    """ Represents a partial sticker object. """

    __slots__ = (
        "_state",
        "format_type",
        "guild_id",
        "name"
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        id: int,  # ruff: ignore[builtin-parameter-shadowing]
        name: str | None = None,
        guild_id: int | None = None,
        format_type: int | None = 1
    ):
        super().__init__(id=int(id))
        self._state = state

        self.name: str | None = name
        """ The name of the sticker, if any. """

        self.guild_id: int | None = guild_id
        """ The ID of the guild this sticker is in, if any. """

        self.format_type: StickerFormatType = StickerFormatType(format_type)
        """ The format type of the sticker. """

    def __repr__(self) -> str:
        return f"<PartialSticker id={self.id}>"

    def __str__(self) -> str:
        return "PartialSticker"

    async def fetch(self) -> "Sticker":
        """ Returns the sticker data. """
        r = await self._state.query(
            "GET",
            f"/stickers/{self.id}"
        )

        self.guild_id = utils.get_int(r.response, "guild_id")

        return self._state.bot.create_sticker_from_data(
            r.response, guild=self.guild
        )

    @property
    def guild(self) -> "Guild | PartialGuild | None":
        """
        The guild this sticker is in.

        Raises
        ------
        ValueError
            guild_id is not defined, unable to create PartialGuild
        """
        if not self.guild_id:
            return None

        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    async def edit(
        self,
        *,
        name: str | MISSING | None = MISSING,
        description: str | MISSING | None = MISSING,
        tags: str | MISSING | None = MISSING,
        guild_id: int | None = None,
        reason: str | None = None
    ) -> "Sticker":
        """
        Edits the sticker.

        Parameters
        ----------
        guild_id
            Guild ID to edit the sticker from
        name
            Replacement name for the sticker
        description
            Replacement description for the sticker
        tags
            Replacement tags for the sticker
        reason
            The reason for editing the sticker

        Returns
        -------
            The edited sticker

        Raises
        ------
        ValueError
            No guild_id was passed
        """
        if (guild_id := guild_id or self.guild_id) is None:
            raise ValueError("guild_id is a required argument")

        payload = {}

        if name is not MISSING:
            payload["name"] = name
        if description is not MISSING:
            payload["description"] = description
        if tags is not MISSING:
            payload["tags"] = utils.unicode_name(str(tags))

        r = await self._state.query(
            "PATCH",
            f"/guilds/{int(guild_id)}/stickers/{self.id}",
            json=payload,
            reason=reason
        )

        self.guild_id = int(r.response["guild_id"])

        return self._state.bot.create_sticker_from_data(
            r.response, guild=self.guild
        )

    async def delete(
        self,
        *,
        guild_id: int | None = None,
        reason: str | None = None
    ) -> None:
        """
        Deletes the sticker.

        Parameters
        ----------
        guild_id
            Guild ID to delete the sticker from
        reason
            The reason for deleting the sticker

        Raises
        ------
        ValueError
            No guild_id was passed or guild_id is not defined
        """
        if (guild_id := guild_id or self.guild_id) is None:
            raise ValueError(
                "guild_id is a required argument "
                "since it was not provided by object"
            )

        await self._state.query(
            "DELETE",
            f"/guilds/{int(guild_id)}/stickers/{self.id}",
            res_method="text",
            reason=reason
        )

    @property
    def url(self) -> str:
        """ The sticker's URL. """
        img_format = "png"
        if self.format_type == StickerFormatType.gif:
            img_format = "gif"
        if self.format_type == StickerFormatType.lottie:
            img_format = "json"

        return f"https://media.discordapp.net/stickers/{self.id}.{img_format}"


class Sticker(PartialSticker):
    """ Represents a sticker object. """

    __slots__ = (
        "_raw_type",
        "available",
        "description",
        "pack_id",
        "sort_value",
        "tags",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict,
        guild: "PartialGuild | None",
    ):
        super().__init__(
            state=state,
            id=int(data["id"]),
            name=data["name"],
            guild_id=guild.id if guild else None,
            format_type=data["format_type"]
        )

        self._raw_type: int = data["type"]

        self.available: bool = data.get("available", False)
        """ Whether the sticker is available. """

        self.description: str = data["description"]
        """ The description of the sticker. """

        self.pack_id: int | None = utils.get_int(data, "pack_id")
        """ The ID of the sticker pack this sticker belongs to, if any. """

        self.sort_value: int | None = utils.get_int(data, "sort_value")
        """ The sort value of the sticker, if any. """

        self.tags: str = data["tags"]
        """ The tags of the sticker. """

        # Re-define types
        self.name: str  # ty: ignore[incompatible-mutable-override]

    def __str__(self) -> str:
        return self.name

    def __repr__(self) -> str:
        return f"<Sticker id={self.id} name='{self.name}'>"

    @property
    def type(self) -> StickerType:
        """ The type of the sticker. """
        return StickerType(self._raw_type)

    async def edit(
        self,
        *,
        name: str | MISSING | None = MISSING,
        description: str | MISSING | None = MISSING,
        tags: str | MISSING | None = MISSING,
        guild_id: int | None = None,
        reason: str | None = None
    ) -> "Sticker":
        """
        Edits the sticker.

        Parameters
        ----------
        name
            Name of the sticker
        description
            Description of the sticker
        tags
            Tags of the sticker
        guild_id
            Guild ID to use instead of the sticker's own, defaults to the sticker's guild
        reason
            The reason for editing the sticker

        Returns
        -------
            The edited sticker

        Raises
        ------
        ValueError
            Guild is not defined
        """
        if guild_id is None:
            if not self.guild:
                raise ValueError("Sticker is not in a guild")
            guild_id = self.guild.id

        return await super().edit(
            guild_id=guild_id,
            name=name,
            description=description,
            tags=tags,
            reason=reason
        )

    async def delete(
        self,
        *,
        guild_id: int | None = None,
        reason: str | None = None
    ) -> None:
        """
        Deletes the sticker.

        Parameters
        ----------
        guild_id
            Guild ID to use instead of the sticker's own, defaults to the sticker's guild
        reason
            The reason for deleting the sticker

        Raises
        ------
        ValueError
            Guild is not defined
        """
        if guild_id is None:
            if not self.guild:
                raise ValueError("Sticker is not in a guild")
            guild_id = self.guild.id

        await super().delete(guild_id=guild_id, reason=reason)


class StickerPack(PartialBase):
    """ Represents a pack of standard stickers. """

    BANNER_APPLICATION_ID: int = 710982414301790216

    __slots__ = (
        "_state",
        "banner_asset_id",
        "cover_sticker_id",
        "description",
        "name",
        "sku_id",
        "stickers",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict
    ):
        super().__init__(id=int(data["id"]))
        self._state = state

        self.name: str = data["name"]
        """ The name of the sticker pack. """

        self.description: str = data["description"]
        """ The description of the sticker pack. """

        self.sku_id: int = int(data["sku_id"])
        """ The ID of the sticker pack's SKU. """

        self.cover_sticker_id: int | None = utils.get_int(data, "cover_sticker_id")
        """ The ID of the sticker shown as the pack's icon, if any. """

        self.banner_asset_id: int | None = utils.get_int(data, "banner_asset_id")
        """ The ID of the sticker pack's banner image, if any. """

        self.stickers: list[Sticker] = [
            self._state.bot.create_sticker_from_data(g)
            for g in data.get("stickers", [])
        ]
        """ The stickers in the pack. """

    def __str__(self) -> str:
        return self.name

    def __repr__(self) -> str:
        return f"<StickerPack id={self.id} name='{self.name}'>"

    @property
    def cover_sticker(self) -> Sticker | None:
        """ The sticker shown as the pack's icon, if any. """
        if not self.cover_sticker_id:
            return None

        return next((
            g for g in self.stickers
            if g.id == self.cover_sticker_id
        ), None)

    @property
    def banner(self) -> Asset | None:
        """ The banner of the sticker pack, if any. """
        if not self.banner_asset_id:
            return None

        return Asset._from_application_asset(
            self._state,
            self.BANNER_APPLICATION_ID,
            f"store/{self.banner_asset_id}"
        )
