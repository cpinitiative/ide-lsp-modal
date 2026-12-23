"""Tests the real language servers. See README.md for how to tell the tests where they are."""

import asyncio
import time
from pathlib import Path

import pytest

import session
import web
from lsp_client import LspClient

CPP = """\
#include <bits/stdc++.h>
int main() {
\tstd::vector<int> v;
\t
}
"""
PYTHON = "import heapq\n\nprint(1)\n"
JAVA = """\
import java.util.*;

public class Main {
\tpublic static void main(String[] args) {
\t\tList<Integer> list = new ArrayList<>();
\t\t
\t}
}
"""


def requires(*paths):
    missing = [str(path) for path in paths if not Path(path).exists()]
    return pytest.mark.skipif(bool(missing), reason=f"{missing} not found")


requires_clangd = requires(web.CLANGD)
requires_pyright = requires(web.NODE, web.PYRIGHT)
requires_jdtls = requires(web.JAVA, web.JDTLS_HOME)


def cpp_client(server_url: str, query: str = "") -> LspClient:
    return LspClient(f"{server_url}/clangd{query}", "file:///workspace/main.cpp", "cpp")


def messages(diagnostics: dict) -> str:
    return "\n".join(diagnostic["message"] for diagnostic in diagnostics["diagnostics"])


@requires_clangd
def test_clangd_publishes_diagnostics_once_per_pause(server_url):
    async def main():
        async with cpp_client(server_url) as client:
            assert messages(await client.open(CPP)) == ""

            text = "int x = foo;"
            for i, character in enumerate(text):
                await client.insert(3, 1 + i, character)
                await asyncio.sleep(0.02)
            start = time.monotonic()
            assert "foo" in messages(await client.next_diagnostics())
            assert time.monotonic() - start > session.TYPING_PAUSE_SECONDS - 0.05
            with pytest.raises(TimeoutError):
                await client.next_diagnostics(timeout=1)

    asyncio.run(main())


@requires_clangd
def test_clangd_requests_see_edits_that_have_no_diagnostics_yet(server_url):
    async def main():
        async with cpp_client(server_url) as client:
            await client.open(CPP)
            await client.insert(3, 1, "std::map<int, int> scores;\n\t")
            await client.insert(4, 1, "scores.")
            assert any(item.startswith("emplace") for item in await client.completions(4, 8))
            # The unfinished statement still gets its diagnostics, even though the request already
            # made clangd parse this version.
            assert messages(await client.next_diagnostics()) != ""
            await client.insert(4, 8, "clear();")
            assert messages(await client.next_diagnostics()) == ""

    asyncio.run(main())


@requires_clangd
def test_clangd_publishes_diagnostics_while_the_user_keeps_typing(server_url):
    async def main():
        async with cpp_client(server_url) as client:
            await client.open(CPP)

            async def type_forever():
                while True:
                    await client.insert(3, 1, "x")
                    await asyncio.sleep(0.1)

            typing = asyncio.create_task(type_forever())
            await client.next_diagnostics(timeout=session.MAX_TYPING_SECONDS + 2)
            typing.cancel()

    asyncio.run(main())


@requires_clangd
def test_clangd_compiler_options(server_url):
    async def main():
        query = "?compiler_options=-Wall%20-Wduplicated-cond%20-Wlogical-op"
        async with cpp_client(server_url, query) as client:
            first = await client.open(CPP.replace("v;", "v; int unused;"))
            assert messages(first) == "Unused variable 'unused'"

    asyncio.run(main())


@requires_pyright
def test_pyright(server_url):
    async def main():
        uri = "file:///workspace/main.py"
        async with LspClient(f"{server_url}/pyright", uri, "python") as client:
            assert messages(await client.open(PYTHON)) == ""
            await client.insert(1, 0, "heapq.")
            assert "heappush" in await client.completions(1, 6)
            await client.insert(1, 6, "heappush([], undefined)")
            assert '"undefined" is not defined' in messages(await client.next_diagnostics())
            assert "window/logMessage" not in client.server_methods
            # Documentation from prepare_pyright.py
            assert "Prints the values" in await client.hover(2, 1)
            assert "Push item onto heap" in await client.hover(1, 7)

    asyncio.run(main())


@requires_jdtls
def test_jdtls(server_url):
    async def main():
        uri = "file:///workspace/main.java"
        async with LspClient(f"{server_url}/jdtls", uri, "java") as client:
            first = await client.open(JAVA)
            assert first["uri"] == uri
            # In particular, it is fine for main.java to contain the public class Main.
            assert messages(first) == "The value of the local variable list is not used"
            await client.insert(5, 2, "list.")
            assert any(item.startswith("add(") for item in await client.completions(5, 7))
            # The source code may contain the URI that we translate.
            await client.insert(5, 2, f'int x = "{uri}";')
            while "cannot convert" not in messages(await client.next_diagnostics()):
                pass

    asyncio.run(main())
