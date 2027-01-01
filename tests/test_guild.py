import unittest

from types import SimpleNamespace
from datetime import UTC, datetime

from discord_http import (
    ScheduledEvent, ScheduledEventRecurrenceRule,
    ScheduledEventRecurrenceFrequency, ScheduledEventRecurrenceWeekday,
    GuildIncidentsData, WelcomeScreen, GuildWidgetSettings, GuildTemplate,
    GuildPreview, GuildOnboarding, OnboardingPromptOption,
    OnboardingPromptType, OnboardingMode, NSFWLevel, PremiumTier, MFALevel,
    Guild, PartialChannel, PartialGuild, GuildChannelPosition, GuildVanityURL,
    Webhook,
)
from discord_http.guild import GuildWidget

from _fake_client import FakeBot


class FakeCache:
    def get_guild(self, guild_id):
        return None

    def intern_features(self, raw_features):
        return tuple(raw_features or ())


class FakeState:
    def __init__(self):
        self.cache = FakeCache()
        self.bot = FakeBot(self)


def _scheduled_event_data(**overrides):
    data = {
        "id": "1", "guild_id": "2", "name": "evt",
        "privacy_level": 2, "status": 1, "entity_type": 2,
        "scheduled_start_time": "2024-01-01T00:00:00.000000+00:00",
    }
    data.update(overrides)
    return data


class TestScheduledEventChannel(unittest.TestCase):
    """ Regression tests: `.channel` used to compare `entity_id` (a snowflake
    string) against `ScheduledEventEntityType` members via `in (...)`, which
    raised ValueError for stage events and stayed None for voice events. """

    def test_voice_event_with_channel_id_resolves_channel(self) -> None:
        event = ScheduledEvent(state=FakeState(), data=_scheduled_event_data(
            entity_type=2, channel_id="888"
        ))
        self.assertIsNotNone(event.channel)
        self.assertEqual(event.channel.id, 888)

    def test_stage_event_with_entity_id_does_not_crash(self) -> None:
        event = ScheduledEvent(state=FakeState(), data=_scheduled_event_data(
            entity_type=1, entity_id="999", channel_id="888"
        ))
        self.assertEqual(event.channel.id, 888)

    def test_external_event_has_no_channel(self) -> None:
        event = ScheduledEvent(state=FakeState(), data=_scheduled_event_data(
            entity_type=3, channel_id=None
        ))
        self.assertIsNone(event.channel)


class TestScheduledEventImage(unittest.TestCase):
    def test_image_property_builds_asset(self) -> None:
        event = ScheduledEvent(state=FakeState(), data=_scheduled_event_data(image="abc123"))
        self.assertIsNotNone(event.image)
        self.assertIn("abc123", event.image.url)

    def test_image_property_none_when_absent(self) -> None:
        event = ScheduledEvent(state=FakeState(), data=_scheduled_event_data())
        self.assertIsNone(event.image)


class TestScheduledEventRecurrenceRule(unittest.TestCase):
    def test_to_dict_omits_discord_only_fields(self) -> None:
        rule = ScheduledEventRecurrenceRule(
            start=datetime(2024, 1, 1, tzinfo=UTC),
            frequency=ScheduledEventRecurrenceFrequency.weekly,
            interval=1,
            end=datetime(2024, 6, 1, tzinfo=UTC),
            by_weekday=[ScheduledEventRecurrenceWeekday.friday],
            count=10,
        )
        payload = rule.to_dict()

        self.assertNotIn("end", payload)
        self.assertNotIn("count", payload)
        self.assertNotIn("by_year_day", payload)
        self.assertEqual(payload["frequency"], 2)
        self.assertEqual(payload["by_weekday"], [4])

    def test_from_data_parses_nested_n_weekday(self) -> None:
        rule = ScheduledEventRecurrenceRule._from_data({
            "start": "2024-01-01T00:00:00.000000+00:00",
            "frequency": 1,
            "interval": 2,
            "by_n_weekday": [{"n": 2, "day": 3}],
        })

        self.assertEqual(rule.frequency, ScheduledEventRecurrenceFrequency.monthly)
        self.assertEqual(len(rule.by_n_weekday), 1)
        self.assertEqual(rule.by_n_weekday[0].n, 2)
        self.assertEqual(rule.by_n_weekday[0].day, ScheduledEventRecurrenceWeekday.thursday)


class TestGuildIncidentsData(unittest.TestCase):
    def test_from_data_parses_timestamps(self) -> None:
        data = GuildIncidentsData._from_data({
            "invites_disabled_until": "2024-01-01T00:00:00.000000+00:00",
            "dms_disabled_until": None,
            "dm_spam_detected_at": None,
            "raid_detected_at": None,
        })
        self.assertIsNotNone(data.invites_disabled_until)
        self.assertIsNone(data.dms_disabled_until)


