import secrets

from aiohttp import MultipartWriter
from typing import TYPE_CHECKING, Any

from . import utils
from .embeds import Embed
from .enums import ResponseType
from .file import File
from .flags import MessageFlags
from .mentions import AllowedMentions
from .utils import Snowflake
from .view import View, Modal

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .http import DiscordAPI
    from .message import Attachment, MessageReference, Poll, SharedClientTheme
    from .sticker import PartialSticker
    from .user import PartialUser, User

MISSING = utils.MISSING

__all__ = (
    "AutocompleteResponse",
    "BaseResponse",
    "DeferResponse",
    "EmptyResponse",
    "MessageResponse",
    "ModalResponse",
    "Ping",
)


class Ping(Snowflake):
    """
    Represents a ping response from the Discord API.

    Usually reserved for internal use.
    """

    __slots__ = (
        "_raw_user",
        "_state",
        "application_id",
        "version",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict
    ):
        super().__init__(id=int(data["id"]))

        self._state = state
        self._raw_user = data["user"]

        self.application_id: int = int(data["application_id"])
        """ The ID of the application that created the ping. """

        self.version: int = int(data["version"])
        """ The version of the ping. """

    def __repr__(self) -> str:
        return f"<Ping application={self.application} user='{self.user}'>"

    @property
    def application(self) -> "PartialUser":
        """ The partial user object of the application. """
        return self._state.bot.get_partial_user(self.application_id)

    @property
    def user(self) -> "User":
        """ The user object of the bot. """
        return self._state.bot.create_user_from_data(self._raw_user)


class BaseResponse:
    """ Represents a base response for interactions. """

    __slots__ = ("_boundary",)

    def __init__(self):
        pass

    def _get_boundary(self) -> str:
        """ The multipart boundary of this response, created the first time it is needed. """
        try:
            return self._boundary
        except AttributeError:
            # Has to be random, or an uploaded file can fake its own ending and sneak in a payload
            self._boundary: str = secrets.token_hex(16)
            return self._boundary

    def _build_multipart(
        self,
        payload: dict,
        files: list[File] | MISSING | None = MISSING
    ) -> MultipartWriter:
        """
        Build the multipart data, with the same boundary as `content_type`.

        Parameters
        ----------
        payload
            The JSON data to send
        files
            The files to send along with it

        Returns
        -------
            The multipart data
        """
        multidata = utils.MultipartData(self._get_boundary())

        if isinstance(files, list):
            for i, file in enumerate(files):
                multidata.attach(
                    f"files[{i}]",
                    file,
                    filename=file.filename
                )

        multidata.attach("payload_json", payload)
        return multidata.finish()

    @property
    def content_type(self) -> str:
        """ The content type of the response. """
        return f"multipart/form-data; boundary={self._get_boundary()}"

    def to_dict(self) -> dict:
        """ Default method to convert the response to a `dict`. """
        raise NotImplementedError

    def to_multipart(self) -> bytes | MultipartWriter:
        """ Default method to convert the response to multipart data. """
        raise NotImplementedError


class DeferResponse(BaseResponse):
    """ Represents a response that defers the interaction. """

    __slots__ = (
        "ephemeral",
        "flags",
        "thinking",
    )

    def __init__(
        self,
        *,
        thinking: bool = False,
        ephemeral: bool = False,
        flags: MessageFlags | None = None,
    ):
        self.ephemeral: bool = ephemeral
        """ Whether the response is ephemeral or not. """

        self.thinking: bool = thinking
        """ Whether the response is thinking or not. """

        self.flags: MessageFlags = flags or MessageFlags(0)
        """ The flags for the response. """

        if self.ephemeral:
            self.flags |= MessageFlags.ephemeral

    def to_dict(self) -> dict:
        """ Returns the response as a `dict`. """
        return {
            "type": (
                int(ResponseType.deferred_channel_message_with_source)
                if self.thinking else int(ResponseType.deferred_update_message)
            ),
            "data": {
                "flags": int(self.flags)
            }
        }

    def to_multipart(self) -> MultipartWriter:
        """ Returns the multipart data. """
        return self._build_multipart(self.to_dict())


class AutocompleteResponse(BaseResponse):
    """ Represents an autocomplete response. """

    __slots__ = ("choices",)

    def __init__(
        self,
        choices: dict[Any, str]
    ):
        self.choices: dict[Any, str] = choices
        """ A dictionary of choices, where keys are sent to Discord and values are shown to the user. """

    def to_dict(self) -> dict:
        """ Returns the response as a `dict`. """
        return {
            "type": int(ResponseType.application_command_autocomplete_result),
            "data": {
                "choices": [
                    {"name": value, "value": key}
                    for key, value in self.choices.items()
                ][:25]  # Discord only allows 25 choices, so we limit it
            }
        }

    def to_multipart(self) -> MultipartWriter:
        """ Returns the multipart data. """
        return self._build_multipart(self.to_dict())


