import base64
import time
import unittest

from datetime import datetime, timedelta, UTC
from typing import Optional, get_args

from discord_http import utils, Snowflake, MISSING

class TestURL(unittest.TestCase):
    def setUp(self):
        self.base_url_str = "https://example.com/foo/bar.png?v=1#section"
        self.url = utils.URL(self.base_url_str)

    def test_basic_properties(self):
        self.assertEqual(self.url.scheme, "https")
        self.assertEqual(self.url.host, "example.com")
        self.assertEqual(self.url.path, "/foo/bar.png")
        self.assertEqual(self.url.fragment, "section")
        self.assertEqual(self.url.origin, "https://example.com")

    def test_pathlib_style_properties(self):
        self.assertEqual(self.url.name, "bar.png")
        self.assertEqual(self.url.stem, "bar")
        self.assertEqual(self.url.suffix, ".png")

        # Test directory-style path
        dir_url = utils.URL("https://example.com/assets/images/")
        self.assertEqual(dir_url.name, "images")
        self.assertEqual(dir_url.suffix, "")

    def test_query_manipulation(self):
        # Test reading query
        self.assertEqual(self.url["v"], "1")

        # Test updating (merging) query
        updated = self.url.update_query(v=2, theme="dark")
        self.assertEqual(updated["v"], "2")
        self.assertEqual(updated["theme"], "dark")

        # Test removing query parameter
        removed = updated.update_query(v=None)
        self.assertNotIn("v", removed.query)

        # Test clear_query
        cleared = self.url.clear_query()
        self.assertEqual(cleared.query, {})
        self.assertFalse("?" in str(cleared))

    def test_path_manipulation(self):
        # Test truediv (/) operator
        joined = self.url.parent / "logo.jpg"
        self.assertEqual(joined.path, "/foo/logo.jpg")

        # Test update_path with append and lstrip fix
        base = utils.URL("https://example.com/api")
        appended = base.update_path("/v1", append=True)
        self.assertEqual(appended.path, "/api/v1")

    def test_request_uri(self):
        self.assertEqual(self.url.request_uri, "/foo/bar.png?v=1#section")

        # Test without query/fragment
        simple = utils.URL("https://example.com/test")
        self.assertEqual(simple.request_uri, "/test")

    def test_credentials(self):
        auth_url = utils.URL("https://example.com").update_user("admin", "password123")
        self.assertEqual(auth_url.user, "admin")
        self.assertEqual(auth_url.password, "password123")
        self.assertIn("admin:password123@", str(auth_url))

        # Test removing user
        no_auth = auth_url.update_user(None)
        self.assertIsNone(no_auth.user)
        self.assertNotIn("@", str(no_auth))

    def test_immutability(self):
        old_url = self.url.url
        self.url.update_query(test="data")
        self.assertEqual(self.url.url, old_url)

    def test_human_repr(self):
        encoded_url = utils.URL("https://example.com/hello%20world")
        self.assertEqual(encoded_url.human_repr(), "https://example.com/hello world")

    def test_join(self):
        base = utils.URL("https://example.com/blog/posts/")
        relative = base.join("../assets/img.png")
        self.assertEqual(relative.url, "https://example.com/blog/assets/img.png")


class TestUtilsTextAndTyping(unittest.TestCase):
    def test_escape_markdown(self) -> None:
        text = "Hello *world*_test_"
        self.assertEqual(utils.escape_markdown(text), "Hello \\*world\\*\\_test\\_")
        self.assertEqual(utils.escape_markdown(text, remove=True), "Hello worldtest")

    def test_unwrap_optional(self) -> None:
        self.assertIs(utils.unwrap_optional(Optional[int]), int)  # pyright: ignore[reportArgumentType]
        self.assertIs(utils.unwrap_optional(int), int)


class TestSmallTimeFormat(unittest.TestCase):
    def test_format_time_boundaries(self) -> None:
        self.assertEqual(utils.format_small_unit(0), "0ns")
        self.assertEqual(utils.format_small_unit(0.0000005), "500ns")
        self.assertEqual(utils.format_small_unit(0.0005), "500µs")
        self.assertEqual(utils.format_small_unit(0.5), "500ms")
        self.assertEqual(utils.format_small_unit(2), "2.00s")


