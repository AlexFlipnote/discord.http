import asyncio
import inspect
import logging
import secrets

from collections.abc import Callable, Iterable, Iterator
from io import BytesIO
from typing import TYPE_CHECKING, ClassVar, Self

from .asset import Asset
from .colour import Colour
from .emoji import EmojiParser
from .enums import (
    ButtonStyles, ComponentType, TextStyles,
    ChannelType, SeparatorSpacingType, InteractionType,
    MenuActionItemStyles, ThumbnailSize
)
from .errors import HTTPException
from .file import File
from .flags import ContentScanFlags
from .role import PartialRole

if TYPE_CHECKING:
    from . import Snowflake
    from .channel import BaseChannel
    from .context import Context
    from .http import DiscordAPI
    from .member import Member
    from .response import BaseResponse
    from .role import Role
    from .user import User

_log = logging.getLogger(__name__)

_components_action_row = (
    ComponentType.button,
    ComponentType.string_select,
    ComponentType.text_input,
    ComponentType.user_select,
    ComponentType.role_select,
    ComponentType.mentionable_select,
    ComponentType.channel_select,
    ComponentType.overflow_menu,
)

_components_v2 = (
    ComponentType.action_row,
    ComponentType.section,
    ComponentType.text_display,
    ComponentType.thumbnail,
    ComponentType.media_gallery,
    ComponentType.file,
    ComponentType.separator,
    ComponentType.collapsible,
)

_components_collapsible = (
    ComponentType.action_row,
    ComponentType.text_display,
    ComponentType.section,
    ComponentType.media_gallery,
    ComponentType.separator,
    ComponentType.file,
)

_components_root = (
    ComponentType.action_row,
    ComponentType.section,
    ComponentType.text_display,
    ComponentType.media_gallery,
    ComponentType.file,
    ComponentType.separator,
    ComponentType.container,
    ComponentType.collapsible,
)

_components_need_v2 = (
    ComponentType.section,
    ComponentType.text_display,
    ComponentType.thumbnail,
    ComponentType.media_gallery,
    ComponentType.file,
    ComponentType.separator,
    ComponentType.container,
    ComponentType.collapsible,
    ComponentType.overflow_menu,
)

_components_label = (
    ComponentType.text_input,
    ComponentType.string_select,
    ComponentType.role_select,
    ComponentType.user_select,
    ComponentType.mentionable_select,
    ComponentType.channel_select,
    ComponentType.file_upload,
    ComponentType.radio_group,
    ComponentType.checkbox_group,
    ComponentType.checkbox,
    ComponentType.color_picker,
)

_components_inaccessible = (
    ComponentType.content_inventory_entry,
    ComponentType.checkpoint,
)

_select_types = (
    ComponentType.string_select,
    ComponentType.user_select,
    ComponentType.role_select,
    ComponentType.mentionable_select,
    ComponentType.channel_select,
)

_special_buttons = (ButtonStyles.link, ButtonStyles.premium)

__all__ = (
    "ActionRow",
    "AttachmentComponent",
    "Button",
    "ChannelSelect",
    "CheckboxComponent",
    "CheckboxGroupComponent",
    "CheckpointComponent",
    "CollapsibleComponent",
    "CollapsibleItem",
    "ColorPickerComponent",
    "ColourPickerComponent",
    "ComponentOption",
    "ContainerComponent",
    "ContentInventoryEntry",
    "FileComponent",
    "FileUploadComponent",
    "Item",
    "LabelComponent",
    "Link",
    "LockedItem",
    "MediaGalleryComponent",
    "MediaGalleryItem",
    "MentionableSelect",
    "MenuActionItem",
    "Modal",
    "OverflowMenuComponent",
    "OverflowMenuGroup",
    "Premium",
    "RadioComponent",
    "RoleSelect",
    "SectionComponent",
    "Select",
    "SeparatorComponent",
    "TextDisplayComponent",
    "TextInputComponent",
    "ThumbnailComponent",
    "UnknownComponent",
    "UserSelect",
    "View",
)


def _garbage_id() -> str:
    """ Returns a random ID to satisfy Discord API. """
    return secrets.token_hex(16)


class AttachmentComponent:
    """ Represents an attachment component. """

    __slots__ = (
        "_state",
        "attachment_id",
        "content_scan_flags",
        "content_type",
        "filename",
        "flags",
        "height",
        "placeholder",
        "placeholder_version",
        "proxy_url",
        "size",
        "spoiler",
        "url",
        "width",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict
    ):
        self._state = state

        edata: dict | None = data.get("file") or data.get("media")
        if edata is None:
            raise ValueError("Either file or media must be provided")

        self.spoiler: bool = data.get("spoiler", False)
        """ Whether the attachment is a spoiler or not. """

        self.filename: str | None = data.get("name", "")
        """ The filename of the attachment, if any. """

        self.size: int = data.get("size", 0)
        """ The size of the attachment in bytes. """

        self.url: str = edata["url"]
        """ The URL of the attachment. """

        self.proxy_url: str | None = edata.get("proxy_url", None)
        """ The proxied URL of the attachment, if any. """

        self.height: int | None = edata.get("height", None)
        """ The height of the attachment, if any. """

        self.width: int | None = edata.get("width", None)
        """ The width of the attachment, if any. """

        self.placeholder: str | None = edata.get("placeholder", None)
        """ The placeholder of the attachment, if any. """

        self.placeholder_version: int | None = edata.get("placeholder_version", None)
        """ The placeholder version of the attachment, if any. """

        self.content_type: str | None = edata.get("content_type", None)
        """ The content type of the attachment, if any. """

        self.flags: int = edata.get("flags", 0)
        """ The flags of the attachment, if any. """

        self.attachment_id: int | None = (
            int(edata["attachment_id"])
            if edata.get("attachment_id") else None
        )
        """ The ID of the uploaded attachment, if the media was uploaded as one. """

        self.content_scan_flags: ContentScanFlags | None = (
            ContentScanFlags(edata["content_scan_metadata"].get("flags", 0))
            if edata.get("content_scan_metadata") else None
        )
        """ The flags from Discord's content scanning, if the media has been scanned. """

    def __str__(self) -> str:
        if self.filename:
            return f"attachment://{self.filename}"
        return self.url

    def __repr__(self) -> str:
        return f"<AttachmentComponent url={self.url}>"

    async def fetch(self, *, use_cached: bool = False) -> bytes:
        """
        Fetches the file from the attachment URL and returns it as bytes.

        Media that was not uploaded to Discord points at whatever URL the author
        of the message chose. That is always fetched through Discord's proxy, so
        the bot never connects to a host picked by a user.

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
        """ The URL the media is downloaded from, external media always goes through Discord's proxy. """
        external = self.attachment_id is None
        return (self.proxy_url or self.url) if (use_cached or external) else self.url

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
            Example: `./path/to/file.png`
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
        filename: str,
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
        data = await self.fetch()

        return File(
            data=BytesIO(data),
            filename=str(filename),
            spoiler=spoiler
        )

    def to_dict(self) -> dict:
        """ Returns a dict representation of the attachment. """
        data = {
            "filename": self.filename,
            "size": self.size,
            "url": self.url,
            "proxy_url": self.proxy_url,
            "spoiler": self.spoiler,
            "flags": self.flags
        }

        if self.height:
            data["height"] = self.height
        if self.width:
            data["width"] = self.width
        if self.content_type:
            data["content_type"] = self.content_type

        return data


class Item:
    """ Base class for all components in discord.http API. """

    __slots__ = ("type",)

    def __init__(
        self,
        *,
        type: ComponentType  # ruff: ignore[builtin-parameter-shadowing]
    ):
        self.type: ComponentType = type
        """ The type of the component. """

    def __repr__(self) -> str:
        return f"<Item type={self.type}>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the item. """
        raise NotImplementedError("to_dict not implemented")


class LockedItem(Item):
    """ Used for valid components, but cannot be used directly. """

    __slots__ = ("_data",)

    def __init__(self, *, type: ComponentType, **kwargs: dict):  # ruff: ignore[builtin-parameter-shadowing]
        self.type: ComponentType = type
        """ The type of the component. """

        self._data: dict = kwargs

    def __repr__(self) -> str:
        return f"<LockedItem[{self.type.name}] data={self._data}>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the content inventory entry. """
        return {
            "type": int(self.type),
            "data": {
                k: v
                for k, v in self._data.items()
            }
        }


class UnknownComponent(Item):
    """
    Represents a component this version of the library does not know about.

    It is kept exactly as Discord sent it, so a view can be read and sent again without losing it.
    """

    __slots__ = ("data",)

    def __init__(self, data: dict):
        super().__init__(type=ComponentType(data.get("type", 0)))

        self.data: dict = data
        """ The raw component data from Discord, including its real type. """

    def __repr__(self) -> str:
        return f"<UnknownComponent type={self.data.get('type')}>"

    def to_dict(self) -> dict:
        """ Returns the component the way Discord sent it. """
        return dict(self.data)


def _is_allowed(item: Item, types: tuple[ComponentType, ...]) -> bool:
    """ Whether a component can be used where only certain types are, unknown ones came from Discord so they can. """
    return isinstance(item, UnknownComponent) or item.type in types


class TextInputComponent(Item):
    """ Represents a text input component in a modal. """

    __slots__ = (
        "custom_id",
        "default",
        "description",
        "label",
        "max_length",
        "min_length",
        "placeholder",
        "required",
        "style",
    )

    def __init__(
        self,
        *,
        label: str | None = None,
        description: str | None = None,
        custom_id: str | None = None,
        style: TextStyles | int | None = None,
        placeholder: str | None = None,
        min_length: int | None = None,
        max_length: int | None = None,
        default: str | None = None,
        required: bool = True,
    ):
        super().__init__(type=ComponentType.text_input)

        self.custom_id: str = (
            str(custom_id)
            if custom_id else _garbage_id()
        )
        """ The custom ID of the text input. """

        self.label: str | None = label
        """ The label of the text input. """

        self.description: str | None = description
        """ The description of the text input. """

        self.style: int = int(style or TextStyles.short)
        """ The style of the text input. """

        self.placeholder: str | None = placeholder
        """ The placeholder text of the text input. """

        self.min_length: int | None = min_length
        """ The minimum length of the text input. """

        self.max_length: int | None = max_length
        """ The maximum length of the text input. """

        self.default: str | None = default
        """ The default value of the text input. """

        self.required: bool = required
        """ Whether the text input is required or not. """

    def to_dict(self) -> dict:
        """ Returns a dict representation of the modal item. """
        if len(self.custom_id) > 100:
            raise ValueError("custom_id must be 100 characters or less")
        if self.placeholder and len(self.placeholder) > 100:
            raise ValueError("placeholder must be 100 characters or less")
        if self.default and len(self.default) > 4000:
            raise ValueError("default value must be 4000 characters or less")
        if isinstance(self.min_length, int) and self.min_length not in range(4001):
            raise ValueError("min_length must be between 0 and 4,000")
        if isinstance(self.max_length, int) and self.max_length not in range(1, 4001):
            raise ValueError("max_length must be between 1 and 4,000")

        payload = {
            "type": int(self.type),
            "custom_id": self.custom_id,
            "style": self.style,
            "required": self.required,
        }

        if self.min_length is not None:
            payload["min_length"] = int(self.min_length)
        if self.max_length is not None:
            payload["max_length"] = int(self.max_length)
        if self.placeholder is not None:
            payload["placeholder"] = str(self.placeholder)
        if self.default is not None:
            payload["value"] = str(self.default)

        return payload


