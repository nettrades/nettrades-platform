import _ast
import os
import sys

os.chdir("/work")
names = {"__name__": "__main__"}
try:
    code = sys.argv.pop()
    tree = compile(code, "code", "exec", 0x400)
    last = (
        tree.body.pop() if tree.body and isinstance(tree.body[-1], _ast.Expr) else None
    )
    exec(compile(tree, "code", "exec"), names)
    if (
        last is not None
        and (value := eval(compile(_ast.Expression(last.value), "code", "eval"), names))
        is not None
    ):
        print(value)
except Exception as wrong:
    # Short, and with the line of the code: Python's own way also shows this program.
    line, at = getattr(wrong, "lineno", None), wrong.__traceback__
    while at:
        if at.tb_frame.f_code.co_filename == "code":
            line = at.tb_lineno
        at = at.tb_next
    lines = code.splitlines()
    if line and line <= len(lines):
        print(f"line {line}: {lines[line - 1].strip()[:200]}")
    print(f"{type(wrong).__name__}: {wrong}")
    sys.stdout.flush()
    os._exit(1)