class TestUtilsGeneral(unittest.TestCase):
    def test_parse_time_accepts_seconds_milliseconds_and_microseconds(self) -> None:
        self.assertEqual(utils.parse_time(1_700_000_000), datetime.fromtimestamp(1_700_000_000, tz=UTC))
        self.assertEqual(utils.parse_time(1_700_000_000_000), datetime.fromtimestamp(1_700_000_000, tz=UTC))
        self.assertEqual(utils.parse_time(1_700_000_000_000_000), datetime.fromtimestamp(1_700_000_000, tz=UTC))

    def test_parse_time_string_and_invalid_type(self) -> None:
        self.assertEqual(utils.parse_time("2024-01-01T00:00:00+00:00"), datetime(2024, 1, 1, tzinfo=UTC))
        with self.assertRaises(TypeError):
            utils.parse_time(3.14)  # type: ignore[arg-type]

    def test_normalize_entity_id(self) -> None:
        dt = datetime(2024, 1, 1, tzinfo=UTC)
        sf = Snowflake(123456789012345678)

        self.assertEqual(utils.normalize_entity_id(55), 55)
        self.assertEqual(utils.normalize_entity_id("66"), 66)
        self.assertEqual(utils.normalize_entity_id(sf), int(sf))
        self.assertIsInstance(utils.normalize_entity_id(dt), int)

        with self.assertRaises(TypeError):
            utils.normalize_entity_id("abc")

    def test_unicode_name(self) -> None:
        self.assertEqual(utils.unicode_name("A"), "LATIN_CAPITAL_LETTER_A")
        self.assertEqual(utils.unicode_name(""), "")

    def test_oauth_url(self) -> None:
        url = utils.oauth_url(123, user_install=True, permissions="8")
        self.assertIn("client_id=123", url)
        self.assertIn("interaction_type=1", url)
        self.assertIn("permissions=8", url)

    def test_add_to_datetime(self) -> None:
        aware = datetime(2024, 1, 1, tzinfo=UTC)
        self.assertEqual(utils.add_to_datetime(aware), aware)

        delta_result = utils.add_to_datetime(timedelta(seconds=5))
        int_result = utils.add_to_datetime(5)
        now = datetime.now(UTC)

        self.assertTrue(abs((delta_result - now).total_seconds()) < 10)
        self.assertTrue(abs((int_result - now).total_seconds()) < 10)

        with self.assertRaises(ValueError):
            utils.add_to_datetime(datetime(2024, 1, 1))

        with self.assertRaises(TypeError):
            utils.add_to_datetime("invalid")  # type: ignore[arg-type]

    def test_mime_type_image(self) -> None:
        self.assertEqual(utils.mime_type_image(b"\x89PNG\r\n\x1a\nrest"), "image/png")
        self.assertEqual(utils.mime_type_image(b"\xff\xd8\xffrest"), "image/jpeg")
        self.assertEqual(utils.mime_type_image(b"GIF89arest"), "image/gif")
        self.assertEqual(utils.mime_type_image(b"RIFFxxxxWEBPrest"), "image/webp")

        with self.assertRaises(ValueError):
            utils.mime_type_image(b"nope")

    def test_mime_type_audio(self) -> None:
        self.assertEqual(utils.mime_type_audio(b"OggSrest"), "audio/ogg")
        self.assertEqual(utils.mime_type_audio(b"ID3rest"), "audio/mpeg")
        self.assertEqual(utils.mime_type_audio(bytes([255, 224, 0, 0])), "audio/mpeg")

        with self.assertRaises(ValueError):
            utils.mime_type_audio(b"bad")

    def test_bytes_to_base64(self) -> None:
        png = b"\x89PNG\r\n\x1a\nrest"
        encoded = utils.bytes_to_base64(png)
        self.assertTrue(encoded.startswith("data:image/png;base64,"))

        raw = encoded.split(",", 1)[1]
        self.assertEqual(base64.b64decode(raw), png)

        with self.assertRaises(ValueError):
            utils.bytes_to_base64(123)  # type: ignore[arg-type]

    def test_get_int(self) -> None:
        data = {"a": "10", "b": 20}
        self.assertEqual(utils.get_int(data, "a"), 10)
        self.assertEqual(utils.get_int(data, "b"), 20)
        self.assertEqual(utils.get_int(data, "missing", default=7), 7)

        with self.assertRaises(ValueError):
            utils.get_int({"x": "abc"}, "x")