class Button(Item):
    """ Represents a button component in a message. """

    __slots__ = (
        "custom_id",
        "disabled",
        "emoji",
        "label",
        "sku_id",
        "style",
        "url",
    )

    def __init__(
        self,
        *,
        label: str | None = None,
        custom_id: str | None = None,
        style: ButtonStyles | str | int = ButtonStyles.primary,
        emoji: str | dict | None = None,
        url: str | None = None,
        sku_id: "Snowflake | int | None" = None,
        disabled: bool = False
    ):
        super().__init__(type=ComponentType.button)

        self.label: str | None = label
        """ The label of the button. """

        self.disabled: bool = disabled
        """ Whether the button is disabled or not. """

        self.url: str | None = url
        """ The URL of the button, only required for link buttons. """

        self.emoji: str | dict | None = emoji
        """ The emoji associated with the button. """

        self.sku_id: "Snowflake | int | None" = sku_id
        """ The SKU ID of the button, only required for premium buttons. """

        self.style: ButtonStyles | str | int = style
        """ The style of the button. """

        self.custom_id: str | None = str(custom_id) if custom_id else None
        """ The custom ID of the button. """

        match style:
            case x if isinstance(x, ButtonStyles):
                pass

            case x if isinstance(x, int):
                self.style = ButtonStyles(style)

            case x if isinstance(x, str):
                try:
                    self.style = ButtonStyles[x]
                except KeyError:
                    self.style = ButtonStyles.primary

            case _:
                self.style = ButtonStyles.primary

        if self.style in _special_buttons:
            self.custom_id = None  # Force none for special buttons
        elif self.custom_id is None:
            self.custom_id = _garbage_id()

    def to_dict(self) -> dict:
        """ Returns a dict representation of the button. """
        if self.style == ButtonStyles.link and not self.url:
            raise ValueError("url is required for link buttons")
        if self.style == ButtonStyles.premium and not self.sku_id:
            raise ValueError("sku_id is required for premium buttons")

        payload = {
            "type": int(self.type),
            "style": int(self.style),
            "disabled": self.disabled,
        }

        if self.sku_id:
            if self.style != ButtonStyles.premium:
                raise ValueError("Cannot have sku_id without premium style")

            # Ignore everything else if sku_id is present
            # https://discord.com/developers/docs/interactions/message-components#button-object-button-structure
            payload["sku_id"] = str(int(self.sku_id))
            return payload

        if self.custom_id and self.url:
            raise ValueError("Cannot have both custom_id and url")

        if self.emoji:
            if isinstance(self.emoji, str):
                payload["emoji"] = EmojiParser(self.emoji).to_dict()
            elif isinstance(self.emoji, dict):
                payload["emoji"] = self.emoji

        if self.label:
            if len(self.label) > 80:
                raise ValueError("button label must be 80 characters or less")
            payload["label"] = self.label

        if self.custom_id:
            if len(self.custom_id) > 100:
                raise ValueError("button custom_id must be 100 characters or less")
            payload["custom_id"] = self.custom_id

        if self.url:
            if len(self.url) > 512:
                raise ValueError("button url must be 512 characters or less")
            payload["url"] = self.url

        return payload

    @classmethod
    def from_dict(cls, data: dict) -> "Button":
        """ Returns a button from a dict provided by Discord. """
        if data.get("url"):
            return Link(
                url=data["url"],
                label=data.get("label"),
                emoji=data.get("emoji"),
                disabled=data.get("disabled", False)
            )

        return Button(
            label=data.get("label"),
            custom_id=data.get("custom_id"),
            style=data.get("style", ButtonStyles.primary),
            emoji=data.get("emoji"),
            sku_id=data.get("sku_id"),
            disabled=data.get("disabled", False)
        )


class Premium(Button):
    """ Button alias for the premium SKU style. """

    __slots__ = ()

    def __init__(
        self,
        sku_id: "Snowflake | int"
    ):
        super().__init__(
            sku_id=sku_id,
            style=ButtonStyles.premium
        )

    def __repr__(self) -> str:
        return f"<Premium sku_id={self.sku_id}>"


class Link(Button):
    """ Button alias for the link style. """

    __slots__ = ()

    def __init__(
        self,
        *,
        label: str | None = None,
        url: str,
        emoji: str | dict | None = None,
        disabled: bool = False
    ):
        super().__init__(
            url=url,
            label=label,
            emoji=emoji,
            style=ButtonStyles.link,
            disabled=disabled
        )

        # Link buttons use url instead of custom_id
        self.custom_id: str | None = None
        """ The custom ID of the button. """

    def __repr__(self) -> str:
        return f"<Link url='{self.url}'>"


class MenuActionItem(Item):
    """ Represents an action item inside an overflow menu. """

    __slots__ = (
        "custom_id",
        "description",
        "disabled",
        "emoji",
        "label",
        "style",
        "url",
    )

    def __init__(
        self,
        *,
        label: str,
        description: str | None = None,
        custom_id: str | None = None,
        style: MenuActionItemStyles | str | int = MenuActionItemStyles.default,
        emoji: str | dict | None = None,
        url: str | None = None,
        disabled: bool = False
    ):
        super().__init__(type=ComponentType.menu_action_item)

        self.label: str = label
        """ The label of the menu item. """

        self.description: str | None = description
        """ The description shown below the label. """

        self.url: str | None = url
        """ The URL of the menu item, only required for link items. """

        self.emoji: str | dict | None = emoji
        """ The emoji associated with the menu item. """

        self.disabled: bool = disabled
        """ Whether the menu item is disabled or not. """

        self.style: MenuActionItemStyles | str | int = style
        """ The style of the menu item. """

        self.custom_id: str | None = str(custom_id) if custom_id else None
        """ The custom ID of the menu item. """

        match style:
            case x if isinstance(x, MenuActionItemStyles):
                pass

            case x if isinstance(x, int):
                self.style = MenuActionItemStyles(style)

            case x if isinstance(x, str):
                try:
                    self.style = MenuActionItemStyles[x]
                except KeyError:
                    self.style = MenuActionItemStyles.default

            case _:
                self.style = MenuActionItemStyles.default

        # Link items open a URL instead of sending an interaction
        if self.style == MenuActionItemStyles.link:
            self.custom_id = None
        elif self.custom_id is None:
            self.custom_id = _garbage_id()

    def __repr__(self) -> str:
        return f"<MenuActionItem label='{self.label}' style={self.style}>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the menu item. """
        if not self.label:
            raise ValueError("label is required for menu action items")
        if self.style == MenuActionItemStyles.link and not self.url:
            raise ValueError("url is required for link menu action items")
        if self.custom_id and self.url:
            raise ValueError("Cannot have both custom_id and url")

        payload = {
            "type": int(self.type),
            "style": int(self.style),
            "label": self.label,
            "disabled": self.disabled,
        }

        if self.description is not None:
            payload["description"] = self.description

        if self.emoji:
            if isinstance(self.emoji, str):
                payload["emoji"] = EmojiParser(self.emoji).to_dict()
            elif isinstance(self.emoji, dict):
                payload["emoji"] = self.emoji

        if self.custom_id:
            if len(self.custom_id) > 100:
                raise ValueError("menu action item custom_id must be 100 characters or less")
            payload["custom_id"] = self.custom_id

        if self.url:
            if len(self.url) > 512:
                raise ValueError("menu action item url must be 512 characters or less")
            payload["url"] = self.url

        return payload

    @classmethod
    def from_dict(cls, data: dict) -> "MenuActionItem":
        """ Returns a menu action item from a dict provided by Discord. """
        return cls(
            label=data.get("label", ""),
            style=data.get("style", int(MenuActionItemStyles.default)),
            custom_id=data.get("custom_id"),
            description=data.get("description"),
            url=data.get("url"),
            emoji=data.get("emoji"),
            disabled=data.get("disabled", False),
        )


class OverflowMenuGroup:
    """ Represents a group of action items inside an overflow menu. """

    __slots__ = (
        "components",
        "label",
    )

    def __init__(
        self,
        *components: MenuActionItem,
        label: str | None = None
    ):
        self.components: list[MenuActionItem] = list(components)
        """ The menu action items contained within the group. """

        self.label: str | None = label
        """ The label shown above the group. """

    def __repr__(self) -> str:
        return f"<OverflowMenuGroup label='{self.label}' components={self.components}>"

    def add_item(
        self,
        item: MenuActionItem | str,
        *,
        description: str | None = None,
        custom_id: str | None = None,
        style: MenuActionItemStyles | str | int = MenuActionItemStyles.default,
        emoji: str | dict | None = None,
        url: str | None = None,
        disabled: bool = False
    ) -> MenuActionItem:
        """
        Add a menu action item to the group.

        Either pass a `MenuActionItem`, or a label with the options to build one, example:

        .. code-block:: python

            group.add_item("Delete", custom_id="delete", style="danger")

        Parameters
        ----------
        item
            The menu action item to add, or the label of a new one
        description
            The description of the new item when a label is given
        custom_id
            The custom ID of the new item when a label is given
        style
            The style of the new item when a label is given
        emoji
            The emoji of the new item when a label is given
        url
            The URL of the new item when a label is given, for link items
        disabled
            Whether the new item is disabled when a label is given

        Returns
        -------
            Returns the item that was added
        """
        if isinstance(item, str):
            item = MenuActionItem(
                label=item,
                style=style,
                custom_id=custom_id,
                description=description,
                url=url,
                emoji=emoji,
                disabled=disabled
            )

        self.components.append(item)
        return item

    def to_dict(self) -> dict:
        """ Returns a dict representation of the group. """
        if not self.components:
            raise ValueError("Cannot have an overflow menu group with no items")

        for i in self.components:
            if not isinstance(i, MenuActionItem):
                raise TypeError("Overflow menu groups can only contain MenuActionItem")

        payload: dict = {
            "components": [g.to_dict() for g in self.components]
        }

        if self.label is not None:
            payload["label"] = self.label

        return payload

    @classmethod
    def from_dict(cls, data: dict) -> "OverflowMenuGroup":
        """ Returns an overflow menu group from a dict provided by Discord. """
        return cls(
            *[MenuActionItem.from_dict(g) for g in data.get("components", [])],
            label=data.get("label")
        )


