from pathlib import Path

from .base import LanguageServerAdapter, is_notification

CLIENT_URI = "file:///workspace/main.java"

PROJECT_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<projectDescription>
  <name>workspace</name>
  <comment></comment>
  <projects></projects>
  <buildSpec></buildSpec>
  <natures></natures>
</projectDescription>
"""

SETTINGS = {
    "java": {
        # Diagnostics come from the editor buffer. Builds only write unused .class files.
        "autobuild": {"enabled": False},
        "import": {"maven": {"enabled": False}, "gradle": {"enabled": False}},
    }
}

UNUSED_NOTIFICATIONS = ("language/status", "window/logMessage")

JVM_FLAGS = [
    # The JVM's defaults depend on the machine: on a 32-core host it uses 2.6 GiB per session.
    "-Xmx256m",
    "-XX:+ExitOnOutOfMemoryError",
    "-XX:ActiveProcessorCount=2",
    "-XX:+UseSerialGC",
    # Sessions are too short for the optimizing compiler to pay for itself.
    "-XX:TieredStopAtLevel=1",
    "-XX:-UsePerfData",
    "--sun-misc-unsafe-memory-access=allow",  # silences a warning about a dependency
    # The JVM logs to stdout by default, which would corrupt the protocol.
    "-Xlog:disable",
    "-Xlog:all=error:stderr",
]


def find_launcher(jdtls_home: Path) -> Path:
    [launcher] = jdtls_home.glob("plugins/org.eclipse.equinox.launcher_*.jar")
    return launcher


class JdtlsAdapter(LanguageServerAdapter):
    """Runs Eclipse jdtls in a throwaway workspace.

    jdtls needs the file to exist on disk in a workspace, and names it Main.java so that
    `public class Main` is accepted. The client only knows CLIENT_URI, so URIs are translated.
    """

    def __init__(self, java: str, jdtls_home: Path, cache_flags: list[str] | None = None):
        self._java = java
        self._jdtls_home = jdtls_home
        # prepare_jdtls.py creates these files. jdtls also works without them, but starting it then
        # takes twice as much CPU time.
        self._cache_flags = cache_flags or [
            f"-XX:SharedArchiveFile={jdtls_home / 'classes.jsa'}",
            f"-Djdt.core.sharedIndexLocation={jdtls_home / 'index'}",
        ]

    def command(self, workdir: Path) -> list[str]:
        workspace = workdir / "workspace"
        workspace.mkdir()
        (workspace / ".project").write_text(PROJECT_XML)
        (workspace / "Main.java").touch()
        self._workdir_uri = workdir.as_uri()
        self._workspace_uri = workspace.as_uri()
        self._file_uri = (workspace / "Main.java").as_uri()

        return [
            self._java,
            *JVM_FLAGS,
            *self._cache_flags,
            f"-Djava.io.tmpdir={workdir}",
            "-Declipse.application=org.eclipse.jdt.ls.core.id1",
            "-Declipse.product=org.eclipse.jdt.ls.core.product",
            # Sessions share the read-only configuration and only write to their own.
            f"-Dosgi.sharedConfiguration.area={self._jdtls_home / 'config_linux'}",
            "-Dosgi.sharedConfiguration.area.readOnly=true",
            "-Dosgi.configuration.cascaded=true",
            "-jar",
            str(find_launcher(self._jdtls_home)),
            "-configuration",
            str(workdir / "configuration"),
            "-data",
            str(workdir / "data"),
        ]

    def from_client(self, message: dict) -> dict:
        if message.get("method") == "initialize":
            params = message["params"]
            params["rootUri"] = self._workspace_uri
            params["workspaceFolders"] = [{"uri": self._workspace_uri, "name": "workspace"}]
            params["initializationOptions"] = {"settings": SETTINGS}
            # jdtls would report progress about 1,000 times per minute.
            params.setdefault("capabilities", {}).setdefault("window", {})["workDoneProgress"] = False
        return self._translate(message)

    def _translate(self, value):
        if isinstance(value, str):
            return value.replace(CLIENT_URI, self._file_uri)
        if isinstance(value, list):
            return [self._translate(item) for item in value]
        if isinstance(value, dict):
            # Leave the source code alone: it may legitimately contain the URI.
            return {k: v if k == "text" else self._translate(v) for k, v in value.items()}
        return value

    def from_server(self, message: bytes) -> bytes | None:
        if any(is_notification(message, method) for method in UNUSED_NOTIFICATIONS):
            return None
        # The path contains the random session directory, so it can't occur in the source code.
        message = message.replace(self._file_uri.encode(), CLIENT_URI.encode())
        # jdtls also reports problems with the project.
        if is_notification(message, "textDocument/publishDiagnostics"):
            return None if self._workdir_uri.encode() in message else message
        return message
