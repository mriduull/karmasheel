"""Look for any use of Pillow's ImageMath, the condition for accepting CVE-2026-137940.

Searches this repository and everything this Python environment can import. It
prefers a false alarm to a miss, and raises InspectionError when it cannot look
at something. It reads code without running it, so it cannot prove that ImageMath
is unreachable; docs/PRE_MERGE_SECURITY.md lists what it cannot see.

Stdlib only. Used by audit_dependencies.py.
"""

from __future__ import annotations

import ast
import json
import mmap
import os
import re
import sys
from importlib import metadata
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SOURCE = {".py", ".pyw"}
# Names stay readable in compiled code. A .pth file can hold import lines.
OPAQUE = {".pyc", ".so", ".pyd", ".dll", ".dylib", ".pth"}
# Python loads __pycache__ files only next to their source, which is searched.
SKIPPED_FOLDERS = {".git", "node_modules", "__pycache__"}

MODULES = ("ImageMath", "_imagingmath")
MENTIONS = (b"ImageMath", b"_imagingmath")
PIL = re.compile(rb"\bPIL\b")
UNKNOWN = "\0"  # stands for a part of a string that is only known at run time
# In a string: a module path, import code, or a PIL module chosen at run time.
# Other sentences that mention the name are not a use.
STRING_USE = re.compile(
    r"[\w.:]*\b(ImageMath|_imagingmath)\b[\w.:]*"
    r"|.*\bimport\b.*\b(ImageMath|_imagingmath)\b.*"
    r"|.*\b(ImageMath|_imagingmath)\b.*\bimport\b.*"
    r"|PIL\.(\0|%|\{).*",
    re.DOTALL,
)


class InspectionError(Exception):
    """Something that can hold code could not be inspected."""


def _text(node):
    """The value of a string expression, with UNKNOWN for its variable parts."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else UNKNOWN
    if isinstance(node, ast.JoinedStr):
        return "".join(_text(part) for part in node.values)
    if isinstance(node, ast.FormattedValue):
        return _text(node.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _text(node.left) + _text(node.right)
    return UNKNOWN


def _is_use(node):
    if isinstance(node, ast.Import):
        return any(part in MODULES for name in node.names for part in name.name.split("."))
    if isinstance(node, ast.ImportFrom):
        parts = [*(node.module or "").split("."), *(name.name for name in node.names)]
        return any(part in MODULES for part in parts)
    if isinstance(node, ast.Attribute):
        return node.attr in MODULES
    if isinstance(node, ast.Name):
        return node.id in MODULES
    if isinstance(node, ast.Call) and node.args:
        # import_module(f".{name}", "PIL")
        package = [*node.args[1:], *(k.value for k in node.keywords if k.arg == "package")]
        return UNKNOWN in _text(node.args[0]) and _text(node.args[0]).startswith(".") and any(
            _text(argument) == "PIL" for argument in package
        )
    if isinstance(node, (ast.Constant, ast.JoinedStr, ast.BinOp)):
        return STRING_USE.fullmatch(_text(node)) is not None
    return False


def uses_in_source(source: bytes, name="<source>"):
    """Line numbers where Python source uses ImageMath. Comments and docstrings do not count."""
    # Parse only what can matter. The plain search first is much faster.
    if not any(name in source for name in MENTIONS) and not (
        b"PIL" in source and PIL.search(source)
    ):
        return []
    try:
        nodes = list(ast.walk(ast.parse(source, name)))
        docstrings = {
            id(node.value)
            for node in nodes
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        }
        return sorted({n.lineno for n in nodes if id(n) not in docstrings and _is_use(n)})
    except (SyntaxError, ValueError, RecursionError) as error:
        raise InspectionError(f"cannot parse {name}: {error}") from error


def _files(root, seen):
    """Every file below a folder, following links once and leaving out other environments."""

    def fail(error):
        raise InspectionError(f"cannot read {error.filename}: {error.strerror}") from error

    for folder, folders, files in os.walk(root, onerror=fail, followlinks=True):
        real = os.path.realpath(folder)
        if real in seen or (folder != str(root) and "pyvenv.cfg" in files):
            folders.clear()
            continue
        seen.add(real)
        folders[:] = [name for name in folders if name not in SKIPPED_FOLDERS]
        for name in files:
            yield Path(folder, name)


def _uses_in_file(path):
    is_library = ".so." in path.name  # such as libexample.so.1
    if path.suffix not in SOURCE | OPAQUE and not is_library:
        return []
    try:
        if path.suffix in SOURCE:
            return [f"{path}:{line}" for line in uses_in_source(path.read_bytes(), str(path))]
        with open(path, "rb") as file:
            if os.fstat(file.fileno()).st_size == 0:
                return []
            with mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as content:
                found = any(content.find(name) >= 0 for name in MENTIONS)
                return [f"{path} (compiled or .pth)"] if found else []
    except OSError as error:
        raise InspectionError(f"cannot read {path}: {error.strerror}") from error


def find_uses(repository=REPOSITORY, search_path=None):
    """Places that use ImageMath in the repository or in importable packages."""
    search_path = sys.path if search_path is None else search_path
    for distribution in metadata.distributions(path=list(search_path)):
        origin = json.loads(distribution.read_text("direct_url.json") or "{}")
        if origin.get("dir_info", {}).get("editable"):
            raise InspectionError(f"{distribution.name} is an editable install, stored elsewhere")

    roots = [Path(repository)]
    for entry in search_path:
        path = Path(entry or ".").resolve()
        if path.is_dir():
            roots.append(path)
        elif path.exists():
            raise InspectionError(f"cannot look inside {path}")
    if not Path(repository).is_dir():
        raise InspectionError(f"{repository} does not exist")

    # Pillow's own definition of the module, only where Pillow is installed.
    own = {
        file
        for root in roots[1:]
        for pattern in ("ImageMath.py", "_imagingmath.*")
        for file in (root / "PIL").glob(pattern)
    }
    if not any(file.name == "ImageMath.py" for file in own):
        raise InspectionError("Pillow's files were not found, so the search missed the packages")

    skipped = {file.resolve() for file in own} | {Path(__file__).resolve()}
    skipped_names = {file.name for file in skipped}
    seen = set()
    return [
        use
        for root in roots
        for path in _files(root, seen)
        if path.name not in skipped_names or path.resolve() not in skipped
        for use in _uses_in_file(path)
    ]
