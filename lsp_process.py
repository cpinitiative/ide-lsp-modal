import asyncio
import os
import signal
import tempfile
from pathlib import Path

from adapters.base import LanguageServerAdapter

# Large messages (completion lists, mostly) are read in pieces of up to twice this size.
PIPE_BUFFER_BYTES = 1 << 20


class ServerExited(Exception):
    pass


class LanguageServerProcess:
    """A language server speaking LSP over stdio, in a private temporary directory.

    See: https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/
    """

    _proc: asyncio.subprocess.Process

    def __init__(self, adapter: LanguageServerAdapter):
        self._adapter = adapter
        self._tmpdir = tempfile.TemporaryDirectory(prefix="lsp-", ignore_cleanup_errors=True)
        self.workdir = Path(self._tmpdir.name).resolve()

    async def __aenter__(self):
        try:
            command = self._adapter.command(self.workdir)
            self._proc = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                cwd=self.workdir,
                # Language servers process untrusted input and don't need the container's
                # environment, so don't give it to them.
                env={
                    "PATH": os.environ.get("PATH", os.defpath),
                    "LANG": "C.UTF-8",
                    "HOME": str(self.workdir),
                    "TMPDIR": str(self.workdir),
                    **self._adapter.env(self.workdir),
                },
                start_new_session=True,
                limit=PIPE_BUFFER_BYTES,
            )
        except BaseException:
            self._tmpdir.cleanup()
            raise
        return self

    async def __aexit__(self, exc_type, exc, tb):
        try:
            # There is no state worth saving, so skip the shutdown handshake. The group also
            # contains any helper processes the server started.
            try:
                os.killpg(self._proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await self._proc.wait()
        finally:
            self._tmpdir.cleanup()

    async def read(self) -> bytes:
        """Return the body of the next message from the server."""
        try:
            headers = await self._proc.stdout.readuntil(b"\r\n\r\n")
            for header in headers.split(b"\r\n"):
                name, _, value = header.partition(b":")
                if name.lower() == b"content-length":
                    return await self._proc.stdout.readexactly(int(value))
        except (asyncio.IncompleteReadError, ConnectionResetError):
            raise ServerExited() from None
        raise ValueError(f"Expected a Content-Length header, but got {headers!r}")

    def write(self, body: bytes) -> None:
        """Queue a message for the server. Follow up with `drain` to apply backpressure."""
        self._proc.stdin.write(b"Content-Length: %d\r\n\r\n%b" % (len(body), body))

    async def drain(self) -> None:
        try:
            await self._proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            raise ServerExited() from None

    def usage(self) -> str:
        """CPU time and peak memory so far, for the logs."""
        try:
            stat = Path(f"/proc/{self._proc.pid}/stat").read_text().rpartition(")")[2].split()
            status = Path(f"/proc/{self._proc.pid}/status").read_text()
        except OSError:
            return "exited"
        cpu_seconds = (int(stat[11]) + int(stat[12])) / os.sysconf("SC_CLK_TCK")
        peak_kib = next(
            (int(line.split()[1]) for line in status.splitlines() if line.startswith("VmHWM")), 0
        )
        return f"{cpu_seconds:.1f} CPU-s, {peak_kib // 1024} MiB peak"