class TestWelcomeScreen(unittest.TestCase):
    def test_from_data_and_channel_to_dict(self) -> None:
        screen = WelcomeScreen(state=FakeState(), guild_id=2, data={
            "description": "hi",
            "welcome_channels": [
                {"channel_id": "1", "description": "d", "emoji_id": None, "emoji_name": "wave"}
            ],
        })
        self.assertEqual(screen.description, "hi")
        self.assertEqual(len(screen.welcome_channels), 1)

        channel = screen.welcome_channels[0].channel
        self.assertEqual(channel.id, 1)
        self.assertEqual(channel.guild_id, 2)

        payload = screen.welcome_channels[0].to_dict()
        self.assertEqual(payload["channel_id"], "1")
        self.assertEqual(payload["emoji_name"], "wave")


class TestGuildWidgetSettings(unittest.TestCase):
    def test_from_data(self) -> None:
        settings = GuildWidgetSettings(
            state=FakeState(), guild_id=2, data={"enabled": True, "channel_id": "123"}
        )
        self.assertTrue(settings.enabled)
        self.assertEqual(settings.channel.id, 123)
        self.assertEqual(settings.channel.guild_id, 2)

    def test_from_data_no_channel_is_none(self) -> None:
        settings = GuildWidgetSettings(
            state=FakeState(), guild_id=2, data={"enabled": False}
        )
        self.assertIsNone(settings.channel)


class TestGuildWidget(unittest.TestCase):
    def test_channels_resolve_to_partial_channel(self) -> None:
        widget = GuildWidget(state=FakeState(), data={
            "id": "1", "name": "g", "channels": [
                {"id": "5", "name": "general", "position": 0},
            ], "members": [],
        })
        channel = widget.channels[0].channel
        self.assertIsInstance(channel, PartialChannel)
        self.assertEqual(channel.id, 5)
        self.assertEqual(channel.guild_id, 1)

    def test_members_stay_raw_since_ids_are_anonymized(self) -> None:
        widget = GuildWidget(state=FakeState(), data={
            "id": "1", "name": "g", "channels": [], "members": [
                {"id": "999", "username": "anon", "status": "online", "avatar_url": "https://x"},
            ],
        })
        self.assertEqual(widget.members[0].id, 999)


class TestOnboardingPromptOptionEmojiClearing(unittest.TestCase):
    """ Regression test: to_dict() used to omit falsy emoji fields entirely,
    meaning a previously-set emoji could never actually be cleared via edit. """

    def test_to_dict_always_emits_emoji_fields(self) -> None:
        option = OnboardingPromptOption(state=FakeState(), data={
            "id": "1", "title": "opt", "channel_ids": [], "role_ids": [],
        })
        payload = option.to_dict()

        self.assertIn("emoji_id", payload)
        self.assertIn("emoji_name", payload)
        self.assertIn("emoji_animated", payload)
        self.assertIsNone(payload["emoji_id"])
        self.assertIsNone(payload["emoji_name"])
        self.assertFalse(payload["emoji_animated"])

    def test_from_data_reads_nested_emoji_object(self) -> None:
        option = OnboardingPromptOption(state=FakeState(), data={
            "id": "1", "title": "opt", "channel_ids": [], "role_ids": [],
            "emoji": {"id": None, "name": "wave", "animated": False},
        })
        self.assertEqual(option.emoji.name, "wave")


class TestGuildTemplate(unittest.TestCase):
    def test_parses_creator_and_dates(self) -> None:
        template = GuildTemplate(state=FakeState(), data={
            "code": "abc", "name": "tmpl", "description": None, "usage_count": 0,
            "creator_id": "2",
            "creator": {"id": "2", "username": "bob", "discriminator": "0001", "avatar": None},
            "created_at": "2020-04-02T21:10:38+00:00",
            "updated_at": "2020-05-01T17:57:38+00:00",
            "source_guild_id": "3", "serialized_source_guild": {}, "is_dirty": None,
        })
        self.assertEqual(template.creator.name, "bob")
        self.assertEqual(template.guild_id, 3)
        self.assertFalse(template.is_dirty)


