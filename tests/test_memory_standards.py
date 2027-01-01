""" Guards the memory conventions of the library, so new code can't quietly regress them. """

import enum
import importlib
import inspect
import pkgutil
import re
import unittest

from pathlib import Path
from unittest import mock

import discord_http

from discord_http.gateway import cache as cache_module
from discord_http.gateway.activity import Activity
from discord_http.gateway.flags import GatewayCacheFlags
from discord_http.gateway.parser import Parser
from discord_http.member import Member
from discord_http.user import User

from test_gateway_parser_cache import FakeBot, _guild_data, _member_data, _presence_data


# Long-lived or one-per-process objects, a __dict__ costs nothing meaningful here
DICT_ALLOWED = {
    "discord_http.backend.DiscordHTTP",
    "discord_http.client.Client",
    "discord_http.commands.Choice",
    "discord_http.commands.ChoiceMeta",
    "discord_http.commands.Cog",
    "discord_http.commands.Command",
    "discord_http.commands.Interaction",
    "discord_http.commands.Listener",
    "discord_http.commands.PartialCommand",
    "discord_http.commands.Range",
    "discord_http.commands.RangeMeta",
    "discord_http.commands.SubCommand",
    "discord_http.commands.SubGroup",
    "discord_http.commands._CommandMeta",
    "discord_http.gateway.client.GatewayClient",
    "discord_http.gateway.shard.Shard",
    "discord_http.guild._GuildLimits",
    "discord_http.http.DiscordAPI",
    "discord_http.http.HTTPSession",
    "discord_http.tasks.Loop",
    "discord_http.utils.CustomFormatter",
    "discord_http.utils.MultipartData",
    "discord_http.utils.ExponentialBackoff",
    # Voice objects live for a whole voice connection, at most a handful per guild
    "discord_http.voice.client.VoiceClient",
    "discord_http.voice.connection.VoiceConnection",
    "discord_http.voice.gateway_udp.VoiceUDPProtocol",
    "discord_http.voice.opus.Decoder",
    "discord_http.voice.opus.Encoder",
    "discord_http.voice.player.AudioPlayer",
    "discord_http.voice.player.AudioSource",
    "discord_http.voice.player.FFmpegOpusAudio",
    "discord_http.voice.player.FFmpegPCMAudio",
    "discord_http.voice.player.PCMAudio",
    "discord_http.voice.player.PCMVolumeTransformer",
    "discord_http.voice.player._FFmpegAudio",
    "discord_http.voice.receiver.VoiceReceiver",
    "discord_http.voice.sinks.AudioSink",
    "discord_http.voice.sinks.CallbackSink",
    "discord_http.voice.sinks.WaveSink",
    "discord_http.voice.socket.VoiceSocket",
}

# Slots that intentionally replace a lazy property from the partial base class
SHADOW_ALLOWED = {
    "discord_http.member.Member._user",
}


def _slots_of(cls: type) -> tuple[str, ...]:
    slots = cls.__dict__.get("__slots__", ())
    return (slots,) if isinstance(slots, str) else tuple(slots)


def _library_classes() -> list[type]:
    classes: dict[str, type] = {}

    for info in pkgutil.walk_packages(discord_http.__path__, "discord_http."):
        module = importlib.import_module(info.name)
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ != module.__name__:
                continue
            if issubclass(cls, (BaseException, enum.Enum)):
                continue
            if any(b.__name__ in ("TypedDict", "Protocol", "NamedTuple") for b in cls.__mro__):
                continue
            classes[f"{cls.__module__}.{cls.__qualname__}"] = cls

    return list(classes.values())


def _name(cls: type) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