class OverflowMenuComponent(Item):
    """
    Represents an overflow menu component in a message.

    Can be used like a button inside action rows and as a section accessory.
    On click, it shows a menu of grouped menu action items.
    Requires components v2.

    If you only need one group, you can pass the items directly
    and they will be put inside a single unlabeled group, example:

    .. code-block:: python

        OverflowMenuComponent(
            MenuActionItem(label="Edit", custom_id="edit"),
            MenuActionItem(label="Delete", custom_id="delete", style="danger"),
        )
    """

    __slots__ = ("groups",)

    def __init__(
        self,
        *groups: OverflowMenuGroup | MenuActionItem
    ):
        super().__init__(type=ComponentType.overflow_menu)

        self.groups: list[OverflowMenuGroup] = []
        """ The groups of menu action items contained within the overflow menu. """

        for g in groups:
            if isinstance(g, OverflowMenuGroup):
                self.groups.append(g)
            else:
                self.add_item(g)

    def __repr__(self) -> str:
        return f"<OverflowMenuComponent groups={self.groups}>"

    def add_item(
        self,
        item: MenuActionItem | str,
        *,
        description: str | None = None,
        custom_id: str | None = None,
        style: MenuActionItemStyles | str | int = MenuActionItemStyles.default,
        emoji: str | dict | None = None,
        url: str | None = None,
        disabled: bool = False
    ) -> MenuActionItem:
        """
        Add a menu action item to the last group of the overflow menu.

        If the overflow menu has no groups yet, an unlabeled one is created.
        Either pass a `MenuActionItem`, or a label with the options to build one, example:

        .. code-block:: python

            menu.add_item("Delete", custom_id="delete", style="danger")

        Parameters
        ----------
        item
            The menu action item to add, or the label of a new one
        description
            The description of the new item when a label is given
        custom_id
            The custom ID of the new item when a label is given
        style
            The style of the new item when a label is given
        emoji
            The emoji of the new item when a label is given
        url
            The URL of the new item when a label is given, for link items
        disabled
            Whether the new item is disabled when a label is given

        Returns
        -------
            Returns the item that was added

        Raises
        ------
        TypeError
            If the item is not a MenuActionItem or a string
        """
        if not isinstance(item, MenuActionItem | str):
            raise TypeError("Overflow menus can only contain OverflowMenuGroup or MenuActionItem")

        if not self.groups:
            self.groups.append(OverflowMenuGroup())

        return self.groups[-1].add_item(
            item,
            style=style,
            custom_id=custom_id,
            description=description,
            url=url,
            emoji=emoji,
            disabled=disabled
        )

    def add_group(
        self,
        *items: MenuActionItem,
        label: str | None = None
    ) -> OverflowMenuGroup:
        """
        Add a group of menu action items to the overflow menu.

        Parameters
        ----------
        items
            The menu action items to put in the group
        label
            The label shown above the group

        Returns
        -------
            Returns the group that was added
        """
        group = OverflowMenuGroup(*items, label=label)
        self.groups.append(group)
        return group

    def to_dict(self) -> dict:
        """ Returns a dict representation of the overflow menu. """
        if not self.groups:
            raise ValueError("Cannot have an overflow menu with no groups")

        return {
            "type": int(self.type),
            "groups": [g.to_dict() for g in self.groups]
        }

    @classmethod
    def from_dict(cls, data: dict) -> "OverflowMenuComponent":
        """ Returns an overflow menu from a dict provided by Discord. """
        return cls(*[
            OverflowMenuGroup.from_dict(g)
            for g in data.get("groups", [])
        ])


class Select(Item):
    """ Represents a select menu component in a message. """

    __slots__ = (
        "_default_values",
        "_options",
        "custom_id",
        "description",
        "disabled",
        "label",
        "max_values",
        "min_values",
        "options",
        "placeholder",
        "required",
    )

    def __init__(
        self,
        *,
        label: str | None = None,
        description: str | None = None,
        custom_id: str | None = None,
        placeholder: str | None = None,
        min_values: int | None = 1,
        max_values: int | None = 1,
        options: "list[ComponentOption | str | dict] | None" = None,
        required: bool | None = None,
        disabled: bool = False,
        _type: ComponentType | None = None
    ):
        super().__init__(
            type=_type or ComponentType.string_select
        )

        self.label: str | None = label
        """ The label of the select menu (only works for modals). """

        self.description: str | None = description
        """ The description of the select menu (only works for modals). """

        self.placeholder: str | None = placeholder
        """ The placeholder text for the select menu. """

        self.min_values: int | None = min_values
        """ The minimum number of values that can be selected. """

        self.max_values: int | None = max_values
        """ The maximum number of values that can be selected. """

        self.disabled: bool = disabled
        """ Whether the select menu is disabled or not. """

        self.required: bool | None = required
        """ Whether the select menu is required or not (only works for modals). """

        self.custom_id: str = (
            str(custom_id)
            if custom_id else _garbage_id()
        )
        """ The custom ID of the select menu. """

        self._options: list[ComponentOption | str | dict] = list(options or [])
        self._default_values: list[dict[str, str]] = []

    def __repr__(self) -> str:
        return f"<Select custom_id='{self.custom_id}'>"

    def add_item(
        self,
        *,
        label: str,
        value: str,
        description: str | None = None,
        emoji: str | None = None,
        default: bool = False
    ) -> None:
        """
        Add an item to the select menu.

        Parameters
        ----------
        label
            Label of the item
        value
            The value of the item, which will be shown on interaction response
        description
            Description of the item
        emoji
            Emoji shown on the left side of the item
        default
            Whether the item is selected by default

        Raises
        ------
        ValueError
            If there are more than 25 options
        """
        if len(self._options) >= 25:
            raise ValueError("Cannot have more than 25 options in a select menu")

        self._options.append(ComponentOption(
            label=label,
            value=value,
            description=description,
            emoji=emoji,
            default=default
        ))

    def to_dict(self) -> dict:
        """ Returns a dict representation of the select menu. """
        if len(self.custom_id) > 100:
            raise ValueError("custom_id must be 100 characters or less")
        if self.min_values is not None and not (0 <= self.min_values <= 25):
            raise ValueError("min_values must be between 0 and 25")
        if self.max_values is not None and not (1 <= self.max_values <= 25):
            raise ValueError("max_values must be between 1 and 25")

        options = [_select_option(g) for g in self._options]

        for opt in options:
            if len(opt.get("label", "")) > 100:
                raise ValueError("Option label must be 100 characters or less")
            if len(opt.get("value", "")) > 100:
                raise ValueError("Option value must be 100 characters or less")
            if len(opt.get("description", "")) > 100:
                raise ValueError("Option description must be 100 characters or less")

        payload = {
            "type": int(self.type),
            "custom_id": self.custom_id,
            "min_values": self.min_values,
            "max_values": self.max_values,
            "disabled": self.disabled,
        }

        if self.placeholder is not None:
            if len(self.placeholder) > 150:
                raise ValueError("placeholder must be 150 characters or less")
            payload["placeholder"] = self.placeholder
        if self._default_values:
            payload["default_values"] = self._default_values
        if options:
            if len(options) > 25:
                raise ValueError("Cannot have more than 25 options")
            payload["options"] = options
        if self.required is not None:
            payload["required"] = self.required

        return payload

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        """ Returns a select menu from a dict provided by Discord. """
        select = cls(
            custom_id=data.get("custom_id"),
            placeholder=data.get("placeholder"),
            min_values=data.get("min_values", 1),
            max_values=data.get("max_values", 1),
            disabled=data.get("disabled", False)
        )

        if data.get("required") is not None:
            select.required = data["required"]

        select._options = list(data.get("options") or [])
        select._default_values = list(data.get("default_values") or [])
        return select


class UserSelect(Select):
    """ Represents a user select menu component in a message. """

    __slots__ = ()

    def __init__(
        self,
        *,
        label: str | None = None,
        description: str | None = None,
        custom_id: str | None = None,
        placeholder: str | None = None,
        min_values: int | None = 1,
        max_values: int | None = 1,
        default_values: list["Member | int"] | None = None,
        required: bool = False,
        disabled: bool = False
    ):
        super().__init__(
            _type=ComponentType.user_select,
            placeholder=placeholder,
            custom_id=custom_id,
            min_values=min_values,
            max_values=max_values,
            disabled=disabled,
            label=label,
            description=description,
            required=required
        )

        if isinstance(default_values, list):
            self._default_values = [
                {"id": str(int(g)), "type": "user"}
                for g in default_values
            ]

    def __repr__(self) -> str:
        return f"<UserSelect custom_id='{self.custom_id}'>"


class RoleSelect(Select):
    """ Represents a role select menu component in a message. """

    __slots__ = ()

    def __init__(
        self,
        *,
        label: str | None = None,
        description: str | None = None,
        custom_id: str | None = None,
        placeholder: str | None = None,
        min_values: int | None = 1,
        max_values: int | None = 1,
        default_values: list["Role | int"] | None = None,
        required: bool = False,
        disabled: bool = False
    ):
        super().__init__(
            _type=ComponentType.role_select,
            placeholder=placeholder,
            custom_id=custom_id,
            min_values=min_values,
            max_values=max_values,
            disabled=disabled,
            label=label,
            description=description,
            required=required
        )

        if isinstance(default_values, list):
            self._default_values = [
                {"id": str(int(g)), "type": "role"}
                for g in default_values
            ]

    def __repr__(self) -> str:
        return f"<RoleSelect custom_id='{self.custom_id}'>"


class MentionableSelect(Select):
    """ Represents a mentionable select menu component in a message. """

    __slots__ = ()

    def __init__(
        self,
        *,
        label: str | None = None,
        description: str | None = None,
        custom_id: str | None = None,
        placeholder: str | None = None,
        min_values: int | None = 1,
        max_values: int | None = 1,
        default_values: list["Member | User | PartialRole | int"] | None = None,
        required: bool = False,
        disabled: bool = False
    ):
        super().__init__(
            _type=ComponentType.mentionable_select,
            placeholder=placeholder,
            custom_id=custom_id,
            min_values=min_values,
            max_values=max_values,
            disabled=disabled,
            label=label,
            description=description,
            required=required
        )

        if isinstance(default_values, list):
            self._default_values = [
                {"id": str(int(g)), "type": "role" if isinstance(g, PartialRole) else "user"}
                for g in default_values
            ]

    def __repr__(self) -> str:
        return f"<MentionableSelect custom_id='{self.custom_id}'>"


class ChannelSelect(Select):
    """
    Represents a channel select menu component in a message.

    Pass the channel types that can be selected, or none to allow every type, example:

    .. code-block:: python

        ChannelSelect(ChannelType.guild_text, ChannelType.guild_voice, custom_id="pick")
        ChannelSelect(custom_id="pick")  # Every channel type
    """

    __slots__ = ("channel_types",)

    def __init__(
        self,
        *channel_types: ChannelType | int | list[ChannelType | int],
        label: str | None = None,
        description: str | None = None,
        custom_id: str | None = None,
        placeholder: str | None = None,
        min_values: int | None = 1,
        max_values: int | None = 1,
        default_values: list["BaseChannel | int"] | None = None,
        required: bool = False,
        disabled: bool = False,
    ):
        super().__init__(
            _type=ComponentType.channel_select,
            placeholder=placeholder,
            custom_id=custom_id,
            min_values=min_values,
            max_values=max_values,
            disabled=disabled,
            label=label,
            description=description,
            required=required
        )

        # A list is still accepted, from before channel types were passed one by one
        flat: list[ChannelType | int] = []
        for c in channel_types:
            flat.extend(c if isinstance(c, list) else [c])

        # Reason for types is to make sure the ints are valid ChannelTypes
        self.channel_types: list[ChannelType] = [
            ChannelType(int(c)) for c in flat
            if isinstance(c, (ChannelType, int))
        ]
        """ The channel types that can be selected, empty means every type can be selected. """

        if isinstance(default_values, list):
            self._default_values = [
                {"id": str(int(g)), "type": "channel"}
                for g in default_values
            ]

    def __repr__(self) -> str:
        return f"<ChannelSelect custom_id='{self.custom_id}' channel_types={self.channel_types}>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the channel select menu. """
        payload = super().to_dict()
        if self.channel_types:
            payload["channel_types"] = [int(c) for c in self.channel_types]
        return payload

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        """ Returns a channel select menu from a dict provided by Discord. """
        select = super().from_dict(data)
        select.channel_types = [ChannelType(c) for c in data.get("channel_types") or []]
        return select


