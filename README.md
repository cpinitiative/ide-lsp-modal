# Language Servers on Modal

This repo contains the code necessary to run language servers on [Modal](https://modal.com/), used by the [USACO Guide IDE](https://ide.usaco.guide/).

## Overview

Modal provides serverless function execution, allowing us to scale up or scale down the number of machines running these language servers. This previously was quite challenging to do without Modal -- we had to provision a large VM to handle peak traffic to the USACO Guide IDE, but this VM sat idle most of the time and frequently crashed, requiring a manual restart. Additionally, Modal provides a far superior developer experience compared to managing our own servers.

One concern is that Modal does not guarantee where your functions will run. If the function ends up running on a server that's far away from the end user, the latency for the language server may be quite high, which is undesireable. In practice though, the latency seems to be very good.

Another concern is Modal could preempt the container while a user is connected. This isn't too bad -- the user can just reload the page.

## How it works

Each websocket connection gets its own language server process in its own temporary directory. Each websocket message is one LSP message.

| Endpoint | Server | Document |
| --- | --- | --- |
| `/clangd?compiler_options=...` | clangd from LLVM | `file:///workspace/main.cpp` |
| `/pyright` | pyright | `file:///workspace/main.py` |
| `/jdtls` | Eclipse JDT language server | `file:///workspace/main.java` |

- `lsp_server.py`: the Modal app and its image.
- `web.py`: the websocket endpoints. This part doesn't depend on Modal.
- `session.py`: relays messages between a websocket and a language server process.
- `lsp_process.py`: runs a language server.
- `adapters/`: what is specific to each language server.
- `prepare_*.py`: run while the image is built, so that sessions have less to do.

### Closing connections

The server closes the connection with code

- 1000 if the client hasn't sent a request or notification for 5 minutes. With `?reconnect=1`, clients promise to reconnect when the user comes back, and this happens after 2.5 minutes.
- 1011 if the language server crashed.

Modal may also close it at any time because it stopped the container, and does so after 4 hours.

### Keeping it cheap

Modal bills for the CPU time and memory that the language servers use. The language servers are designed for big projects and one user per machine, so most of the work here is to stop them from doing things that don't matter for a single small file:

- clangd parses the file whenever a request needs it, rather than after every keystroke, and publishes diagnostics when the user pauses. It doesn't index the standard library, and returns freed memory. clang-tidy stays on: it costs next to nothing, and finds mistakes such as `unique` without `erase`.
- pyright gets a source file for each Python module that is implemented in C. Otherwise it searches for one whenever it shows a function such as `print`.
- jdtls runs with a small heap and without the optimizing compiler, and starts from a class archive and a search index of the JDK that are built once. It doesn't report progress, which was 95% of its messages.

The IDE runs the language servers in the user's browser when it can. With `?reason=...` it says why it needs this server instead, and the line that is logged for each session starts with that: `clangd 'low-memory' session ended ...`. The reasons are in the IDE's `src/lib/lsp/backends.ts`.

The logs have the CPU time and peak memory of each session. When upgrading a language server, compare them before and after.

## Setup

```bash
pip install -r requirements.txt
```

This pins the Modal client. Modal records the client version on each deploy and retires old ones, so deploy from an environment with these requirements installed.


## Development

```bash
modal serve lsp_server.py
```

### Running locally

`web.py` runs without Modal. The environment variables say where the language servers are, and the defaults are their locations in the Modal image:

```bash
pip install -r requirements-dev.txt
export CLANGD=.../bin/clangd            # needs ../lib/clang relative to it
export NODE=.../bin/node
export PYRIGHT=.../node_modules/pyright
export JAVA=.../bin/java                # JDK 25
export JDTLS_HOME=.../jdtls
python prepare_pyright.py               # once; writes to this Python's site-packages
python prepare_jdtls.py $JAVA $JDTLS_HOME  # once
uvicorn web:web_app
```

### Tests

```bash
pytest
```

This uses the same environment variables, and skips the tests of language servers that it can't find.

## Deployment

```bash
MODAL_IMAGE_BUILDER_VERSION=2025.06 modal deploy --env claude lsp_server.py
```

The IDE uses the deployment in the `claude` environment of the `cpinitiative` workspace. Its URL is in the IDE's `.env`.

The workspace may still default to Modal's 2023.12 image builder, whose Debian 11 base can no longer install apt packages. Setting `MODAL_IMAGE_BUILDER_VERSION=2025.06` builds this app on Debian 12 instead. It can be dropped once the workspace's image builder is updated in the Modal dashboard.
