import ast
import io
import itertools
import sys
import tokenize
from pathlib import Path

SKIPPED = "api/generated"


def check(path: Path) -> list[str]:
    problems: list[str] = []
    source = path.read_text(encoding="utf-8")
    comment_lines = [
        token.start[0]
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.COMMENT and token.line.lstrip().startswith("#")
    ]
    problems.extend(
        f"{path}:{line}: consecutive comment lines"
        for previous, line in itertools.pairwise(comment_lines)
        if line == previous + 1
    )
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        docstring = ast.get_docstring(node, clean=False)
        if docstring is not None and "\n" in docstring:
            problems.append(f"{path}:{node.body[0].lineno}: multi-line docstring")
    return problems


def python_files(root: Path) -> list[Path]:
    paths = [root] if root.is_file() else sorted(root.rglob("*.py"))
    return [path for path in paths if SKIPPED not in path.as_posix()]


def main(roots: list[str]) -> int:
    problems = [
        problem for root in roots for path in python_files(Path(root)) for problem in check(path)
    ]
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
