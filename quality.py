"""Enforce both thresholds on each Python file, including tests and this gate."""

from pathlib import Path

from radon.complexity import cc_visit
from radon.metrics import mi_visit


def scores(source):
    blocks = cc_visit(source)
    scores = []
    while blocks:
        block = blocks.pop()
        scores.append(block.complexity)
        blocks.extend(getattr(block, "closures", ()))
        blocks.extend(getattr(block, "methods", ()))
    return max(scores, default=0), mi_visit(source, True)


if __name__ == "__main__":
    failed = False
    for path in sorted(
        [Path(__file__), *Path("sentry").rglob("*.py"), *Path("tests").rglob("*.py")]
    ):
        cc, mi = scores(path.read_text())
        print(f"{path.name:24} CC {cc:2}  MI {mi:5.2f}")
        if cc > 8 or mi < 50:
            failed = True
    raise SystemExit(int(failed))
