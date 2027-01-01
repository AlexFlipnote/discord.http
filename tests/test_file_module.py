import asyncio
import io
import tempfile
import unittest

from pathlib import Path

from discord_http import File
from discord_http.utils import MultipartData


class TestFile(unittest.TestCase):
    def test_bytes_io_requires_filename(self) -> None:
        with self.assertRaises(ValueError):
            File(io.BytesIO(b"abc"))

    def test_bytes_io_roundtrip_and_reset(self) -> None:
        buffer = io.BytesIO(b"abcdef")
        file = File(buffer, filename="sample.bin")

        self.assertEqual(file.filename, "sample.bin")
        self.assertEqual(file.data.read(2), b"ab")
        file.reset()
        self.assertEqual(file.data.read(3), b"abc")

    def test_same_file_can_be_sent_twice(self) -> None:
        async def upload(file: File) -> bytes:
            multidata = MultipartData()
            multidata.attach("files[0]", file)
            return await multidata.as_bytes()

        buffer = io.BytesIO(b"skip:content")
        buffer.seek(5)
        file = File(buffer, filename="sample.bin")

        for _ in range(3):
            sent = asyncio.run(upload(file))
            self.assertIn(b"\r\n\r\ncontent\r\n", sent)

    def test_upload_leaves_the_file_open_for_a_retry(self) -> None:
        async def upload(data: File | io.BufferedReader) -> None:
            multidata = MultipartData()
            multidata.attach("files[0]", data)
            await multidata.close()

        for wrap in (File, lambda path: open(path, "rb")):
            file = wrap(__file__)
            self.addCleanup(file.close)
            asyncio.run(upload(file))

            stream = file.data if isinstance(file, File) else file
            self.assertFalse(stream.closed)

    def test_spoiler_prefix(self) -> None:
        file = File(io.BytesIO(b"abc"), filename="x.txt", spoiler=True)
        self.assertEqual(file.filename, "SPOILER_x.txt")

    def test_to_dict_includes_optional_metadata(self) -> None:
        file = File(
            io.BytesIO(b"abc"),
            filename="voice.ogg",
            title="Voice",
            description="Test",
            duration_secs=3,
            waveform="wave",
        )
        payload = file.to_dict(0)

        self.assertEqual(payload["id"], 0)
        self.assertEqual(payload["filename"], "voice.ogg")
        self.assertEqual(payload["title"], "Voice")
        self.assertEqual(payload["description"], "Test")
        self.assertEqual(payload["duration_secs"], 3)
        self.assertEqual(payload["waveform"], "wave")

    def test_path_input_opens_file(self) -> None:
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(b"hello")
            temp_path = Path(tmp.name)

        try:
            file = File(str(temp_path))
            self.assertEqual(file.filename, temp_path.name)
            self.assertEqual(file.data.read(), b"hello")
            file.close()
        finally:
            temp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
