import numbers
import operator
import random

from collections.abc import Callable
from enum import Enum as _Enum
from types import NotImplementedType
from typing import Any, Self

__all__ = (
    "ApplicationCommandPermissionType",
    "ApplicationCommandType",
    "ApplicationEventWebhookStatus",
    "ApplicationRoleConnectionMetadataType",
    "AuditLogType",
    "AutoModRuleActionType",
    "AutoModRuleEventType",
    "AutoModRulePresetType",
    "AutoModRuleTriggerType",
    "BaseEnum",
    "BaseThemeType",
    "ButtonStyles",
    "ChannelType",
    "CommandOptionType",
    "ComponentType",
    "ContentFilterLevel",
    "DefaultAvatarType",
    "DefaultNotificationLevel",
    "DisplayNameEffectType",
    "DisplayNameFontType",
    "EntitlementOwnerType",
    "EntitlementType",
    "ExpireBehaviour",
    "ForumLayoutType",
    "IntegrationType",
    "InteractionContextType",
    "InteractionType",
    "InviteTargetType",
    "InviteTargetUsersJobStatusType",
    "InviteType",
    "Locale",
    "MFALevel",
    "MenuActionItemStyles",
    "MessageReferenceType",
    "MessageType",
    "NSFWLevel",
    "OnboardingMode",
    "OnboardingPromptType",
    "PermissionType",
    "PremiumTier",
    "PrivacyLevelType",
    "ReactionType",
    "ResponseType",
    "SKUType",
    "ScheduledEventEntityType",
    "ScheduledEventRecurrenceFrequency",
    "ScheduledEventRecurrenceMonth",
    "ScheduledEventRecurrenceWeekday",
    "ScheduledEventStatusType",
    "SeparatorSpacingType",
    "SortOrderType",
    "StickerFormatType",
    "StickerType",
    "SubscriptionStatus",
    "TeamMembershipState",
    "TextStyles",
    "ThumbnailSize",
    "VerificationLevel",
    "VideoQualityType",
    "WebhookType",
)

_OPERATOR_TABLE: dict[str, Callable[[Any, Any], bool]] = {
    "gt": operator.gt,
    "lt": operator.lt,
    "ge": operator.ge,
    "le": operator.le,
    "eq": operator.eq,
}

_AUDIT_LOG_TARGET_CATEGORY_MAP: dict[int, str] = {
    -1: "all",
    73: "channel"
}

_AUDIT_LOG_TARGET_RANGE_MAP: list[tuple[int, int, str]] = [
    (0, 9, "guild"),
    (10, 19, "channel"),
    (20, 29, "user"),
    (30, 39, "role"),
    (40, 49, "invite"),
    (50, 59, "webhook"),
    (60, 69, "emoji"),
    (70, 79, "message"),
    (80, 82, "integration"),
    (83, 89, "stage_instance"),
    (90, 92, "sticker"),
    (93, 102, "guild_scheduled_event"),
    (103, 112, "thread"),
    (113, 121, "integration_or_app_command"),
    (130, 132, "soundboard_sound"),
    (140, 142, "auto_moderation"),
    (143, 146, "user"),
    (150, 151, "creator_monetization"),
    (163, 167, "onboarding"),
    (190, 191, "guild"),
    (192, 193, "channel"),
    (200, 202, "guild_scheduled_event"),
]

_unknown_members: dict[type, "BaseEnum"] = {}
""" One cached `unknown = -1` pseudo-member per enum class, so unrecognised values don't allocate on every parse. """


