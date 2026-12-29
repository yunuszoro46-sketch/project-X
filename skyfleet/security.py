"""Shared AST security checker, runtime sandbox builtins, and similarity normalizer."""

from __future__ import annotations

import ast
import builtins
import hashlib
from typing import Any, Iterable

ALLOWED_MODULES: frozenset[str] = frozenset(
    {
        "math",
        "heapq",
        "collections",
        "itertools",
        "statistics",
        "random",
        "dataclasses",
        "typing",
        "functools",
        "bisect",
        "copy",
        "enum",
        "json",
        "__future__",
        "numpy",
        "skyfleet.helpers",
    }
)

BLOCKED_MODULE_PREFIXES: tuple[str, ...] = (
    "numpy.ctypeslib",
    "numpy.f2py",
    "numpy.distutils",
    "numpy.testing",
    "numpy.lib.npyio",
    "numpy.lib._npyio_impl",
)

BLOCKED_BUILTINS: frozenset[str] = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "__import__",
        "breakpoint",
        "input",
        "globals",
        "locals",
        "vars",
        "dir",
        "memoryview",
        "help",
        "exit",
        "quit",
        "setattr",
        "delattr",
    }
)

# High-risk builtins blocked even on bare Load (prevents aliasing like `f = open`).
# `getattr` is handled separately so direct constant-attribute `getattr(obj, "x")` is allowed
# while aliasing (`g = getattr`), dynamic attribute names, and dunder access remain blocked.
BLOCKED_ALIAS_NAMES: frozenset[str] = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "__import__",
        "breakpoint",
        "globals",
        "locals",
        "memoryview",
        "setattr",
        "delattr",
        "SystemExit",
        "KeyboardInterrupt",
        "BaseException",
    }
)

BLOCKED_IMPORT_NAMES: frozenset[str] = frozenset(
    {
        "bltns",
        "sys",
        "_sys",
        "_os",
        "inspect",
        "builtins",
        "os",
        "io",
        "importlib",
        "subprocess",
        "shutil",
        "socket",
        "ctypes",
        "pathlib",
        "load",
        "save",
        "savez",
        "savez_compressed",
        "loadtxt",
        "savetxt",
        "genfromtxt",
        "fromfile",
        "memmap",
        "tofile",
    }
)

BLOCKED_PRIVATE_ATTRS: frozenset[str] = frozenset(
    {
        "_sys",
        "_os",
        "bltns",
    }
)

BLOCKED_NUMPY_IO_ATTRS: frozenset[str] = frozenset(
    {
        "load",
        "save",
        "savez",
        "savez_compressed",
        "loadtxt",
        "savetxt",
        "genfromtxt",
        "fromfile",
        "memmap",
        "tofile",
        "ctypeslib",
        "f2py",
        "distutils",
        "testing",
    }
)

BLOCKED_DUNDER_ATTRS: frozenset[str] = frozenset(
    {
        "__subclasses__",
        "__bases__",
        "__mro__",
        "__class__",
        "__getattribute__",
        "__setattr__",
        "__delattr__",
        "__reduce__",
        "__reduce_ex__",
        "__globals__",
        "__code__",
        "__closure__",
        "__builtins__",
        "__import__",
        "__loader__",
        "__spec__",
        "__dict__",
        "__func__",
        "__self__",
        "__module__",
        "__wrapped__",
        "gi_frame",
        "cr_frame",
        "ag_frame",
        "tb_frame",
        "f_globals",
        "f_builtins",
        "f_locals",
        "f_back",
        "f_code",
    }
)


def _is_allowed_module(module_name: str, extra_allowed: Iterable[str] = ()) -> bool:
    for blocked in BLOCKED_MODULE_PREFIXES:
        if module_name == blocked or module_name.startswith(blocked + "."):
            return False

    allowed = ALLOWED_MODULES | frozenset(extra_allowed)
    if module_name in allowed:
        return True
    top = module_name.split(".", 1)[0]
    if top in allowed and top != "skyfleet":
        return True
    return False


def build_safe_builtins(extra_allowed_modules: Iterable[str] = ()) -> dict[str, Any]:
    """Build restricted builtins dict blocking unsafe primitives and unapproved imports."""
    safe: dict[str, Any] = {}
    for name, obj in builtins.__dict__.items():
        if name in BLOCKED_BUILTINS:
            continue
        safe[name] = obj

    real_import = builtins.__import__
    real_getattr = builtins.getattr

    def _safe_import(
        name: str,
        globals: dict[str, Any] | None = None,
        locals: dict[str, Any] | None = None,
        fromlist: tuple[str, ...] | list[str] = (),
        level: int = 0,
    ) -> Any:
        if level != 0:
            raise ImportError("Relative imports are not allowed.")
        if not _is_allowed_module(name, extra_allowed_modules):
            raise ImportError(f"Module '{name}' is not in the allowed imports list.")
        if fromlist:
            for item in fromlist:
                if isinstance(item, str) and (
                    item in BLOCKED_IMPORT_NAMES or item in BLOCKED_DUNDER_ATTRS
                ):
                    raise ImportError(f"Importing '{item}' from '{name}' is not allowed.")
        return real_import(name, globals, locals, fromlist, level)

    def _safe_getattr(obj: Any, name: str, *default: Any) -> Any:
        if isinstance(name, str) and (
            name in BLOCKED_DUNDER_ATTRS
            or name in BLOCKED_PRIVATE_ATTRS
            or name.startswith("__")
        ):
            raise AttributeError(f"Access to '{name}' is not allowed.")
        return real_getattr(obj, name, *default)

    safe["__import__"] = _safe_import
    safe["getattr"] = _safe_getattr
    return safe


