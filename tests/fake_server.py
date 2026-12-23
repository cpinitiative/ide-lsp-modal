"""A language server that answers requests with what it was sent, and does whatever it is told."""

import json
import sys


def read() -> dict:
    length = int(sys.stdin.buffer.readline().split(b":")[1])
    sys.stdin.buffer.readline()
    return json.loads(sys.stdin.buffer.read(length))


def write(message: dict) -> None:
    body = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False).encode()
    header = f"Content-Length: {len(body)}\r\nContent-Type: application/vscode-jsonrpc\r\n\r\n"
    sys.stdout.buffer.write(header.encode() + body)
    sys.stdout.buffer.flush()


while True:
    message = read()
    match message.get("method"):
        case "crash":
            sys.exit(1)
        case "ask":
            write({"id": "from server", "method": "workspace/configuration", "params": {}})
        case _ if "id" in message:
            write({"id": message["id"], "result": message.get("params")})
