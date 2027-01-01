"""
Runs the examples, the README and the docs, so they can't quietly stop working.

Nothing connects to Discord, `Client.start` and `Client.offline_run` are replaced with something that does nothing.
"""

import asyncio
import contextlib
import io
import re
import textwrap
import unittest

from pathlib import Path
from unittest import mock

from discord_http import Client

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = sorted((ROOT / "examples").glob("*.py"))
DOCS = sorted((ROOT / "docs" / "pages").glob("*.rst"))


def readme_snippets() -> list[tuple[str, str]]:
    """ Every Python snippet in the README, by its docs marker. """
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    return re.findall(r"^```py(?:thon)?(?: <!-- DOCS: (\w+) -->)?\n(.*?)^```", text, re.DOTALL | re.MULTILINE)


def docs_snippets() -> list[tuple[str, str]]:
    """ The complete bots in the docs, anything with a `...` in it is only a fragment. """
    found = []
    for path in DOCS:
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"^( *)\.\. code-block:: python\n\n((?:\1 +.*\n|\n)+)", text, re.MULTILINE):
            code = textwrap.dedent(match[2])
            if re.search(r"^from discord_http import .*\bClient\b", code, re.MULTILINE) and "..." not in code:
                line = text.count("\n", 0, match.start()) + 1
                found.append((f"{path.name}:{line}", code))
    return found


class TestExamples(unittest.TestCase):
    def setUp(self):
        self.clients: list[Client] = []
        self.booted: list[Client] = []
        original_init = Client.__init__

        def init(client: Client, *args, **kwargs) -> None:
            original_init(client, *args, **kwargs)
            self.clients.append(client)

        def boot(client: Client, *_args, **_kwargs) -> None:
            self.booted.append(client)

        for name, replacement in (("__init__", init), ("start", boot), ("offline_run", boot)):
            patcher = mock.patch.object(Client, name, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.addCleanup(self._close_loops)

    def _close_loops(self) -> None:
        for client in self.clients:
            # The client starts a cleanup task as soon as it is made
            tasks = asyncio.all_tasks(client.loop)
            for task in tasks:
                task.cancel()
            client.loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))
            client.loop.close()

        self.clients.clear()
        self.booted.clear()
        asyncio.set_event_loop(None)

    def run_code(self, code: str, name: str) -> dict:
        """ Runs the code like a script, and builds what a bot would sync to Discord. """
        self._close_loops()
        scope = {"__name__": "__main__"}

        with contextlib.redirect_stdout(io.StringIO()), self.assertNoLogs("discord_http", level="WARNING"):
            exec(compile(code, name, "exec"), scope)

        for client in self.clients:
            for cmd in client.commands.values():
                self.assertEqual(cmd.to_dict()["name"], cmd.name)

        return scope

    def test_examples(self):
        self.assertTrue(EXAMPLES)
        for path in EXAMPLES:
            with self.subTest(path.name):
                self.run_code(path.read_text(encoding="utf-8"), str(path))
                self.assertEqual(len(self.booted), 1, "the example never starts its client")

    def test_readme(self):
        snippets = readme_snippets()
        self.assertEqual(len(snippets), 4)
        for name, code in snippets:
            with self.subTest(name):
                self.run_code(code, f"README.md:{name}")
                self.assertEqual(len(self.booted), 1, "the snippet never starts its client")

    def test_docs(self):
        snippets = docs_snippets()
        # If this drops, the pattern above stopped finding them
        self.assertGreaterEqual(len(snippets), 10)
        for name, code in snippets:
            with self.subTest(name):
                self.run_code(code, name)

    def test_loop_example_starts_its_loop(self):
        path = ROOT / "examples" / "loop_example.py"
        scope = self.run_code(path.read_text(encoding="utf-8"), str(path))
        client, loop = self.booted[0], scope["test_loop"]

        async def boot() -> None:
            await client.setup_hook()
            self.assertTrue(loop.is_running())

            loop.cancel()
            await asyncio.gather(loop.fetch_task(), return_exceptions=True)

        client.loop.run_until_complete(boot())


if __name__ == "__main__":
    unittest.main()