class BaseEnum(_Enum):
    """
    Enum, but with more comparison operators to make life easier.

    This allows you to compare enums with their values or names directly, example:

    .. code-block:: python

        IntegrationType.guild == 0  # True
        IntegrationType.guild == "guild"  # True
        IntegrationType.guild > 0  # False
        IntegrationType.guild < "huh"  # True (because "guild" < "huh")

    Honestly.. I just wanted it to be more convenient to compare enums
    without having to convert them first, lol.
    """

    def __str__(self) -> str:
        """ Return the name of the enum. """
        return self.name

    def __int__(self) -> int:
        """ Return the value of the enum. """
        return self.value

    def __hash__(self) -> int:
        """ Return the hash of the enum. """
        return hash(self._value_)

    def __gt__(self, other: Self | str | int) -> bool:
        """ Greater than. """
        if isinstance(other, self.__class__):
            return self._value_ > other._value_
        return self._dispatch(other, "gt")

    def __lt__(self, other: Self | str | int) -> bool:
        """ Less than. """
        if isinstance(other, self.__class__):
            return self._value_ < other._value_
        return self._dispatch(other, "lt")

    def __ge__(self, other: Self | str | int) -> bool:
        """ Greater than or equal to. """
        if isinstance(other, self.__class__):
            return self._value_ >= other._value_
        return self._dispatch(other, "ge")

    def __le__(self, other: Self | str | int) -> bool:
        """ Less than or equal to. """
        if isinstance(other, self.__class__):
            return self._value_ <= other._value_
        return self._dispatch(other, "le")

    def __eq__(self, other: object) -> bool:
        """ Equal to. """
        if isinstance(other, self.__class__):
            return self._value_ == other._value_
        res = self._dispatch(other, "eq")
        return res if res is not NotImplemented else False

    @classmethod
    def _missing_(cls, value: object) -> "BaseEnum":  # noqa: ARG003, the name has to match Enum._missing_
        """
        If an invalid enum is provided, return a fitting `unknown` member.

        The class' own if it declares one (some use a sentinel other than -1),
        otherwise a cached `unknown = -1` pseudo-member shared by every unrecognised value.
        """
        if (real_unknown := cls.__members__.get("unknown")) is not None:
            return real_unknown

        if (obj := _unknown_members.get(cls)) is not None:
            return obj

        obj = object.__new__(cls)
        obj._name_ = "unknown"
        obj._value_ = -1
        _unknown_members[cls] = obj
        return obj

    @property
    def pretty_name(self) -> str:
        """ A prettified version of the enum name. """
        return self.name.replace("_", " ").capitalize()

    @classmethod
    def random(cls) -> Self:
        """ Return a random enum. """
        return random.choice(list(cls))

    @classmethod
    def try_get(cls, key: str | int | None, default: Self | None = None) -> Self | None:
        """
        Try to get an enum member by name or value, returning a default if not found.

        Parameters
        ----------
        key
            The name or value of the enum member to retrieve.
        default
            The value to return if the key is not found.

        Returns
        -------
            The enum member if found, otherwise the default value.
        """
        if key is None:
            return default
        try:
            return cls[key] if isinstance(key, str) else cls(key)
        except (KeyError, ValueError):
            return default

    @classmethod
    def names(cls) -> list[str]:
        """ Return a list of all enum names. """
        return [m.name for m in cls]

    @classmethod
    def values(cls) -> list[int | str]:
        """ Return a list of all enum values. """
        return [m.value for m in cls]

    @classmethod
    def to_dict(cls) -> dict[str, int | str]:
        """ Return a dictionary mapping names to values. """
        return {m.name: m.value for m in cls}

    def _dispatch(self, other: object, op_name: str) -> bool | NotImplementedType:
        """
        Internal helper to handle comparisons.

        Parameters
        ----------
        other
            The value to compare against, which can be an enum member, its name, or its value.
        op_name
            The name of the operator to use for comparison (e.g., "gt" for greater than).

        Returns
        -------
            The result of the comparison if the types are compatible, otherwise NotImplemented.
        """
        if (op := _OPERATOR_TABLE.get(op_name)) is None:
            raise ValueError(f"Invalid operator name: '{op_name}'")

        # Most common case, checked before the much slower stuff
        if isinstance(other, int | float):
            return op(self._value_, other)

        if isinstance(other, str):
            try:
                other = self.__class__[other]
            except KeyError:
                valid = ", ".join(self.__class__.__members__.keys())
                raise ValueError(
                    f"Invalid string: '{other}' is not a valid {self.__class__.__name__}. "
                    f"Expected one of: {valid}"
                ) from None

        if isinstance(other, self.__class__):
            return op(self._value_, other._value_)
        if isinstance(other, numbers.Real):
            return op(self._value_, other)

        return NotImplemented


class IntegrationType(BaseEnum):
    """ Represents the integration type of a command. """
    guild = 0
    user = 1


class InteractionContextType(BaseEnum):
    """ Represents the context where an interaction can be used, or was triggered from. """
    guild = 0
    bot_dm = 1
    private_channel = 2


class BaseThemeType(BaseEnum):
    """ Represents the base theme of a shared client theme. """
    unset = 0
    dark = 1
    light = 2
    darker = 3
    midnight = 4