class TestGuildOnboarding(unittest.TestCase):
    def test_parses_prompts_and_mode(self) -> None:
        onboarding = GuildOnboarding(state=FakeState(), data={
            "guild_id": "1", "enabled": True, "mode": 1,
            "default_channel_ids": ["1"],
            "prompts": [{
                "id": "10", "type": 1, "title": "p",
                "single_select": False, "required": True, "in_onboarding": True,
                "options": [],
            }],
        })
        self.assertEqual(onboarding.mode, OnboardingMode.onboarding_advanced)
        self.assertEqual(onboarding.prompts[0].type, OnboardingPromptType.dropdown)


class TestGuildPreview(unittest.TestCase):
    def test_parses_basic_fields(self) -> None:
        preview = GuildPreview(state=FakeState(), data={
            "id": "1", "name": "g", "icon": None, "splash": None, "discovery_splash": None,
            "emojis": [], "features": [], "approximate_member_count": 5,
            "approximate_presence_count": 2, "description": None, "stickers": [],
        })
        self.assertEqual(preview.name, "g")
        self.assertEqual(preview.approximate_member_count, 5)


class TestGuildPremiumTierEnumConversion(unittest.TestCase):
    """ premium_tier/nsfw_level/mfa_level moved from raw ints to enums this
    session; make sure the dict-keyed `_GUILD_LIMITS[int(self.premium_tier)]`
    lookups still work with the enum in place. """

    def test_enum_fields_and_limits(self) -> None:
        guild = Guild(state=FakeState(), data={
            "id": "1", "name": "g", "features": [],
            "premium_tier": 3, "nsfw_level": 1, "mfa_level": 1,
        })
        self.assertEqual(guild.premium_tier, PremiumTier.tier_3)
        self.assertEqual(guild.nsfw_level, NSFWLevel.explicit)
        self.assertEqual(guild.mfa_level, MFALevel.elevated)
        self.assertEqual(guild.emojis_limit, 250)
        self.assertEqual(guild.filesize_limit, 104_857_600)


class TestGuildWelcomeScreenField(unittest.TestCase):
    def test_parsed_from_guild_object(self) -> None:
        guild = Guild(state=FakeState(), data={
            "id": "1", "name": "g", "features": [],
            "welcome_screen": {"description": "hi", "welcome_channels": []},
        })
        self.assertIsNotNone(guild.welcome_screen)
        self.assertEqual(guild.welcome_screen.description, "hi")


class _GatewayCacheState(FakeState):
    """ A `_state` whose `.bot` looks enough like a gateway-enabled Client for `_populate_internal_cache`. """

    def __init__(self, cache_flags):
        super().__init__()

        class _Bot:
            _gateway_cache = cache_flags

        self.bot = _Bot()


class TestPopulateInternalCacheVoiceStates(unittest.TestCase):
    """ Regression test: the voice_states branch of `_populate_internal_cache` was
    accidentally left nested inside the `threads` branch, so any GUILD_CREATE
    payload without a threads array silently never cached its voice states. """

    def test_voice_states_cached_without_threads_key(self) -> None:
        from discord_http.gateway.flags import GatewayCacheFlags

        state = _GatewayCacheState(GatewayCacheFlags.voice_states)
        data = {
            "id": "1", "name": "g", "features": [],
            "voice_states": [{
                "user_id": "111", "session_id": "abc", "channel_id": "999",
                "deaf": False, "mute": False, "self_deaf": False,
                "self_mute": False, "self_video": False, "suppress": False,
            }],
        }

        guild = Guild(state=state, data=data)
        guild._populate_internal_cache(data)

        self.assertEqual(len(guild._cache_voice_states), 1)
        self.assertIn(111, guild._cache_voice_states)


class _MeBot(FakeBot):
    class _User:
        id = 4242

    user = _User()


class _MeState(FakeState):
    def __init__(self):
        self.cache = FakeCache()
        self.bot = _MeBot(self)


class TestPartialGuildMe(unittest.TestCase):
    """ Regression test: the fallback used the guild's own ID instead of the bot's user ID. """

    def test_falls_back_to_partial_member_of_the_bot(self) -> None:
        guild = PartialGuild(state=_MeState(), id=1)
        me = guild.me
        self.assertEqual(me.id, 4242)
        self.assertEqual(me.guild_id, 1)


class TestGuildRegion(unittest.TestCase):
    """ Regression test: a missing region used to become "" instead of None. """

    def test_missing_region_is_none(self) -> None:
        guild = Guild(state=FakeState(), data={"id": "1", "name": "g", "features": []})
        self.assertIsNone(guild.region)

    def test_present_region(self) -> None:
        guild = Guild(state=FakeState(), data={"id": "1", "name": "g", "features": [], "region": "europe"})
        self.assertEqual(guild.region, "europe")


