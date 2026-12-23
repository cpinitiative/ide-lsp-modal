import asyncio
import json

import websockets


class LspClient:
    """A minimal language client that edits a single document."""

    def __init__(self, url: str, uri: str, language: str):
        self.url, self.uri, self.language = url, uri, language
        self.document = {"textDocument": {"uri": uri}}
        self.diagnostics = asyncio.Queue()
        self.server_methods: list[str] = []
        self.responses: dict[int, asyncio.Future] = {}
        self.version = 0

    async def __aenter__(self):
        self.websocket = await websockets.connect(self.url, max_size=None)
        self.reader = asyncio.create_task(self._read())
        return self

    async def __aexit__(self, *_):
        self.reader.cancel()
        await self.websocket.close()

    async def _read(self):
        async for data in self.websocket:
            message = json.loads(data)
            if "method" not in message:
                self.responses.pop(message["id"]).set_result(message)
                continue
            self.server_methods.append(message["method"])
            if message["method"] == "textDocument/publishDiagnostics":
                self.diagnostics.put_nowait(message["params"])
            if "id" in message:
                items = message["params"].get("items", []) if message.get("params") else []
                await self.send({"id": message["id"], "result": [None] * len(items) or None})

    async def send(self, message: dict):
        await self.websocket.send(json.dumps({"jsonrpc": "2.0", **message}))

    async def notify(self, method: str, params: dict):
        await self.send({"method": method, "params": params})

    async def request(self, method: str, params: dict):
        request_id = len(self.responses) + 1000 * self.version + 1
        while request_id in self.responses:
            request_id += 1
        response = self.responses[request_id] = asyncio.get_running_loop().create_future()
        await self.send({"id": request_id, "method": method, "params": params})
        message = await asyncio.wait_for(response, 60)
        assert "error" not in message, message
        return message["result"]

    async def open(self, text: str) -> dict:
        """Initialize the server, open the document and return its first diagnostics."""
        capabilities = {
            "workspace": {"configuration": True},
            "textDocument": {"hover": {"contentFormat": ["markdown"]}},
        }
        await self.request("initialize", {"processId": None, "capabilities": capabilities})
        await self.notify("initialized", {})
        item = {"uri": self.uri, "languageId": self.language, "version": 0, "text": text}
        await self.notify("textDocument/didOpen", {"textDocument": item})
        return await self.next_diagnostics()

    async def insert(self, line: int, character: int, text: str):
        self.version += 1
        position = {"line": line, "character": character}
        await self.notify(
            "textDocument/didChange",
            {
                "textDocument": {"uri": self.uri, "version": self.version},
                "contentChanges": [{"range": {"start": position, "end": position}, "text": text}],
            },
        )

    async def next_diagnostics(self, timeout: float = 60) -> dict:
        return await asyncio.wait_for(self.diagnostics.get(), timeout)

    async def completions(self, line: int, character: int) -> list[str]:
        position = {"position": {"line": line, "character": character}}
        result = await self.request("textDocument/completion", {**self.document, **position})
        return [item["label"].strip() for item in result["items"]]

    async def hover(self, line: int, character: int) -> str:
        position = {"position": {"line": line, "character": character}}
        return json.dumps(await self.request("textDocument/hover", {**self.document, **position}))
