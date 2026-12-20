"""Tests for the dashboard -> Google Drive sync (offline; the live upload is a seam)."""
from __future__ import annotations

import os

from stringtheory import drive_sync


def _write(tmp_path, name="dashboard.html", body="<html>hi</html>"):
    p = tmp_path / name
    p.write_text(body, encoding="utf-8")
    return str(p)


def test_push_file_reads_bytes_and_calls_uploader(tmp_path):
    captured = {}

    def fake(name, data, mime):
        captured["name"] = name
        captured["data"] = data
        captured["mime"] = mime
        return "https://drive/link"

    path = _write(tmp_path, body="<html>abc</html>")
    link = drive_sync.push_file(path, fake)

    assert link == "https://drive/link"
    assert captured["name"] == "dashboard.html"        # basename by default
    assert captured["data"] == b"<html>abc</html>"     # raw bytes
    assert captured["mime"] == "text/html"             # default mime


def test_push_file_name_override(tmp_path):
    seen = []
    drive_sync.push_file(_write(tmp_path), lambda n, d, m: seen.append(n) or "x",
                         name="STRING dashboard.html")
    assert seen == ["STRING dashboard.html"]


def test_push_file_binary_safe(tmp_path):
    # Non-UTF8 bytes must survive untouched (read as binary, not text).
    p = tmp_path / "blob.bin"
    p.write_bytes(b"\x00\xff\x01\xfe")
    got = {}
    drive_sync.push_file(str(p), lambda n, d, m: got.setdefault("d", d) or "x",
                         mime="application/octet-stream")
    assert got["d"] == b"\x00\xff\x01\xfe"


def test_sync_dashboard_is_push_file_with_defaults(tmp_path, monkeypatch):
    # sync_dashboard wires push_file to the service-account uploader; verify it
    # passes the stable name + html mime through the seam without touching Google.
    calls = {}

    def fake_uploader_factory(folder_id, credentials_path="service_account.json"):
        calls["folder"] = folder_id
        calls["creds"] = credentials_path

        def up(name, data, mime):
            calls["name"], calls["mime"] = name, mime
            return "https://drive/d/FILEID/view"
        return up

    monkeypatch.setattr(drive_sync, "service_account_uploader", fake_uploader_factory)
    link = drive_sync.sync_dashboard(_write(tmp_path), "FOLDER123", "creds.json")

    assert link == "https://drive/d/FILEID/view"
    assert calls["folder"] == "FOLDER123"
    assert calls["creds"] == "creds.json"
    assert calls["name"] == "STRING dashboard.html"
    assert calls["mime"] == "text/html"


def test_web_link_shape():
    assert drive_sync._web_link("abc123") == "https://drive.google.com/file/d/abc123/view"
