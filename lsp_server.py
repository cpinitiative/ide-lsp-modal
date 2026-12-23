import modal

NODE_VERSION = "22.24.0"
PYRIGHT_VERSION = "1.1.414"
LLVM_VERSION = "23.1.8"

image = (
    modal.Image.debian_slim()
    .apt_install("wget", "xz-utils")
    .pip_install("fastapi[standard]")
    .run_commands(
        f"wget -nv https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-linux-x64.tar.xz -O /tmp/node.tar.xz",
        "mkdir -p /opt/node && tar -xf /tmp/node.tar.xz -C /opt/node --strip-components=1",
        "rm /tmp/node.tar.xz",
        f"PATH=/opt/node/bin:$PATH npm install --prefix /opt/pyright pyright@{PYRIGHT_VERSION}",
    )
    .add_local_python_source("prepare_pyright", copy=True)
    .run_commands("python /root/prepare_pyright.py")
    .run_commands(
        # LLVM's own release builds use profile-guided and link-time optimization, unlike the ones of
        # github.com/clangd, and use less CPU. The archive is 2 GB, but we only keep 120 MB of it.
        "mkdir -p /opt/clangd",
        f"wget -nv https://github.com/llvm/llvm-project/releases/download/llvmorg-{LLVM_VERSION}/LLVM-{LLVM_VERSION}-Linux-X64.tar.xz -O- "
        "| tar -xJ -C /opt/clangd --strip-components=1 --wildcards '*/bin/clangd' '*/lib/clang/*/include/*'",
        "/opt/clangd/bin/clangd --version",
    )
    .run_commands(
        "wget -nv https://github.com/adoptium/temurin25-binaries/releases/download/jdk-25.0.3%2B9/OpenJDK25U-jdk_x64_linux_hotspot_25.0.3_9.tar.gz -O /tmp/jdk.tar.gz",
        "mkdir -p /opt/java && tar -xzf /tmp/jdk.tar.gz -C /opt/java --strip-components=1",
        "rm /tmp/jdk.tar.gz",
        "wget -nv https://download.eclipse.org/jdtls/snapshots/jdt-language-server-1.64.0-202611061638.tar.gz -O /tmp/jdtls.tar.gz",
        "mkdir -p /opt/jdtls && tar -xzf /tmp/jdtls.tar.gz -C /opt/jdtls",
        "rm /tmp/jdtls.tar.gz",
    )
    .add_local_python_source("adapters", "lsp_process", "prepare_jdtls", copy=True)
    .run_commands("python /root/prepare_jdtls.py /opt/java/bin/java /opt/jdtls")
    .add_local_python_source("session", "web")
)

app = modal.App("lsp-server", image=image)


# One websocket is one input. Modal bills what a container uses, or what it reserves if that is more.
# Even the default reservation (0.125 cores) is about what several sessions use, so sessions of all
# languages share containers.
@app.function(timeout=4 * 60 * 60)
@modal.concurrent(max_inputs=20)
@modal.asgi_app()
def main():
    from web import web_app

    return web_app