def validate_bot_source(
    source_code: str,
    extra_allowed_modules: Iterable[str] = (),
) -> tuple[bool, list[str]]:
    """Validate participant bot source code using Python AST inspection.

    Returns (is_valid, error_messages).
    """
    errors: list[str] = []
    if not isinstance(source_code, str) or not source_code.strip():
        return False, ["Bot source file is empty."]

    try:
        tree = ast.parse(source_code)
    except SyntaxError as exc:
        return False, [f"SyntaxError at line {exc.lineno}: {exc.msg}"]

    has_controller_class = False
    call_func_ids = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}

    # Collect aliases pointing to numpy so we can block np.load / np.save / etc.
    numpy_aliases: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for alias in n.names:
                if alias.name == "numpy" or alias.name.startswith("numpy."):
                    numpy_aliases.add(alias.asname or alias.name.split(".", 1)[0])

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "SkyFleetController":
            has_controller_class = True

        elif isinstance(node, ast.Import):
            for alias in node.names:
                if not _is_allowed_module(alias.name, extra_allowed_modules):
                    errors.append(
                        f"Line {node.lineno}: disallowed import '{alias.name}'."
                    )
                elif alias.name == "skyfleet.helpers" and alias.asname is None:
                    errors.append(
                        f"Line {node.lineno}: use 'from skyfleet.helpers import ...' or 'import skyfleet.helpers as h'."
                    )

        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level and node.level > 0:
                errors.append(
                    f"Line {node.lineno}: relative imports are not allowed."
                )
            elif not _is_allowed_module(mod, extra_allowed_modules):
                errors.append(
                    f"Line {node.lineno}: disallowed import from '{mod}'."
                )
            else:
                for alias in node.names:
                    if alias.name in BLOCKED_IMPORT_NAMES or alias.name in BLOCKED_DUNDER_ATTRS:
                        errors.append(
                            f"Line {node.lineno}: disallowed import '{alias.name}' from '{mod}'."
                        )
                    elif alias.name == "*" and (mod == "numpy" or mod.startswith("numpy.")):
                        errors.append(
                            f"Line {node.lineno}: wildcard import from '{mod}' is not allowed."
                        )

        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in BLOCKED_BUILTINS:
                errors.append(
                    f"Line {node.lineno}: disallowed builtin call '{func.id}()'."
                )
            elif isinstance(func, ast.Name) and func.id == "getattr":
                if len(node.args) < 2:
                    errors.append(
                        f"Line {node.lineno}: getattr() requires at least 2 arguments."
                    )
                elif isinstance(node.args[1], ast.Constant) and isinstance(
                    node.args[1].value, str
                ):
                    attr_val = node.args[1].value
                    if (
                        attr_val.startswith("__")
                        or attr_val in BLOCKED_DUNDER_ATTRS
                        or attr_val in BLOCKED_PRIVATE_ATTRS
                    ):
                        errors.append(
                            f"Line {node.lineno}: disallowed dunder/private getattr('{attr_val}')."
                        )
                else:
                    errors.append(
                        f"Line {node.lineno}: dynamic getattr() attribute name is not allowed."
                    )

        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id in BLOCKED_ALIAS_NAMES:
                errors.append(
                    f"Line {node.lineno}: disallowed builtin reference '{node.id}'."
                )
            elif node.id == "getattr" and id(node) not in call_func_ids:
                errors.append(
                    f"Line {node.lineno}: disallowed builtin reference 'getattr'."
                )

        elif isinstance(node, ast.Attribute):
            if node.attr in BLOCKED_DUNDER_ATTRS or node.attr in BLOCKED_PRIVATE_ATTRS:
                errors.append(
                    f"Line {node.lineno}: disallowed attribute access '.{node.attr}'."
                )
            elif (
                node.attr in BLOCKED_NUMPY_IO_ATTRS
                and isinstance(node.value, ast.Name)
                and node.value.id in numpy_aliases
            ):
                errors.append(
                    f"Line {node.lineno}: disallowed numpy attribute access '{node.value.id}.{node.attr}'."
                )

        elif isinstance(node, ast.MatchClass):
            for kwd_attr in node.kwd_attrs:
                if (
                    kwd_attr in BLOCKED_DUNDER_ATTRS
                    or kwd_attr in BLOCKED_PRIVATE_ATTRS
                    or kwd_attr.startswith("__")
                ):
                    errors.append(
                        f"Line {node.lineno}: disallowed match pattern attribute '{kwd_attr}'."
                    )

    if not has_controller_class:
        errors.append("Missing required class 'SkyFleetController'.")

    return len(errors) == 0, errors


def normalized_ast_fingerprint(source_code: str) -> tuple[str, list[str]]:
    """Produce a normalized AST hash and token shingles for duplicate detection."""
    raw_hash = hashlib.sha256(source_code.encode("utf-8", errors="replace")).hexdigest()
    try:
        tree = ast.parse(source_code)
    except SyntaxError:
        return raw_hash, []

    tokens: list[str] = []
    for node in ast.walk(tree):
        tag = type(node).__name__
        if isinstance(node, ast.Constant):
            val_type = type(node.value).__name__
            tokens.append(f"{tag}:{val_type}")
        else:
            tokens.append(tag)

    if len(tokens) < 5:
        shingles = ["-".join(tokens)] if tokens else []
    else:
        shingles = [
            "-".join(tokens[i : i + 5]) for i in range(len(tokens) - 4)
        ]
    ast_hash = hashlib.sha256("|".join(tokens).encode("utf-8")).hexdigest()
    return ast_hash, shingles
