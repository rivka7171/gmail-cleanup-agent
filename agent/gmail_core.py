"""
Gmail backend (Google API). Used ONLY by the MCP server process
(agent/mcp_gmail_server.py) - the agent graph talks to Gmail through MCP.

Safety properties:
  * "delete" always means "move to Trash" (recoverable) - never permanent delete.
  * Only the gmail.modify scope is requested.
  * Every mutating call returns per-message results ({"ok": [...], "failed": [...]})
    so the caller can report failures honestly.
"""
from __future__ import annotations

import contextlib
import sys
import threading
from typing import Any

from agent import config

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
BATCH = 50  # Google allows up to 100 calls per batch request

_lock = threading.RLock()


class GmailAuthError(RuntimeError):
    pass


class RealBackend:
    def __init__(self):
        self._service = None
        self._email: str | None = None

    # ───────────────────────── auth ─────────────────────────

    def _load_creds(self):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        token = config.token_path()
        if not token.exists():
            return None
        creds = Credentials.from_authorized_user_file(str(token), SCOPES)
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                token.write_text(creds.to_json(), encoding="utf-8")
            except Exception:
                return None
        return creds if creds and creds.valid else None

    def _svc(self):
        with _lock:
            if self._service is not None:
                return self._service
            creds = self._load_creds()
            if not creds:
                raise GmailAuthError(
                    "לא מחובר ל-Gmail. העלי credentials.json במסך ההגדרות ולחצי 'התחבר ל-Gmail'."
                )
            from googleapiclient.discovery import build
            self._service = build("gmail", "v1", credentials=creds, cache_discovery=False)
            return self._service

    def status(self) -> dict[str, Any]:
        has_credentials = config.credentials_path().exists()
        connected = False
        email = self._email
        if config.token_path().exists():
            try:
                email = self.get_profile()["email"]
                connected = True
            except Exception:
                connected = False
        return {"connected": connected, "has_credentials": has_credentials,
                "email": email, "mock": False}

    def connect(self) -> dict[str, Any]:
        """Run the OAuth flow (opens the system browser). Blocks until finished."""
        creds_file = config.credentials_path()
        if not creds_file.exists():
            raise GmailAuthError("credentials.json לא נמצא. העלי אותו במסך ההגדרות.")
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(str(creds_file), SCOPES)
        # stdout belongs to the MCP stdio protocol - never print there
        with contextlib.redirect_stdout(sys.stderr):
            creds = flow.run_local_server(port=0, authorization_prompt_message="",
                                          success_message="Gmail connected. You can close this tab.")
        config.token_path().write_text(creds.to_json(), encoding="utf-8")
        with _lock:
            self._service = None
        return self.status()

    def disconnect(self) -> dict[str, Any]:
        with _lock:
            self._service = None
            self._email = None
        try:
            config.token_path().unlink()
        except FileNotFoundError:
            pass
        return self.status()

    def get_profile(self) -> dict[str, Any]:
        p = self._svc().users().getProfile(userId="me").execute()
        self._email = p.get("emailAddress")
        return {"email": self._email, "messages_total": p.get("messagesTotal"),
                "threads_total": p.get("threadsTotal")}

    # ───────────────────────── read ─────────────────────────

    def list_messages(self, query: str, max_results: int = 500, page_token: str | None = None) -> dict:
        svc = self._svc()
        max_results = max(1, min(int(max_results), 500))
        resp = svc.users().messages().list(
            userId="me", q=query, maxResults=max_results, pageToken=page_token or None
        ).execute()
        ids = [m["id"] for m in resp.get("messages", [])]
        details: dict[str, dict] = {}
        errors: list[str] = []

        def make_cb(mid):
            def cb(_req_id, response, exception):
                if exception is not None:
                    errors.append(f"{mid}: {exception}")
                else:
                    details[mid] = response
            return cb

        for i in range(0, len(ids), BATCH):
            batch = svc.new_batch_http_request()
            for mid in ids[i:i + BATCH]:
                batch.add(
                    svc.users().messages().get(
                        userId="me", id=mid, format="metadata",
                        metadataHeaders=["From", "Subject", "Date", "List-Unsubscribe"],
                    ),
                    callback=make_cb(mid),
                )
            batch.execute()

        if ids and not details:
            raise RuntimeError("Gmail returned no message details: " + "; ".join(errors[:3]))

        emails = []
        for mid in ids:  # keep Gmail's order
            d = details.get(mid)
            if not d:
                continue
            h = {x["name"].lower(): x["value"] for x in d.get("payload", {}).get("headers", [])}
            emails.append({
                "id": mid,
                "thread_id": d.get("threadId"),
                "from": h.get("from", ""),
                "subject": h.get("subject", "(ללא נושא)"),
                "date": h.get("date", ""),
                "size_bytes": d.get("sizeEstimate", 0),
                "labels": d.get("labelIds", []),
                "snippet": (d.get("snippet") or "")[:140],
                "list_unsubscribe": "list-unsubscribe" in h,
            })
        return {"emails": emails, "next_page_token": resp.get("nextPageToken"),
                "total_estimate": resp.get("resultSizeEstimate", len(emails))}

    # ───────────────────────── write ─────────────────────────

    def _each(self, ids: list[str], build_request) -> dict:
        """Run one request per id in batches; collect per-message success/failure."""
        svc = self._svc()
        ok: list[str] = []
        failed: list[dict] = []

        def make_cb(mid):
            def cb(_req_id, _response, exception):
                if exception is None:
                    ok.append(mid)
                else:
                    failed.append({"id": mid, "error": str(exception)[:200]})
            return cb

        for i in range(0, len(ids), BATCH):
            batch = svc.new_batch_http_request()
            for mid in ids[i:i + BATCH]:
                batch.add(build_request(svc, mid), callback=make_cb(mid))
            batch.execute()
        return {"ok": ok, "failed": failed}

    def trash(self, ids):
        return self._each(ids, lambda s, m: s.users().messages().trash(userId="me", id=m))

    def untrash(self, ids):
        return self._each(ids, lambda s, m: s.users().messages().untrash(userId="me", id=m))

    def _modify(self, ids, add=None, remove=None):
        body = {"addLabelIds": add or [], "removeLabelIds": remove or []}
        return self._each(ids, lambda s, m: s.users().messages().modify(userId="me", id=m, body=body))

    def archive(self, ids):
        return self._modify(ids, remove=["INBOX"])

    def unarchive(self, ids):
        return self._modify(ids, add=["INBOX"])

    def _label_id(self, name: str, create: bool) -> str | None:
        svc = self._svc()
        labels = svc.users().labels().list(userId="me").execute().get("labels", [])
        for l in labels:
            if l["name"].lower() == name.lower():
                return l["id"]
        if not create:
            return None
        new = svc.users().labels().create(
            userId="me", body={"name": name, "labelListVisibility": "labelShow",
                               "messageListVisibility": "show"}).execute()
        return new["id"]

    def label(self, ids, name):
        lid = self._label_id(name, create=True)
        return self._modify(ids, add=[lid])

    def unlabel(self, ids, name):
        lid = self._label_id(name, create=False)
        if not lid:
            return {"ok": list(ids), "failed": []}
        return self._modify(ids, remove=[lid])


_backend = None
_backend_lock = threading.Lock()


def get_backend():
    """Real Gmail backend, or the in-memory fake when GCA_MOCK=1."""
    global _backend
    with _backend_lock:
        if _backend is None:
            if config.is_mock():
                from agent.mock_mailbox import MockBackend
                _backend = MockBackend()
            else:
                _backend = RealBackend()
        return _backend
