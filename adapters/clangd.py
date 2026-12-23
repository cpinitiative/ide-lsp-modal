from pathlib import Path

from .base import LanguageServerAdapter, is_notification

CONFIG = """\
Index:
  # By default, clangd parses the whole standard library a second time to offer symbols from headers
  # that the file doesn't include. That costs as much as opening the file itself.
  StandardLibrary: No
"""


class ClangdAdapter(LanguageServerAdapter):
    """Runs clangd so that it only parses the file when somebody needs the result.

    By default, clangd parses the file after nearly every keystroke to publish diagnostics that are
    outdated 100 ms later. We use its wantDiagnostics extension to ask for diagnostics only when the
    user pauses. Requests such as completion always see the latest edits regardless.

    See https://clangd.llvm.org/extensions#force-diagnostics-generation
    """

    def __init__(self, clangd: str, compiler_options: str | None = None):
        self._clangd = clangd
        self._compiler_options = compiler_options or ""

    def command(self, workdir: Path) -> list[str]:
        self._workdir_uri = workdir.as_uri().encode()
        (workdir / "compile_flags.txt").write_text("\n".join(self._compiler_options.split()))
        (workdir / "clangd").mkdir()
        (workdir / "clangd" / "config.yaml").write_text(CONFIG)
        return [
            self._clangd,
            "--log=error",
            "--background-index=false",
            "--malloc-trim",
            f"--compile-commands-dir={workdir}",
        ]

    def env(self, workdir: Path) -> dict[str, str]:
        return {
            "XDG_CONFIG_HOME": str(workdir),
            # Building the preamble needs a lot of memory for a moment. By default, glibc keeps most
            # of it: in a pool per thread, and scattered over the heap because it allocates
            # increasingly large blocks there. Setting the thresholds to their initial value stops
            # them from growing.
            "MALLOC_ARENA_MAX": "1",
            "MALLOC_MMAP_THRESHOLD_": str(128 * 1024),
            "MALLOC_TRIM_THRESHOLD_": str(128 * 1024),
        }

    def from_client(self, message: dict) -> dict:
        if message.get("method") == "textDocument/didChange":
            message["params"]["wantDiagnostics"] = False
        return message

    def from_server(self, message: bytes) -> bytes | None:
        # clangd also reports problems with config.yaml, even if there are none.
        if is_notification(message, "textDocument/publishDiagnostics"):
            return None if self._workdir_uri in message else message
        return message

    def on_typing_paused(self, last_change: dict) -> dict | None:
        # If a request already made clangd parse this version, it reuses the result.
        return {
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {
                "textDocument": last_change["params"]["textDocument"],
                "contentChanges": [],
                "wantDiagnostics": True,
            },
        }
