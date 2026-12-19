"""Offline CLI regression tests for the multipart splitter."""

import pathlib
import subprocess
import sys
import tempfile
import unittest


SCRIPT = (
    pathlib.Path(__file__).resolve().parents[1]
    / "velma-detect-skill" / "scripts" / "split_redaction.py"
)
HEADERS = (
    "HTTP/1.1 200 OK\r\n"
    "Content-Type: multipart/form-data; boundary=demo\r\n\r\n"
)
BODY = (
    b'--demo\r\nContent-Disposition: form-data; name="metadata"\r\n\r\n{}\r\n'
    b'--demo\r\nContent-Disposition: form-data; name="audio"\r\n\r\n'
    b'test bytes\r\n--demo--\r\n'
)


class SplitRedactionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = pathlib.Path(directory.name)
        self.headers = root / "response headers.txt"
        self.body = root / "response body.bin"
        self.output = root / "output"
        self.headers.write_bytes(HEADERS.encode("ascii"))
        self.body.write_bytes(BODY)

    def run_splitter(self):
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(self.headers), str(self.body), str(self.output)],
            capture_output=True,
            text=True,
        )

    def assert_read_error(self, path):
        result = self.run_splitter()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(len(result.stderr.splitlines()), 1, result.stderr)
        prefix = "Cannot read %s: " % path
        self.assertTrue(result.stderr.startswith(prefix), result.stderr)
        self.assertTrue(result.stderr[len(prefix):].strip())
        self.assertFalse(self.output.exists())

    def test_missing_headers(self):
        self.headers.unlink()
        self.assert_read_error(self.headers)

    def test_missing_body(self):
        self.body.unlink()
        self.assert_read_error(self.body)

    def test_headers_path_is_a_directory(self):
        self.headers.unlink()
        self.headers.mkdir()
        self.assert_read_error(self.headers)

    def test_body_path_is_a_directory(self):
        self.body.unlink()
        self.body.mkdir()
        self.assert_read_error(self.body)

    def test_valid_multipart_response(self):
        result = self.run_splitter()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual((self.output / "metadata.json").read_bytes(), b"{}")
        self.assertEqual((self.output / "redacted.mp3").read_bytes(), b"test bytes")

    def test_http_error_response(self):
        self.headers.write_bytes(b"HTTP/1.1 429 Too Many Requests\r\n\r\n")
        self.body.write_bytes(b'{"detail": "Rate limit reached"}')
        result = self.run_splitter()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "HTTP 429: Rate limit reached\n")
        self.assertFalse(self.output.exists())
