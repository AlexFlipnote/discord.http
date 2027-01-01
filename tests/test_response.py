import io
import unittest

from email.parser import BytesParser
from email.policy import HTTP
from types import SimpleNamespace

import orjson

from discord_http import AllowedMentions, Attachment, Embed, File, MessageFlags, SharedClientTheme, Snowflake, View
from discord_http.enums import ResponseType
from discord_http.response import (
    AutocompleteResponse, DeferResponse, EmptyResponse,
    MessageResponse, ModalResponse,
)
from discord_http.view import Modal


class _Sink:
    """ Collects what aiohttp would have sent over the wire. """

    def __init__(self):
        self.body = bytearray()

    async def write(self, chunk: bytes) -> None:
        self.body += chunk


async def _parse_multipart(writer, content_type: str) -> dict[str, bytes]:
    sink = _Sink()
    await writer.write(sink)
    message = BytesParser(policy=HTTP).parsebytes(
        f"Content-Type: {content_type}\r\n\r\n".encode() + bytes(sink.body)
    )
    return {
        part.get_param("name", header="Content-Disposition"): part.get_payload(decode=True)
        for part in message.iter_parts()
    }


def _attachment(id_: int = 99) -> Attachment:
    return Attachment(state=SimpleNamespace(), data={  # type: ignore[arg-type]
        "id": str(id_), "filename": "old.png", "size": 1, "url": "https://x", "proxy_url": "https://x",
    })


class TestMultipartBoundary(unittest.IsolatedAsyncioTestCase):
    async def test_file_cannot_inject_its_own_payload(self) -> None:
        evil = (
            "x\r\n-----------------discord.http\r\n"
            'Content-Disposition: form-data; name="payload_json"\r\n\r\n'
            '{"content": "@everyone pwned"}\r\n'
            "-----------------discord.http--\r\n"
        ).encode()
        response = MessageResponse("safe", file=File(io.BytesIO(evil), "a.txt"), allowed_mentions=AllowedMentions.none())

        parts = await _parse_multipart(response.to_multipart(is_request=True), response.content_type)
        self.assertEqual(parts["files[0]"], evil)
        self.assertEqual(orjson.loads(parts["payload_json"])["content"], "safe")

    def test_boundary_is_random_but_stable_per_response(self) -> None:
        for make in (
            lambda: MessageResponse("a"), DeferResponse, lambda: AutocompleteResponse({}),
            lambda: ModalResponse(Modal(title="t", custom_id="m")),
        ):
            response = make()
            self.assertEqual(response.to_multipart().content_type, response.content_type)
            self.assertEqual(response.to_multipart().content_type, response.content_type)
            self.assertNotEqual(response.content_type, make().content_type)


class TestMessageResponseFlags(unittest.TestCase):
    def test_flags_are_left_out_unless_given(self) -> None:
        self.assertNotIn("flags", MessageResponse("x").to_dict(is_request=True))
        self.assertNotIn("flags", MessageResponse("x", flags=None).to_dict(is_request=True))

    def test_explicit_zero_is_sent(self) -> None:
        payload = MessageResponse("x", flags=MessageFlags(0)).to_dict(is_request=True)
        self.assertEqual(payload["flags"], 0)

    def test_flags_changed_after_creation_are_sent(self) -> None:
        response = MessageResponse("x")
        response.flags |= MessageFlags.suppress_embeds
        self.assertEqual(response.to_dict(is_request=True)["flags"], int(MessageFlags.suppress_embeds))

    def test_ephemeral_is_sent(self) -> None:
        payload = MessageResponse("x", ephemeral=True).to_dict(is_request=True)
        self.assertEqual(payload["flags"], int(MessageFlags.ephemeral))


