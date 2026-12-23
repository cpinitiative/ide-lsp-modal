from pathlib import Path


def is_notification(message: bytes, method: str) -> bool:
    """Whether a message from the server is a notification with this method, without parsing it."""
    return message.startswith(b'{"jsonrpc":"2.0","method":"%b"' % method.encode())


class LanguageServerAdapter:
    """Everything that is specific to one language server.

    One adapter instance serves one session. `workdir` is a private directory that is deleted when
    the session ends; it is also the server's working directory, $HOME and $TMPDIR.
    """

    def command(self, workdir: Path) -> list[str]:
        """Prepare `workdir` and return the command to run."""
        raise NotImplementedError

    def env(self, workdir: Path) -> dict[str, str]:
        return {}

    def from_client(self, message: dict) -> dict:
        """Return the message to send to the server."""
        return message

    def from_server(self, message: bytes) -> bytes | None:
        """Return the message to send to the client, or None to drop it."""
        return message

    def on_typing_paused(self, last_change: dict) -> dict | None:
        """Return an additional message for the server, or None.

        `last_change` is the latest textDocument/didChange. This is called shortly after it, unless
        another one follows, but at least every few seconds while the user keeps typing.
        """
        return None