class FileUploadComponent(Item):
    """ Represents a file upload component in a modal. """

    __slots__ = (
        "custom_id",
        "description",
        "file_types",
        "label",
        "max_values",
        "min_values",
        "required",
    )

    def __init__(
        self,
        *,
        label: str | None = None,
        description: str | None = None,
        custom_id: str | None = None,
        min_values: int | None = None,
        max_values: int | None = None,
        file_types: list[str] | None = None,
        required: bool = True,
    ):
        super().__init__(
            type=ComponentType.file_upload
        )

        self.custom_id: str = (
            str(custom_id)
            if custom_id else _garbage_id()
        )
        """ The custom ID of the file upload component. """

        self.min_values: int | None = min_values
        """ The minimum number of values that can be uploaded. """

        self.max_values: int | None = max_values
        """ The maximum number of values that can be uploaded. """

        self.required: bool = required
        """ Whether the file upload component is required or not. """

        self.label: str | None = label
        """ The label of the file upload component. """

        self.description: str | None = description
        """ The description of the file upload component. """

        self.file_types: list[str] | None = file_types
        """ List of allowed extensions, can be `image`, `video`, `audio` or any dot-prefixed extensions such as `.pdf` """

    def __repr__(self) -> str:
        return f"<FileUploadComponent custom_id='{self.custom_id}'>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the file upload component. """
        if len(self.custom_id) > 100:
            raise ValueError("custom_id must be 100 characters or less")

        payload = {
            "type": int(self.type),
            "custom_id": self.custom_id,
            "required": self.required,
        }

        if self.min_values is not None:
            if not (0 <= self.min_values <= 10):
                raise ValueError("min_values must be between 0 and 10")
            payload["min_values"] = int(self.min_values)

        if self.max_values is not None:
            if not (1 <= self.max_values <= 10):
                raise ValueError("max_values must be between 1 and 10")
            payload["max_values"] = int(self.max_values)

        if self.file_types is not None:
            if not (1 <= len(self.file_types) <= 10):
                raise ValueError("file_types must be a range between 1 and 10")
            payload["file_types"] = [str(g) for g in self.file_types]

        return payload


class TextDisplayComponent(Item):
    """ Represents a text display component in a message. """

    __slots__ = ("content",)

    def __init__(
        self,
        content: str
    ):
        super().__init__(type=ComponentType.text_display)

        self.content: str = content
        """ The content of the text display component. """

    def __repr__(self) -> str:
        return f"<TextDisplay content='{self.content}'>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the text display. """
        return {
            "type": int(self.type),
            "content": self.content
        }


def _as_item(item: "Item | str") -> "Item":
    """ Turns a string into a text display, anything else is returned as is. """
    if isinstance(item, str):
        return TextDisplayComponent(item)
    return item


class ComponentOption:
    """ Represents an option for select, radio and checkbox components. """

    __slots__ = (
        "default",
        "description",
        "emoji",
        "label",
        "value",
    )

    def __init__(
        self,
        *,
        label: str,
        value: str,
        description: str | None = None,
        emoji: str | None = None,
        default: bool = False
    ):
        self.label: str = label
        """ The label of the option. """

        self.value: str = value
        """ The value of the option. """

        self.description: str | None = description
        """ The description of the option. """

        self.emoji: str | None = emoji
        """ The emoji shown on the left side of the option, only supported in select menus. """

        self.default: bool = default
        """ Whether the option is the default selection. """

    def to_dict(self) -> dict:
        """ Returns a dict representation of the option. """
        if len(self.label) > 100:
            raise ValueError("label must be 100 characters or less")
        if len(self.value) > 100:
            raise ValueError("value must be 100 characters or less")

        payload: dict = {
            "value": str(self.value),
            "label": str(self.label),
        }

        if self.default:
            payload["default"] = True

        if self.description is not None:
            if len(self.description) > 100:
                raise ValueError("description must be 100 characters or less")
            payload["description"] = str(self.description)

        # Radio and checkbox options have no emoji, selects add it through _select_option()
        if self.emoji:
            raise ValueError("emoji is only supported on select menu options")

        return payload


def _as_option(option: "ComponentOption | str") -> "ComponentOption":
    """ Turns a string into an option using it as both label and value, anything else is returned as is. """
    if isinstance(option, str):
        return ComponentOption(label=option, value=option)
    return option


def _select_option(option: "ComponentOption | str | dict") -> dict:
    """ Turns a select option into its dict, validation happens in Select.to_dict(). """
    if isinstance(option, dict):
        return option

    option = _as_option(option)
    payload: dict = {
        "label": option.label,
        "value": option.value,
        "default": option.default
    }

    if option.description is not None:
        payload["description"] = option.description
    if option.emoji:
        payload["emoji"] = EmojiParser(option.emoji).to_dict()

    return payload


class RadioComponent(Item):
    """ Represents a radio button component in a modal. """

    __slots__ = (
        "custom_id",
        "description",
        "label",
        "options",
        "required",
    )

    def __init__(
        self,
        *options: "ComponentOption | str",
        label: str | None = None,
        description: str | None = None,
        custom_id: str,
        required: bool = True
    ):
        super().__init__(type=ComponentType.radio_group)

        self.options: list["ComponentOption"] = [_as_option(g) for g in options]
        """ The options for the radio component, strings are used as both label and value. """

        self.custom_id: str = custom_id
        """ The custom ID of the radio component. """

        self.required: bool = required
        """ Whether the radio component is required or not. """

        # Label shortcuts
        self.label: str | None = label
        """ The label of the radio component. """

        self.description: str | None = description
        """ The description of the radio component. """

    def add_item(
        self,
        *,
        label: str,
        value: str,
        description: str | None = None,
        default: bool = False
    ) -> None:
        """
        Add an item to the radio component.

        Parameters
        ----------
        label
            The label of the option, what the user sees
        value
            The value of the option, which will be returned on interaction response
        description
            The description of the option, additional text shown below the label
        default
            Whether the option is the default selection
        """
        if len(self.options) >= 10:
            raise ValueError("Cannot have more than 10 options in a radio component")

        self.options.append(ComponentOption(
            label=label,
            value=value,
            description=description,
            default=default
        ))

    def to_dict(self) -> dict:
        """ Returns a dict representation of the radio component. """
        if len(self.custom_id) > 100:
            raise ValueError("custom_id must be 100 characters or less")
        if not (2 <= len(self.options) <= 10):
            raise ValueError("RadioComponent must have between 2 and 10 options")

        return {
            "type": int(self.type),
            "custom_id": self.custom_id,
            "options": [g.to_dict() for g in self.options],
            "required": bool(self.required)  # Discord assumes True when it is missing
        }


class CheckboxGroupComponent(Item):
    """ Represents a checkbox group component in a modal. """

    __slots__ = (
        "custom_id",
        "description",
        "label",
        "max_values",
        "min_values",
        "options",
        "required",
    )

    def __init__(
        self,
        *options: ComponentOption | str,
        label: str | None = None,
        description: str | None = None,
        custom_id: str | None = None,
        min_values: int | None = None,
        max_values: int | None = None,
        required: bool = True
    ):
        super().__init__(type=ComponentType.checkbox_group)
        self.custom_id: str = custom_id or _garbage_id()
        """ The custom ID of the checkbox group component. """

        self.options: list[ComponentOption] = [_as_option(g) for g in options]
        """ The options for the checkbox group component, strings are used as both label and value. """

        self.label: str | None = label
        """ The label of the checkbox group component. """

        self.description: str | None = description
        """ The description of the checkbox group component. """

        self.min_values: int | None = min_values
        """ The minimum number of values that can be selected, `None` means 1 if required and 0 if not. """

        self.max_values: int | None = max_values
        """ The maximum number of values that can be selected. """

        self.required: bool = required
        """ Whether the checkbox group component is required or not. """

    def add_item(
        self,
        *,
        label: str,
        value: str,
        description: str | None = None,
        default: bool = False
    ) -> None:
        """
        Add an item to the checkbox group component.

        Parameters
        ----------
        label
            The label of the option, what the user sees
        value
            The value of the option, which will be returned on interaction response
        description
            The description of the option, additional text shown below the label
        default
            Whether the option is selected by default
        """
        if len(self.options) >= 10:
            raise ValueError("Cannot have more than 10 options in a checkbox group component")

        self.options.append(ComponentOption(
            label=label,
            value=value,
            description=description,
            default=default
        ))

    def to_dict(self) -> dict:
        """ Returns a dict representation of the checkbox group component. """
        if len(self.custom_id) > 100:
            raise ValueError("custom_id must be 100 characters or less")
        if not (1 <= len(self.options) <= 10):
            raise ValueError("CheckboxGroupComponent must have between 1 and 10 options")

        min_values = self.min_values
        if min_values is None:
            min_values = 1 if self.required else 0

        max_values = self.max_values
        if max_values is None:
            max_values = len(self.options)

        if not (0 <= min_values <= 10):
            raise ValueError("min_values must be between 0 and 10")
        if not (1 <= max_values <= 10):
            raise ValueError("max_values must be between 1 and 10")
        if min_values > max_values:
            raise ValueError("min_values cannot be higher than max_values")

        return {
            "type": int(self.type),
            "custom_id": self.custom_id,
            "options": [o.to_dict() for o in self.options],
            "min_values": min_values,
            "max_values": max_values,
            "required": bool(self.required)
        }


class CheckboxComponent(Item):
    """
    Represents a checkbox component in a modal.

    This is a single checkbox component, and returns a boolean value on interaction.
    """

    __slots__ = (
        "custom_id",
        "default",
        "description",
        "label",
    )

    def __init__(
        self,
        *,
        label: str | None = None,
        description: str | None = None,
        custom_id: str | None = None,
        default: bool = False
    ):
        super().__init__(type=ComponentType.checkbox)
        self.custom_id: str = custom_id or _garbage_id()
        """ The custom ID of the checkbox component. """

        self.label: str | None = label
        """ The label of the checkbox component. """

        self.description: str | None = description
        """ The description of the checkbox component. """

        self.default: bool = default
        """ Whether the checkbox is checked by default. """

    def to_dict(self) -> dict:
        """ Returns a dict representation of the checkbox component. """
        if len(self.custom_id) > 100:
            raise ValueError("custom_id must be 100 characters or less")

        return {
            "type": int(self.type),
            "custom_id": self.custom_id,
            "default": self.default
        }


class ColourPickerComponent(Item):
    """
    Represents a colour picker component in a modal.

    On submit, the picked colour is returned as a `Colour` in `Context.modal_values`,
    or `None` if the picker was optional and left empty.
    """

    __slots__ = (
        "custom_id",
        "default",
        "description",
        "label",
        "required",
    )

    def __init__(
        self,
        *,
        label: str | None = None,
        description: str | None = None,
        custom_id: str | None = None,
        default: Colour | int | None = None,
        required: bool = True
    ):
        super().__init__(type=ComponentType.color_picker)

        self.custom_id: str = (
            str(custom_id)
            if custom_id else _garbage_id()
        )
        """ The custom ID of the colour picker component. """

        self.label: str | None = label
        """ The label of the colour picker component. """

        self.description: str | None = description
        """ The description of the colour picker component. """

        self.required: bool = required
        """ Whether a colour has to be picked before the modal can be submitted. """

        self.default: Colour | int | None = default
        """ The colour that is picked by default. """

    def __repr__(self) -> str:
        return f"<ColourPickerComponent custom_id='{self.custom_id}'>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the colour picker component. """
        if len(self.custom_id) > 100:
            raise ValueError("custom_id must be 100 characters or less")

        payload = {
            "type": int(self.type),
            "custom_id": self.custom_id,
            "required": self.required,
        }

        if self.default is not None:
            default = int(self.default)
            if not (0 <= default <= 0xFFFFFF):
                raise ValueError("default must be between 0x000000 and 0xFFFFFF")
            payload["default"] = default

        return payload


class ColorPickerComponent(ColourPickerComponent):
    """ Alias for ColourPickerComponent. """

    __slots__ = ()

    def __repr__(self) -> str:
        return f"<ColorPickerComponent custom_id='{self.custom_id}'>"


