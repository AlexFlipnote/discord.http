from typing import TYPE_CHECKING, Literal, overload

from . import utils
from .asset import Asset
from .embeds import Embed
from .enums import ResponseType
from .file import File
from .flags import MessageFlags
from .mentions import AllowedMentions
from .object import PartialBase, Snowflake
from .response import MessageResponse
from .user import User
from .view import View

if TYPE_CHECKING:
    from .channel import PartialChannel
    from .guild import Guild, PartialGuild
    from .http import DiscordAPI
    from .message import WebhookMessage, Poll

__all__ = (
    "PartialWebhook",
    "Webhook",
)

MISSING = utils.MISSING


class PartialWebhook(PartialBase):
    """ Represents a partial webhook object. """

    __slots__ = (
        "_state",
        "token",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        id: int,  # ruff: ignore[builtin-parameter-shadowing]
        token: str | None = None
    ):
        super().__init__(id=int(id))
        self._state = state

        self.token: str | None = token
        """ The token of the webhook, if any. """

    def __repr__(self) -> str:
        return f"<PartialWebhook id={self.id}>"

    def __str__(self) -> str:
        return "PartialWebhook"

    async def fetch(self) -> "Webhook":
        """ Fetch the webhook. """
        r = await self._state.query(
            "GET",
            f"/webhooks/{self.id}"
        )

        return Webhook(
            state=self._state,
            data=r.response
        )

    @overload
    async def send(
        self,
        content: str | MISSING | None = MISSING,
        *,
        username: str | MISSING | None = MISSING,
        avatar_url: str | MISSING | None = MISSING,
        embed: Embed | MISSING | None = MISSING,
        embeds: list[Embed] | MISSING | None = MISSING,
        file: File | MISSING | None = MISSING,
        files: list[File] | MISSING | None = MISSING,
        ephemeral: bool | None = False,
        view: View | MISSING | None = MISSING,
        type: ResponseType | int = 4,
        allowed_mentions: AllowedMentions | None = None,
        wait: Literal[False],
        flags: MessageFlags | MISSING | None = MISSING,
        thread_id: int | MISSING | None = MISSING,
        thread_name: str | MISSING | None = MISSING,
        applied_tags: list[Snowflake | int] | MISSING | None = MISSING,
        poll: "Poll | MISSING | None" = MISSING,
    ) -> None:
        ...

    @overload
    async def send(
        self,
        content: str | MISSING | None = MISSING,
        *,
        username: str | MISSING | None = MISSING,
        avatar_url: str | MISSING | None = MISSING,
        embed: Embed | MISSING | None = MISSING,
        embeds: list[Embed] | MISSING | None = MISSING,
        file: File | MISSING | None = MISSING,
        files: list[File] | MISSING | None = MISSING,
        ephemeral: bool | None = False,
        view: View | MISSING | None = MISSING,
        type: ResponseType | int = 4,
        allowed_mentions: AllowedMentions | None = None,
        wait: bool = True,
        flags: MessageFlags | MISSING | None = MISSING,
        thread_id: int | MISSING | None = MISSING,
        thread_name: str | MISSING | None = MISSING,
        applied_tags: list[Snowflake | int] | MISSING | None = MISSING,
        poll: "Poll | MISSING | None" = MISSING,
    ) -> "WebhookMessage":
        ...

    async def send(
        self,
        content: str | MISSING | None = MISSING,
        *,
        username: str | MISSING | None = MISSING,
        avatar_url: str | MISSING | None = MISSING,
        embed: Embed | MISSING | None = MISSING,
        embeds: list[Embed] | MISSING | None = MISSING,
        file: File | MISSING | None = MISSING,
        files: list[File] | MISSING | None = MISSING,
        ephemeral: bool | None = False,
        view: View | MISSING | None = MISSING,
        type: ResponseType | int = 4,  # ruff: ignore[builtin-parameter-shadowing]
        allowed_mentions: AllowedMentions | None = None,
        wait: bool = True,
        flags: MessageFlags | MISSING | None = MISSING,
        thread_id: int | MISSING | None = MISSING,
        thread_name: str | MISSING | None = MISSING,
        applied_tags: list[Snowflake | int] | MISSING | None = MISSING,
        poll: "Poll | MISSING | None" = MISSING,
    ) -> "WebhookMessage | None":
        """
        Send a message with the webhook.

        Parameters
        ----------
        content
            Content of the message
        username
            Username of the webhook
        avatar_url
            Avatar URL of the webhook
        embed
            Embed of the message
        embeds
            Embeds of the message
        file
            File of the message
        files
            Files of the message
        ephemeral
            Whether the message should be sent as ephemeral
        view
            Components of the message
        type
            Which type of response should be sent
        allowed_mentions
            Allowed mentions of the message
        wait
            Whether to wait for the message to be sent
        flags
            Flags of the message
        thread_id
            Thread ID to send the message to
        thread_name
            Name of the thread to create, only for forum and media channels
        applied_tags
            Tag IDs to apply to the created thread, only for forum and media channels
        poll
            Poll to send with the message

        Returns
        -------
            The message that was sent, if `wait` is `True`.

        Raises
        ------
        ValueError
            - If the webhook has no token
            - If `avatar_url` does not start with `https://`
        """
        if self.token is None:
            raise ValueError("Cannot send a message with a webhook that has no token")

        params = {}
        if thread_id is not MISSING and thread_id is not None:
            params["thread_id"] = str(thread_id)
        if wait is True:
            params["wait"] = "true"
        if view is not MISSING:
            params["with_components"] = "true"

        payload = MessageResponse(
            content=content,
            embed=embed,
            embeds=embeds,
            file=file,
            files=files,
            ephemeral=ephemeral,
            view=view,
            type=type,
            flags=flags,
            poll=poll,
            allowed_mentions=(
                allowed_mentions or
                self._state.bot._default_allowed_mentions
            )
        )

        multidata = utils.MultipartData()

        if isinstance(payload.files, list):
            for i, file in enumerate(payload.files):
                multidata.attach(
                    f"file{i}",
                    file,
                    filename=file.filename
                )

        modified_payload = payload.to_dict(is_request=True)
        if username is not MISSING:
            modified_payload["username"] = str(username)
        if avatar_url is not MISSING:
            if not avatar_url.startswith("https://"):
                raise ValueError("avatar_url must start with https://")
            modified_payload["avatar_url"] = str(avatar_url)
        if thread_name is not MISSING and thread_name is not None:
            modified_payload["thread_name"] = str(thread_name)
        if applied_tags is not MISSING and applied_tags is not None:
            modified_payload["applied_tags"] = [
                str(int(g)) for g in applied_tags
            ]

        multidata.attach("payload_json", modified_payload)

        r = await self._state.query(
            "POST",
            f"/webhooks/{self.id}/{utils.quote_path(self.token)}",
            webhook=True,
            params=params,
            data=multidata.finish(),
            headers={"Content-Type": multidata.content_type}
        )

        if wait is True:
            return self._state.bot.create_webhook_message_from_data(
                r.response,
                application_id=self.id,
                token=self.token
            )

        return None

    async def send_slack(
        self,
        payload: dict,
        *,
        wait: bool = True,
        thread_id: int | MISSING | None = MISSING,
    ) -> None:
        """
        Send a Slack-compatible webhook.

        Parameters
        ----------
        payload
            The Slack-formatted payload to send
        wait
            Whether to wait for server confirmation of the message send
        thread_id
            Thread ID to send the message to

        Raises
        ------
        ValueError
            If the webhook has no token
        """
        if self.token is None:
            raise ValueError("Cannot execute a webhook that has no token")

        params = {}
        if thread_id is not MISSING and thread_id is not None:
            params["thread_id"] = str(thread_id)
        # These endpoints default to wait=true, unlike the regular execute endpoint
        params["wait"] = "true" if wait else "false"

        await self._state.query(
            "POST",
            f"/webhooks/{self.id}/{utils.quote_path(self.token)}/slack",
            webhook=True,
            params=params,
            json=payload,
            res_method="text"
        )

    async def send_github(
        self,
        payload: dict,
        *,
        wait: bool = True,
        thread_id: int | MISSING | None = MISSING,
    ) -> None:
        """
        Send a GitHub-compatible webhook.

        Parameters
        ----------
        payload
            The GitHub-formatted payload to send
        wait
            Whether to wait for server confirmation of the message send
        thread_id
            Thread ID to send the message to

        Raises
        ------
        ValueError
            If the webhook has no token
        """
        if self.token is None:
            raise ValueError("Cannot execute a webhook that has no token")

        params = {}
        if thread_id is not MISSING and thread_id is not None:
            params["thread_id"] = str(thread_id)
        # These endpoints default to wait=true, unlike the regular execute endpoint
        params["wait"] = "true" if wait else "false"

        await self._state.query(
            "POST",
            f"/webhooks/{self.id}/{utils.quote_path(self.token)}/github",
            webhook=True,
            params=params,
            json=payload,
            res_method="text"
        )

    async def delete(
        self,
        *,
        reason: str | None = None
    ) -> None:
        """
        Delete the webhook.

        Parameters
        ----------
        reason
            The reason for deleting the webhook
        """
        if self.token is None:
            await self._state.query(
                "DELETE",
                f"/webhooks/{self.id}",
                res_method="text",
                reason=reason
            )

            return

        await self._state.query(
            "DELETE",
            f"/webhooks/{self.id}/{utils.quote_path(self.token)}",
            res_method="text",
            reason=reason
        )

    async def edit(
        self,
        *,
        name: str | MISSING | None = MISSING,
        avatar: File | bytes | MISSING | None = MISSING,
        channel_id: int | MISSING | None = MISSING,
        reason: str | None = None
    ) -> "Webhook":
        """
        Edit the webhook.

        Parameters
        ----------
        name
            Name of the webhook
        avatar
            Avatar of the webhook
        channel_id
            Channel ID to move the webhook to
        reason
            Reason for the audit log

        Returns
        -------
            The webhook that was edited
        """
        payload = {}

        if name is not MISSING:
            payload["name"] = str(name)
        if avatar is not MISSING:
            payload["avatar"] = utils.bytes_to_base64(avatar) if avatar is not None else None

        api_url = f"/webhooks/{self.id}"

        if channel_id is not MISSING:
            payload["channel_id"] = str(channel_id)

        r = await self._state.query(
            "PATCH",
            api_url,
            json=payload,
            reason=reason
        )

        return Webhook(
            state=self._state,
            data=r.response
        )


