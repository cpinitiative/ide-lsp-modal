import threading
import time

import pytest
import uvicorn

from web import web_app


@pytest.fixture(scope="session")
def server_url():
    server = uvicorn.Server(uvicorn.Config(web_app, port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"ws://127.0.0.1:{port}"
    server.should_exit = True
    thread.join()