class SeparatorComponent(Item):
    """ Represents a separator component in a message. """

    __slots__ = ("divider", "spacing",)

    def __init__(
        self,
        *,
        spacing: SeparatorSpacingType | int | None = None,
        divider: bool | None = None
    ):
        super().__init__(type=ComponentType.separator)

        self.spacing: SeparatorSpacingType | None = (
            SeparatorSpacingType(spacing)
            if spacing is not None else None
        )
        """ The spacing type of the separator. """

        self.divider: bool | None = divider
        """ Whether the separator is a divider or not. """

    def __repr__(self) -> str:
        return f"<Separator spacing={self.spacing} divider={self.divider}>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the separator. """
        payload: dict = {
            "type": int(self.type)
        }

        if self.spacing is not None:
            payload["spacing"] = int(self.spacing)
        if self.divider is not None:
            payload["divider"] = self.divider

        return payload


class InteractionStorage:
    """ Storage class for waiting for interactions in a command. """

    __slots__ = (
        "_call_after",
        "_event_wait",
        "_key_ctx_id",
        "_loop",
        "_msg_cache",
        "_store_interaction",
        "_timeout",
        "_timeout_bool",
        "_timeout_expiry",
        "_user_ids",
    )

    def __init__(self):
        self._event_wait: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

        self._store_interaction: "Context | None" = None

        self._call_after: Callable | None = None
        self._user_ids: set[int] = set()
        self._timeout_bool = False
        self._timeout: float | None = None
        self._timeout_expiry: float | None = None
        self._msg_cache: str | int | None = None
        self._key_ctx_id: int | None = None

    def __repr__(self) -> str:
        return (
            f"<InteractionStorage timeout={self._timeout} "
            f"msg={self._msg_cache}>"
        )

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        """ The event loop this storage is running in. """
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        return self._loop

    @property
    def _event(self) -> asyncio.Event:
        """ The event waiter. """
        if self._event_wait is None:
            self._event_wait = asyncio.Event()
        return self._event_wait

    def _update_event(self, value: bool) -> None:
        """
        Update the event waiter to either set or clear.

        Parameters
        ----------
        value
            `True` means the event is set
            `False` means the event is cleared
        """
        if value is True:
            self._event.set()
        elif value is False:
            self._event.clear()

    async def _wait_for_event(self, deadline: float | None) -> None:
        """
        Waits for the view to be interacted with, calling on_timeout if the deadline passes first.

        Done in the waiting coroutine itself, a separate watcher task per view costs far more.

        Parameters
        ----------
        deadline
            The event loop time the view times out at, `None` to never time out
        """
        if deadline is not None:
            try:
                async with asyncio.timeout_at(deadline):
                    await self._event.wait()
                return
            except TimeoutError:
                if self._timeout_expiry == deadline:
                    await self._dispatch_timeout()
                    return

        await self._event.wait()

    async def _dispatch_timeout(self) -> None:
        """ Dispatches the timeout event. """
        if self._event.is_set():
            return

        # Not in on_timeout(), someone will override it and forget super()
        self._timeout_bool = True

        try:
            await self.on_timeout()
        except Exception:
            _log.exception("View on_timeout raised an exception")
        finally:
            self._update_event(True)

    async def _end_wait(self) -> None:
        """ Times out right away, used when the bot shuts down. """
        await self._dispatch_timeout()

    async def on_timeout(self) -> None:
        """ Called when the view times out. """
        self._timeout_bool = True
        self._update_event(True)

    def is_timeout(self) -> bool:
        """ Whether the view has timed out. """
        return self._timeout_bool

    def _allows(self, ctx: "Context") -> bool:
        """ Whether the user behind an interaction is one of those being waited for. """
        return not self._user_ids or ctx.user.id in self._user_ids

    def _reset_key(self, ctx: "Context") -> None:
        """
        Forget which message the last wait was for, unless this one continues on it.

        Parameters
        ----------
        ctx
            The context that is about to be waited on
        """
        if self._key_ctx_id is None:
            return

        ids = {ctx.id}
        if ctx.message is not None:
            ids.add(ctx.message.id)
            if ctx.message.interaction is not None:
                ids.add(ctx.message.interaction.id)

        if ids.isdisjoint((self._msg_cache, self._key_ctx_id)):
            self._msg_cache = None
            self._key_ctx_id = None

    def _register(self, storages: "dict[str | int, InteractionStorage]", key: str | int) -> None:
        """
        Start receiving interactions for a key, next to anything else that waits on it.

        Parameters
        ----------
        storages
            The storages the bot looks interactions up in
        key
            The message, interaction or custom ID to receive interactions for
        """
        current = storages.get(key)
        if current is None:
            storages[key] = self
        elif isinstance(current, _SharedStorage):
            current.storages.append(self)
        else:
            storages[key] = _SharedStorage(current, self)

    def _unregister(self, storages: "dict[str | int, InteractionStorage]", key: str | int) -> None:
        """
        Stop receiving interactions for a key, leaving anything else that waits on it alone.

        Parameters
        ----------
        storages
            The storages the bot looks interactions up in
        key
            The key it was registered with
        """
        current = storages.get(key)
        if current is self:
            del storages[key]
        elif isinstance(current, _SharedStorage) and self in current.storages:
            current.storages.remove(self)
            if len(current.storages) == 1:
                storages[key] = current.storages[0]

    def accepts(self, ctx: "Context") -> bool:  # noqa: ARG002
        """
        Whether an interaction on the stored message is meant for this storage.

        A message can carry components that have nothing to do with whatever is
        being waited for, those go to their own handlers instead.

        Parameters
        ----------
        ctx
            The context of the interaction that arrived
        """
        return True

    async def callback(
        self,
        ctx: "Context"
    ) -> "BaseResponse | None":
        """ Called when the view is interacted with. """
        if self.is_timeout():
            return None

        if not self._allows(ctx):
            return ctx.response.send_message(
                "You are not allowed to interact with this message",
                ephemeral=True
            )

        self._store_interaction = ctx
        self._update_event(True)

        if not self._call_after:
            return None

        return await self._call_after(ctx)

    async def wait(
        self,
        ctx: "Context",
        *,
        call_after: Callable | None = None,
        users: Iterable["Snowflake | int | str"] | None = None,
        original_response: bool = False,
        custom_id: str | int | None = None,
        timeout: float | None = 60,
    ) -> "Context | None":
        """
        Tell the command to wait for an interaction response.

        It will continue your code either if it was interacted with or timed out

        The wait only exists in the running process, so it is gone after a restart.
        Use `Client.interaction` for components that have to work for longer than that.

        Parameters
        ----------
        ctx
            Passing the current context of the bot
        call_after
            Coroutine to call after the view is interacted with (will be ignored if timeout)
            The new context does follow with the call_after function, example:

            .. code-block:: python

                test = await view.wait(ctx, call_after=call_after, timeout=10)
                if not test:
                    return None  # Timed out

                async def call_after(ctx):
                    await ctx.response.edit_message(content="Hello world")

        users
            Users that are allowed to interact with the view, as objects or IDs
            (`int` or a string of digits).
            Anyone else gets an ephemeral rejection.
        original_response
            Whether to force the original response to be used as the message target
        custom_id
            Custom ID of the view, if not provided, it will use Context.id or Context.message.
            Once provided, later waits on the same view keep using it.
        timeout
            How long it should take until the code simply times out.
            Set to `None` for the view to never time out on its own.

        Returns
        -------
            Returns the new context of the interaction, or `None` if timed out

        Raises
        ------
        TypeError
            - If `call_after` is provided and is not a coroutine function
            - If `users` contains something that is not a user or an ID
        """
        if call_after is not None and not inspect.iscoroutinefunction(call_after):
            raise TypeError("call_after must be a coroutine function")

        self._user_ids = set()
        for user in users or ():
            # Dropping an entry here would quietly open the view to everyone
            if isinstance(user, str) and user.isdigit():
                self._user_ids.add(int(user))
            elif isinstance(user, int) and not isinstance(user, bool):
                self._user_ids.add(user)
            elif isinstance(user_id := getattr(user, "id", None), int):
                self._user_ids.add(user_id)
            else:
                raise TypeError(f"users must contain user objects or IDs, not {user!r}")

        self._call_after = call_after
        self._timeout = timeout

        deadline = self.loop.time() + timeout if timeout is not None else None
        self._timeout_expiry = deadline

        self._timeout_bool = False
        self._store_interaction = None
        self._update_event(False)
        self._reset_key(ctx)

        # If user provides a custom_id
        if custom_id is not None:
            self._msg_cache = custom_id
            self._key_ctx_id = None

        # If an interaction was made, and the initial Context.id is in message
        if (
            self._msg_cache is None and
            ctx.message is not None and
            ctx.message.interaction is not None
        ):
            self._msg_cache = ctx.message.interaction.id
            self._key_ctx_id = ctx.id

        # If we're in the command init, use the initial Context.id
        if self._msg_cache is None:
            self._msg_cache = ctx.id
            self._key_ctx_id = ctx.id

        # If for some reason msg_cache is still None
        # Or if user has spesifically asked for original_response
        if (
            self._msg_cache is None or
            original_response is True
        ):
            try:
                await asyncio.sleep(0.15)  # Make sure Discord has time to store the message
                msg = await ctx.original_response()
                self._msg_cache = msg.id
                self._key_ctx_id = ctx.id
            except Exception as e:
                _log.warning(f"Failed to fetch origin message: {e}")
                return None

        storage_key = self._msg_cache
        self._register(ctx.bot._view_storage, storage_key)
        try:
            await self._wait_for_event(deadline)
        finally:
            self._unregister(ctx.bot._view_storage, storage_key)

        if self.is_timeout():
            return None
        return self._store_interaction


class _SharedStorage(InteractionStorage):
    """ Several storages waiting on the same key, only created once a second one shows up. """

    __slots__ = ("storages",)

    def __init__(self, *storages: InteractionStorage):
        super().__init__()
        self.storages: list[InteractionStorage] = list(storages)

    def _pick(self, ctx: "Context") -> InteractionStorage:
        """ The storage an interaction is meant for. """
        # Newest first, people close a modal and open it again
        storages = self.storages[::-1]
        matches = [g for g in storages if g.accepts(ctx)] or storages

        for g in matches:
            if g._allows(ctx) and not g.is_timeout():
                return g

        return matches[0]

    def accepts(self, ctx: "Context") -> bool:
        """
        Whether an interaction is meant for any of the storages.

        Parameters
        ----------
        ctx
            The context of the interaction that arrived
        """
        return any(g.accepts(ctx) for g in self.storages)

    async def _end_wait(self) -> None:
        """ Times out everything that shares the key. """
        await asyncio.gather(*(g._end_wait() for g in self.storages))

    async def callback(self, ctx: "Context") -> "BaseResponse | None":
        """ Called when any of the storages is interacted with. """
        storage = self._pick(ctx)
        payload = await storage.callback(ctx)

        # This shared one never times out, so nobody else would answer the click
        if payload is None and storage.is_timeout() and ctx.type == InteractionType.message_component:
            return ctx.response.defer()

        return payload


