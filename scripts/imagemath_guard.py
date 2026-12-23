"""Look for any use of Pillow's ImageMath, the condition for accepting CVE-2026-137940.

Searches this repository and everything this Python environment can import. It
prefers a false alarm to a miss, and raises InspectionError when it cannot look
at something. It reads code without running it, so it cannot prove that ImageMath
is unreachable; docs/PRE_MERGE_SECURITY.md lists what it cannot see.

Stdlib only. Used by audit_dependencies.py.
"""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import marshal
import mmap
import os
import re
import subprocess
import sys
from importlib import metadata
from importlib.util import MAGIC_NUMBER
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
FINGERPRINTS = Path(__file__).resolve().with_name("pillow_fingerprints.json")
SOURCE = {".py", ".pyw"}
# Names stay readable in compiled code. A .pth file can hold import lines.
OPAQUE = {".pyc", ".so", ".pyd", ".dll", ".dylib", ".pth"}
CACHED = re.compile(r"(?P<module>\w+)\.(?P<tag>[\w-]+)(\.opt-(?P<level>[12]))?\.pyc")
OUTDATED = "compiled, and differs from its source; delete it if it is only outdated"
PILLOW_FILE = re.compile(r"PIL/(ImageMath\.py|_imagingmath\.([\w-]+\.)?(so|pyd))")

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
        if isinstance(node.value, bytes):  # exec() accepts code as bytes
            return node.value.decode("utf-8", "replace")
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


def _check_fingerprints(version, digests):
    """Refuse files that are not, byte for byte, those of one reviewed official wheel.

    The installed package's own checksums cannot show this: whoever makes a fake
    package also writes its checksums.
    """
    try:
        trusted = json.loads(FINGERPRINTS.read_text(encoding="utf-8"))
        trusted_version = trusted["version"]
        wheels = {wheel["filename"]: dict(wheel["files"]) for wheel in trusted["wheels"]}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise InspectionError(f"cannot read the trusted fingerprints: {error!r}") from error
    if version != trusted_version:
        raise InspectionError(
            f"no trusted fingerprints for Pillow {version}, only for {trusted_version}"
        )
    if digests in wheels.values():
        return
    if any(digests.keys() == files.keys() for files in wheels.values()):
        raise InspectionError(
            f"the installed {' or '.join(sorted(digests))} differs from the official Pillow wheel"
        )
    raise InspectionError(
        f"no trusted fingerprints for this build of Pillow ({', '.join(sorted(digests))}); "
        f"reviewed wheels: {', '.join(wheels) or 'none'}"
    )


def _pillow_files(search_path):
    """Pillow's own definition of the module: its source and its compiled part.

    Trusted only if the one installed Pillow lists them with matching checksums,
    and they are those of a reviewed official wheel.
    """
    installed = [
        distribution
        for distribution in metadata.distributions(path=search_path)
        if (distribution.metadata["Name"] or "").lower() == "pillow"
    ]
    if len(installed) != 1:
        raise InspectionError(f"expected one installed Pillow, found {len(installed)}")

    own, digests = {}, {}
    for entry in installed[0].files or []:
        if not PILLOW_FILE.fullmatch(entry.as_posix()):
            continue
        path = Path(entry.locate()).resolve()
        try:
            digest = hashlib.sha256(path.read_bytes()).digest()
        except OSError as error:
            raise InspectionError(f"cannot read {path}: {error.strerror}") from error
        expected = base64.urlsafe_b64encode(digest).decode().rstrip("=")
        if entry.hash is None or (entry.hash.mode, entry.hash.value) != ("sha256", expected):
            raise InspectionError(f"{path} does not match Pillow's list of files")
        own[path] = path.suffix
        digests[entry.as_posix()] = digest.hex()
    if sorted(suffix == ".py" for suffix in own.values()) != [False, True]:
        raise InspectionError("Pillow's list of files does not name ImageMath and its compiled part")
    _check_fingerprints(installed[0].version, digests)

    folder = next(iter(own)).parent
    for root in search_path:
        for other in (Path(root, "PIL"), Path(root, "PIL.py")):
            if other.exists() and other.resolve() != folder:
                raise InspectionError(f"{other} can be imported in place of Pillow")
    return set(own)