class DefaultAvatarType(BaseEnum):
    """ Represents the default avatar types for users. """
    blurple = 0
    grey = 1
    gray = 1
    green = 2
    orange = 3
    red = 4
    pink = 5


class InviteType(BaseEnum):
    """ Represents the type of a Discord invite. """
    guild = 0
    group = 1
    dm = 2
    unknown = 3


class InviteTargetType(BaseEnum):
    """ Represents the target type of a voice channel invite. """
    stream = 1
    embedded_application = 2


class InviteTargetUsersJobStatusType(BaseEnum):
    """ Represents the status of an invite's target users file processing job. """
    unspecified = 0
    processing = 1
    completed = 2
    failed = 3


class ApplicationCommandType(BaseEnum):
    """ Represents the type of an application command. """
    chat_input = 1
    user = 2
    message = 3
    primary_entry_point = 4


class ApplicationCommandPermissionType(BaseEnum):
    """ Represents the type of target an application command permission overwrite applies to. """
    role = 1
    user = 2
    channel = 3


class ApplicationRoleConnectionMetadataType(BaseEnum):
    """ Represents the comparison operation of an application role connection metadata record. """
    integer_less_than_or_equal = 1
    integer_greater_than_or_equal = 2
    integer_equal = 3
    integer_not_equal = 4
    datetime_less_than_or_equal = 5
    datetime_greater_than_or_equal = 6
    boolean_equal = 7
    boolean_not_equal = 8


class ApplicationEventWebhookStatus(BaseEnum):
    """ Represents the status of an application's event webhooks. """
    disabled = 1
    enabled = 2
    disabled_by_discord = 3


class TeamMembershipState(BaseEnum):
    """ Represents the membership state of a team member. """
    invited = 1
    accepted = 2


class ReactionType(BaseEnum):
    """ Represents the type of a message reaction. """
    normal = 0
    burst = 1


class DefaultNotificationLevel(BaseEnum):
    """ Represents the default notification level for a guild. """
    all_messages = 0
    only_mentions = 1


class MFALevel(BaseEnum):
    """ Represents the multi-factor authentication level for a guild. """
    none = 0
    elevated = 1


class MessageType(BaseEnum):
    """ Represents the type of a Discord message. """
    default = 0
    recipient_add = 1
    recipient_remove = 2
    call = 3
    channel_name_change = 4
    channel_icon_change = 5
    channel_pinned_message = 6
    user_join = 7
    guild_boost = 8
    guild_boost_tier_1 = 9
    guild_boost_tier_2 = 10
    guild_boost_tier_3 = 11
    channel_follow_add = 12
    guild_discovery_disqualified = 14
    guild_discovery_requalified = 15
    guild_discovery_grace_period_initial_warning = 16
    guild_discovery_grace_period_final_warning = 17
    thread_created = 18
    reply = 19
    chat_input_command = 20
    thread_starter_message = 21
    guild_invite_reminder = 22
    context_menu_command = 23
    auto_moderation_action = 24
    role_subscription_purchase = 25
    interaction_premium_upsell = 26
    stage_start = 27
    stage_end = 28
    stage_speaker = 29
    stage_topic = 31
    guild_application_premium_subscription = 32
    premium_referal = 35
    guild_incident_alert_mode_enabled = 36
    guild_incident_alert_mode_disabled = 37
    guild_incident_report_raid = 38
    guild_incident_report_false_alarm = 39
    guild_deadchat_revive_prompt = 40
    custom_gift = 41
    guild_gaming_stats_prompt = 42
    purchase_notification = 44
    poll_result = 46
    changelog = 47
    nitro_notification = 48
    channel_linked_to_lobby = 49
    gifting_prompt = 50
    in_game_message_nux = 51
    guild_join_request_accept_notification = 52
    guild_join_request_reject_notification = 53
    guild_join_request_withdrawn_notification = 54
    hd_streaming_upgraded = 55
    report_to_mod_deleted_message = 58
    report_to_mod_timeout_user = 59
    report_to_mod_kick_user = 60
    report_to_mod_ban_user = 61
    report_to_mod_closed_report = 62
    emoji_added = 63


class MessageReferenceType(BaseEnum):
    """ Represents the type of a message reference. """
    default = 0
    forward = 1


class ContentFilterLevel(BaseEnum):
    """ Represents the explicit content filter level for a guild. """
    disabled = 0
    members_without_roles = 1
    all_members = 2


