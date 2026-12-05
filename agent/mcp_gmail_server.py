"""
Gmail MCP server (stdio).

Exposes Gmail as Model Context Protocol tools. The agent graph connects to this
server as an MCP client (see agent/tools.py) instead of calling Google directly.

Run standalone:  python -m agent.mcp_gmail_server
Mock mailbox:    GCA_MOCK=1 python -m agent.mcp_gmail_server

NOTE: stdout is the MCP transport. Never print to stdout in this process.
"""
from __future__ import annotations

import sys

from mcp.server.fastmcp import FastMCP

from agent.gmail_core import get_backend

mcp = FastMCP("gmail-cleanup")


@mcp.tool()
def gmail_status() -> dict:
    """Connection status: whether Google credentials exist, whether the account is connected, and its email."""
    return get_backend().status()


@mcp.tool()
def gmail_connect() -> dict:
    """Start the Google OAuth flow (opens the browser) and connect the account. Blocks until done."""
    return get_backend().connect()


@mcp.tool()
def gmail_disconnect() -> dict:
    """Forget the stored Google token (disconnect the account)."""
    return get_backend().disconnect()


@mcp.tool()
def gmail_get_profile() -> dict:
    """Return the connected account's email address and mailbox totals."""
    return get_backend().get_profile()


@mcp.tool()
def gmail_list_messages(query: str, max_results: int = 500, page_token: str | None = None) -> dict:
    """Search messages with a Gmail search query. Returns metadata only
    (id, from, subject, date, size, labels, snippet) plus next_page_token and total_estimate."""
    return get_backend().list_messages(query, max_results, page_token)


@mcp.tool()
def gmail_trash_messages(ids: list[str]) -> dict:
    """Move messages to Trash (recoverable for 30 days). Never deletes permanently."""
    return get_backend().trash(ids)


@mcp.tool()
def gmail_untrash_messages(ids: list[str]) -> dict:
    """Restore messages from Trash."""
    return get_backend().untrash(ids)


@mcp.tool()
def gmail_archive_messages(ids: list[str]) -> dict:
    """Archive messages (remove the INBOX label)."""
    return get_backend().archive(ids)


@mcp.tool()
def gmail_unarchive_messages(ids: list[str]) -> dict:
    """Move archived messages back to the inbox."""
    return get_backend().unarchive(ids)


@mcp.tool()
def gmail_label_messages(ids: list[str], label: str) -> dict:
    """Add a label to messages (the label is created if it does not exist)."""
    return get_backend().label(ids, label)


@mcp.tool()
def gmail_unlabel_messages(ids: list[str], label: str) -> dict:
    """Remove a label from messages."""
    return get_backend().unlabel(ids, label)


def main() -> None:
    print("gmail-cleanup MCP server starting (stdio)", file=sys.stderr)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
