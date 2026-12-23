"""Runs at image build time: does work once that jdtls would otherwise repeat in every session.

Usage: python prepare_jdtls.py <java> <jdtls home>

This runs a short session, and keeps
- a class data sharing archive, so that the JVM maps ~8,000 parsed and verified classes into memory
  instead of loading them from jars, and
- jdtls's search index of the JDK, which it otherwise builds by reading every class in the JDK.
"""

import asyncio
import json
import subprocess
import sys
import zlib
from pathlib import Path

from adapters.jdtls import CLIENT_URI, JdtlsAdapter, find_launcher
from lsp_process import LanguageServerProcess, ServerExited

SOURCE = """\
import java.io.*;
import java.util.*;

public class Main {
    record Edge(int to, long cost) {}

    public static void main(String[] args) throws IOException {
        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));
        StringTokenizer st = new StringTokenizer(br.readLine());
        int n = Integer.parseInt(st.nextToken());
        Map<Integer, List<Edge>> adj = new HashMap<>();
        for (int i = 0; i < n; i++) adj.computeIfAbsent(i, k -> new ArrayList<>()).add(new Edge(i, 1L));
        PriorityQueue<long[]> pq = new PriorityQueue<>((a, b) -> Long.compare(a[0], b[0]));
        String text = undefined;
        pq.
        System.out.println(adj.size());
    }
}
"""
DOCUMENT = {"uri": CLIENT_URI}
AFTER_DOT = {"line": 14, "character": 11}
IN_CALL = {"line": 9, "character": 33}

REQUESTS = {
    "textDocument/completion": {"position": AFTER_DOT},
    "textDocument/hover": {"position": IN_CALL},
    "textDocument/signatureHelp": {"position": IN_CALL},
    "textDocument/definition": {"position": IN_CALL},
    "textDocument/documentHighlight": {"position": IN_CALL},
    "textDocument/documentSymbol": {},
    "textDocument/foldingRange": {},
    "textDocument/semanticTokens/full": {},
    "textDocument/codeAction": {
        "range": {"start": AFTER_DOT, "end": AFTER_DOT},
        "context": {"diagnostics": []},
    },
    "textDocument/formatting": {"options": {"tabSize": 4, "insertSpaces": False}},
    # Waits until the JDK is indexed.
    "textDocument/references": {"position": IN_CALL, "context": {"includeDeclaration": True}},
}

CAPABILITIES = {
    "textDocument": {
        "completion": {
            "contextSupport": True,
            "completionItem": {"snippetSupport": True, "documentationFormat": ["markdown"]},
        },
        "documentSymbol": {"hierarchicalDocumentSymbolSupport": True},
        "codeAction": {
            "codeActionLiteralSupport": {"codeActionKind": {"valueSet": ["quickfix", "refactor"]}}
        },
        "semanticTokens": {
            "requests": {"full": True},
            "tokenTypes": [],
            "tokenModifiers": [],
            "formats": ["relative"],
        },
    },
    "workspace": {"configuration": True},
}


async def run_training_session(java: str, jdtls_home: Path) -> None:
    archive = jdtls_home / "classes.jsa"
    adapter = JdtlsAdapter(java, jdtls_home, [f"-XX:ArchiveClassesAtExit={archive}"])
    process = LanguageServerProcess(adapter)

    def send(message: dict) -> None:
        process.write(json.dumps(adapter.from_client({"jsonrpc": "2.0", **message})).encode())

    async def wait_for(is_expected) -> None:
        while True:
            message = json.loads(await process.read())
            if "id" in message and "method" in message:
                is_configuration = message["method"] == "workspace/configuration"
                result = [None] * len(message["params"]["items"]) if is_configuration else None
                send({"id": message["id"], "result": result})
            elif is_expected(message):
                if "error" in message:
                    raise RuntimeError(message["error"])
                return

    async def request(method: str, params: dict | None) -> None:
        send({"id": method, "method": method, "params": params})
        await wait_for(lambda message: message.get("id") == method)

    async with process:
        await request("initialize", {"processId": None, "capabilities": CAPABILITIES})
        send({"method": "initialized", "params": {}})
        document = {**DOCUMENT, "languageId": "java", "version": 1, "text": SOURCE}
        send({"method": "textDocument/didOpen", "params": {"textDocument": document}})
        await wait_for(
            lambda message: message.get("method") == "textDocument/publishDiagnostics"
            and message["params"]["diagnostics"]
        )
        for method, params in REQUESTS.items():
            await request(method, {"textDocument": DOCUMENT, **params})
        await request("shutdown", None)
        save_index(java, jdtls_home, process.workdir)

        # The JVM writes the archive as it exits.
        send({"method": "exit"})
        try:
            while True:
                await process.read()
        except ServerExited:
            pass
    if not archive.exists():
        raise RuntimeError("The JVM didn't write the class archive")


def save_index(java: str, jdtls_home: Path, workdir: Path) -> None:
    # Where jdtls looks for it: ClasspathEntry.getLibraryIndexLocation() in eclipse.jdt.core.
    library = Path(java).resolve().parent.parent / "lib" / "jrt-fs.jar"
    name = f"{zlib.crc32(str(library).encode())}.index"
    index = (
        workdir / "data" / ".metadata" / ".plugins" / "org.eclipse.jdt.core" / name
    ).read_bytes()

    signature = b"INDEX VERSION "
    if not index.startswith(signature, 2) or len(index) < 1_000_000:
        raise RuntimeError("Unexpected index format")
    version = index[2 + len(signature) :][: index[1] - len(signature)].decode()
    destination = jdtls_home / "index" / version
    destination.mkdir(parents=True, exist_ok=True)
    (destination / name).write_bytes(index)


def main() -> None:
    java, jdtls_home = sys.argv[1], Path(sys.argv[2])
    # Resolve and cache the metadata of all bundles.
    launcher = find_launcher(jdtls_home)
    configuration = jdtls_home / "config_linux"
    subprocess.run(
        [java, "-jar", launcher, "-initialize", "-configuration", configuration], check=True
    )
    asyncio.run(asyncio.wait_for(run_training_session(java, jdtls_home), timeout=600))


if __name__ == "__main__":
    main()
