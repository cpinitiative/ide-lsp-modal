"""Runs at image build time: gives pyright documentation for the modules that are implemented in C.

pyright's type stubs have no documentation, so it looks for the source of every function it shows.
C modules such as builtins have none, but pyright searches the whole import graph for it whenever
somebody types `print(`, which used to be two thirds of its CPU time. Giving it something to find is
much cheaper, and shows users the documentation as a bonus.

This writes files with only the documentation next to the installed packages of the Python that runs
it, and adds them to the end of its module search path. pyright asks Python for that path. Python
itself never loads them, because it finds the real modules first.
"""

import importlib
import inspect
import sys
import sysconfig
from pathlib import Path


def render(name: str, value: object, indent: str = "") -> str:
    doc = inspect.getdoc(value)
    if not name.isidentifier() or not doc or "See help(type" in doc:
        return ""
    body = f"{indent}    {doc!r}\n"
    if inspect.isclass(value):
        members = (render(n, v, indent + "    ") for n, v in vars(value).items())
        return f"{indent}class {name}:\n{body}{''.join(members)}\n"
    if callable(value):
        return f"{indent}def {name}(*args, **kwargs):\n{body}\n"
    return ""


def c_modules() -> list[str]:
    extensions = Path(sysconfig.get_path("platstdlib"), "lib-dynload").glob("*.so")
    names = {*sys.builtin_module_names, *(path.name.split(".")[0] for path in extensions)}
    return sorted(name for name in names if "test" not in name)


def main() -> None:
    site_packages = Path(sysconfig.get_path("purelib"))
    docs = site_packages / "pyright-docs"
    docs.mkdir(exist_ok=True)
    for name in c_modules():
        try:
            members = vars(importlib.import_module(name))
        except ImportError:  # some extensions need libraries that aren't installed
            continue
        source = "".join(render(n, v) for n, v in members.items() if not n.startswith("__"))
        compile(source, name, "exec")
        (docs / f"{name}.py").write_text(source)
    (site_packages / "pyright-docs.pth").write_text(f"{docs.name}\n")


if __name__ == "__main__":
    main()
