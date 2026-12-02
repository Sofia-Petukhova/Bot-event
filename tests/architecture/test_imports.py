"""Check import boundaries and cycles."""

import ast
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOMAINS = {"schedule", "tasks", "reminders"}


def imports(path):
    parts = path.relative_to(ROOT).with_suffix("").parts
    package = ".".join(parts[:-1])
    source = path.read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            target = resolve_name(
                "." * node.level + (node.module or ""), package
            )
            if node.module:
                yield target
            yield from (f"{target}.{alias.name}" for alias in node.names)


def test_domains_and_application_do_not_depend_on_adapters():
    for path in (ROOT / "bot").rglob("*.py"):
        group = path.relative_to(ROOT / "bot").parts[0]
        if group not in DOMAINS | {"application"}:
            continue
        blocked = {"aiogram", "sqlite3", "bot.db", "bot.telegram", "bot.main"}
        if group in DOMAINS:
            blocked |= {"bot.application"} | {
                "bot." + d for d in DOMAINS - {group}
            }
        for name in imports(path):
            assert all(
                name != b and not name.startswith(b + ".") for b in blocked
            ), (
                path,
                name,
            )


def test_internal_modules_have_no_import_cycles():
    from graphlib import TopologicalSorter

    files = {}
    for path in (ROOT / "bot").rglob("*.py"):
        parts = list(path.relative_to(ROOT).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        files[".".join(parts)] = path
    graph = TopologicalSorter()
    for module, path in files.items():
        graph.add(
            module,
            *(
                name
                for name in imports(path)
                if name in files and name != module
            ),
        )
    list(graph.static_order())


def test_application_imports_only_public_domain_interfaces():
    internals = {
        ".".join(path.relative_to(ROOT).with_suffix("").parts)
        for domain in DOMAINS
        for path in (ROOT / "bot" / domain).rglob("*.py")
        if path.stem != "__init__"
    }
    for path in (ROOT / "bot/application").rglob("*.py"):
        for name in imports(path):
            assert not any(
                name == m or name.startswith(m + ".") for m in internals
            )
