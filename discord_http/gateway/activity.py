from typing import TYPE_CHECKING
from datetime import datetime

from .. import utils
from ..asset import Asset
from ..emoji import EmojiParser

from .flags import ActivityFlags
from .enums import ActivityType

if TYPE_CHECKING:
    from ..http import DiscordAPI

__all__ = (
    "Activity",
    "ActivityAssets",
    "ActivityParty",
    "ActivitySecrets",
    "ActivityTimestamps",
)


class ActivityAssets:
    """ Represents the assets of an activity. """
    __slots__ = (
        "__weakref__",
        "_raw_large_image",
        "_raw_small_image",
        "_state",
        "application_id",
        "large_text",
        "small_text",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        application_id: int | None,
        data: dict
    ):
        self._state = state

        self.application_id: int | None = application_id
        """ The ID of the application this activity belongs to, if any. """

        self.large_text: str | None = data.get("large_text")
        """ The text for the large image, if any. """

        self.small_text: str | None = data.get("small_text")
        """ The text for the small image, if any. """

        self._raw_large_image: str | None = data.get("large_image")
        self._raw_small_image: str | None = data.get("small_image")

    @property
    def large_image(self) -> Asset | None:
        """ The large image asset of the activity, if any. """
        return self._get_image(self._raw_large_image)

    @property
    def small_image(self) -> Asset | None:
        """ The small image asset of the activity, if any. """
        return self._get_image(self._raw_small_image)

    def _get_image(self, image: str | None) -> Asset | None:
        if not image:
            return None

        if image.startswith("spotify:"):
            return Asset(
                state=self._state,
                url=f"https://i.scdn.co/image/{image.removeprefix('spotify:')}",
                key=image
            )

        if self.application_id is None and not image.startswith("mp:"):
            return None

        return Asset._from_activity_asset(
            state=self._state,
            activity_id=self.application_id or 0,
            image=image
        )


class ActivityTimestamps:
    """ Represents the timestamps of an activity. """
    __slots__ = ("_raw_timestamps",)

    def __init__(self, *, data: dict):
        self._raw_timestamps: int = utils.pack_timestamps(
            data.get("start") or None,
            data.get("end") or None
        )

    def __repr__(self) -> str:
        return f"<ActivityTimestamps start={self.start} end={self.end}>"

    @property
    def start(self) -> datetime | None:
        """ The start time of the activity, if any. """
        return utils.unpack_timestamp(self._raw_timestamps, 0)

    @property
    def end(self) -> datetime | None:
        """ The end time of the activity, if any. """
        return utils.unpack_timestamp(self._raw_timestamps, 1)


class ActivitySecrets:
    """ Represents the secrets of an activity. """

    __slots__ = (
        "join",
        "match",
        "spectate",
    )

    def __init__(self, *, data: dict):
        self.join: str | None = data.get("join")
        """ The secret for joining the activity, if any. """

        self.spectate: str | None = data.get("spectate")
        """ The secret for spectating the activity, if any. """

        self.match: str | None = data.get("match")
        """ The secret for joining a specific match, if any. """

    def __repr__(self) -> str:
        return (
            f"<ActivitySecrets join={self.join} "
            f"spectate={self.spectate} match={self.match}>"
        )


class ActivityParty:
    """ Represents the party of an activity. """

    __slots__ = (
        "current_size",
        "id",
        "max_size",
    )

    def __init__(self, *, data: dict):
        self.id: str | None = data.get("id")
        """ The ID of the party, if any. """

        self.current_size: int | None = None
        """ The current size of the party, if any. """

        self.max_size: int | None = None
        """ The maximum size of the party, if any. """

        if size := data.get("size"):
            self.current_size = size[0]
            self.max_size = size[1]


class Activity:
    """ Represents an activity. """

    __slots__ = (
        "_raw_buttons",
        "_raw_created_at",
        "_raw_flags",
        "_raw_type",
        "_state",
        "application_id",
        "assets",
        "details",
        "emoji",
        "instance",
        "name",
        "party",
        "secrets",
        "session_id",
        "state",
        "sync_id",
        "timestamps",
        "url",
    )

    def __init__(
        self,
        *,
        state: "DiscordAPI",
        data: dict
    ):
        self._state = state
        self._raw_type: int = data["type"]

        name: str = data["name"]
        if (cache := state.cache) is not None and cache._presence_dedup_enabled:
            name = cache.intern_activity_name(name)

        self.name: str = name
        """ The name of the activity. """

        self.url: str | None = data.get("url")
        """ The URL of the activity, if any. """

        self._raw_created_at: int | str = data["created_at"]

        self.timestamps: ActivityTimestamps | None = None
        """ The timestamps of the activity, if any. """

        self.application_id: int | None = utils.get_int(data, "application_id")
        """ The ID of the application this activity belongs to, if any. """

        self.state: str | None = data.get("state")
        """ The state of the activity, if any. """

        self.details: str | None = data.get("details")
        """ The details of the activity, if any. """

        self.sync_id: str | None = data.get("sync_id")
        """ The sync ID of the activity, if any. """

        self.session_id: str | None = data.get("session_id")
        """ The session ID of the activity, if any. """

        self.emoji: EmojiParser | None = None
        """ The emoji of the activity, if any. """

        self.party: ActivityParty | None = None
        """ The party of the activity, if any. """

        self.assets: ActivityAssets | None = None
        """ The assets of the activity, if any. """

        self.secrets: ActivitySecrets | None = None
        """ The secrets of the activity, if any. """

        self.instance: bool = data.get("instance", False)
        """ Whether the activity is an instance, if any. """

        self._raw_flags: int = data.get("flags", 0)

        self._raw_buttons: tuple[str, ...] = tuple(data.get("buttons") or ())

        self._from_data(data)

    def __str__(self) -> str:
        return self.name

    def __repr__(self) -> str:
        return f"<Activity name={self.name} type={self.type}>"

    def _from_data(self, data: dict) -> None:
        if timestamps := data.get("timestamps"):
            self.timestamps = ActivityTimestamps(data=timestamps)

        if secrets := data.get("secrets"):
            self.secrets = ActivitySecrets(data=secrets)

        if party := data.get("party"):
            self.party = ActivityParty(data=party)

        if emoji := data.get("emoji"):
            self.emoji = EmojiParser.from_dict(emoji)

        if assets := data.get("assets"):
            built_assets = ActivityAssets(
                state=self._state,
                application_id=self.application_id,
                data=assets
            )

            if (cache := self._state.cache) is not None and cache._presence_dedup_enabled:
                built_assets = cache._dedupe_activity_assets(built_assets)
                self.application_id = built_assets.application_id

            self.assets = built_assets

    @property
    def buttons(self) -> list[str]:
        """ The buttons of the activity, if any. """
        return list(self._raw_buttons)

    @property
    def type(self) -> ActivityType:
        """ The type of the activity. """
        return ActivityType(self._raw_type)

    @property
    def created_at(self) -> datetime:
        """ The time the activity was created at. """
        return utils.parse_time(self._raw_created_at)

    @property
    def flags(self) -> ActivityFlags:
        """ The flags of the activity, if any. """
        return ActivityFlags(self._raw_flags)