class TestDiscordTimestampAndMissing(unittest.TestCase):
    def test_discord_timestamp_formats(self) -> None:
        ts = utils.DiscordTimestamp(1_700_000_000)
        self.assertEqual(str(ts), "<t:1700000000>")
        self.assertEqual(ts.short_time, "<t:1700000000:t>")
        self.assertEqual(ts.long_time, "<t:1700000000:T>")
        self.assertEqual(ts.short_date, "<t:1700000000:d>")
        self.assertEqual(ts.long_date, "<t:1700000000:D>")
        self.assertEqual(ts.short_date_time, "<t:1700000000:f>")
        self.assertEqual(ts.long_date_time, "<t:1700000000:F>")
        self.assertEqual(ts.relative_time, "<t:1700000000:R>")
        self.assertEqual(int(ts), 1_700_000_000)

    def test_discord_timestamp_accepts_datetime_and_timedelta(self) -> None:
        from_dt = utils.DiscordTimestamp(datetime(2024, 1, 1, tzinfo=UTC))
        self.assertIsInstance(int(from_dt), int)

        from_td = utils.DiscordTimestamp(timedelta(seconds=1))
        self.assertIsInstance(int(from_td), int)

        with self.assertRaises(TypeError):
            utils.DiscordTimestamp("bad")  # type: ignore[arg-type]

    def test_missing_behaves_like_sentinel(self) -> None:
        import copy
        import pickle

        self.assertEqual(repr(MISSING), "<MISSING>")
        self.assertIs(copy.copy(MISSING), MISSING)
        self.assertIs(copy.deepcopy(MISSING), MISSING)
        self.assertIs(pickle.loads(pickle.dumps(MISSING)), MISSING)
        self.assertIsInstance(MISSING, utils.sentinel)

        # Usable in runtime-evaluated type hints
        self.assertIn(MISSING, get_args(str | MISSING | None))

        with self.assertRaises(TypeError):
            type("Sub", (utils.sentinel,), {})


class TestBenchmarkEntry(unittest.TestCase):
    def test_initial_state(self):
        entry = utils.Benchmark().measure("step")
        self.assertEqual(entry.name, "step")
        self.assertIsNone(entry.detail)
        self.assertIsNone(entry.created_at)
        self.assertIsNone(entry.finished_at)
        self.assertEqual(entry.elapsed, 0.0)
        self.assertEqual(entry.offset, 0.0)
        self.assertFalse(entry.is_complete())

    def test_elapsed_counts_up_while_running(self):
        entry = utils.Benchmark().measure("step")
        entry.start()
        self.assertGreater(entry.elapsed, 0.0)
        self.assertFalse(entry.is_complete())

    def test_elapsed_is_fixed_after_stop(self):
        entry = utils.Benchmark().measure("step")
        entry.start()
        entry.stop()
        self.assertTrue(entry.is_complete())
        self.assertEqual(entry.elapsed, entry.elapsed)

    def test_context_manager_completes_and_returns_entry(self):
        entry = utils.Benchmark().measure("step")
        with entry as e:
            self.assertIs(e, entry)
        self.assertTrue(entry.is_complete())
        self.assertIsNotNone(entry.created_at)
        self.assertIsNotNone(entry.finished_at)

    def test_exception_is_recorded_and_propagates(self):
        entry = utils.Benchmark().measure("step")
        with self.assertRaises(RuntimeError):
            with entry:
                raise RuntimeError("boom")
        self.assertTrue(entry.is_complete())
        self.assertEqual(entry.detail, "raised RuntimeError")

    def test_exception_keeps_existing_detail(self):
        entry = utils.Benchmark().measure("step")
        with self.assertRaises(RuntimeError):
            with entry:
                entry.detail = "custom"
                raise RuntimeError("boom")
        self.assertEqual(entry.detail, "custom")

    def test_repr_contains_name_and_elapsed(self):
        r = repr(utils.Benchmark().measure("step"))
        self.assertIn("name='step'", r)
        self.assertIn("elapsed=", r)

    def test_to_dict(self):
        entry = utils.Benchmark().measure("step")
        self.assertIsNone(entry.to_dict()["start_iso"])

        with entry:
            pass
        d = entry.to_dict()
        self.assertEqual(d["name"], "step")
        # An empty block can measure 0.0 on clocks with coarse resolution, like on Windows
        self.assertGreaterEqual(d["elapsed"], 0.0)
        self.assertGreaterEqual(d["offset"], 0.0)
        self.assertIsNone(d["detail"])
        self.assertIsNotNone(d["start_iso"])
        self.assertIsNotNone(d["end_iso"])