class ModalResponse(BaseResponse):
    """ Represents a modal response. """

    __slots__ = ("modal",)

    def __init__(self, modal: Modal):
        self.modal: Modal = modal
        """ The modal to be displayed to the user. """

    def to_dict(self) -> dict:
        """ Returns the response as a `dict`. """
        return {
            "type": int(ResponseType.modal),
            "data": self.modal.to_dict()
        }

    def to_multipart(self) -> MultipartWriter:
        """ Returns the multipart data. """
        return self._build_multipart(self.to_dict())


class EmptyResponse(BaseResponse):
    """
    Represents an empty response.

    This is used when no data is needed to be sent back to Discord.
    Instead, you respond later with a normal message.
    """

    __slots__ = ()

    def __init__(self):
        pass

    def to_dict(self) -> dict:
        """ Returns the response as a `dict`. """
        return {}

    def to_multipart(self) -> bytes:
        """ Returns the multipart data. """
        return b""


class MessageResponse(BaseResponse):
    """ Represents a message response. """

    __slots__ = (
        "_flags_given",
        "allowed_mentions",
        "attachments",
        "content",
        "embeds",
        "enforce_nonce",
        "ephemeral",
        "files",
        "flags",
        "message_reference",
        "nonce",
        "poll",
        "shared_client_theme",
        "stickers",
        "tts",
        "type",
        "view",
    )

    def __init__(
        self,
        content: str | MISSING | None = MISSING,
        *,
        file: File | MISSING | None = MISSING,
        files: list[File] | MISSING | None = MISSING,
        embed: Embed | MISSING | None = MISSING,
        embeds: list[Embed] | MISSING | None = MISSING,
        attachment: "File | Attachment | Snowflake | MISSING | None" = MISSING,
        attachments: "Sequence[File | Attachment | Snowflake] | MISSING | None" = MISSING,
        view: View | MISSING | None = MISSING,
        tts: bool | None = False,
        allowed_mentions: AllowedMentions | MISSING | None = MISSING,
        message_reference: "MessageReference | MISSING | None" = MISSING,
        poll: "Poll | MISSING | None" = MISSING,
        type: ResponseType | int = 4,  # ruff: ignore[builtin-parameter-shadowing]
        ephemeral: bool | None = False,
        flags: MessageFlags | MISSING | None = MISSING,
        stickers: "list[PartialSticker | Snowflake | int] | MISSING | None" = MISSING,
        nonce: int | str | MISSING | None = MISSING,
        enforce_nonce: bool = False,
        shared_client_theme: "SharedClientTheme | MISSING | None" = MISSING,
    ):
        self.content: str | MISSING | None = content
        """ The content of the message. """

        self.files: list[File] | MISSING | None = files
        """ The files to be sent with the message. A single file may be passed via `file` instead. """

        self.embeds: list[Embed] | MISSING = embeds if embeds is not None else []
        """ The embeds to be sent with the message. A single embed may be passed via `embed` instead. """

        self.attachments: "Sequence[File | Attachment | Snowflake] | MISSING | None" = attachments
        """
        The attachments of the message, both new files and existing ones to keep.

        A single attachment may be passed via `attachment` instead.
        """

        self.ephemeral: bool | None = ephemeral
        """ Whether the message should be ephemeral or not. """

        self.view: View | MISSING | None = view
        """ A view to be sent with the message. """

        self.tts: bool | None = tts
        """ Whether the message should be sent as a TTS message. """

        self.type: ResponseType | int = type
        """ The type of the response. Defaults to `ResponseType.message`. """

        self.allowed_mentions: AllowedMentions | MISSING | None = allowed_mentions
        """ Allowed mentions for the message. """

        self.message_reference: "MessageReference | MISSING | None" = message_reference
        """ A reference to another message, if applicable. """

        self.poll: "Poll | MISSING | None" = poll
        """ A poll to be sent with the message. """

        self.flags: MessageFlags = MessageFlags(0) if flags is None or flags is MISSING else flags
        """ Flags for the message response. """

        # A 0 brings suppressed embeds back, so only send it when asked to
        self._flags_given: bool = flags is not None and flags is not MISSING

        self.stickers: "list[PartialSticker | Snowflake | int] | MISSING | None" = stickers
        """ Stickers from the guild to be sent with the message. """

        self.nonce: int | str | MISSING | None = nonce
        """ A nonce to verify the message was sent. """

        self.enforce_nonce: bool = enforce_nonce
        """ Whether the nonce should be checked for uniqueness. """

        self.shared_client_theme: "SharedClientTheme | MISSING | None" = shared_client_theme
        """ A client theme to be shared with the message. """

        if file is not MISSING and files is not MISSING:
            raise TypeError("Cannot pass both file and files")
        if file is not MISSING and file is not None:
            self.files = [file]

        if embed is not MISSING and embeds is not MISSING:
            raise TypeError("Cannot pass both embed and embeds")
        if embed is not MISSING and embed is not None:
            self.embeds = [embed]

        if attachment is not MISSING and attachments is not MISSING:
            raise TypeError("Cannot pass both attachment and attachments")
        if attachment is not MISSING and attachment is not None:
            self.attachments = [attachment]

        if embed is None or embeds is None:
            self.embeds = []
        if file is None or files is None:
            self.files = []
        if attachment is None or attachments is None:
            self.attachments = []

        if self.view is not MISSING and self.view is None:
            self.view = View()

        if self.attachments is not MISSING and self.attachments is not None:
            from .message import Attachment

            for a in self.attachments:
                if not isinstance(a, (File, Attachment, Snowflake)):
                    raise TypeError(f"Expected File, Attachment or Snowflake as attachment, got {a.__class__.__name__}")

            self.files = [a for a in self.attachments if isinstance(a, File)]

        if self.ephemeral:
            self.flags |= MessageFlags.ephemeral

        if (
            (self.content is not MISSING and self.content) or
            (self.embeds is not MISSING and self.embeds)
        ) and self._is_v2():
            raise ValueError("Cannot send content or embeds together with a Components V2 view")

        if isinstance(self.stickers, list) and len(self.stickers) > 3:
            raise ValueError("Cannot send more than 3 stickers")

        if self.nonce is not MISSING and self.nonce is not None and len(str(self.nonce)) > 25:
            raise ValueError("nonce cannot be longer than 25 characters")

    def _is_v2(self) -> bool:
        """ Whether the view has any components that need the Components V2 flag. """
        return isinstance(self.view, View) and self.view.is_v2()

    def to_dict(self, is_request: bool = False) -> dict:
        """
        The JSON data that is sent to Discord.

        Parameters
        ----------
        is_request
            Whether the data is being sent to Discord or not.

        Returns
        -------
            The JSON data that can either be sent
            to Discord or forwarded to a new parser
        """
        output: dict[str, Any] = {}

        flags = self.flags
        if self._is_v2():
            flags |= MessageFlags.is_components_v2
        if self._flags_given or int(flags):
            output["flags"] = int(flags)

        if self.content is not MISSING:
            # Just force anything to a string, unless it's a None
            output["content"] = (
                str(self.content)
                if self.content is not None
                else None
            )

        if self.tts:
            output["tts"] = bool(self.tts)

        if self.message_reference is not MISSING and self.message_reference is not None:
            output["message_reference"] = self.message_reference.to_dict()

        if self.embeds is not MISSING:
            output["embeds"] = [
                embed.to_dict() for embed in self.embeds
                if isinstance(embed, Embed)
            ]

        if self.poll is not MISSING:
            output["poll"] = self.poll.to_dict() if self.poll is not None else None

        if self.stickers is not MISSING:
            output["sticker_ids"] = [
                str(int(g)) for g in self.stickers or ()
            ]

        if self.nonce is not MISSING and self.nonce is not None:
            output["nonce"] = self.nonce
            if self.enforce_nonce:
                output["enforce_nonce"] = True

        if self.shared_client_theme is not MISSING and self.shared_client_theme is not None:
            output["shared_client_theme"] = self.shared_client_theme.to_dict()

        if self.view is not MISSING:
            if not self.view.items:
                output["components"] = []
            else:
                output["components"] = self.view.to_dict()

        if self.allowed_mentions is not MISSING and self.allowed_mentions is not None:
            output["allowed_mentions"] = self.allowed_mentions.to_dict()

        if self.attachments is not MISSING:
            index = 0
            file_payload = []
            for a in self.attachments or ():
                if isinstance(a, File):
                    file_payload.append(a.to_dict(index))
                    index += 1
                else:
                    file_payload.append({"id": str(int(a))})
            output["attachments"] = file_payload

        elif (
            isinstance(self.files, list) and self.files and
            int(self.type) != int(ResponseType.update_message)
        ):
            # Not on edits, Discord removes every attachment that isn't listed
            output["attachments"] = [f.to_dict(i) for i, f in enumerate(self.files)]

        if is_request:
            return output
        return {"type": int(self.type), "data": output}

    def to_request(self) -> dict[str, Any]:
        """
        The keyword arguments used to send the message to Discord with `DiscordAPI.query()`.

        Plain JSON is sent unless the message has files,
        since multipart data is a lot slower to build and send.

        Returns
        -------
            Either the `json` body, or the multipart `data` and its `headers`
        """
        if isinstance(self.files, list) and self.files:
            return {
                "data": self.to_multipart(is_request=True),
                "headers": {"Content-Type": self.content_type}
            }

        return {"json": self.to_dict(is_request=True)}

    def to_multipart(self, is_request: bool = False) -> MultipartWriter:
        """
        The multipart data that is sent to Discord.

        Parameters
        ----------
        is_request
            Whether the data is being sent to Discord or not.

        Returns
        -------
            The multipart data that can either be sent to Discord or forwarded to a new parser
        """
        return self._build_multipart(
            self.to_dict(is_request=is_request),
            self.files
        )
