"""Check the files needed to start BehaviorVision without importing app.py.

Uses only the Python standard library, connects to no services, and does not
create or modify the database. Exit status 1 means the source is incomplete.
"""
from __future__ import annotations

import ast
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
# External packages installed by requirements.txt (including dependencies).
EXTERNAL = {"cv2", "numpy", "flask", "werkzeug", "psutil", "dotenv", "google"}
BASE_FILES = (
    "app.py", "requirements.txt", ".env.example",
    "templates/base.html",
)


def find_problems(root: Path = ROOT) -> list[str]:
    problems = set()
    required = set(BASE_FILES)
    visited = set()
    pending = ["app.py"]
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        path = root / name
        required.add(name)
        if not path.is_file():
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=name)
        except (OSError, UnicodeError, SyntaxError) as exc:
            problems.add(f"{name}: {exc}")
            continue
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.Import):
                modules = [item.name.split(".")[0] for item in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                modules = [node.module.split(".")[0]]
            for module in modules:
                if (module not in sys.stdlib_module_names
                        and module not in EXTERNAL):
                    pending.append(module + ".py")
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "render_template"
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)):
                required.add("templates/" + node.args[0].value)

    # Follow template inheritance/includes and local CSS/JS references.
    checked_templates = set()
    while True:
        templates = {p for p in required if p.startswith("templates/")}
        todo = templates - checked_templates
        if not todo:
            break
        for name in todo:
            checked_templates.add(name)
            path = root / name
            if not path.is_file():
                continue
            try:
                source = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError) as exc:
                problems.add(f"{name}: {exc}")
                continue
            for filename in re.findall(r"""\{%\s*(?:extends|include)\s*['"]([^'"]+)['"]""", source):
                required.add("templates/" + filename)
            for filename in re.findall(r"""url_for\(\s*['"]static['"]\s*,\s*filename\s*=\s*['"]([^'"]+)['"]""", source):
                required.add("static/" + filename)

    for filename in required:
        if not (root / filename).is_file():
            problems.add("Missing file: " + filename)
    return sorted(problems)


def main() -> int:
    problems = find_problems()
    if problems:
        print("[ERROR] Source check failed:")
        for problem in problems:
            print(" - " + problem)
        print("Restore the listed files from the complete project ZIP or GitHub.")
        return 1
    print("[OK] Application source, templates and referenced static assets.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
