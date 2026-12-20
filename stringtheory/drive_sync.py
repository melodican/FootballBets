"""Sync the generated dashboard to Google Drive so Glen can open it on his phone.

The dashboard is a single self-contained HTML file (``dashboard.py``). This
module pushes it into a Drive folder, *updating the same file in place* each run
so the share link never changes — bookmark it once on the phone and every
reconcile refreshes what you see.

Flow (unattended, on the mini):

    ledger-sync / ledger-dashboard  -> writes data/dashboard.html
    drive_sync.push_file(...)       -> uploads/updates it in a Drive folder
    Glen (phone)                    -> opens the (stable) Drive link

One-time setup on the mini (reuses the Scout's existing service account — no new
credential):

    1. In Google Drive, make a folder (e.g. "STRING").
    2. Share it with the service account's e-mail (…iam.gserviceaccount.com) as
       Editor — exactly as the BFBM feed sheet is already shared.
    3. Copy the folder id from its URL
       (drive.google.com/drive/folders/<THIS>) and pass it as --drive-folder
       (or set $STRING_DRIVE_FOLDER).

Design mirrors ``gsheet.py``: the file read + name resolution is pure and
offline-tested through an injected ``uploader`` seam; the one live uploader talks
to the Drive REST API and is imported lazily, so the core toolkit stays
dependency-free on machines that never publish. The live path needs only
``google-auth`` (already pulled in by gspread) — no extra install.

A Drive file viewed on the phone: the Drive mobile app renders a self-contained
HTML file in its in-app viewer; on desktop use "Open with > browser" if the
preview shows source.
"""
from __future__ import annotations

import os
from typing import Callable, Optional

# The injected seam. Given (name, data, mime) it stores the bytes and returns a
# human-openable link. Tests pass a capturing fake; the mini passes
# :func:`service_account_uploader`.
Uploader = Callable[[str, bytes, str], str]

# Least-privilege: the app only ever touches the one file it creates/updates.
DRIVE_SCOPES = ("https://www.googleapis.com/auth/drive.file",)

_DRIVE_API = "https://www.googleapis.com/drive/v3/files"
_UPLOAD_API = "https://www.googleapis.com/upload/drive/v3/files"


def push_file(local_path: str, uploader: Uploader, *, name: str = "",
              mime: str = "text/html") -> str:
    """Read ``local_path`` and store it through the injected uploader.

    Returns the uploader's link. ``name`` overrides the Drive file name
    (defaults to the local basename), so the dashboard always lands as the same
    named file and is updated in place rather than piling up copies.
    """
    with open(local_path, "rb") as fh:
        data = fh.read()
    return uploader(name or os.path.basename(local_path), data, mime)


def service_account_uploader(folder_id: str,
                             credentials_path: str = "service_account.json"
                             ) -> Uploader:
    """A live uploader: create-or-update a named file inside a Drive folder.

    Finds a file of the same name already in the folder and overwrites its
    bytes; otherwise creates it. Either way the link is stable. google-auth is
    imported lazily — only this path needs it.
    """
    def upload(name: str, data: bytes, mime: str) -> str:
        # Lazy imports: keep the core package dependency-free.
        from google.oauth2 import service_account as _sa
        from google.auth.transport.requests import AuthorizedSession

        creds = _sa.Credentials.from_service_account_file(
            credentials_path, scopes=list(DRIVE_SCOPES))
        session = AuthorizedSession(creds)

        file_id = _find_file(session, name, folder_id)
        if file_id is None:
            file_id = _create(session, name, folder_id)
        _upload_media(session, file_id, data, mime)
        return _web_link(file_id)

    return upload


def _find_file(session, name: str, folder_id: str) -> Optional[str]:
    """Return the id of a same-named, non-trashed file in the folder, or None."""
    safe = name.replace("\\", "\\\\").replace("'", "\\'")
    q = f"name = '{safe}' and '{folder_id}' in parents and trashed = false"
    resp = session.get(_DRIVE_API,
                       params={"q": q, "fields": "files(id)", "spaces": "drive"})
    resp.raise_for_status()
    files = resp.json().get("files", [])
    return files[0]["id"] if files else None


def _create(session, name: str, folder_id: str) -> str:
    """Create an empty file in the folder; return its id (media follows)."""
    resp = session.post(_DRIVE_API, params={"fields": "id"},
                        json={"name": name, "parents": [folder_id]})
    resp.raise_for_status()
    return resp.json()["id"]


def _upload_media(session, file_id: str, data: bytes, mime: str) -> None:
    """Overwrite a file's bytes (simple media upload)."""
    resp = session.patch(f"{_UPLOAD_API}/{file_id}",
                         params={"uploadType": "media", "fields": "id"},
                         data=data, headers={"Content-Type": mime})
    resp.raise_for_status()


def _web_link(file_id: str) -> str:
    return f"https://drive.google.com/file/d/{file_id}/view"


def sync_dashboard(html_path: str, folder_id: str,
                   credentials_path: str = "service_account.json",
                   name: str = "STRING dashboard.html") -> str:
    """Convenience: push the dashboard HTML to Drive and return its link."""
    return push_file(html_path,
                     service_account_uploader(folder_id, credentials_path),
                     name=name, mime="text/html")
