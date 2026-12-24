"""Tests how sessions are relayed and cleaned up, with a fake language server."""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest
import websockets

import web
from adapters.base import LanguageServerAdapter

FAKE_SERVER = Path(__file__).with_name("fake_server.py")


class FakeAdapter(LanguageServerAdapter):
    workdirs: list[Path] = []

    def __init__(self, *_):
        pass

    def command(self, workdir: Path) -> list[str]:
        self.workdirs.append(workdir)
        return [sys.executable, str(FAKE_SERVER)]


@pytest.fixture
def url(server_url, monkeypatch):
    monkeypatch.setattr(web, "ClangdAdapter", FakeAdapter)
    monkeypatch.setattr(web, "IDLE_SECONDS", 3)
    monkeypatch.setattr(web, "IDLE_SECONDS_RECONNECT", 1)
    return f"{server_url}/clangd"


async def echo(websocket, params):
    await websocket.send(json.dumps({"id": 1, "method": "echo", "params": params}))
    return json.loads(await asyncio.wait_for(websocket.recv(), 10))["result"]


def test_relays_large_and_non_ascii_messages(url):
    async def main():
        async with websockets.connect(url, max_size=None) as websocket:
            for text in ("π ≈ 3 🎄", "é" * 1_000_000):
                assert await echo(websocket, text) == text

    asyncio.run(main())


def test_cleans_up_when_the_client_disconnects(url):
    async def main():
        async with websockets.connect(url) as websocket:
            await echo(websocket, 1)
            workdir = FakeAdapter.workdirs[-1]
            assert workdir.exists()
            assert is_running(workdir)
        for _ in range(100):
            if not workdir.exists():
                break
            await asyncio.sleep(0.05)
        assert not workdir.exists()
        assert not is_running(workdir)

    def is_running(workdir: Path) -> bool:
        for process in Path("/proc").glob("[0-9]*"):
            try:
                if os.readlink(process / "cwd").startswith(str(workdir)):
                    return True
            except OSError:
                pass
        return False

    asyncio.run(main())


def test_reports_when_the_server_exits(url):
    async def main():
        async with websockets.connect(url) as websocket:
            await websocket.send('{"method": "crash"}')
            await websocket.wait_closed()
            assert websocket.close_code == 1011

    asyncio.run(main())


@pytest.mark.parametrize(("query", "idle_seconds"), [("", 3), ("?reconnect=1", 1)])
def test_closes_idle_sessions(url, query, idle_seconds):
    async def main():
        async with websockets.connect(url + query) as websocket:
            # Using the server postpones the timeout...
            await asyncio.sleep(0.5)
            await websocket.send('{"method": "ask"}')
            start = time.monotonic()
            # ...but automatic responses to the server's requests don't.
            await websocket.recv()
            await asyncio.sleep(0.5)
            await websocket.send('{"id": "from server", "result": null}')
            await websocket.wait_closed()
            assert websocket.close_code == 1000
            assert idle_seconds - 0.1 < time.monotonic() - start < idle_seconds + 0.4

    asyncio.run(main())


def test_logs_why_the_client_needs_us(url, capsys):
    async def main():
        async with websockets.connect(f"{url}?reason=low-memory%0Aand%20a%20lot%20more") as websocket:
            await echo(websocket, 1)

    asyncio.run(main())
    for _ in range(100):
        output = capsys.readouterr().out
        if output:
            break
        time.sleep(0.05)
    assert output.startswith(r"clangd 'low-memory\nand a lot' session ended (client disconnected): ")
    assert output.count("\n") == 1
