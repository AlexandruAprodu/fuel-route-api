"""Import boundaries that keep the layers apart.

The planner's core modules are pure Python, so they run and test without
settings, a database or a request. The integrations know nothing of the
planner, so a provider can be reused or replaced on its own.
"""

import ast
from pathlib import Path

import pytest

import integrations
from planner import exceptions
from planner.services import geo, optimizer

INTEGRATIONS = Path(integrations.__file__).parent


def imported_modules(path: Path) -> list[str]:
    """List the modules a Python file imports.

    Args:
        path: The file.

    Returns:
        The module named by every import statement in it.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
    return imported


@pytest.mark.parametrize("module", [optimizer, geo, exceptions])
def test_module_imports_nothing_from_django(module):
    """No import statement in the module names django."""
    imported = imported_modules(Path(module.__file__))

    assert not [name for name in imported if name.startswith("django")]


@pytest.mark.parametrize(
    "path",
    sorted(INTEGRATIONS.rglob("*.py")),
    ids=lambda path: str(path.relative_to(INTEGRATIONS)),
)
def test_integrations_import_nothing_from_the_planner(path):
    """No integration imports the planner app or a Django model."""
    imported = imported_modules(path)

    assert not [
        name
        for name in imported
        if name.startswith("planner") or name.startswith("django.db")
    ]
