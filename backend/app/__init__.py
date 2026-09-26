"""Evidence-Driven AI Research Engine backend package.

On Windows, psycopg async mode requires the Selector event loop (the default
ProactorEventLoop is incompatible), so the correct policy is installed as
early as possible.
"""
import asyncio
import sys

if sys.platform == "win32":
    try:
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    except AttributeError:  # pragma: no cover
        pass
