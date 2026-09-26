"""Launcher for the Evidence-Driven AI Research Engine backend API."""
import asyncio
import selectors
import sys

import uvicorn

if __name__ == "__main__":
    config = uvicorn.Config(
        "backend.app.main:app", host="127.0.0.1", port=8000, log_level="info")
    server = uvicorn.Server(config)
    if sys.platform == "win32":
        # psycopg async mode requires a Selector loop; uvicorn's default
        # Windows loop is a ProactorEventLoop, so override it explicitly.
        loop_factory = lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())  # noqa: E731
        asyncio.run(server.serve(), loop_factory=loop_factory)
    else:
        server.run()