class Webhook(PartialWebhook):
    """ Represents a webhook object. """

    __slots__ = (
        "_raw_avatar",
        "application_id",
        "channel_id",
        "guild_id",
        "name",
        "url",
        "user",
    )

    def __init__(self, *, state: "DiscordAPI", data: dict):
        self.application_id: int | None = utils.get_int(data, "application_id")
        """ The ID of the application that created the webhook, if any. """

        super().__init__(
            state=state,
            id=(
                utils.get_int(data, "id") or
                self.application_id or
                0
            ),
            token=data.get("token")
        )

        self.name: str | None = data.get("name")
        """ The name of the webhook, if any. """

        self._raw_avatar: str | None = data.get("avatar")

        self.url: str | None = data.get("url")
        """ The URL of the webhook, if any. """

        self.channel_id: int | None = utils.get_int(data, "channel_id")
        """ The ID of the channel this webhook is in, if any. """

        self.guild_id: int | None = utils.get_int(data, "guild_id")
        """ The ID of the guild this webhook is in, if any. """

        self.user: User | None = None
        """ The user that created the webhook, if any. """

        self._from_data(data)

    def __repr__(self) -> str:
        return f"<Webhook id={self.id} name='{self.name}'>"

    def __str__(self) -> str:
        return self.name or "Unknown"

    def _from_data(self, data: dict) -> None:
        if user := data.get("user"):
            self.user = self._state.bot.create_user_from_data(user)

    @classmethod
    def from_state(cls, *, state: "DiscordAPI", data: dict) -> "Webhook":
        """
        Creates a webhook from data, usually used for followup responses.

        Parameters
        ----------
        state
            The state to use for the webhook
        data
            The data to use for the webhook

        Returns
        -------
            The webhook that was created
        """
        return cls(state=state, data=data)

    @property
    def guild(self) -> "Guild | PartialGuild | None":
        """ The guild the webhook is in. """
        if not self.guild_id:
            return None

        if cache := self._state.cache.get_guild(self.guild_id):
            return cache

        return self._state.bot.get_partial_guild(self.guild_id)

    @property
    def avatar(self) -> "Asset | None":
        """ The avatar of the webhook, if any. """
        if not self._raw_avatar:
            return None

        return Asset._from_avatar(self._state, self.id, self._raw_avatar)

    @property
    def channel(self) -> "PartialChannel | None":
        """ The channel the webhook is in. """
        if not self.channel_id:
            return None

        return self._state.bot.get_partial_channel(self.channel_id)