class TestMessageResponseComponentsV2(unittest.IsolatedAsyncioTestCase):
    async def test_v2_view_adds_the_flag(self) -> None:
        response = MessageResponse(view=View("hello"), ephemeral=True)
        self.assertEqual(
            response.to_dict(is_request=True)["flags"],
            int(MessageFlags.is_components_v2 | MessageFlags.ephemeral)
        )

    async def test_classic_view_does_not(self) -> None:
        from discord_http import Button

        self.assertNotIn("flags", MessageResponse("x", view=View(Button(label="a"))).to_dict(is_request=True))
        self.assertNotIn("flags", MessageResponse("x", view=None).to_dict(is_request=True))

    async def test_v2_with_content_or_embeds_raises(self) -> None:
        with self.assertRaises(ValueError):
            MessageResponse("x", view=View("hello"))
        with self.assertRaises(ValueError):
            MessageResponse(embed=Embed(title="x"), view=View("hello"))

        payload = MessageResponse(None, embeds=[], poll=None, view=View("hello")).to_dict(is_request=True)
        self.assertIsNone(payload["content"])
        self.assertIsNone(payload["poll"])
        self.assertEqual(payload["embeds"], [])


class TestMessageResponseNoneValues(unittest.TestCase):
    def test_none_does_not_crash(self) -> None:
        payload = MessageResponse(
            "x", poll=None, message_reference=None, allowed_mentions=None
        ).to_dict(is_request=True)
        self.assertEqual(payload, {"content": "x", "poll": None})


class TestMessageResponseAttachments(unittest.TestCase):
    def _file(self, name: str = "a.png", **kwargs) -> File:
        return File(io.BytesIO(b"x"), name, **kwargs)

    def test_existing_attachments_are_kept(self) -> None:
        response = MessageResponse(attachments=[_attachment(99), self._file(), Snowflake(id=5), self._file("b.png")])
        self.assertEqual(response.to_dict(is_request=True)["attachments"], [
            {"id": "99"}, {"id": 0, "filename": "a.png"}, {"id": "5"}, {"id": 1, "filename": "b.png"},
        ])
        self.assertEqual([f.filename for f in response.files], ["a.png", "b.png"])

    def test_only_existing_attachments_is_plain_json(self) -> None:
        kwargs = MessageResponse(attachments=(_attachment(99),)).to_request()
        self.assertEqual(kwargs, {"json": {"attachments": [{"id": "99"}]}})

    def test_other_types_raise(self) -> None:
        with self.assertRaises(TypeError):
            MessageResponse(attachments=["cat.png"])  # type: ignore[list-item]

    def test_file_metadata_is_sent(self) -> None:
        expected = [{
            "id": 0, "filename": "a.png", "title": "T", "description": "ALT", "duration_secs": 3, "waveform": "AAA",
        }]
        options = {"title": "T", "description": "ALT", "duration_secs": 3, "waveform": "AAA"}
        for kwargs in ({"file": self._file(**options)}, {"files": [self._file(**options)]}):
            payload = MessageResponse("hi", **kwargs).to_dict(is_request=True)
            self.assertEqual(payload["attachments"], expected)

    def test_files_on_an_update_do_not_replace_attachments(self) -> None:
        response = MessageResponse(file=self._file(), type=ResponseType.update_message)
        self.assertNotIn("attachments", response.to_dict()["data"])


class TestMessageResponseMutualExclusion(unittest.TestCase):
    def test_file_and_files_together_raises(self) -> None:
        with self.assertRaises(TypeError):
            MessageResponse(file=object(), files=[object()])  # type: ignore[arg-type]

    def test_embed_and_embeds_together_raises(self) -> None:
        with self.assertRaises(TypeError):
            MessageResponse(embed=Embed(), embeds=[Embed()])

    def test_attachment_and_attachments_together_raises(self) -> None:
        with self.assertRaises(TypeError):
            MessageResponse(attachment=object(), attachments=[object()])  # type: ignore[arg-type]