class AuditLogType(BaseEnum):
    """ Represents the type of an audit log entry. """
    # Unknown value is only here because Discord
    # might add new audit log without documenting it
    unknown = -1

    guild_update = 1
    channel_create = 10
    channel_update = 11
    channel_delete = 12
    channel_overwrite_create = 13
    channel_overwrite_update = 14
    channel_overwrite_delete = 15
    channel_position_update = 16
    member_kick = 20
    member_prune = 21
    member_ban_add = 22
    member_ban_remove = 23
    member_update = 24
    member_role_update = 25
    member_move = 26
    member_disconnect = 27
    bot_add = 28
    role_create = 30
    role_update = 31
    role_delete = 32
    role_position_update = 33
    invite_create = 40
    invite_update = 41
    invite_delete = 42
    webhook_create = 50
    webhook_update = 51
    webhook_delete = 52
    emoji_create = 60
    emoji_update = 61
    emoji_delete = 62
    message_delete = 72
    message_bulk_delete = 73
    message_pin = 74
    message_unpin = 75
    integration_create = 80
    integration_update = 81
    integration_delete = 82
    stage_instance_create = 83
    stage_instance_update = 84
    stage_instance_delete = 85
    sticker_create = 90
    sticker_update = 91
    sticker_delete = 92
    guild_scheduled_event_create = 100
    guild_scheduled_event_update = 101
    guild_scheduled_event_delete = 102
    thread_create = 110
    thread_update = 111
    thread_delete = 112
    application_command_permission_update = 121
    soundboard_sound_create = 130
    soundboard_sound_update = 131
    soundboard_sound_delete = 132
    auto_moderation_rule_create = 140
    auto_moderation_rule_update = 141
    auto_moderation_rule_delete = 142
    auto_moderation_block_message = 143
    auto_moderation_flag_to_channel = 144
    auto_moderation_user_communication_disabled = 145
    auto_moderation_quarantine_user = 146
    creator_monetization_request_created = 150
    creator_monetization_terms_accepted = 151
    onboarding_prompt_create = 163
    onboarding_prompt_update = 164
    onboarding_prompt_delete = 165
    onboarding_create = 166
    onboarding_update = 167
    home_settings_create = 190
    home_settings_update = 191
    voice_channel_status_create = 192
    voice_channel_status_delete = 193
    guild_scheduled_event_exception_create = 200
    guild_scheduled_event_exception_update = 201
    guild_scheduled_event_exception_delete = 202

    @property
    def target_type(self) -> str | None:
        """ The type of the target of the audit log entry. """
        if self.value in _AUDIT_LOG_TARGET_CATEGORY_MAP:
            return _AUDIT_LOG_TARGET_CATEGORY_MAP[self.value]

        return next((
            category
            for start, end, category in _AUDIT_LOG_TARGET_RANGE_MAP
            if start <= self.value <= end
        ), None)


class Locale(BaseEnum):
    """ Represents a Discord-supported locale. """
    american_english = "en-US"
    british_english = "en-GB"
    bulgarian = "bg"
    chinese = "zh-CN"
    taiwan_chinese = "zh-TW"
    croatian = "hr"
    czech = "cs"
    indonesian = "id"
    danish = "da"
    dutch = "nl"
    finnish = "fi"
    french = "fr"
    german = "de"
    greek = "el"
    hindi = "hi"
    hungarian = "hu"
    italian = "it"
    japanese = "ja"
    korean = "ko"
    latin_american_spanish = "es-419"
    lithuanian = "lt"
    norwegian = "no"
    polish = "pl"
    brazil_portuguese = "pt-BR"
    romanian = "ro"
    russian = "ru"
    spain_spanish = "es-ES"
    swedish = "sv-SE"
    thai = "th"
    turkish = "tr"
    ukrainian = "uk"
    vietnamese = "vi"


class ScheduledEventEntityType(BaseEnum):
    """ Represents the entity type of a scheduled event. """
    stage_instance = 1
    voice = 2
    external = 3


class ScheduledEventStatusType(BaseEnum):
    """ Represents the status of a scheduled event. """
    scheduled = 1
    active = 2
    completed = 3
    canceled = 4


class ScheduledEventRecurrenceFrequency(BaseEnum):
    """ Represents the frequency of a scheduled event's recurrence rule. """
    yearly = 0
    monthly = 1
    weekly = 2
    daily = 3


