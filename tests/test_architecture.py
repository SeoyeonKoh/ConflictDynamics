"""The import rules of AGENT.md, checked on the source without importing it."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "conflict_sim"


def internal_imports(path: Path) -> set[str]:
    """Modules of this package that a file imports, as dotted names below conflict_sim."""
    package = path.relative_to(SRC).parent.parts
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - node.level + 1]
            elif (node.module or "").split(".")[0] == "conflict_sim":
                base = ()
            else:
                continue
            module = tuple((node.module or "").removeprefix("conflict_sim").strip(".").split("."))
            prefix = ".".join(p for p in (*base, *module) if p)
            found.add(prefix)
            found.update(f"{prefix}.{alias.name}".strip(".") for alias in node.names)
        elif isinstance(node, ast.Import):
            found.update(
                alias.name.removeprefix("conflict_sim.")
                for alias in node.names
                if alias.name.startswith("conflict_sim.")
            )
    return found


def offenders(files, forbidden: str) -> list[str]:
    return [
        f"{path.relative_to(SRC)} -> {name}"
        for path in files
        for name in sorted(internal_imports(path))
        if name == forbidden or name.startswith(f"{forbidden}.")
    ]


def test_agent_and_environment_do_not_import_each_other():
    assert offenders((SRC / "agent").glob("*.py"), "environment") == []
    assert offenders((SRC / "environment").glob("*.py"), "agent") == []


def test_only_the_loop_side_touches_storage():
    files = [SRC / "conversation.py", *(SRC / "agent").glob("*.py")]
    assert offenders(files, "storage") == []


def test_the_scorer_stands_alone():
    assert internal_imports(SRC / "score.py") - {""} == set()


def test_the_checker_sees_relative_and_absolute_imports():
    assert "models" in internal_imports(SRC / "environment" / "org.py")
    assert "agent.memory" in internal_imports(SRC / "agent" / "agent.py")
    assert "agent" in internal_imports(SRC / "conversation.py")
