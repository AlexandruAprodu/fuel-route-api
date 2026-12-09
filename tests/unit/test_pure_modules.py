"""The planner's core modules stay pure Python: no Django.

They hold the domain logic, so they run and test without settings, a
database or a request.
"""

import ast
from pathlib import Path

import pytest

from planner import exceptions
from planner.services import geo, optimizer


@pytest.mark.parametrize("module", [optimizer, geo, exceptions])
def test_module_imports_nothing_from_django(module):
    """No import statement in the module names django."""
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    imported = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")

    assert not [name for name in imported if name.startswith("django")]