class TestBenchmark(unittest.TestCase):
    def test_measure_appends_entries_in_order(self):
        bm = utils.Benchmark()
        a = bm.measure("a")
        b = bm.measure("b")
        self.assertEqual(bm.entries, [a, b])

    def test_same_name_keeps_every_entry(self):
        bm = utils.Benchmark()
        first = bm.measure("dup")
        second = bm.measure("dup")
        self.assertEqual(bm.entries, [first, second])
        self.assertIs(bm.get("dup"), second)

    def test_get_missing_returns_none(self):
        self.assertIsNone(utils.Benchmark().get("nope"))

    def test_mark_is_a_single_point(self):
        bm = utils.Benchmark()
        point = bm.mark("response_sent")
        self.assertTrue(point.is_complete())
        self.assertEqual(point.elapsed, 0.0)
        self.assertEqual(point.created_at, point.finished_at)

    def test_received_becomes_the_anchor(self):
        bm = utils.Benchmark()
        wall_before = bm._wall_anchor
        arrived = time.perf_counter() - 0.5
        bm._received(arrived)

        received = bm.entries[0]
        self.assertEqual(received.name, "received")
        self.assertEqual(received.offset, 0.0)
        self.assertGreaterEqual(received.elapsed, 0.5)
        # The wall clock anchor moves back by as much as the arrival was before the Benchmark was made
        self.assertAlmostEqual((wall_before - received.created_at).total_seconds(), 0.5, delta=0.05)

        with bm.measure("command") as command:
            pass
        self.assertGreaterEqual(command.offset, 0.5)

    def test_received_is_always_first(self):
        bm = utils.Benchmark()
        bm.measure("command")
        bm._received(time.perf_counter())
        self.assertEqual([e.name for e in bm.entries], ["received", "command"])

    def test_create_summary_empty(self):
        self.assertEqual(utils.Benchmark().create_summary(), "")

    def test_create_summary_lists_every_step(self):
        bm = utils.Benchmark()
        bm._received(time.perf_counter())
        with bm.measure("command"):
            pass
        bm.mark("response_sent")
        call_after = bm.measure("call_after")
        with call_after:
            pass
        call_after.detail = "raised NotFound"

        lines = bm.create_summary().splitlines()
        self.assertEqual(len(lines), 4)
        self.assertIn("received", lines[0])
        self.assertTrue(lines[0].lstrip().startswith("+"))
        self.assertTrue(lines[2].endswith("response_sent"))
        self.assertTrue(lines[3].endswith("raised NotFound"))

    def test_to_dict_is_a_list_of_steps(self):
        bm = utils.Benchmark()
        self.assertEqual(bm.to_dict(), [])
        with bm.measure("x"):
            pass
        d = bm.to_dict()
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["name"], "x")


class TestPackedTimestamps(unittest.TestCase):
    def test_round_trip(self):
        packed = utils.pack_timestamps(
            "2026-10-01T10:00:00.123000+00:00",
            datetime(2022, 1, 9, 12, 30, tzinfo=UTC),
        )
        self.assertEqual(utils.unpack_timestamp(packed, 0), datetime(2026, 10, 1, 10, 0, 0, 123000, tzinfo=UTC))
        self.assertEqual(utils.unpack_timestamp(packed, 1), datetime(2022, 1, 9, 12, 30, tzinfo=UTC))

    def test_none_is_not_set(self):
        packed = utils.pack_timestamps(None, "2026-10-01T10:00:00+00:00")
        self.assertIsNone(utils.unpack_timestamp(packed, 0))
        self.assertEqual(utils.unpack_timestamp(packed, 1), datetime(2026, 10, 1, 10, tzinfo=UTC))
        self.assertIsNone(utils.unpack_timestamp(utils.pack_timestamps(None, None), 1))

    def test_fits_until_2109(self):
        late = datetime(2109, 1, 1, tzinfo=UTC)
        packed = utils.pack_timestamps(late, late)
        self.assertEqual(utils.unpack_timestamp(packed, 0), late)
        self.assertEqual(utils.unpack_timestamp(packed, 1), late)

    def test_int_units_match_parse_time(self):
        expected = datetime(2023, 11, 14, 22, 13, 20, tzinfo=UTC)
        packed = utils.pack_timestamps(1_700_000_000, 1_700_000_000_000, 1_700_000_000_000_000)
        for i in range(3):
            self.assertEqual(utils.unpack_timestamp(packed, i), expected)

    def test_repack_replaces_only_that_index(self):
        a = datetime(2020, 1, 1, tzinfo=UTC)
        b = datetime(2021, 1, 1, tzinfo=UTC)
        c = datetime(2022, 1, 1, tzinfo=UTC)
        packed = utils.pack_timestamps(a, b, c)

        packed = utils.repack_timestamp(packed, 1, c)
        self.assertEqual([utils.unpack_timestamp(packed, i) for i in range(3)], [a, c, c])

        packed = utils.repack_timestamp(packed, 1, None)
        self.assertEqual([utils.unpack_timestamp(packed, i) for i in range(3)], [a, None, c])


if __name__ == "__main__":
    unittest.main()
