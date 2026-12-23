import os
import sys
from pathlib import Path

from .base import LanguageServerAdapter, is_notification


class PyrightAdapter(LanguageServerAdapter):
    def __init__(self, node: str, pyright: Path):
        self._node = node
        self._pyright = pyright

    def command(self, workdir: Path) -> list[str]:
        return [self._node, str(self._pyright / "langserver.index.js"), "--stdio"]

    def env(self, workdir: Path) -> dict[str, str]:
        # pyright runs `python` to find out where modules are. Make sure that it's ours, which has the
        # files from prepare_pyright.py.
        python_dir = os.path.dirname(sys.executable)
        return {"PATH": os.pathsep.join([python_dir, os.environ.get("PATH", os.defpath)])}

    def from_server(self, message: bytes) -> bytes | None:
        # The IDE doesn't show the log. The first messages even arrive before the response to the
        # client's initialize request, which confuses it.
        return None if is_notification(message, "window/logMessage") else message