class TestMessageResponseEphemeralFlag(unittest.TestCase):
    def test_ephemeral_true_sets_the_flag(self) -> None:
        response = MessageResponse(ephemeral=True)
        self.assertIn(MessageFlags.ephemeral, response.flags)

    def test_ephemeral_false_leaves_flags_untouched(self) -> None:
        response = MessageResponse(ephemeral=False, flags=MessageFlags(0))
        self.assertNotIn(MessageFlags.ephemeral, response.flags)

    def test_ephemeral_true_combines_with_explicit_flags(self) -> None:
        response = MessageResponse(ephemeral=True, flags=MessageFlags.suppress_embeds)
        self.assertIn(MessageFlags.ephemeral, response.flags)
        self.assertIn(MessageFlags.suppress_embeds, response.flags)


class TestMessageResponseViewDefaulting(unittest.IsolatedAsyncioTestCase):
    # View() subclasses InteractionStorage, which requires a running event loop.

    async def test_view_none_becomes_an_empty_view(self) -> None:
        response = MessageResponse(view=None)
        self.assertEqual(response.view.items, [])

    async def test_view_missing_is_left_as_missing(self) -> None:
        from discord_http.utils import MISSING
        response = MessageResponse()
        self.assertIs(response.view, MISSING)


class TestMessageResponseToDictBranching(unittest.TestCase):
    def test_is_request_true_returns_unwrapped_output(self) -> None:
        response = MessageResponse(content="hi")
        payload = response.to_dict(is_request=True)
        self.assertNotIn("type", payload)
        self.assertNotIn("data", payload)
        self.assertEqual(payload["content"], "hi")

    def test_is_request_false_wraps_in_type_and_data(self) -> None:
        response = MessageResponse(content="hi")
        payload = response.to_dict(is_request=False)
        self.assertEqual(payload["type"], int(response.type))
        self.assertEqual(payload["data"]["content"], "hi")

    def test_none_content_is_preserved_as_none_not_stringified(self) -> None:
        response = MessageResponse(content=None)
        payload = response.to_dict(is_request=True)
        self.assertIsNone(payload["content"])

    def test_missing_content_is_omitted(self) -> None:
        response = MessageResponse()
        payload = response.to_dict(is_request=True)
        self.assertNotIn("content", payload)

    def test_embeds_filters_out_non_embed_entries(self) -> None:
        response = MessageResponse(embeds=[Embed(title="a"), None])  # type: ignore[list-item]
        payload = response.to_dict(is_request=True)
        self.assertEqual(len(payload["embeds"]), 1)

    def test_attachments_none_results_in_empty_list(self) -> None:
        response = MessageResponse(attachments=None)
        payload = response.to_dict(is_request=True)
        self.assertEqual(payload["attachments"], [])


class TestMessageResponseNewFields(unittest.TestCase):
    def test_sticker_ids_are_stringified(self) -> None:
        payload = MessageResponse(stickers=[1, 2]).to_dict(is_request=True)
        self.assertEqual(payload["sticker_ids"], ["1", "2"])

    def test_more_than_3_stickers_raises(self) -> None:
        with self.assertRaises(ValueError):
            MessageResponse(stickers=[1, 2, 3, 4])

    def test_enforce_nonce_requires_nonce(self) -> None:
        payload = MessageResponse(enforce_nonce=True).to_dict(is_request=True)
        self.assertNotIn("nonce", payload)
        self.assertNotIn("enforce_nonce", payload)

        payload = MessageResponse(nonce="abc", enforce_nonce=True).to_dict(is_request=True)
        self.assertEqual(payload["nonce"], "abc")
        self.assertTrue(payload["enforce_nonce"])

    def test_nonce_over_25_characters_raises(self) -> None:
        with self.assertRaises(ValueError):
            MessageResponse(nonce="x" * 26)

    def test_shared_client_theme(self) -> None:
        theme = SharedClientTheme(colors=["5865F2", 0x7258F2], gradient_angle=90, base_mix=58, base_theme=1)
        payload = MessageResponse(shared_client_theme=theme).to_dict(is_request=True)
        self.assertEqual(payload["shared_client_theme"], {
            "colors": ["5865F2", "7258F2"], "gradient_angle": 90,
            "base_mix": 58, "base_theme": 1,
        })

    def test_shared_client_theme_validation(self) -> None:
        with self.assertRaises(ValueError):
            SharedClientTheme(colors=[0] * 6)
        with self.assertRaises(ValueError):
            SharedClientTheme(colors=[0], gradient_angle=361)
        with self.assertRaises(ValueError):
            SharedClientTheme(colors=[0], base_mix=101)

    def test_spoiler_file_sets_is_spoiler(self) -> None:
        file = File(io.BytesIO(b"x"), "a.png", spoiler=True)
        payload = MessageResponse(attachments=[file]).to_dict(is_request=True)
        self.assertTrue(payload["attachments"][0]["is_spoiler"])
        self.assertEqual(payload["attachments"][0]["filename"], "SPOILER_a.png")


