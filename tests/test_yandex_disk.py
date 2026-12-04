from contextlib import asynccontextmanager
import hashlib
import io
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uvyazka import yandex_disk


class CloudReaderTests(unittest.IsolatedAsyncioTestCase):
    async def test_folder_continuation_does_not_repeat_parameters_or_expose_urls(self):
        response = {
            "type": "dir", "path": "disk:/Synthetic", "file": "private",
            "_embedded": {
                "items": [{"path": "disk:/Synthetic/example.txt", "sha256": "hash", "file": "signed"}],
                "total": 2, "next_cursor": "next",
            },
        }
        with (
            patch.object(yandex_disk, "_disk_session", self.session),
            patch.object(yandex_disk, "_call", AsyncMock(return_value=response)) as call,
        ):
            result = await yandex_disk.list_folder("disk:/Synthetic", limit=1)
            self.assertEqual(call.await_args.args[2], {"path": "disk:/Synthetic", "limit": 1})
            self.assertEqual(result["next_cursor"], "next")
            self.assertNotIn("file", result["folder"])
            self.assertNotIn("file", result["items"][0])
            await yandex_disk.list_folder(cursor=result["next_cursor"])
            self.assertEqual(call.await_args.args[2], {"cursor": "next"})

    @asynccontextmanager
    async def session(self):
        yield object()

    async def test_read_checks_cloud_hash_and_resumes_inside_a_long_evidence_block(self):
        long_line = "a" * (yandex_disk.TEXT_BUDGET + 2)
        path = "disk:/Synthetic/notes.txt"
        data = (long_line + "\nSecond line\n").encode()
        sha256 = hashlib.sha256(data).hexdigest()
        replies = {"disk.get_item": {"type": "file", "path": path, "sha256": sha256, "size": len(data)},
                   "disk.get_download_url": {"method": "GET", "href": "https://downloader.disk.yandex.ru/synthetic"}}
        with (
            patch.object(yandex_disk, "_disk_session", self.session),
            patch.object(yandex_disk, "_call", AsyncMock(side_effect=lambda _, tool, args: replies[tool])) as call,
            patch.object(yandex_disk, "_read_bytes", Mock(side_effect=lambda *_: io.BytesIO(data))) as content,
        ):
            first = await yandex_disk.read_file(path)
            self.assertEqual(first["source"]["sha256"], sha256)
            self.assertEqual(first["blocks"][0]["text"] + "aa", long_line)
            self.assertEqual(first["next"]["offset"], 0)
            second = await yandex_disk.read_file(path, **first["next"])
            self.assertEqual([block["text"] for block in second["blocks"]], ["aa", "Second line"])
            self.assertIsNone(second["next"])
            with self.assertRaisesRegex(yandex_disk.DiskError, "changed"):
                await yandex_disk.read_file(path, expected_sha256="0" * 64)
            self.assertEqual(call.await_args.args[1], "disk.get_item")
            self.assertEqual(content.call_count, 2)
            content.side_effect = lambda *_: io.BytesIO(b"x" * len(data))
            with self.assertRaisesRegex(yandex_disk.DiskError, "differ"):
                await yandex_disk.read_file(path)

    async def test_download_rejects_non_disk_host(self):
        with self.assertRaisesRegex(yandex_disk.DiskError, "outside"):
            yandex_disk._read_bytes("https://disk.yandex.ru.example.org/file", 1)


if __name__ == "__main__":
    unittest.main()