class TestGuildRulesChannel(unittest.TestCase):
    def test_rules_channel_resolves_to_partial_channel(self) -> None:
        guild = Guild(state=FakeState(), data={"id": "1", "name": "g", "features": [], "rules_channel_id": "5"})
        self.assertEqual(guild.rules_channel_id, 5)
        self.assertEqual(guild.rules_channel.id, 5)

    def test_missing_rules_channel_is_none(self) -> None:
        guild = Guild(state=FakeState(), data={"id": "1", "name": "g", "features": []})
        self.assertIsNone(guild.rules_channel)


class TestGuildChannelPosition(unittest.TestCase):
    def test_to_dict_only_includes_set_fields(self) -> None:
        self.assertEqual(GuildChannelPosition(channel=1).to_dict(), {"id": "1"})

    def test_to_dict_full(self) -> None:
        pos = GuildChannelPosition(channel=1, position=3, parent_id=2, lock_permissions=True)
        self.assertEqual(
            pos.to_dict(),
            {"id": "1", "position": 3, "parent_id": "2", "lock_permissions": True}
        )

    def test_to_dict_parent_id_none_moves_out_of_category(self) -> None:
        pos = GuildChannelPosition(channel=1, parent_id=None)
        self.assertEqual(pos.to_dict(), {"id": "1", "parent_id": None})


class FakeResponse:
    status = 200

    def __init__(self, response):
        self.response = response


class _QueryState(FakeState):
    def __init__(self, response=None):
        super().__init__()
        self._response = response
        self.calls = []

    async def query(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        return FakeResponse(self._response)


class TestPartialGuildEndpoints(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_role_member_counts(self) -> None:
        state = _QueryState({"10": 1337, "11": 2})
        counts = await PartialGuild(state=state, id=1).fetch_role_member_counts()
        self.assertEqual(counts, {10: 1337, 11: 2})
        self.assertEqual(state.calls[0][1], "/guilds/1/roles/member-counts")

    async def test_search_messages_bools_survive_the_url(self) -> None:
        from yarl import URL

        state = _QueryState({"messages": [], "total_results": 0})
        search = PartialGuild(state=state, id=1).search_messages(pinned=True, mention_everyone=False, include_nsfw=True)
        self.assertEqual([m async for m in search], [])

        query = URL("https://x").with_query(state.calls[0][2]["params"]).query
        self.assertEqual((query["pinned"], query["mention_everyone"], query["include_nsfw"]), ("true", "false", "true"))

    async def test_fetch_vanity_url(self) -> None:
        state = _QueryState({"code": "abc", "uses": 12})
        vanity = await PartialGuild(state=state, id=1).fetch_vanity_url()
        self.assertEqual(vanity, GuildVanityURL(code="abc", uses=12))

    async def test_fetch_vanity_url_unset(self) -> None:
        state = _QueryState({"code": None, "uses": 0})
        vanity = await PartialGuild(state=state, id=1).fetch_vanity_url()
        self.assertIsNone(vanity.code)

    async def test_fetch_webhooks(self) -> None:
        state = _QueryState([{"id": "5", "type": 1, "name": "hook", "channel_id": "6", "guild_id": "1"}])
        webhooks = await PartialGuild(state=state, id=1).fetch_webhooks()
        self.assertIsInstance(webhooks[0], Webhook)
        self.assertEqual(webhooks[0].id, 5)
        self.assertEqual(state.calls[0][1], "/guilds/1/webhooks")

    async def test_fetch_soundboard_sounds_reads_items(self) -> None:
        state = _QueryState({"items": [{
            "name": "Yay", "sound_id": "7", "volume": 1, "emoji_id": None,
            "emoji_name": None, "guild_id": "1", "available": True
        }]})
        sounds = await PartialGuild(state=state, id=1).fetch_soundboard_sounds()
        self.assertEqual([s.id for s in sounds], [7])

    async def test_edit_channel_positions(self) -> None:
        state = _QueryState("")
        await PartialGuild(state=state, id=1).edit_channel_positions(
            GuildChannelPosition(channel=2, position=0),
            GuildChannelPosition(channel=3, parent_id=4, lock_permissions=True),
        )
        method, path, kwargs = state.calls[0]
        self.assertEqual((method, path), ("PATCH", "/guilds/1/channels"))
        self.assertEqual(kwargs["json"], [
            {"id": "2", "position": 0},
            {"id": "3", "parent_id": "4", "lock_permissions": True},
        ])

    async def test_edit_channel_positions_requires_input(self) -> None:
        with self.assertRaises(ValueError):
            await PartialGuild(state=_QueryState(), id=1).edit_channel_positions()



if __name__ == "__main__":
    unittest.main()
