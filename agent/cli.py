"""
Entrypoint of the Gmail Cleanup Agent.

    python -m agent.cli                 interactive terminal (CLI) - the main interface
    python -m agent.cli --mock          same, with a fake demo mailbox (no Gmail needed)
    python -m agent.cli --web           bonus: local web UI (React) in the browser
    python -m agent.cli --web --port 9000 --no-browser
    python -m agent.cli --mcp-server    run only the Gmail MCP server (used internally)

When packaged with PyInstaller this is the program the .exe runs.
"""
from __future__ import annotations

import argparse
import multiprocessing
import socket
import sys
import threading
import webbrowser

BANNER = """
==============================================================
   Gmail Cleanup Agent  v1.0.0
   LangGraph + OpenRouter + Gmail MCP
==============================================================
"""


def _free_port(preferred: int) -> int:
    for port in (preferred, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("no free port")


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()
    argv = sys.argv[1:] if argv is None else argv

    if "--mcp-server" in argv:  # internal: the agent spawns this exe again as the MCP server
        from agent.mcp_gmail_server import main as mcp_main
        mcp_main()
        return 0

    parser = argparse.ArgumentParser(prog="agent", description="Gmail Cleanup Agent (terminal by default)")
    parser.add_argument("--web", action="store_true", help="start the web UI instead of the terminal")
    parser.add_argument("--port", type=int, default=8765, help="web UI port (with --web)")
    parser.add_argument("--no-browser", action="store_true", help="don't open the browser (with --web)")
    parser.add_argument("--mock", action="store_true", help="use a fake demo mailbox instead of Gmail")
    args = parser.parse_args(argv)

    if args.mock:
        import os
        os.environ["GCA_MOCK"] = "1"

    if not args.web:
        from agent.terminal import run_terminal
        return run_terminal()

    try:
        from dotenv import load_dotenv
        load_dotenv()  # development convenience; the packaged app uses the settings screen
    except Exception:
        pass

    import uvicorn

    from agent import config, tools
    from agent.api import app

    config.apply_env()
    port = _free_port(args.port)
    url = f"http://127.0.0.1:{port}"
    print(BANNER)
    print(f"[INFO] UI:        {url}")
    print(f"[INFO] Data dir:  {config.data_dir()}")
    if config.is_mock():
        print("[INFO] MOCK MODE: using a fake demo mailbox (no Gmail account needed)")
    print("[INFO] Press Ctrl+C to stop.\n")
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    try:
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    except KeyboardInterrupt:
        pass
    finally:
        tools.shutdown_client()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