class ScheduledEventRecurrenceWeekday(BaseEnum):
    """ Represents a weekday used in a scheduled event's recurrence rule. """
    monday = 0
    tuesday = 1
    wednesday = 2
    thursday = 3
    friday = 4
    saturday = 5
    sunday = 6


class ScheduledEventRecurrenceMonth(BaseEnum):
    """ Represents a month used in a scheduled event's recurrence rule. """
    january = 1
    february = 2
    march = 3
    april = 4
    may = 5
    june = 6
    july = 7
    august = 8
    september = 9
    october = 10
    november = 11
    december = 12


class OnboardingPromptType(BaseEnum):
    """ Represents the type of a guild onboarding prompt. """
    multiple_choice = 0
    dropdown = 1


class OnboardingMode(BaseEnum):
    """ Represents the constraint mode of a guild's onboarding. """
    onboarding_default = 0
    onboarding_advanced = 1


class DisplayNameFontType(BaseEnum):
    """ Represents the font type of a user's display name style. """
    # Aliases (aka. the ones actually used)
    gg_sans = 11
    tempo = 12
    sakura = 3
    jellybean = 4
    modern = 6
    medieval = 7
    _8bit = 8  # Underscore is only there to be valid
    eightbit = 8
    vampyre = 10
    monkey_bars = 13
    mainframe = 14
    headbang = 15
    journal = 16

    # Code names
    default = 11  # Why is this 11? We'll never know...
    bangers = 1  # Deprecated
    bio_rhyme = 2  # Deprecated
    cherry_bomb = 3
    chicle = 4
    compagnon = 5  # Deprecated
    museo_moderno = 6
    neo_castel = 7
    pixelify = 8
    ribes = 9  # Deprecated
    sinistre = 10
    zilla_slab = 12
    playpen_sans = 13
    orbitron = 14
    new_rocker = 15
    kalam = 16


class DisplayNameEffectType(BaseEnum):
    """ Represents the effect type of a user's display name style. """
    solid = 1
    gradient = 2
    neon = 3
    toon = 4
    pop = 5
    glow = 6
    prism = 7
    gummy = 8

    # These mostly falls back to solid
    test_1 = 1001
    test_2 = 1002
    test_3 = 1003
    test_4 = 1004


class VerificationLevel(BaseEnum):
    """ Represents the verification level required for a guild. """
    none = 0
    low = 1
    medium = 2
    high = 3
    very_high = 4


class NSFWLevel(BaseEnum):
    """ Represents the NSFW level of a guild. """
    default = 0
    explicit = 1
    safe = 2
    age_restricted = 3


class PremiumTier(BaseEnum):
    """ Represents the premium tier (boost level) of a guild. """
    none = 0
    tier_1 = 1
    tier_2 = 2
    tier_3 = 3


class ExpireBehaviour(BaseEnum):
    """ Represents the behaviour when an integration subscription expires. """
    remove_role = 0
    kick = 1


class ChannelType(BaseEnum):
    """ Represents the type of a Discord channel. """
    unknown = -1
    guild_text = 0
    dm = 1
    guild_voice = 2
    group_dm = 3
    guild_category = 4
    guild_news = 5
    guild_store = 6
    guild_news_thread = 10
    guild_public_thread = 11
    guild_private_thread = 12
    guild_stage_voice = 13
    guild_directory = 14
    guild_forum = 15
    guild_media = 16


class CommandOptionType(BaseEnum):
    """ Represents the type of a command option. """
    sub_command = 1
    sub_command_group = 2
    string = 3
    integer = 4
    boolean = 5
    user = 6
    channel = 7
    role = 8
    mentionable = 9
    number = 10
    attachment = 11


class WebhookType(BaseEnum):
    """ Represents the type of a webhook. """
    incoming = 1
    channel_follower = 2
    application = 3


class ResponseType(BaseEnum):
    """ Represents the type of an interaction response. """
    pong = 1
    channel_message_with_source = 4
    deferred_channel_message_with_source = 5
    deferred_update_message = 6
    update_message = 7
    application_command_autocomplete_result = 8
    modal = 9
    premium_required = 10
    launch_activity = 12


class VideoQualityType(BaseEnum):
    """ Represents the video quality mode of a voice channel. """
    auto = 1
    full = 2


class ForumLayoutType(BaseEnum):
    """ Represents the default layout type for a forum channel. """
    not_set = 0
    list_view = 1
    gallery_view = 2


