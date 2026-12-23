"""The websocket API. Doesn't depend on Modal, so it can also run locally (see README.md)."""

import os
from pathlib import Path

from fastapi import FastAPI, WebSocket

from adapters.clangd import ClangdAdapter
from adapters.jdtls import JdtlsAdapter
from adapters.pyright import PyrightAdapter
from session import IDLE_SECONDS, IDLE_SECONDS_RECONNECT, run_session

# The defaults are where the Modal image has them.
CLANGD = os.environ.get("CLANGD", "/opt/clangd/bin/clangd")
NODE = os.environ.get("NODE", "/opt/node/bin/node")
PYRIGHT = Path(os.environ.get("PYRIGHT", "/opt/pyright/node_modules/pyright"))
JAVA = os.environ.get("JAVA", "/opt/java/bin/java")
JDTLS_HOME = Path(os.environ.get("JDTLS_HOME", "/opt/jdtls"))

web_app = FastAPI()


def idle_seconds(reconnect: bool) -> float:
    return IDLE_SECONDS_RECONNECT if reconnect else IDLE_SECONDS


@web_app.websocket("/clangd")
async def clangd(
    websocket: WebSocket, compiler_options: str | None = None, reconnect: bool = False
):
    adapter = ClangdAdapter(CLANGD, compiler_options)
    await run_session(websocket, "clangd", adapter, idle_seconds(reconnect))


@web_app.websocket("/pyright")
async def pyright(websocket: WebSocket, reconnect: bool = False):
    adapter = PyrightAdapter(NODE, PYRIGHT)
    await run_session(websocket, "pyright", adapter, idle_seconds(reconnect))


@web_app.websocket("/jdtls")
async def jdtls(websocket: WebSocket, reconnect: bool = False):
    adapter = JdtlsAdapter(JAVA, JDTLS_HOME)
    await run_session(websocket, "jdtls", adapter, idle_seconds(reconnect))