class ThumbnailComponent(Item):
    """ Represents a thumbnail component in a message. """

    __slots__ = (
        "description",
        "size",
        "spoiler",
        "url",
    )

    def __init__(
        self,
        url: File | Asset | AttachmentComponent | str,
        *,
        description: str | None = None,
        spoiler: bool = False,
        size: ThumbnailSize | int | None = None
    ):
        super().__init__(type=ComponentType.thumbnail)

        self.url: File | Asset | AttachmentComponent | str = url
        """ The URL of the thumbnail image, files are sent as an attachment. """

        self.description: str | None = description
        """ The description of the thumbnail. """

        self.spoiler: bool = spoiler
        """ Whether the thumbnail is a spoiler or not. """

        self.size: ThumbnailSize | None = (
            ThumbnailSize(size)
            if size is not None else None
        )
        """ How big the thumbnail is displayed, Discord uses `ThumbnailSize.large_responsive` when not set. """

    def __repr__(self) -> str:
        return f"<Thumbnail url='{self.url}'>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the thumbnail. """
        url = str(self.url)
        if isinstance(self.url, File):
            url = f"attachment://{self.url.filename}"

        payload = {
            "type": int(self.type),
            "media": {
                "url": url
            }
        }

        if self.description is not None:
            if len(self.description) > 1024:
                raise ValueError("description must be 1024 characters or less")
            payload["description"] = self.description
        if self.spoiler:
            payload["spoiler"] = bool(self.spoiler)
        if self.size is not None:
            payload["size"] = int(self.size)

        return payload


# What a section accessory can be, media shortcuts are sent as thumbnails
_SectionAccessory = (
    Button | OverflowMenuComponent | ThumbnailComponent | UnknownComponent |
    AttachmentComponent | Asset | File | str
)


def _accessory_dict(accessory: "Item | AttachmentComponent | Asset | File | str") -> dict:
    """ Turns a section accessory into its dict, media shortcuts are sent as thumbnails. """
    if isinstance(accessory, AttachmentComponent | Asset):
        url = str(accessory.url)
    elif isinstance(accessory, File):
        url = f"attachment://{accessory.filename}"
    elif isinstance(accessory, str):
        url = accessory
    else:
        return accessory.to_dict()

    return {
        "type": int(ComponentType.thumbnail),
        "media": {
            "url": url
        }
    }


class SectionComponent(Item):
    """
    Represents a section component in a message, text with an accessory beside it.

    The accessory can be a button, overflow menu or thumbnail.
    Media accessories also accept a URL, `Asset` or `File`, which are sent as a thumbnail, example:

    .. code-block:: python

        SectionComponent("Pikachu", "Electric type", accessory=Button(label="Catch", custom_id="catch"))

    A section always needs an accessory, use a `TextDisplayComponent` for plain text.
    """

    __slots__ = (
        "accessory",
        "components",
    )

    def __init__(
        self,
        *components: TextDisplayComponent | UnknownComponent | str,
        accessory: _SectionAccessory
    ):
        super().__init__(type=ComponentType.section)

        self.components: list[TextDisplayComponent | UnknownComponent | str] = list(components)
        """ The components contained within the section. """

        self.accessory: _SectionAccessory = accessory
        """ The accessory component for the section. """

    def __repr__(self) -> str:
        return f"<SectionComponent components={self.components} accessory={self.accessory}>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the section component. """
        if not (1 <= len(self.components) <= 3):
            raise ValueError("SectionComponent must have between 1 and 3 child components")

        if self.accessory is None:
            raise ValueError("SectionComponent needs an accessory, use TextDisplayComponent for plain text")

        comps: list[TextDisplayComponent | UnknownComponent] = []
        for g in self.components:
            if isinstance(g, str):
                comps.append(TextDisplayComponent(g))
            elif isinstance(g, TextDisplayComponent | UnknownComponent):
                comps.append(g)
            else:
                raise TypeError("Components must be TextDisplayComponent or str")

        return {
            "type": int(self.type),
            "components": [g.to_dict() for g in comps],
            "accessory": _accessory_dict(self.accessory)
        }


class ActionRow(Item):
    """ Represents an action row component in a message, containing buttons, selects, and links. """

    __slots__ = (
        "components",
    )

    def __init__(
        self,
        *components: Button | Select | Link | OverflowMenuComponent | UnknownComponent
    ):
        super().__init__(type=ComponentType.action_row)

        self.components: list[Button | Select | Link | OverflowMenuComponent | UnknownComponent] = list(components)
        """ The components contained within the action row. """

    def __repr__(self) -> str:
        return f"<ActionRow components={self.components}>"

    def add_item(
        self,
        item: Button | Select | Link | OverflowMenuComponent
    ) -> None:
        """
        Add an item to the action row.

        Parameters
        ----------
        item
            The item to add to the action row
        """
        self.components.append(item)

    def remove_items(
        self,
        *,
        label: str | None = None,
        custom_id: str | None = None
    ) -> int:
        """
        Remove items from the action row.

        Parameters
        ----------
        label
            Label of the item
        custom_id
            Custom ID of the item

        Returns
        -------
            Returns the amount of items removed
        """
        removed = 0

        for g in list(self.components):
            if (
                custom_id is not None and
                getattr(g, "custom_id", None) == custom_id
            ):
                self.components.remove(g)
                removed += 1

            elif (
                label is not None and
                isinstance(g, Button) and
                g.label == label
            ):
                self.components.remove(g)
                removed += 1

        return removed

    def to_dict(self) -> dict:
        """ Returns a dict representation of the action row. """
        for i in self.components:
            if not _is_allowed(i, _components_action_row):
                raise ValueError(
                    f"Component type {i.type} is not supported inside an action row"
                )

        if len(self.components) <= 0:
            raise ValueError("Cannot have an action row with no components")
        if len(self.components) > 5:
            raise ValueError("Cannot have an action row with more than 5 components")
        if (
            len(self.components) > 1 and
            any(g.type in _select_types for g in self.components)
        ):
            raise ValueError("Cannot have an action row with more than two items if any select menu is present")

        return {
            "type": int(self.type),
            "components": [g.to_dict() for g in self.components]
        }

    _cls_table: ClassVar[dict[int, type[Button | Select | OverflowMenuComponent]]] = {
        2: Button,
        3: Select,
        5: UserSelect,
        6: RoleSelect,
        7: MentionableSelect,
        8: ChannelSelect,
        25: OverflowMenuComponent,
    }

    @classmethod
    def from_dict(cls, data: dict) -> "ActionRow":
        """ Returns an action row from a dict provided by Discord. """
        items = []

        for c in data.get("components", []):
            cls_ = cls._cls_table.get(c.get("type", 2))
            items.append(cls_.from_dict(c) if cls_ else UnknownComponent(c))

        return ActionRow(*items)


def _build_items(items: "Iterable[Item | str]") -> list[Item]:
    """
    Turns shortcuts into the components Discord expects.

    Strings become text displays, and loose buttons, overflow menus and selects are put inside action rows.
    Buttons and overflow menus next to each other share a row (up to 5), a select always gets a row of its own.
    """
    built: list[Item] = []
    row: ActionRow | None = None

    for g in items:
        g = _as_item(g)

        if isinstance(g, Select):
            built.append(ActionRow(g))
            row = None

        elif isinstance(g, Button | OverflowMenuComponent):
            if row is None or len(row.components) >= 5:
                row = ActionRow()
                built.append(row)
            row.components.append(g)

        else:
            built.append(g)
            row = None

    return built


class MediaGalleryItem:
    """ Represents an item in a media gallery. """

    __slots__ = (
        "description",
        "spoiler",
        "url",
    )

    def __init__(
        self,
        url: File | Asset | AttachmentComponent | str,
        *,
        description: str | None = None,
        spoiler: bool = False
    ):
        self.url: File | Asset | AttachmentComponent | str = url
        """ The URL of the media item, can be a file, asset, attachment component, or a string URL. """

        self.description: str | None = description
        """ The description of the media item. """

        self.spoiler: bool = spoiler
        """ Whether the media item is marked as a spoiler. """

    def __repr__(self) -> str:
        return f"<MediaGalleryItem url={self.url}>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the media gallery item. """
        if self.description and len(self.description) > 1024:
            raise ValueError("description must be 1024 characters or less")

        url = str(self.url)
        if isinstance(self.url, File):
            url = f"attachment://{self.url.filename}"

        return {
            "media": {
                "url": url
            },
            "description": self.description,
            "spoiler": self.spoiler
        }


class MediaGalleryComponent(Item):
    """ Represents a media gallery component in a message. """

    __slots__ = ("items",)

    def __init__(
        self,
        *items: MediaGalleryItem | File | Asset | str
    ):
        super().__init__(type=ComponentType.media_gallery)

        self.items: list[MediaGalleryItem | File | Asset | str] = list(items)
        """ The items contained within the media gallery. """

    def __repr__(self) -> str:
        return f"<MediaGalleryComponent items={self.items}>"

    def add_item(
        self,
        item: MediaGalleryItem | AttachmentComponent | File | Asset | str,
        *,
        description: str | None = None,
        spoiler: bool = False
    ) -> None:
        """
        Add items to the media gallery.

        Parameters
        ----------
        item
            Items to add to the media gallery
        description
            The description of this media
        spoiler
            If the media should be marked as spoiler or not
        """
        if len(self.items) >= 10:
            raise ValueError("Cannot have more than 10 items in a media gallery component")

        if not isinstance(item, MediaGalleryItem):
            item = MediaGalleryItem(item, spoiler=spoiler, description=description)

        self.items.append(item)

    def to_dict(self) -> dict:
        """ Returns a dict representation of the media gallery component. """
        if not (1 <= len(self.items) <= 10):
            raise ValueError("MediaGalleryComponent must have between 1 and 10 items")

        payload: list[MediaGalleryItem] = []

        for g in self.items:
            # This is probably useless, will re-check later
            if isinstance(g, File | Asset):
                payload.append(MediaGalleryItem(g))
            elif isinstance(g, str):
                payload.append(MediaGalleryItem(url=g))
            else:
                payload.append(g)

        return {
            "type": int(self.type),
            "items": [g.to_dict() for g in payload]
        }


class FileComponent(Item):
    """ Represents a file component in a message. """

    __slots__ = ("file", "spoiler",)

    def __init__(
        self,
        file: File | Asset | AttachmentComponent | str,
        *,
        spoiler: bool = False
    ):
        super().__init__(type=ComponentType.file)

        self.file: File | Asset | AttachmentComponent | str = file
        """ The file to be sent. """

        self.spoiler: bool = spoiler
        """ Whether the file is a spoiler. """

    def __repr__(self) -> str:
        return f"<FileComponent file={self.file}>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the file component. """
        url = str(self.file)
        if isinstance(self.file, File):
            url = f"attachment://{self.file.filename}"

        return {
            "type": int(self.type),
            "file": {"url": url},
            "spoiler": self.spoiler
        }


class ContentInventoryEntry(LockedItem):
    """
    Represents a content inventory entry component in a message.

    This is used for the content inventory feature in Discord.
    """

    __slots__ = ()

    def __init__(self, *_: dict, **kwargs: dict):
        super().__init__(type=ComponentType.content_inventory_entry)
        self._data: dict = kwargs


class CheckpointComponent(LockedItem):
    """
    Represents a checkpoint component in a message.

    This is used for the checkpoint feature in Discord.
    """
    __slots__ = ()

    def __init__(self, *_: dict, **kwargs: dict):
        super().__init__(type=ComponentType.checkpoint)
        self._data: dict = kwargs