class SortOrderType(BaseEnum):
    """ Represents the default sort order for posts in a forum channel. """
    latest_activity = 0
    creation_date = 1


class EntitlementType(BaseEnum):
    """ Represents the type of an entitlement. """
    purchase = 1
    premium_subscription = 2
    developer_gift = 3
    test_mode_purchase = 4
    free_purchase = 5
    user_gift = 6
    premium_purchase = 7
    application_subscription = 8
    free_staff_purchase = 9
    quest_reward = 10
    fractional_redemption = 11
    virtual_currency_redemption = 12
    guild_powerup = 13


class AutoModRuleTriggerType(BaseEnum):
    """ Represents the trigger type for an AutoMod rule. """
    keyword = 1
    harmful_link = 2
    spam = 3
    keyword_preset = 4
    mention_spam = 5
    member_profile = 6


class AutoModRuleEventType(BaseEnum):
    """ Represents the event type that triggers an AutoMod rule. """
    message_send = 1
    member_update = 2


class AutoModRuleActionType(BaseEnum):
    """ Represents the action type taken when an AutoMod rule is triggered. """
    block_message = 1
    send_alert_message = 2
    timeout = 3
    block_member_interactions = 4


class AutoModRulePresetType(BaseEnum):
    """ Represents the preset keyword filter type for an AutoMod rule. """
    profanity = 1
    sexual_content = 2
    slurs = 3


class EntitlementOwnerType(BaseEnum):
    """ Represents who owns an entitlement. """
    guild = 1
    user = 2


class SKUType(BaseEnum):
    """ Represents the type of an application SKU. """
    durable = 2
    consumable = 3
    subscription = 5
    subscription_group = 6


class SubscriptionStatus(BaseEnum):
    """ Represents the status of a subscription. """
    active = 0
    inactive = 1
    ending = 2


class InteractionType(BaseEnum):
    """ Represents the type of a Discord interaction. """
    ping = 1
    application_command = 2
    message_component = 3
    application_command_autocomplete = 4
    modal_submit = 5


class StickerType(BaseEnum):
    """ Represents the type of a sticker. """
    standard = 1
    guild = 2


class StickerFormatType(BaseEnum):
    """ Represents the format type of a sticker. """
    png = 1
    apng = 2
    lottie = 3
    gif = 4


class ComponentType(BaseEnum):
    """ Represents the type of a message component. """
    action_row = 1

    # Components v1
    button = 2
    string_select = 3
    text_input = 4
    user_select = 5
    role_select = 6
    mentionable_select = 7
    channel_select = 8

    # Components v2
    section = 9
    text_display = 10
    thumbnail = 11
    media_gallery = 12
    file = 13
    separator = 14
    content_inventory_entry = 16  # Can't be used by bots
    container = 17
    label = 18
    file_upload = 19

    checkpoint = 20  # Not sure.. very new value

    radio_group = 21
    checkbox_group = 22
    checkbox = 23
    collapsible = 24

    overflow_menu = 25
    menu_action_item = 26

    color_picker = 28


class SeparatorSpacingType(BaseEnum):
    """ Represents the spacing size of a separator component. """
    small = 1
    large = 2


class ThumbnailSize(BaseEnum):
    """ Represents how big a thumbnail component is displayed. """
    large_responsive = 0  # Default, large on larger screens and medium on small screens
    large = 1  # 85px
    medium_responsive = 2  # Medium on larger screens and small on small screens
    medium = 3  # 60px
    small = 4  # 40px


class ButtonStyles(BaseEnum):
    """ Represents the visual style of a button component. """
    # Original names
    primary = 1
    secondary = 2
    success = 3
    danger = 4
    link = 5
    premium = 6

    # Aliases
    blurple = 1
    grey = 2
    gray = 2
    green = 3
    destructive = 4
    red = 4
    url = 5


class MenuActionItemStyles(BaseEnum):
    """ Represents the visual style of a menu action item inside an overflow menu. """
    default = 1
    danger = 2
    link = 3

    # Aliases
    red = 2
    destructive = 2
    url = 3


class TextStyles(BaseEnum):
    """ Represents the style of a text input component. """
    short = 1
    paragraph = 2


class PermissionType(BaseEnum):
    """ Represents the type of a permission overwrite target. """
    role = 0
    member = 1


class PrivacyLevelType(BaseEnum):
    """ Represents the privacy level of a stage instance or scheduled event. """
    public = 1
    guild_only = 2
