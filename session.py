import asyncio
import json
import time

from fastapi import WebSocket, WebSocketDisconnect

from adapters.base import LanguageServerAdapter
from lsp_process import LanguageServerProcess, ServerExited

TYPING_PAUSE_SECONDS = 0.4
MAX_TYPING_SECONDS = 2.0

# Clients that don't reconnect by themselves lose language features until the page is reloaded, so
# be generous to them.
IDLE_SECONDS = 5 * 60
# Clients that pass reconnect=1 stop idle sessions by themselves after 2 minutes. This only catches
# the ones that can't, such as suspended laptops.
IDLE_SECONDS_RECONNECT = 2.5 * 60

# https://developer.mozilla.org/en-US/docs/Web/API/CloseEvent/code
CLOSE_IDLE = 1000
CLOSE_SERVER_EXITED = 1011


class Session:
    """Connects one websocket to one language server process."""

    def __init__(
        self,
        websocket: WebSocket,
        process: LanguageServerProcess,
        adapter: LanguageServerAdapter,
        idle_seconds: float,
    ):
        self._websocket = websocket
        self._process = process
        self._adapter = adapter
        self._idle_seconds = idle_seconds
        self._last_activity = time.monotonic()

        self._pause_timer: asyncio.TimerHandle | None = None
        self._pause_deadline = 0.0

    async def run(self) -> str:
        """Relay messages until the session ends. Returns why it ended."""
        tasks = {
            asyncio.create_task(self._client_to_server()),
            asyncio.create_task(self._server_to_client()),
        }
        try:
            while True:
                remaining = self._last_activity + self._idle_seconds - time.monotonic()
                if remaining <= 0:
                    await self._websocket.close(CLOSE_IDLE, "Inactive, please refresh")
                    return "idle"
                done, _ = await asyncio.wait(
                    tasks, timeout=remaining, return_when=asyncio.FIRST_COMPLETED
                )
                for task in done:
                    task.result()  # always raises, since the tasks loop forever
        except WebSocketDisconnect:
            return "client disconnected"
        except ServerExited:
            await self._websocket.close(CLOSE_SERVER_EXITED, "Language server exited")
            return "language server exited"
        finally:
            self._cancel_pause_timer()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _server_to_client(self) -> None:
        while True:
            message = self._adapter.from_server(await self._process.read())
            if message is not None:
                await self._websocket.send_text(message.decode())

    async def _client_to_server(self) -> None:
        while True:
            message = json.loads(await self._websocket.receive_text())
            method = message.get("method")
            # Responses to the server's own requests don't mean that the user is active.
            if method is not None:
                self._last_activity = time.monotonic()
            self._send(self._adapter.from_client(message))
            # Before draining, so that the timer of an older change can't fire in the meantime.
            if method == "textDocument/didChange":
                self._restart_pause_timer(message)
            elif method == "textDocument/didClose":
                self._cancel_pause_timer()
            await self._process.drain()

    def _send(self, message: dict) -> None:
        self._process.write(json.dumps(message, separators=(",", ":")).encode())

    def _restart_pause_timer(self, change: dict) -> None:
        loop = asyncio.get_running_loop()
        if self._pause_timer is None:
            self._pause_deadline = loop.time() + MAX_TYPING_SECONDS
        else:
            self._pause_timer.cancel()
        due = min(loop.time() + TYPING_PAUSE_SECONDS, self._pause_deadline)
        self._pause_timer = loop.call_at(due, self._on_typing_paused, change)

    def _on_typing_paused(self, last_change: dict) -> None:
        self._pause_timer = None
        message = self._adapter.on_typing_paused(last_change)
        if message is not None:
            self._send(message)

    def _cancel_pause_timer(self) -> None:
        if self._pause_timer is not None:
            self._pause_timer.cancel()
            self._pause_timer = None


async def run_session(
    websocket: WebSocket, name: str, adapter: LanguageServerAdapter, idle_seconds: float
) -> None:
    """Serve one websocket connection until either side goes away."""
    await websocket.accept()
    start = time.monotonic()
    async with LanguageServerProcess(adapter) as process:
        reason = "interrupted"
        try:
            reason = await Session(websocket, process, adapter, idle_seconds).run()
        finally:
            # One line per session, so that the logs show where the money goes.
            print(
                f"{name} session ended ({reason}): "
                f"{time.monotonic() - start:.0f} s, {process.usage()}"
            )