class TestMessageResponseToRequest(unittest.TestCase):
    def test_without_files_sends_plain_json(self) -> None:
        # Multipart is only worth its cost when there are files to upload
        response = MessageResponse(content="hello", embed=Embed(title="t"))
        kwargs = response.to_request()
        self.assertEqual(set(kwargs), {"json"})
        self.assertEqual(kwargs["json"], response.to_dict(is_request=True))

    def test_cleared_files_still_send_plain_json(self) -> None:
        kwargs = MessageResponse(content="hello", files=None).to_request()
        self.assertEqual(set(kwargs), {"json"})

    def test_with_files_sends_multipart(self) -> None:
        response = MessageResponse(content="hello", file=File(io.BytesIO(b"x"), "a.png"))
        kwargs = response.to_request()
        self.assertEqual(set(kwargs), {"data", "headers"})
        self.assertEqual(kwargs["headers"], {"Content-Type": response.content_type})


class TestAutocompleteResponseTruncation(unittest.TestCase):
    def test_truncates_to_25_choices(self) -> None:
        choices = {str(i): str(i) for i in range(30)}
        response = AutocompleteResponse(choices)
        payload = response.to_dict()
        self.assertEqual(len(payload["data"]["choices"]), 25)

    def test_choice_key_value_mapping(self) -> None:
        response = AutocompleteResponse({"internal": "Shown To User"})
        payload = response.to_dict()
        self.assertEqual(payload["data"]["choices"][0], {
            "name": "Shown To User", "value": "internal",
        })

    def test_type_is_autocomplete_result(self) -> None:
        response = AutocompleteResponse({})
        payload = response.to_dict()
        self.assertEqual(payload["type"], int(ResponseType.application_command_autocomplete_result))


class TestDeferResponse(unittest.TestCase):
    def test_thinking_true_uses_deferred_channel_message_with_source(self) -> None:
        response = DeferResponse(thinking=True)
        payload = response.to_dict()
        self.assertEqual(payload["type"], int(ResponseType.deferred_channel_message_with_source))

    def test_thinking_false_uses_deferred_update_message(self) -> None:
        response = DeferResponse(thinking=False)
        payload = response.to_dict()
        self.assertEqual(payload["type"], int(ResponseType.deferred_update_message))

    def test_ephemeral_sets_the_flag(self) -> None:
        response = DeferResponse(ephemeral=True)
        self.assertIn(MessageFlags.ephemeral, response.flags)
        payload = response.to_dict()
        self.assertEqual(payload["data"]["flags"], int(MessageFlags.ephemeral))


class TestEmptyResponse(unittest.TestCase):
    def test_to_dict_is_empty(self) -> None:
        self.assertEqual(EmptyResponse().to_dict(), {})

    def test_to_multipart_is_empty_bytes(self) -> None:
        self.assertEqual(EmptyResponse().to_multipart(), b"")


class TestModalResponse(unittest.IsolatedAsyncioTestCase):
    # Modal subclasses InteractionStorage, which requires a running event loop.

    async def test_to_dict_wraps_modal_data(self) -> None:
        modal = Modal(title="t", custom_id="m")
        response = ModalResponse(modal)
        payload = response.to_dict()
        self.assertEqual(payload["type"], int(ResponseType.modal))
        self.assertEqual(payload["data"]["title"], "t")


if __name__ == "__main__":
    unittest.main()
