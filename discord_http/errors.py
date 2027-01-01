import time

from typing import TYPE_CHECKING

from .cooldowns import Cooldown
from .flags import Permissions

if TYPE_CHECKING:
    from .http import HTTPResponse

__all__ = (
    "AutomodBlock",
    "BotMissingPermissions",
    "CheckFailed",
    "CommandError",
    "CommandOnCooldown",
    "DiscordException",
    "DiscordServerError",
    "FFmpegError",
    "Forbidden",
    "HTTPException",
    "InvalidMember",
    "LoginFailed",
    "NotFound",
    "OpusError",
    "OpusNotLoaded",
    "Ratelimited",
    "Unauthorized",
    "UserMissingPermissions",
    "VoiceConnectionClosed",
)


class DiscordException(Exception):  # ruff: ignore[exception-class-without-error-suffix]
    """ Base exception for discord_http. """


class OpusError(DiscordException):
    """ Raised when libopus returns an error code. """


class OpusNotLoaded(DiscordException):
    """ Raised when an Opus operation is attempted but libopus is not available. """


class FFmpegError(DiscordException):
    """ Raised when ffmpeg exits with an error while producing audio. """


class VoiceConnectionClosed(DiscordException):
    """ Raised when the voice websocket closes before the connection is established. """

    def __init__(self, code: int | None, reason: str | None = None):
        self.code: int | None = code
        """ The websocket close code, or `None` if there was none. """

        self.reason: str | None = reason
        """ The close reason Discord gave, if any. """

        message = f"Voice connection closed (code {code})"
        if reason:
            message += f": {reason}"
        super().__init__(message)


class CheckFailed(DiscordException):
    """ Raised whenever a check fails. """


class InvalidMember(CheckFailed):
    """ Raised whenever a user was found, but not a member of a guild. """


class CommandError(Exception):
    """ Raised whenever a command error occurs. """


class CommandOnCooldown(CheckFailed):
    """ Raised whenever a command is on cooldown. """
    def __init__(self, cooldown: Cooldown, retry_after: float):
        self.cooldown: Cooldown = cooldown
        """ The cooldown that was triggered. """

        self.retry_after: float = retry_after
        """ The time in seconds until the cooldown expires. """

        self.retry_after_ts: float = int(time.time() + retry_after)
        """ The timestamp when the cooldown expires. """

        self.discord_format: str = f"<t:{self.retry_after_ts}:R>"
        """ The Discord timestamp format for the retry after time. """

        super().__init__(f"Command is on cooldown, try again {self.discord_format}")


class UserMissingPermissions(CheckFailed):
    """ Raised whenever a user is missing permissions. """
    def __init__(self, perms: Permissions):
        self.permissions: Permissions = perms
        """ The permissions the user is missing. """

        super().__init__(f"Missing permissions: {', '.join(perms.list_names)}")


class BotMissingPermissions(CheckFailed):
    """ Raised whenever a bot is missing permissions. """
    def __init__(self, perms: Permissions):
        self.permissions: Permissions = perms
        """ The permissions the bot is missing. """

        super().__init__(f"Bot is missing permissions: {', '.join(perms.list_names)}")


class HTTPException(DiscordException):
    """ Base exception for HTTP requests. """
    def __init__(self, r: "HTTPResponse"):
        self.request: "HTTPResponse" = r
        """ The HTTP request that caused the exception. """

        self.status: int = r.status
        """ The HTTP status code. """

        self.code: int
        """ The error code returned by Discord, if any. """

        self.text: str
        """ The error message returned by Discord, if any. """

        if isinstance(r.response, dict):
            self.code = r.response.get("code", 0)
            self.text = r.response.get(
                "message",
                str(r.response)  # Fallback to raw response
            )
            if r.response.get("errors", None):
                self.text += f"\n{r.response['errors']}"
        else:
            response = r.response
            self.text = (
                response.decode("utf-8", "replace")
                if isinstance(response, bytes)
                else str(response)
            )
            self.code = 0

        error_text = f"HTTP {self.request.status} > {self.request.reason} (code: {self.code})"
        if len(self.text):
            error_text += f": {self.text}"

        super().__init__(error_text)


class NotFound(HTTPException):
    """ Raised whenever a HTTP request returns 404. """


class Unauthorized(HTTPException):
    """ Raised whenever a HTTP request returns 401 (invalid or revoked token). """


class Forbidden(HTTPException):
    """ Raised whenever a HTTP request returns 403. """


class AutomodBlock(HTTPException):
    """ Raised whenever a HTTP request was blocked by Discord. """


class LoginFailed(DiscordException, RuntimeError):  # ruff: ignore[exception-class-without-error-suffix]
    """ Raised when the bot could not log in, because of its token or because Discord could not be reached. """

    def __init__(self, message: str, original: HTTPException | None = None):
        self.original: HTTPException | None = original
        """ What Discord answered with, `None` if it was never asked. An `Unauthorized` means the token is wrong. """

        super().__init__(message)


class Ratelimited(HTTPException):
    """ Raised whenever a HTTP request returns 429, but without a Retry-After header. """


class DiscordServerError(HTTPException):
    """ Raised whenever an unexpected HTTP error occurs. """
