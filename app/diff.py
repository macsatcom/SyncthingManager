from typing import Any


def diff(before: dict, after: dict, prefix: str = "") -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for k in list(before) + [k for k in after if k not in before]:
        path = f"{prefix}{k}"
        b, a = before.get(k), after.get(k)
        if isinstance(b, dict) and isinstance(a, dict):
            rows.extend(diff(b, a, path + "."))
        elif b != a or (k in before) != (k in after):
            rows.append({"path": path, "before": b, "after": a})
    return rows
