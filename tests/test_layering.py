"""Enforce the repository layering described in spec.md ("Repository layout").

Dependencies point one way only:

    powerup_chess  <-  engine  <-  bots  <-  analysis
                                         <-  GUIs / server / web

A layer may import the layers to its left, never one to its right or a
sibling on the right-hand branch (analysis and the GUIs never import each
other). Stock python-chess (``chess``) may only be imported by analysis.
The check parses every Python file (no imports are executed) and looks at
the top-level module name of each ``import`` / ``from ... import``.
"""

import ast
import os
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# analysis scripts import each other by bare name (common, bots used to live here)
ANALYSIS_MODULES = {f[:-3] for f in os.listdir(os.path.join(REPO, "analysis")) if f.endswith(".py")}
GUI_MODULES = {"minimal_web_gui", "server", "web"}

FORBIDDEN = {
    "powerup_chess": {"engine", "bots", "analysis", "chess"} | ANALYSIS_MODULES | GUI_MODULES,
    "engine": {"bots", "analysis", "chess"} | ANALYSIS_MODULES | GUI_MODULES,
    "bots": {"analysis", "chess"} | ANALYSIS_MODULES | GUI_MODULES,
    "analysis": GUI_MODULES,
    "gui": {"analysis", "chess"} | ANALYSIS_MODULES,
}


def _layer_files(layer: str):
    if layer == "gui":
        roots = [os.path.join(REPO, "minimal_web_gui.py"), os.path.join(REPO, "server"), os.path.join(REPO, "web")]
    else:
        roots = [os.path.join(REPO, layer)]
    for root in roots:
        if os.path.isfile(root):
            yield root
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in ("__pycache__", "_stock", "node_modules")]
            for f in filenames:
                if f.endswith(".py"):
                    yield os.path.join(dirpath, f)


def _imports(path: str):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.lineno, node.module.split(".")[0]


class LayeringTestCase(unittest.TestCase):
    def test_layers_only_import_downwards(self):
        violations = []
        for layer, forbidden in FORBIDDEN.items():
            for path in _layer_files(layer):
                for lineno, name in _imports(path):
                    if name in forbidden and not (layer == "analysis" and name in ANALYSIS_MODULES):
                        violations.append(f"{os.path.relpath(path, REPO)}:{lineno}: {layer} must not import {name}")
        self.assertEqual(violations, [], "\n" + "\n".join(violations))

    def test_layers_exist(self):
        for layer in ("powerup_chess", "engine", "bots", "analysis"):
            self.assertTrue(list(_layer_files(layer)), layer)


if __name__ == "__main__":
    unittest.main()
