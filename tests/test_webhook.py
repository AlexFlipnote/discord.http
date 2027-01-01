import io
import unittest

from types import SimpleNamespace

import orjson

from discord_http import AllowedMentions, File, PartialWebhook, View, Webhook

from _fake_client import FakeBot as FullFakeBot


class FakeState:
    pass


class FakeResponse:
    def __init__(self, response):
        self.response = response


class RecordingState:
    def __init__(self):
        self.calls = []

    async def query(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        return FakeResponse(None)


class FakeBot:
    _default_allowed_mentions = AllowedMentions()


def _payload_json(writer) -> dict:
    for part, *_ in writer._parts:
        if part.headers.get("Content-Type") == "application/json":
            return orjson.loads(part._value)
    raise AssertionError("payload_json not found")


class TestWebhookIdResolution(unittest.TestCase):
    """ Regression test (found via live testing, not review): Webhook.id used
    to prefer `application_id` over the webhook's own `id`. Discord always
    sets `application_id` to the creating bot's application ID on bot-created
    webhooks, so this silently pointed every send() call at the wrong URL
    (401 Invalid Webhook Token) for essentially every webhook a bot creates
    for itself. """

    def test_id_prefers_the_webhooks_own_id(self) -> None:
        webhook = Webhook(state=FakeState(), data={
            "id": "111", "application_id": "222",
            "channel_id": "1", "guild_id": "2", "name": "hook", "token": "tok",
        })
        self.assertEqual(webhook.id, 111)
        self.assertEqual(webhook.application_id, 222)

    def test_falls_back_to_application_id_when_id_missing(self) -> None:
        webhook = Webhook(state=FakeState(), data={
            "application_id": "222",
            "channel_id": "1", "guild_id": "2", "name": "hook", "token": "tok",
        })
        self.assertEqual(webhook.id, 222)


class TestWebhookSendForumThread(unittest.IsolatedAsyncioTestCase):
    async def test_thread_name_and_applied_tags(self) -> None:
        state = RecordingState()
        state.bot = FakeBot()
        webhook = PartialWebhook(state=state, id=1, token="tok")
        await webhook.send("hi", thread_name="post", applied_tags=[10, 11], wait=False)

        method, path, kwargs = state.calls[0]
        self.assertEqual(path, "/webhooks/1/tok")
        self.assertEqual(kwargs["params"], {})

        payload = _payload_json(kwargs["data"])
        self.assertEqual(payload["thread_name"], "post")
        self.assertEqual(payload["applied_tags"], ["10", "11"])

    async def test_query_params(self) -> None:
        state = RecordingState()
        state.bot = FakeBot()
        webhook = PartialWebhook(state=state, id=1, token="tok")
        await webhook.send("hi", thread_id=5, view=None, wait=False)

        kwargs = state.calls[0][2]
        self.assertEqual(kwargs["params"], {"thread_id": "5", "with_components": "true"})
        self.assertNotIn("thread_name", _payload_json(kwargs["data"]))



class MessageBot(FullFakeBot):
    application_id = 900
    _default_allowed_mentions = AllowedMentions.none()


class MessageState(RecordingState):
    """ Answers every request with a message, like Discord does. """

    cache = None

    def __init__(self):
        super().__init__()
        self.bot = MessageBot(self)

    async def query(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        return FakeResponse({
            "id": "10", "channel_id": "77", "type": 0, "content": "hi",
            "author": {"id": "7", "username": "hook", "discriminator": "0000", "avatar": None},
        })


class TestWebhookMessages(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.state = MessageState()
        self.webhook = PartialWebhook(state=self.state, id=7, token="tok")

    async def test_thread_is_remembered(self) -> None:
        msg = await self.webhook.send("hi", thread_id=5)
        self.assertEqual(msg.thread_id, 5)

        edited = await msg.edit(content="new")
        self.assertEqual(edited.thread_id, 5)
        await edited.delete()

        for method, path, kwargs in self.state.calls[1:]:
            self.assertIn(method, ("PATCH", "DELETE"))
            self.assertEqual(path, "/webhooks/7/tok/messages/10")
            self.assertEqual(kwargs["params"], {"thread_id": "5"})

    async def test_guild_survives_an_edit(self) -> None:
        self.state.cache = SimpleNamespace(get_guild=lambda _: None)
        webhook = Webhook(state=self.state, data={"id": "7", "type": 1, "token": "tok", "guild_id": "3"})
        msg = await webhook.send("hi")
        self.assertEqual(msg.guild_id, 3)
        self.assertEqual((await msg.edit(content="new")).guild_id, 3)

    async def test_created_thread_comes_from_the_response(self) -> None:
        msg = await self.webhook.send("hi", thread_name="post")
        self.assertEqual(msg.thread_id, 77)

    async def test_normal_channel_is_not_a_thread(self) -> None:
        msg = await self.webhook.send("hi")
        self.assertIsNone(msg.thread_id)
        await msg.edit(content="new")
        self.assertEqual(self.state.calls[1][2]["params"], {})
        self.assertEqual(self.state.calls[1][2]["json"], {"content": "new"})

    async def test_view_edit_asks_for_components(self) -> None:
        msg = await self.webhook.send("hi")
        await msg.edit(view=View())
        self.assertEqual(self.state.calls[1][2]["params"], {"with_components": "true"})

    async def test_interaction_message_sends_no_params(self) -> None:
        await PartialWebhook(state=self.state, id=900, token="tok").edit_message(10, view=View())
        self.assertEqual(self.state.calls[0][2]["params"], {})

    async def test_by_id(self) -> None:
        msg = await self.webhook.fetch_message(10, thread_id=5)
        self.assertEqual((msg.id, msg.thread_id), (10, 5))
        await self.webhook.edit_message(10, content="x")
        await self.webhook.delete_message(10, thread_id=5, reason="bye")

        self.assertEqual([c[:2] for c in self.state.calls], [
            (method, "/webhooks/7/tok/messages/10") for method in ("GET", "PATCH", "DELETE")
        ])
        self.assertEqual([c[2]["params"] for c in self.state.calls], [{"thread_id": "5"}, {}, {"thread_id": "5"}])
        self.assertTrue(all(c[2]["webhook"] for c in self.state.calls))

    async def test_without_token_raises(self) -> None:
        with self.assertRaises(ValueError):
            await PartialWebhook(state=self.state, id=7).fetch_message(10)

    async def test_allowed_mentions_none_uses_the_default(self) -> None:
        await self.webhook.edit_message(10, content="@everyone", allowed_mentions=None)
        self.assertEqual(self.state.calls[0][2]["json"]["allowed_mentions"], {"parse": []})

    async def test_files_match_their_attachment_ids(self) -> None:
        await self.webhook.send(files=[
            File(io.BytesIO(b"a"), "a.png", description="ALT"), File(io.BytesIO(b"b"), "b.png"),
        ])
        kwargs = self.state.calls[0][2]
        self.assertEqual(kwargs["headers"], {"Content-Type": kwargs["data"].content_type})

        dispositions = [part.headers["Content-Disposition"] for part, *_ in kwargs["data"]._parts]
        self.assertIn('name="files[0]"', dispositions[0].replace("%5B", "[").replace("%5D", "]"))
        self.assertIn('name="files[1]"', dispositions[1].replace("%5B", "[").replace("%5D", "]"))
        self.assertEqual(_payload_json(kwargs["data"])["attachments"], [
            {"id": 0, "filename": "a.png", "description": "ALT"}, {"id": 1, "filename": "b.png"},
        ])


if __name__ == "__main__":
    unittest.main()
