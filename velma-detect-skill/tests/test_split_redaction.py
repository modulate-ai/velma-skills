"""Offline checks for splitting curl header and body files."""

import importlib.util
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "split_redaction.py"
spec = importlib.util.spec_from_file_location("split_redaction", SCRIPT)
splitter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(splitter)

HEADERS = (b"HTTP/1.1 200 OK\r\n"
           b'Content-Type: multipart/mixed; boundary="sample"\r\n\r\n')
METADATA = b'{ "redactions": [] }\n'
AUDIO = b"\xff\xfb\x00\x80\r\n\x00\xfe\r\n"


def multipart(include_audio=True):
    parts = [("metadata", "application/json", METADATA)]
    if include_audio:
        parts.append(("audio", "audio/mpeg", AUDIO))
    body = bytearray()
    for name, kind, payload in parts:
        body.extend(b"--sample\r\n")
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n'.encode())
        body.extend(f"Content-Type: {kind}\r\n\r\n".encode())
        body.extend(payload + b"\r\n")
    return bytes(body) + b"--sample--\r\n"


class SplitRedactionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "output"

    def split(self, headers, body):
        header_file = self.root / "headers"
        body_file = self.root / "body"
        header_file.write_bytes(headers)
        body_file.write_bytes(body)
        errors = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(errors):
            result = splitter.main([str(SCRIPT), str(header_file), str(body_file), str(self.out)])
        return result, errors.getvalue()

    def test_preserves_part_bytes_including_trailing_newlines(self):
        status, errors = self.split(HEADERS, multipart())
        self.assertEqual(status, 0, errors)
        self.assertEqual((self.out / "metadata.json").read_bytes(), METADATA)
        self.assertEqual((self.out / "redacted.mp3").read_bytes(), AUDIO)

    def test_uses_final_response_after_continue(self):
        status, errors = self.split(b"HTTP/1.1 100 Continue\r\n\r\n" + HEADERS, multipart())
        self.assertEqual(status, 0, errors)
        self.assertEqual((self.out / "redacted.mp3").read_bytes(), AUDIO)

    def test_reports_json_error_details(self):
        status, errors = self.split(
            b"HTTP/1.1 429 Too Many Requests\r\nContent-Type: application/json\r\n\r\n",
            b'{"detail":"Insufficient credits."}',
        )
        self.assertEqual(status, 1)
        self.assertIn("429", errors)
        self.assertIn("Insufficient credits.", errors)
        self.assertFalse(self.out.exists())

    def test_missing_audio_does_not_write_partial_output(self):
        status, errors = self.split(HEADERS, multipart(include_audio=False))
        self.assertEqual(status, 1)
        self.assertIn("audio", errors)
        self.assertFalse(self.out.exists())
