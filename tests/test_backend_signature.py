import asyncio
import logging
import time
import unittest

import orjson

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from unittest import mock

from discord_http import Client, IntegrationType, User
from tests.test_context import _payload


class TestRequestSignature(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.client = Client(token="a.b.c", logging_level=logging.CRITICAL)
        for task in self.client._background_tasks:
            task.cancel()

        backend = self.client.backend
        backend.verify_key = self.key.public_key()
        backend.router.add_post("/", backend._index_interactions_endpoint)
        self.backend = backend

        self.http = TestClient(TestServer(backend))
        await self.http.start_server()
        self.addAsyncCleanup(self.http.close)

    def _signed(self, interaction_id: str = "1", *, age: float = 0.0) -> tuple[bytes, dict]:
        body = orjson.dumps({
            "id": interaction_id, "type": 1, "application_id": "9", "version": 1, "token": "tok",
            "user": {"id": "5", "username": "discord", "discriminator": "0", "avatar": None},
        })
        timestamp = str(int(time.time() - age))
        return body, {
            "X-Signature-Ed25519": self.key.sign(timestamp.encode() + body).hex(),
            "X-Signature-Timestamp": timestamp,
        }

    async def _post(self, body: bytes, headers: dict) -> int:
        async with self.http.post("/", data=body, headers=headers) as response:
            return response.status

    async def test_valid_request_is_accepted_once(self) -> None:
        body, headers = self._signed()
        self.assertEqual(await self._post(body, headers), 200)
        self.assertEqual(await self._post(body, headers), 401)

    async def test_other_interactions_are_not_affected(self) -> None:
        self.assertEqual(await self._post(*self._signed("1")), 200)
        self.assertEqual(await self._post(*self._signed("2")), 200)

    async def test_old_request_is_refused(self) -> None:
        self.assertEqual(await self._post(*self._signed(age=3600)), 401)
        self.assertEqual(await self._post(*self._signed(age=-3600)), 401)

    async def test_stale_requests_warn_once(self) -> None:
        with self.assertLogs("discord_http.backend", level="WARNING") as logs:
            for i in range(3):
                await self._post(*self._signed(str(i), age=3600))
        self.assertEqual(len(logs.output), 1)
        self.assertIn("NTP", logs.output[0])

    async def test_drifting_clock_is_tolerated(self) -> None:
        self.assertEqual(await self._post(*self._signed("1", age=120)), 200)
        self.assertEqual(await self._post(*self._signed("2", age=-120)), 200)

    async def test_max_age_can_be_turned_off(self) -> None:
        self.backend.signature_max_age = None
        body, headers = self._signed(age=86400)
        self.assertEqual(await self._post(body, headers), 200)
        self.assertEqual(await self._post(body, headers), 200)

    async def test_tampered_body_is_refused(self) -> None:
        body, headers = self._signed()
        self.assertEqual(await self._post(body + b" ", headers), 401)

    async def test_malformed_headers_are_refused_without_reading_the_body(self) -> None:
        body, headers = self._signed()
        for bad in (
            {},
            {**headers, "X-Signature-Ed25519": "abcd"},
            {**headers, "X-Signature-Timestamp": "soon"},
            {**headers, "X-Signature-Timestamp": ""},
        ):
            with self.subTest(headers=bad):
                self.assertEqual(await self._post(body, bad), 401)

    async def test_seen_interactions_are_forgotten_once_expired(self) -> None:
        self.assertEqual(await self._post(*self._signed("1")), 200)
        self.assertIn(1, self.backend._seen_interactions)

        # As if the window it is remembered for had passed
        self.backend._seen_interactions_expiry[0] = (0.0, 1)
        self.assertEqual(await self._post(*self._signed("2")), 200)
        self.assertEqual(self.backend._seen_interactions, {2})


class _SignedTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.client = Client(token="a.b.c", logging_level=logging.CRITICAL)
        for task in self.client._background_tasks:
            task.cancel()

        self.backend = self.client.backend
        self.backend.verify_key = self.key.public_key()
        self.backend.router.add_post("/", self.backend._index_interactions_endpoint)
        self.backend.router.add_post("/events", self.backend._index_webhook_events_endpoint)

        self.http = TestClient(TestServer(self.backend))
        await self.http.start_server()
        self.addAsyncCleanup(self.http.close)

    def _sign(self, body: bytes, *, age: float = 0.0) -> dict:
        timestamp = str(int(time.time() - age))
        return {
            "X-Signature-Ed25519": self.key.sign(timestamp.encode() + body).hex(),
            "X-Signature-Timestamp": timestamp,
        }

    async def _post(self, path: str, body: bytes, **kwargs) -> int:
        async with self.http.post(path, data=body, headers=self._sign(body, **kwargs)) as response:
            return response.status


class TestBodyLimits(_SignedTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.backend.max_body_size = 1000
        self.junk = {"X-Signature-Ed25519": "0" * 128, "X-Signature-Timestamp": "1"}

    async def test_declared_size_is_refused_before_the_body_arrives(self) -> None:
        reader, writer = await asyncio.open_connection(self.http.host, self.http.port)
        self.addCleanup(writer.close)

        headers = "".join(f"{k}: {v}\r\n" for k, v in self.junk.items())
        writer.write(f"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 1001\r\n{headers}\r\n".encode())

        status = await asyncio.wait_for(reader.readline(), timeout=2)
        self.assertIn(b"413", status)

    async def test_chunked_body_is_counted(self) -> None:
        async def chunks():
            for _ in range(20):
                yield b"x" * 100

        with self.assertLogs("discord_http.backend", level="WARNING") as logs:
            for _ in range(2):
                async with self.http.post("/", data=chunks(), headers=self.junk) as response:
                    self.assertEqual(response.status, 413)

        self.assertEqual(len(logs.output), 1)
        self.assertIn("max_body_size", logs.output[0])

    async def test_other_paths_keep_the_application_limit(self) -> None:
        async def upload(request: web.Request) -> web.Response:
            return web.Response(text=str(len(await request.read())))

        # The router is frozen once the server runs, so this one gets its own
        client = Client(token="a.b.c", logging_level=logging.CRITICAL)
        for task in client._background_tasks:
            task.cancel()
        client.backend.max_body_size = 1000
        client.backend.router.add_post("/upload", upload)

        async with TestClient(TestServer(client.backend)) as http, http.post("/upload", data=b"x" * 5000) as response:
            self.assertEqual(await response.text(), "5000")

    async def test_stalled_body_times_out(self) -> None:
        reader, writer = await asyncio.open_connection(self.http.host, self.http.port)
        self.addCleanup(writer.close)

        headers = "".join(f"{k}: {v}\r\n" for k, v in self.junk.items())
        with mock.patch("discord_http.backend._BODY_READ_TIMEOUT", 0.05):
            writer.write(f"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 500\r\n{headers}\r\nabc".encode())
            status = await asyncio.wait_for(reader.readline(), timeout=2)

        self.assertIn(b"400", status)


class TestSlowInteractions(_SignedTest):
    """ Discord gives up without a word, so the log has to say it. """

    async def _run(self, data: dict) -> list[str]:
        body = orjson.dumps(data)
        with (
            mock.patch("discord_http.backend._INTERACTION_RESPONSE_TIMEOUT", 0.05),
            self.assertLogs("discord_http.backend", level="WARNING") as logs
        ):
            logging.getLogger("discord_http.backend").warning("something, or assertLogs complains")
            await self._post("/", body)
        return logs.output[1:]

    def _command(self) -> dict:
        return _payload(2, {
            "id": "1", "name": "settings", "type": 1,
            "options": [{"name": "language", "type": 1, "options": []}]
        })

    def _register(self, answer) -> None:
        group = self.client.group("settings")(lambda: None)

        @group.command("language")
        async def language(ctx):
            await asyncio.sleep(0.1)
            return answer(ctx)

    async def test_slow_command_is_named(self) -> None:
        self._register(lambda ctx: ctx.response.send_message("late"))
        logs = await self._run(self._command())
        self.assertEqual(len(logs), 1)
        self.assertIn("command settings language took", logs[0])
        self.assertIn("defer(call_after=", logs[0])

    async def test_empty_response_answered_on_its_own(self) -> None:
        self._register(lambda ctx: ctx.response.send_empty())
        self.assertEqual(await self._run(self._command()), [])

    async def test_fast_command_is_quiet(self) -> None:
        @self.client.command()
        async def ping(ctx):
            return ctx.response.send_message("Pong!")

        self.assertEqual(await self._run(_payload(2, {"id": "1", "name": "ping", "type": 1})), [])

    async def test_slow_component_is_named(self) -> None:
        @self.client.interaction("btn")
        async def on_btn(ctx):
            await asyncio.sleep(0.1)
            return ctx.response.defer()

        logs = await self._run(_payload(3, {"custom_id": "btn", "component_type": 2}))
        self.assertIn("interaction btn took", logs[0])


class TestWebhookEvents(_SignedTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.received: list[tuple] = []

        @self.client.listener()
        async def on_application_authorized(*args):
            self.received.append(args)

    def _authorized(self, timestamp: str = "2026-01-01T00:00:00") -> bytes:
        return orjson.dumps({
            "version": 1, "application_id": "9", "type": 1,
            "event": {
                "type": "APPLICATION_AUTHORIZED", "timestamp": timestamp,
                "data": {
                    "integration_type": 1, "scopes": ["applications.commands"],
                    "user": {"id": "5", "username": "discord", "discriminator": "0", "avatar": None},
                }
            }
        })

    async def _send(self, body: bytes, **kwargs) -> int:
        status = await self._post("/events", body, **kwargs)
        await asyncio.sleep(0)
        return status

    async def test_authorized_argument_order(self) -> None:
        self.assertEqual(await self._send(self._authorized()), 204)

        # Working bots depend on this order, the docs were the ones that had it wrong
        ((scopes, user, guild, integration_type),) = self.received
        self.assertEqual(scopes, ["applications.commands"])
        self.assertIsInstance(user, User)
        self.assertEqual(user.id, 5)
        self.assertIsNone(guild)
        self.assertEqual(integration_type, IntegrationType.user)

    async def test_retry_is_acknowledged_but_dispatched_once(self) -> None:
        body = self._authorized()
        self.assertEqual(await self._send(body), 204)
        self.assertEqual(await self._send(body, age=60), 204)
        self.assertEqual(len(self.received), 1)

        self.assertEqual(await self._send(self._authorized("2026-01-01T00:00:01")), 204)
        self.assertEqual(len(self.received), 2)

    async def test_digests_are_forgotten_once_expired(self) -> None:
        await self._send(self._authorized())
        for digest in self.backend._seen_webhook_events:
            self.backend._seen_webhook_events[digest] = 0.0

        await self._send(self._authorized("2026-01-01T00:00:01"))
        self.assertEqual(len(self.backend._seen_webhook_events), 1)

    async def test_forged_event_is_not_remembered(self) -> None:
        body = self._authorized()
        async with self.http.post("/events", data=body, headers=self._sign(b"other")) as response:
            self.assertEqual(response.status, 401)
        self.assertEqual(await self._send(body), 204)
        self.assertEqual(len(self.received), 1)

    async def test_json_that_is_not_an_object(self) -> None:
        for body in (b"[]", b"null", b'"hi"'):
            with self.subTest(body=body):
                self.assertEqual(await self._send(body), 400)


if __name__ == "__main__":
    unittest.main()
