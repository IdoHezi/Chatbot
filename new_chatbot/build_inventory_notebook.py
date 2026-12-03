"""Synchronize the tested inventory support module into the standalone Colab notebook."""

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODULE_PATH = ROOT / "inventory_tools.py"
NOTEBOOK_PATH = ROOT / "inventory_agent_colab_extended.ipynb"


def source_lines(lines: list[str]) -> list[str]:
    return [line + "\n" for line in lines]


def compile_notebook_cells(notebook: dict) -> None:
    for index, cell in enumerate(notebook["cells"]):
        if cell.get("cell_type") != "code":
            continue
        source = "".join(cell.get("source", []))
        python_source = "\n".join(
            line for line in source.splitlines()
            if not line.lstrip().startswith(("%", "!"))
        )
        compile(python_source, f"notebook-cell-{index}", "exec")
        if cell.get("outputs"):
            raise ValueError(f"Code cell {index} has saved output; generated notebooks must be clean")


def build() -> None:
    module_source = MODULE_PATH.read_text(encoding="utf-8")
    module_lines = module_source.splitlines()
    module_ast = ast.parse(module_source)
    service = next(
        node for node in module_ast.body
        if isinstance(node, ast.ClassDef) and node.name == "InventoryService"
    )
    tools = next(
        node for node in module_ast.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_model_tools"
    )

    notebook = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
    notebook["cells"][6]["source"] = source_lines(module_lines[:service.lineno - 1])
    notebook["cells"][8]["source"] = source_lines(module_lines[service.lineno - 1:service.end_lineno])
    notebook["cells"][10]["source"] = source_lines(module_lines[tools.lineno - 1:])

    for cell in notebook["cells"]:
        if cell.get("cell_type") == "code":
            cell["execution_count"] = None
            cell["outputs"] = []

    compile_notebook_cells(notebook)
    NOTEBOOK_PATH.write_text(
        json.dumps(notebook, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Built {NOTEBOOK_PATH.name}: {len(notebook['cells'])} cells; outputs cleared; code cells compile.")


if __name__ == "__main__":
    build()