class ContainerComponent(Item):
    """ Represents a container component in a message. """

    __slots__ = (
        "colour",
        "items",
        "spoiler",
    )

    def __init__(
        self,
        *items: Item | str,
        colour: Colour | int | None = None,
        spoiler: bool | None = None
    ):
        super().__init__(type=ComponentType.container)

        self.items: list[Item] = [_as_item(g) for g in items]
        """
        The items contained within the container.

        Strings are turned into text displays, and loose buttons and selects are put inside action rows when sent.
        """

        self.colour: Colour | int | None = colour
        """ The colour of the container, can be a Colour object or an integer. """

        self.spoiler: bool | None = spoiler
        """ Whether the container is marked as a spoiler. """

    def __repr__(self) -> str:
        return f"<ContainerComponent items={self.items}>"

    def add_item(self, item: Item | str) -> Item:
        """
        Add an item to the container component.

        Parameters
        ----------
        item
            The item to add to the container component, strings are turned into text displays

        Returns
        -------
            Returns the item that was added
        """
        if len(self.items) >= 40:
            raise ValueError("Cannot have more than 40 items in a container component")

        item = _as_item(item)

        if isinstance(item, ContainerComponent):
            raise ValueError("Cannot add container component to container component")

        self.items.append(item)
        return item

    def remove_index(
        self,
        index: int
    ) -> Item | None:
        """
        Remove an item from the container component.

        Parameters
        ----------
        index
            The index of the item to remove

        Returns
        -------
            Returns whether the item was removed
        """
        try:
            return self.items.pop(index)
        except IndexError:
            return None

    def to_dict(self) -> dict:
        """ Returns a dict representation of the container component. """
        items = _build_items(self.items)

        for i in items:
            if not _is_allowed(i, _components_v2):
                raise ValueError(
                    f"Component type {i.type} is not supported inside a container"
                )

        if len(self.items) > 40:
            raise ValueError("Cannot have more than 40 items in container")

        payload = {
            "type": int(self.type),
            "components": [g.to_dict() for g in items]
        }

        if self.colour is not None:
            payload["accent_color"] = int(self.colour)
        if self.spoiler is not None:
            payload["spoiler"] = bool(self.spoiler)

        return payload


class CollapsibleItem:
    """ Represents a single item in a collapsible component, its label and the components it hides. """

    __slots__ = (
        "components",
        "description",
        "expanded",
        "label",
    )

    def __init__(
        self,
        label: str,
        *components: (
            ActionRow | TextDisplayComponent | SectionComponent |
            MediaGalleryComponent | SeparatorComponent | FileComponent |
            Button | Select | OverflowMenuComponent | str
        ),
        description: str | None = None,
        expanded: bool = False
    ):
        self.label: str = label
        """ The label that is clicked to toggle the item. """

        self.components: list[Item | str] = list(components)
        """
        The components shown when the item is expanded.

        Strings are sent as text displays, and loose buttons and selects are put inside action rows.
        """

        self.description: str | None = description
        """ The description shown under the label. """

        self.expanded: bool = expanded
        """ Whether the item starts expanded. """

    def __repr__(self) -> str:
        return f"<CollapsibleItem label='{self.label}' components={self.components}>"

    def add_item(self, item: Item | str) -> Item | str:
        """
        Add a component to the collapsible item.

        Parameters
        ----------
        item
            The component to add, strings are sent as text displays

        Returns
        -------
            Returns the item that was added
        """
        self.components.append(item)
        return item

    def to_dict(self) -> dict:
        """ Returns a dict representation of the collapsible item. """
        if not (1 <= len(self.components) <= 40):
            raise ValueError("CollapsibleItem must have between 1 and 40 components")

        comps = _build_items(self.components)

        for i in comps:
            if not _is_allowed(i, _components_collapsible):
                raise ValueError(
                    f"Component type {i.type} is not supported inside a collapsible item"
                )

        payload = {
            "label": self.label,
            "components": [g.to_dict() for g in comps]
        }

        if self.description is not None:
            payload["description"] = self.description
        if self.expanded:
            payload["expanded"] = True

        return payload


class CollapsibleComponent(Item):
    """
    Represents a collapsible component in a message.

    Each item has a label that can be clicked to show or hide the components inside it, example:

    .. code-block:: python

        view = View(
            CollapsibleComponent(
                CollapsibleItem("Rules", "1. Be nice", "2. No spam"),
                CollapsibleItem("FAQ", "Ask in #help", expanded=True),
            )
        )
    """

    __slots__ = ("items",)

    def __init__(self, *items: CollapsibleItem):
        super().__init__(type=ComponentType.collapsible)

        self.items: list[CollapsibleItem] = list(items)
        """ The items contained within the collapsible component. """

    def __repr__(self) -> str:
        return f"<CollapsibleComponent items={self.items}>"

    def add_item(
        self,
        item: CollapsibleItem | str,
        *components: (
            ActionRow | TextDisplayComponent | SectionComponent |
            MediaGalleryComponent | SeparatorComponent | FileComponent |
            Button | Select | OverflowMenuComponent | str
        ),
        description: str | None = None,
        expanded: bool = False
    ) -> CollapsibleItem:
        """
        Add an item to the collapsible component.

        Either pass a `CollapsibleItem`, or a label followed by its components, example:

        .. code-block:: python

            collapsible.add_item("Rules", "1. Be nice", "2. No spam", expanded=True)

        Parameters
        ----------
        item
            The item to add, or the label of a new item
        components
            The components of the new item when a label is given, strings are sent as text displays
        description
            The description of the new item when a label is given
        expanded
            Whether the new item starts expanded when a label is given

        Returns
        -------
            Returns the item that was added
        """
        if not isinstance(item, CollapsibleItem):
            item = CollapsibleItem(
                item, *components,
                description=description,
                expanded=expanded
            )

        elif components:
            raise TypeError("components can only be given together with a label, not a CollapsibleItem")

        self.items.append(item)
        return item

    def remove_index(self, index: int) -> CollapsibleItem | None:
        """
        Remove an item from the collapsible component.

        Parameters
        ----------
        index
            The index of the item to remove

        Returns
        -------
            Returns the removed item if found, otherwise `None`
        """
        try:
            return self.items.pop(index)
        except IndexError:
            return None

    def to_dict(self) -> dict:
        """ Returns a dict representation of the collapsible component. """
        if not self.items:
            raise ValueError("CollapsibleComponent must have at least one item")

        return {
            "type": int(self.type),
            "items": [g.to_dict() for g in self.items]
        }


_TreeNode = tuple[object, list | None, list[tuple[object, list | None]]]


def _walk_tree(items: list) -> Iterator[_TreeNode]:
    """
    Walks every node in a list of components, depth first.

    Yields the node, the list that holds it (`None` for a section accessory)
    and its ancestors from the root as `(node, list that holds it)` pairs.
    """
    def visit(
        node: object,
        owner: list | None,
        ancestors: list[tuple[object, list | None]]
    ) -> Iterator[_TreeNode]:
        yield node, owner, ancestors

        inner = [*ancestors, (node, owner)]

        # Rows, sections, containers, menus and groups nest their components
        for attr in ("components", "items", "groups"):
            children = getattr(node, attr, None)
            if not isinstance(children, list):
                continue
            for child in list(children):
                if isinstance(child, Item | OverflowMenuGroup | CollapsibleItem):
                    yield from visit(child, children, inner)

        accessory = getattr(node, "accessory", None)
        if isinstance(accessory, Item):
            yield from visit(accessory, None, inner)

    for item in list(items):
        yield from visit(item, items, [])


def _walk_payload(components: list[dict]) -> Iterator[dict]:
    """ Walks every component in a list of built components, collapsible items and menu groups are not components. """
    for comp in components:
        if not isinstance(comp, dict):
            continue

        yield comp
        yield from _walk_payload(comp.get("components") or [])

        if comp.get("accessory"):
            yield from _walk_payload([comp["accessory"]])

        for holder in (*(comp.get("items") or []), *(comp.get("groups") or [])):
            if isinstance(holder, dict):
                yield from _walk_payload(holder.get("components") or [])


class View(InteractionStorage):
    """
    Represents a view component in a message.

    Strings are turned into text displays, and buttons and selects can be added without an action row.
    Buttons next to each other share a row (up to 5), a select always gets a row of its own, example:

    .. code-block:: python

        View(
            "Pick one:",
            Button(label="Yes", custom_id="yes"),
            Button(label="No", custom_id="no"),
        )

    Use an `ActionRow` yourself when you want to control which buttons share a row.
    """

    __slots__ = ("items",)

    def __init__(self, *items: Item | str):
        super().__init__()

        self.items: list[Item] = [_as_item(g) for g in items]
        """
        The items contained within the view.

        Strings are turned into text displays, and loose buttons and selects are put inside action rows when sent.
        """

    def __repr__(self) -> str:
        return f"<View items={list(self.items)}>"

    def accepts(self, ctx: "Context") -> bool:
        """
        Whether a component interaction came from one of this view's own components.

        Parameters
        ----------
        ctx
            The context of the interaction that arrived
        """
        if ctx.type != InteractionType.message_component:
            return False

        custom_ids: set[str] = {
            str(custom_id)
            for node, _, _ in _walk_tree(self.items)
            if (custom_id := getattr(node, "custom_id", None)) is not None
        }

        # A view with no interactive components of its own is only there to wait on the message
        return not custom_ids or ctx.custom_id in custom_ids

    def is_v2(self) -> bool:
        """
        Whether the view has any component that needs `MessageFlags.is_components_v2`.

        Buttons and selects inside action rows work without it.
        """
        return any(
            isinstance(node, Item) and node.type in _components_need_v2
            for node, _, _ in _walk_tree(_build_items(self.items))
        )

    def find_custom_id(self, custom_id: str) -> Item | None:
        """
        Find a component anywhere in the view by its custom ID.

        This looks inside action rows, sections (including accessories),
        containers and overflow menus.

        Parameters
        ----------
        custom_id
            The custom ID of the component

        Returns
        -------
            Returns the component if found, otherwise `None`
        """
        for node, _, _ in _walk_tree(self.items):
            if isinstance(node, Item) and getattr(node, "custom_id", None) == str(custom_id):
                return node

        return None

    def remove_custom_id(self, custom_id: str) -> Item | None:
        """
        Remove a component anywhere in the view by its custom ID.

        This looks inside action rows, sections (including accessories),
        containers and overflow menus.

        Action rows, overflow menu groups, overflow menus, collapsible items and
        collapsibles that end up empty are removed as well, since Discord does not accept them empty.

        Parameters
        ----------
        custom_id
            The custom ID of the component

        Returns
        -------
            Returns the removed component if found, otherwise `None`

        Raises
        ------
        ValueError
            If the component is a section accessory, which a section always needs.
            Replace it on the `SectionComponent` instead.
        """
        for node, owner, ancestors in _walk_tree(self.items):
            if not isinstance(node, Item) or getattr(node, "custom_id", None) != str(custom_id):
                continue

            if owner is None:
                raise ValueError(
                    f"Component with custom_id '{custom_id}' is a section accessory and cannot be removed, "
                    "replace it on the SectionComponent instead"
                )

            owner.remove(node)

            # Clean up parents that are now empty, innermost first
            for parent, parent_owner in reversed(ancestors):
                if parent_owner is None:
                    break

                match parent:
                    case ActionRow() | OverflowMenuGroup() | CollapsibleItem() if not parent.components:
                        parent_owner.remove(parent)
                    case OverflowMenuComponent() if not parent.groups:
                        parent_owner.remove(parent)
                    case CollapsibleComponent() if not parent.items:
                        parent_owner.remove(parent)
                    case _:
                        break

            return node

        return None

    def replace_custom_id(self, custom_id: str, item: Item) -> Item | None:
        """
        Replace a component anywhere in the view by its custom ID, keeping its position.

        This also works on section accessories, which cannot be removed.

        Parameters
        ----------
        custom_id
            The custom ID of the component to replace
        item
            The component to put in its place

        Returns
        -------
            Returns the replaced component if found, otherwise `None`

        Raises
        ------
        TypeError
            If the component is a section accessory and `item` cannot be one,
            only buttons, overflow menus and thumbnails can.
        """
        for node, owner, ancestors in _walk_tree(self.items):
            if not isinstance(node, Item) or getattr(node, "custom_id", None) != str(custom_id):
                continue

            if owner is None:
                # Only a section holds a component outside of a list
                section = ancestors[-1][0]
                if isinstance(section, SectionComponent):
                    if not isinstance(item, Button | OverflowMenuComponent | ThumbnailComponent):
                        raise TypeError(
                            f"Component with custom_id '{custom_id}' is a section accessory, "
                            f"which cannot be a {type(item).__name__}"
                        )
                    section.accessory = item
            else:
                owner[owner.index(node)] = item

            return node

        return None

    def walk(self) -> Iterator[Item]:
        """
        Iterate over every component in the view, depth first.

        This goes inside action rows, sections (including accessories),
        containers and overflow menus, example:

        .. code-block:: python

            selects = [g for g in view.walk() if isinstance(g, Select)]

        Yields
        ------
            Every component in the view
        """
        for node, _, _ in _walk_tree(self.items):
            if isinstance(node, Item):
                yield node

    def disable_all(self, disabled: bool = True) -> "View":
        """
        Disable every button, select and menu item in the view.

        Parameters
        ----------
        disabled
            Set to `False` to enable them all again instead

        Returns
        -------
            Returns the view itself, so it can be passed straight into a response, example:

            .. code-block:: python

                return ctx.response.edit_message(view=view.disable_all())
        """
        for node in self.walk():
            # The only components that can be disabled
            if isinstance(node, Button | Select | MenuActionItem):
                node.disabled = disabled

        return self

    def get_item(
        self,
        *,
        label: str | None = None,
        custom_id: str | None = None
    ) -> Item | None:
        """
        Get an item from the view that matches the parameters.

        Parameters
        ----------
        label
            Label of the item
        custom_id
            Custom ID of the item

        Returns
        -------
            Returns the item if found, otherwise `None`
        """
        for g in self.items:
            if (
                custom_id is not None and
                getattr(g, "custom_id", None) == custom_id
            ):
                return g
            if (
                label is not None and
                isinstance(g, Button) and
                g.label == label
            ):
                return g

        return None

    def add_item(self, item: Item | str) -> Item:
        """
        Add an item to the view.

        Parameters
        ----------
        item
            The item to add to the view, strings are turned into text displays

        Returns
        -------
            Returns the added item
        """
        if len(self.items) >= 40:
            raise ValueError("Cannot have more than 40 items in a view")

        item = _as_item(item)

        self.items.append(item)
        return item

    def remove_items(
        self,
        *,
        label: str | None = None,
        custom_id: str | None = None
    ) -> int:
        """
        Remove items from the view that match the parameters.

        Parameters
        ----------
        label
            Label of the item
        custom_id
            Custom ID of the item

        Returns
        -------
            Returns the amount of items removed
        """
        removed = 0

        for g in list(self.items):
            if (
                custom_id is not None and
                getattr(g, "custom_id", None) == custom_id
            ):
                self.items.remove(g)
                removed += 1

            elif (
                label is not None and
                isinstance(g, Button) and
                g.label == label
            ):
                self.items.remove(g)
                removed += 1

        return removed

    def to_dict(self) -> list[dict]:
        """ Returns a dict representation of the view. """
        items = _build_items(self.items)

        for i in items:
            if i.type in _components_inaccessible:
                # Don't bother raising for inaccessible components.
                # They are sent on User side only.
                continue

            if not _is_allowed(i, _components_root):
                raise ValueError(
                    f"Component type {i.type} is not supported as a stand-alone component. "
                    "Either use an action row, container or section component"
                )

        payload = [g.to_dict() for g in items]

        amount = 0
        custom_ids: set[str] = set()

        for comp in _walk_payload(payload):
            amount += 1
            custom_id = comp.get("custom_id")
            if custom_id is None:
                continue
            if custom_id in custom_ids:
                raise ValueError(f"custom_id '{custom_id}' is used by more than one component in the view")
            custom_ids.add(custom_id)

        if amount > 40:
            raise ValueError(f"Cannot have a view with more than 40 components, including nested ones (got {amount})")

        return payload

    @classmethod
    def from_dict(cls, *, state: "DiscordAPI", data: dict) -> "View":
        """ Returns a view from a dict provided by Discord. """
        return View(*[
            _parse_component(state, c)
            for c in data.get("components") or []
        ])


