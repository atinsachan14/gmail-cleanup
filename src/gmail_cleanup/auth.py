"""
Gmail OAuth authentication.

credentials.json and token.json are resolved from os.getcwd() so that
pipx-installed users can store them in any project directory alongside
their cleanup plans. Because that directory may contain files from someone
else, both files are parsed as plain JSON (never pickle) and the OAuth
endpoints in them are forced to Google's.
"""

import json
import os
import subprocess
import sys
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.errors import HttpError

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]

GOOGLE_AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"


def _credentials_path() -> str:
    """Return path to credentials.json in the current working directory."""
    return os.path.join(os.getcwd(), "credentials.json")


def _token_path() -> str:
    """Return path to token.json in the current working directory."""
    return os.path.join(os.getcwd(), "token.json")


def _diagnose_http_error(e: HttpError) -> str:
    """Return a human-readable diagnosis for common HttpError codes."""
    status = e.resp.status if hasattr(e, "resp") else None
    if status == 401:
        return "401 Unauthorized — token may be revoked. Delete token.json and re-auth."
    if status == 403:
        return "403 Forbidden — check Gmail API is enabled and scopes are correct."
    if status == 429:
        return "429 Too Many Requests — Gmail rate limit hit. Wait and retry."
    return f"HTTP {status}: {e}"


def _load_client_config(path: str) -> dict:
    """Read credentials.json and pin its OAuth endpoints to Google.

    A planted file could otherwise set token_uri to a server that receives
    the authorization code during the exchange.
    """
    with open(path) as f:
        config = json.load(f)
    for key in ("installed", "web"):
        if isinstance(config.get(key), dict):
            config[key]["auth_uri"] = GOOGLE_AUTH_URI
            config[key]["token_uri"] = GOOGLE_TOKEN_URI
    return config


def _load_token(path: str) -> Any:
    """Read token.json as data only, with the refresh endpoint pinned to Google."""
    with open(path) as f:
        info = json.load(f)
    info["token_uri"] = GOOGLE_TOKEN_URI
    return Credentials.from_authorized_user_info(info, SCOPES)


def _restrict_to_owner(path: str) -> None:
    """Make path readable by the current user only, before any secret is written."""
    if os.name != "nt":
        os.chmod(path, 0o600)  # os.open's mode does not apply to an existing file
        return
    # Windows ignores file modes; folders like E:\ often let every local user read.
    user = os.environ["USERNAME"]
    domain = os.environ.get("USERDOMAIN")
    account = f"{domain}\\{user}" if domain else user
    result = subprocess.run(
        ["icacls", path, "/inheritance:r", "/grant:r", f"{account}:F"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(f"WARNING: could not restrict access to {path}: {result.stdout or result.stderr}")


def _save_token(path: str, creds: Any) -> None:
    """Write token.json readable by the owner only."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.close(fd)
    _restrict_to_owner(path)
    with open(path, "w") as f:
        f.write(creds.to_json())


def authenticate() -> Any:
    """Authenticate with Gmail API and return credentials.

    Looks for token.json and credentials.json in os.getcwd().
    On first run, opens a browser OAuth flow and writes token.json.
    """
    creds = None
    token_path = _token_path()
    creds_path = _credentials_path()

    if os.path.exists(os.path.join(os.getcwd(), "token.pickle")):
        # Never unpickle: a planted pickle runs code. Users re-auth once.
        print("Note: ignoring legacy token.pickle (unsafe format). You can delete it.")

    if os.path.exists(token_path):
        creds = _load_token(token_path)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except HttpError as e:
                print(f"ERROR refreshing token: {_diagnose_http_error(e)}")
                sys.exit(1)
        else:
            if not os.path.exists(creds_path):
                print("ERROR: credentials.json not found.")
                print(f"  Expected at: {creds_path}")
                print("  Run: bash setup.sh  (or /gmail-cleanup in Claude Code)")
                sys.exit(1)
            flow = InstalledAppFlow.from_client_config(_load_client_config(creds_path), SCOPES)
            creds = flow.run_local_server(port=0)
        _save_token(token_path, creds)

    return creds