def _is_separate_environment(folder, repository):
    """Whether a folder is a virtual environment that is not part of the repository.

    A marker file such as pyvenv.cfg is not enough. The folder must have the layout
    of an environment, and the repository must track nothing in it. A checkout
    in CI therefore has none. The running environment is never separate.
    """
    if folder.resolve() == Path(sys.prefix).resolve():
        return False
    unix = (folder / "bin/python").is_file() and any(folder.glob("lib/python3*/site-packages"))
    windows = (folder / "Scripts/python.exe").is_file() and (folder / "Lib/site-packages").is_dir()
    if not unix and not windows:
        return False
    # Variables such as GIT_DIR, set in Git hooks, could point to another repository.
    environ = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    try:
        tracked = subprocess.run(
            ["git", "-C", str(repository), "ls-files", "-z", "--", str(folder.absolute())],
            capture_output=True,
            check=True,
            env=environ,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return not tracked.stdout


def _files(root, seen, is_left_out=lambda folder: False):
    """Every file below a folder, following links and visiting each folder once."""

    def fail(error):
        raise InspectionError(f"cannot read {error.filename}: {error.strerror}") from error

    for folder, folders, files in os.walk(root, onerror=fail, followlinks=True):
        real = os.path.realpath(folder)
        if real in seen or ("pyvenv.cfg" in files and is_left_out(Path(folder))):
            folders.clear()
            continue
        seen.add(real)
        for name in files:
            yield Path(folder, name)


def _matches_source(cached, source, content):
    """Whether a __pycache__ file is what its source compiles to, so that the source decides."""
    name = CACHED.fullmatch(cached.name)
    if name is None or name["tag"] != sys.implementation.cache_tag:
        return False
    try:
        level = int(name["level"] or 0)
        code = compile(source.read_bytes(), source, "exec", dont_inherit=True, optimize=level)
        return content[:4] == MAGIC_NUMBER and marshal.loads(content[16:]) == code
    except (OSError, SyntaxError, ValueError, EOFError, TypeError):
        return False


def _uses_in_file(path):
    is_library = ".so." in path.name  # such as libexample.so.1
    if path.suffix not in SOURCE | OPAQUE and not is_library:
        return []
    try:
        if path.suffix in SOURCE:
            return [f"{path}:{line}" for line in uses_in_source(path.read_bytes(), str(path))]
        if path.suffix == ".pyc":
            content = path.read_bytes()
            if not any(name in content for name in MENTIONS):
                return []
            source = path.parent.parent / f"{path.name.split('.')[0]}.py"
            if path.parent.name != "__pycache__" or not source.is_file():
                return [f"{path} (compiled or .pth)"]
            if _matches_source(path, source, content):
                return []
            return [f"{path} ({OUTDATED})"]
        with open(path, "rb") as file:
            if os.fstat(file.fileno()).st_size == 0:
                return []
            with mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as content:
                found = any(content.find(name) >= 0 for name in MENTIONS)
                return [f"{path} (compiled or .pth)"] if found else []
    except OSError as error:
        raise InspectionError(f"cannot read {path}: {error.strerror}") from error


def find_uses(repository=REPOSITORY, search_path=None, left_out=None):
    """Places that use ImageMath in the repository or in importable packages.

    Adds the virtual environments that were not searched to the list ``left_out``.
    """
    repository = Path(repository)
    if not repository.is_dir():
        raise InspectionError(f"{repository} does not exist")
    roots = []
    for entry in sys.path if search_path is None else search_path:
        path = Path(entry or ".").resolve()
        if path.is_dir():
            if path not in roots:
                roots.append(path)
        elif path.exists():
            raise InspectionError(f"cannot look inside {path}")

    paths = [str(root) for root in roots]
    for distribution in metadata.distributions(path=paths):
        origin = json.loads(distribution.read_text("direct_url.json") or "{}")
        if origin.get("dir_info", {}).get("editable"):
            raise InspectionError(f"{distribution.name} is an editable install, stored elsewhere")

    # This file names the module in order to look for it.
    skipped = _pillow_files(paths) | {Path(__file__).resolve()}
    skipped_names = {file.name for file in skipped}

    def is_left_out(folder):
        separate = _is_separate_environment(folder, repository)
        if separate and left_out is not None:
            left_out.append(folder)
        return separate

    # Everything importable comes first and in full. Only the rest of the
    # repository can contain environments that this one does not use.
    seen = set()
    searches = [_files(root, seen) for root in roots] + [_files(repository, seen, is_left_out)]
    return [
        use
        for files in searches
        for path in files
        if path.name not in skipped_names or path.resolve() not in skipped
        for use in _uses_in_file(path)
    ]