class TestMemoryStandards(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.classes = _library_classes()

        root = Path(discord_http.__file__).parent
        source = "\n".join(p.read_text(encoding="utf-8") for p in root.rglob("*.py"))
        # Slot declarations themselves don't count as a use
        cls.source = re.sub(r"__slots__\s*=\s*\(.*?\)\n", "", source, flags=re.DOTALL)

    def test_no_instance_dict(self) -> None:
        offenders = sorted(
            _name(cls) for cls in self.classes
            if cls.__dictoffset__ != 0 and _name(cls) not in DICT_ALLOWED
        )
        self.assertEqual(
            offenders, [],
            "These classes get a __dict__, add __slots__ to them (and every base class) "
            "or add them to DICT_ALLOWED if they are long-lived singletons"
        )

    def test_dict_allowlist_is_not_stale(self) -> None:
        names = {_name(cls) for cls in self.classes if cls.__dictoffset__ != 0}
        self.assertEqual(sorted(DICT_ALLOWED - names), [], "Remove these from DICT_ALLOWED, they have slots now")

    def test_no_duplicate_slots(self) -> None:
        offenders = []
        for cls in self.classes:
            own = _slots_of(cls)
            if len(own) != len(set(own)):
                offenders.append(f"{_name(cls)} repeats a slot")
            for slot in own:
                for base in cls.__mro__[1:]:
                    if slot in _slots_of(base):
                        offenders.append(f"{_name(cls)}.{slot} is already a slot on {base.__qualname__}")

        self.assertEqual(offenders, [])

    def test_no_unused_slots(self) -> None:
        offenders = [
            f"{_name(cls)}.{slot}"
            for cls in self.classes
            for slot in _slots_of(cls)
            if not re.search(rf"\.{re.escape(slot)}\b|[\"']{re.escape(slot)}[\"']", self.source)
        ]
        self.assertEqual(offenders, [], "These slots are declared but never read or written")

    def test_slots_do_not_shadow_properties(self) -> None:
        offenders = [
            f"{_name(cls)}.{slot} shadows a property on {base.__qualname__}"
            for cls in self.classes
            for slot in _slots_of(cls)
            for base in cls.__mro__[1:]
            if isinstance(base.__dict__.get(slot), property)
            and f"{_name(cls)}.{slot}" not in SHADOW_ALLOWED
        ]
        self.assertEqual(offenders, [])


class TestCachedObjectsShareMemory(unittest.TestCase):
    """ Measured on 1000 guilds with 100k members, together these save about 15% of the heap. """

    def setUp(self) -> None:
        self.bot = FakeBot(cache_flags=(
            GatewayCacheFlags.guilds | GatewayCacheFlags.members | GatewayCacheFlags.presences |
            GatewayCacheFlags.channels | GatewayCacheFlags.roles | GatewayCacheFlags.voice_states
        ))
        self.parser = Parser(bot=self.bot)

    def _user(self, user_id: int, **data: object) -> User:
        return self.bot.cache._user_from_data({"id": str(user_id), "username": "u", **data})

    def test_identical_cosmetics_are_one_dict(self) -> None:
        def clan() -> dict:
            return {"identity_guild_id": "1", "tag": "ABC"}

        a, b = self._user(1, primary_guild=clan()), self._user(2, primary_guild=clan())
        self.assertIs(a._extra.primary_guild, b._extra.primary_guild)

        self._user(1, primary_guild=clan())
        self.assertIs(a._extra.primary_guild, b._extra.primary_guild)
        self.assertIsNot(self._user(3, primary_guild={"tag": "XYZ"})._extra.primary_guild, a._extra.primary_guild)

    def test_shared_pools_are_bounded(self) -> None:
        pool: dict = {}
        for i in range(cache_module._SHARED_POOL_MAX * 2 + 5):
            self.assertEqual(cache_module._share(pool, i, i), i)
            self.assertLessEqual(len(pool), cache_module._SHARED_POOL_MAX)

        cache = self.bot.cache
        with mock.patch.object(cache_module, "_SHARED_POOL_MAX", 3):
            for i in range(10):
                cache.intern_features([f"FEATURE_{i}"])
                cache.intern_activity_name(f"game {i}")
                self._user(i, primary_guild={"tag": str(i)})
        for name in ("feature", "activity_name", "cosmetic"):
            self.assertLessEqual(len(getattr(cache, f"_Cache__{name}_pool")), 3, name)

    def test_cache_keys_are_the_ids_of_the_objects(self) -> None:
        big = 175928847299117063  # Small ints are always shared, which would hide a copy
        (guild,) = self.parser.guild_create(_guild_data(
            guild_id=big,
            members=[_member_data(big + 1)],
            channels=[{"id": str(big + 2), "type": 0, "name": "c"}],
            voice_states=[{
                "user_id": str(big + 1), "channel_id": str(big + 2), "session_id": "s",
                "deaf": False, "mute": False, "self_deaf": False, "self_mute": False,
                "self_video": False, "suppress": False,
            }],
        ))
        for name in ("members", "channels", "roles", "voice_states"):
            cached = getattr(guild, f"_cache_{name}")
            self.assertEqual(len(cached), 1, name)
            for key, obj in cached.items():
                self.assertIs(key, obj.id, name)

    def test_presence_shares_the_ids_of_its_member(self) -> None:
        big = 175928847299117063
        for listeners in (set(), {"presence_update"}):
            self.bot.listeners = listeners
            (guild,) = self.parser.guild_create(_guild_data(guild_id=big, members=[_member_data(big + 1)]))
            self.parser.presence_update(_presence_data(user_id=big + 1, guild_id=big))
            member = guild._cache_members[big + 1]
            self.assertIs(member.presence.user_id, member.id)
            self.assertIs(member.presence.guild_id, member.guild_id)

    def test_activities_and_buttons_are_tuples(self) -> None:
        data = {"type": 0, "name": "x", "created_at": 1, "buttons": ["a"]}
        self.parser.guild_create(_guild_data(members=[_member_data(5)]))
        self.parser.presence_update(_presence_data(activities=[data]))
        presence = self.bot.cache.get_guild(1).get_member(5).presence
        self.assertIsInstance(presence._activities, tuple)
        self.assertIsInstance(presence.activities, list)
        self.assertIsInstance(presence.activities[0]._raw_buttons, tuple)
        self.assertEqual(presence.activities[0].buttons, ["a"])
        self.assertIs(Activity(state=self.bot.state, data={**data, "buttons": None})._raw_buttons, ())

    def test_rare_fields_live_in_extra(self) -> None:
        for cls, names in ((User, ("system", "verified", "discriminator")), (Member, ("pending", "_raw_permissions"))):
            for name in names:
                self.assertIsInstance(cls.__dict__[name], property, name)

        plain = self._user(1, discriminator="0", system=False)
        self.assertIsNone(plain._extra)
        self.assertEqual((plain.system, plain.verified, plain.discriminator), (False, False, None))

        rare = self._user(2, discriminator="1234", system=True, verified=True)
        self.assertEqual((rare.system, rare.verified, rare.discriminator), (True, True, "1234"))

        (guild,) = self.parser.guild_create(_guild_data(members=[
            _member_data(5), {**_member_data(6), "pending": True}
        ]))
        self.assertIsNone(guild._cache_members[5]._extra)
        self.assertFalse(guild._cache_members[5].pending)
        self.assertTrue(guild._cache_members[6].pending)


if __name__ == "__main__":
    unittest.main()