def _parse_section(state: "DiscordAPI", data: dict) -> SectionComponent:
    """ Turns raw section data into a section, with whatever accessory it has. """
    raw = data["accessory"]
    accessory: Button | OverflowMenuComponent | ThumbnailComponent | UnknownComponent

    match raw.get("type"):
        case int(ComponentType.button):
            accessory = Button.from_dict(raw)
        case int(ComponentType.overflow_menu):
            accessory = OverflowMenuComponent.from_dict(raw)
        case int(ComponentType.thumbnail):
            accessory = ThumbnailComponent(
                AttachmentComponent(state=state, data=raw),
                description=raw.get("description"),
                spoiler=raw.get("spoiler", False),
                size=raw.get("size")
            )
        case _:
            accessory = UnknownComponent(raw)

    return SectionComponent(
        *[
            TextDisplayComponent(g["content"])
            if g.get("type") == int(ComponentType.text_display) else UnknownComponent(g)
            for g in data.get("components", [])
        ],
        accessory=accessory
    )


def _parse_component(state: "DiscordAPI", data: dict) -> Item:
    """
    Turns raw component data into its component.

    Only fields that are known are read, Discord adds new ones whenever it feels like it.

    Parameters
    ----------
    state
        The state used to fetch media in the component
    data
        The raw component data, which is not changed

    Returns
    -------
        The component, or an `UnknownComponent` if the type is not supported
    """
    match data.get("type", 1):
        case int(ComponentType.action_row):
            return ActionRow.from_dict(data)

        case int(ComponentType.section):
            return _parse_section(state, data)

        case int(ComponentType.text_display):
            return TextDisplayComponent(data["content"])

        case int(ComponentType.media_gallery):
            return MediaGalleryComponent(*[
                MediaGalleryItem(
                    url=AttachmentComponent(state=state, data=m),
                    description=m.get("description"),
                    spoiler=m.get("spoiler", False)
                )
                for m in data.get("items", [])
            ])

        case int(ComponentType.file):
            return FileComponent(
                file=AttachmentComponent(state=state, data=data),
                spoiler=data.get("spoiler", False)
            )

        case int(ComponentType.separator):
            return SeparatorComponent(
                spacing=data.get("spacing"),
                divider=data.get("divider")
            )

        case int(ComponentType.container):
            colour = data.get("accent_color")
            return ContainerComponent(
                *[_parse_component(state, c) for c in data.get("components", [])],
                colour=Colour(colour) if colour is not None else None,
                spoiler=True if data.get("spoiler") else None
            )

        case int(ComponentType.collapsible):
            collapsible = CollapsibleComponent()
            for i in data.get("items", []):
                item = collapsible.add_item(
                    i["label"],
                    description=i.get("description"),
                    expanded=i.get("expanded", False)
                )
                # Parsed from Discord, so these are already valid, skipping the constructor's stricter types
                item.components = [_parse_component(state, c) for c in i.get("components", [])]
            return collapsible

        case int(ComponentType.content_inventory_entry):
            return ContentInventoryEntry(**{k: v for k, v in data.items() if k not in ("type", "id")})

        case int(ComponentType.checkpoint):
            return CheckpointComponent(**{k: v for k, v in data.items() if k not in ("type", "id")})

        case _:
            return UnknownComponent(data)


class LabelComponent(Item):
    """ Represents a label component in a modal. """

    __slots__ = (
        "component",
        "description",
        "label",
    )

    def __init__(
        self,
        *,
        label: str | None,
        description: str | None = None,
        component: (
            TextInputComponent | Select |
            FileUploadComponent | RadioComponent | CheckboxGroupComponent |
            CheckboxComponent | ColourPickerComponent
        )
    ):
        super().__init__(type=ComponentType.label)

        self.component: (
            TextInputComponent | Select |
            FileUploadComponent | RadioComponent | CheckboxGroupComponent |
            CheckboxComponent | ColourPickerComponent
        ) = component
        """ The component contained within the label. """

        self.label: str | None = label if label is not None else component.label
        """ The label of the component. """

        self.description: str | None = (
            description if description is not None else component.description
        )
        """ The description of the component. """

    def __repr__(self) -> str:
        return f"<LabelComponent label='{self.label}' component={self.component}>"

    def to_dict(self) -> dict:
        """ Returns a dict representation of the label component. """
        if self.component.type not in _components_label:
            raise ValueError(
                f"Component type {self.component.type} is not supported as a label component."
            )

        if not isinstance(self.label, str):
            if self.label is None:
                raise TypeError(
                    f"{type(self.component)} is being used inside a LabelComponent, but has no label set. "
                    "(Provide one via the 'label' parameter)"
                )
            raise TypeError(f"Label for {type(self.component)} must be provided and be a string")
        if len(self.label) > 45:
            raise ValueError("Label text must be 45 characters or less")

        payload = {
            "type": int(self.type),
            "label": self.label,
            "component": self.component.to_dict()
        }

        if self.description is not None:
            if len(self.description) > 100:
                raise ValueError("Description text must be 100 characters or less")
            payload["description"] = self.description

        return payload


class Modal(InteractionStorage):
    """ Represents a modal component in a message. """

    __slots__ = (
        "custom_id",
        "items",
        "title",
    )

    def __init__(
        self,
        *,
        title: str,
        custom_id: str | None = None
    ):
        super().__init__()

        self.title: str = title
        """ The title of the modal. """

        self.custom_id: str = (
            str(custom_id)
            if custom_id else _garbage_id()
        )
        """ The custom ID of the modal. """

        self.items: list[TextDisplayComponent | LabelComponent | FileUploadComponent] = []
        """ The items contained within the modal. """

    def accepts(self, ctx: "Context") -> bool:
        """
        Whether an interaction is the submission of this modal.

        Parameters
        ----------
        ctx
            The context of the interaction that arrived
        """
        return ctx.type == InteractionType.modal_submit and ctx.custom_id == self.custom_id

    def add_item(
        self,
        component: (
            TextDisplayComponent | TextInputComponent | Select |
            FileUploadComponent | RadioComponent | CheckboxGroupComponent |
            CheckboxComponent | ColourPickerComponent | str
        ),
        *,
        label: str | None = None,
        description: str | None = None,
    ) -> LabelComponent | TextDisplayComponent:
        """
        Add an item to the modal.

        Parameters
        ----------
        component
            The component to add to the modal, strings are turned into text displays
        label
            The label of the component, overwrites component.label
        description
            The description of the component, overwrites component.description, by default None

        Returns
        -------
            The created label component

        Raises
        ------
        TypeError
            If the component is not a TextInputComponent or Select
        """
        if len(self.items) >= 5:
            raise ValueError("Cannot have more than 5 items in a modal")

        if isinstance(component, str):
            component = TextDisplayComponent(component)

        if isinstance(component, TextDisplayComponent):
            # This one is allowed as top-level
            self.items.append(component)
            return component

        item = LabelComponent(
            component=component,
            label=label,
            description=description,
        )

        self.items.append(item)
        return item

    def to_dict(self) -> dict:
        """ Returns a dict representation of the modal. """
        if len(self.items) > 5:
            raise ValueError("Modal can only have 5 items at most")
        if len(self.title) > 45:
            raise ValueError("Modal title must be 45 characters or less")
        if len(self.custom_id) > 100:
            raise ValueError("Modal custom_id must be 100 characters or less")

        return {
            "title": self.title,
            "custom_id": self.custom_id,
            "components": [g.to_dict() for g in self.items]
        }
