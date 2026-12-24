"""Static analysis of generated experiment code (AST), before anything runs.

A second safety layer behind the sandbox (which already has no network): the code may only
import the standard library minus networking/process modules, plus the scientific stack
preinstalled in the sandbox image; it may not spawn processes, evaluate strings as code,
delete directory trees, or touch absolute paths outside its working directory. It must set
seeds, write results.json and support the quick SMOKE mode. Findings feed the CODE-* rules.
"""

import ast
import sys
from dataclasses import dataclass, field

THIRD_PARTY = {"numpy", "pandas", "scipy", "sklearn", "matplotlib"}
FORBIDDEN_MODULES = {
    "socket",
    "ssl",
    "subprocess",
    "multiprocessing",
    "ctypes",
    "http",
    "urllib",
    "ftplib",
    "smtplib",
    "telnetlib",
    "xmlrpc",
    "asyncio",
    "importlib",
    "pty",
    "requests",
    "httpx",
    "aiohttp",
    "urllib3",
    "webbrowser",
    "socketserver",
    "selectors",
    "concurrent",
    "threading",
    "pickle",
    "shelve",
    "marshal",
}
FORBIDDEN_CALLS = {
    "eval",
    "exec",
    "compile",
    "__import__",
    "os.system",
    "os.popen",
    "os.fork",
    "os.kill",
    "os.execv",
    "os.execve",
    "os.execl",
    "os.execvp",
    "os.spawnl",
    "os.spawnv",
    "os.posix_spawn",
    "os.putenv",
    "shutil.rmtree",
    "os.removedirs",
    "os.chmod",
    "os.chown",
    "os.symlink",
    "os.link",
}
ALLOWED_ROOT = "/home/user/exp"
SEED_CALLS = {"seed", "default_rng", "manual_seed", "RandomState"}


@dataclass
class StaticReport:
    syntax_errors: list[str] = field(default_factory=list)
    forbidden: list[str] = field(default_factory=list)
    unknown_imports: list[str] = field(default_factory=list)
    absolute_paths: list[str] = field(default_factory=list)
    seeds_set: bool = False
    writes_results: bool = False
    reads_smoke: bool = False
    entrypoint_present: bool = False


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def analyse(files: dict[str, str], entrypoint: str) -> StaticReport:
    report = StaticReport(entrypoint_present=entrypoint in files)
    local_modules = {p.removesuffix(".py").replace("/", ".") for p in files if p.endswith(".py")}
    stdlib = set(sys.stdlib_module_names)
    for path, source in files.items():
        if not path.endswith(".py"):
            continue
        try:
            tree = ast.parse(source, filename=path)
        except SyntaxError as exc:
            report.syntax_errors.append(f"{path}:{exc.lineno}: {exc.msg}")
            continue
        aliases: dict[str, str] = {}
        inner_fstring_parts = {
            id(v)
            for n in ast.walk(tree)
            if isinstance(n, ast.JoinedStr)
            for i, v in enumerate(n.values)
            if i > 0 and isinstance(v, ast.Constant)
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Import | ast.ImportFrom):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                for full in names:
                    root = full.split(".")[0]
                    if isinstance(node, ast.Import):
                        for a in node.names:
                            aliases[a.asname or a.name.split(".")[0]] = a.name
                    if root in FORBIDDEN_MODULES or (full.startswith("os.") and full in FORBIDDEN_CALLS):
                        report.forbidden.append(f"{path}:{node.lineno}: import {full}")
                    elif (
                        root not in stdlib and root not in THIRD_PARTY and root not in local_modules and root
                    ):
                        report.unknown_imports.append(f"{path}:{node.lineno}: {root}")
            elif isinstance(node, ast.Call):
                name = _dotted(node.func)
                parts = name.split(".")
                resolved = ".".join([aliases.get(parts[0], parts[0]), *parts[1:]]) if parts else name
                if name in FORBIDDEN_CALLS or resolved in FORBIDDEN_CALLS:
                    report.forbidden.append(f"{path}:{node.lineno}: call {name}()")
                if parts and parts[-1] in SEED_CALLS:
                    report.seeds_set = True
                if any(k.arg in ("random_state", "seed") for k in node.keywords):
                    report.seeds_set = True
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                value = node.value
                if id(node) in inner_fstring_parts:
                    continue  # "/fold" in f"{name}/fold{k}" is not the start of a path
                if "results.json" in value:
                    report.writes_results = True
                if value == "SMOKE":
                    report.reads_smoke = True
                if (
                    value.startswith("/")
                    and not value.startswith(ALLOWED_ROOT)
                    and len(value) > 1
                    and " " not in value
                ):
                    report.absolute_paths.append(f"{path}:{node.lineno}: {value[:80]}")
    return report
