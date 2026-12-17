def suggest_path(instance, defaults_folder: dict, label: str) -> str:
    base = getattr(instance, "base_folder", None) or (defaults_folder or {}).get("path") or ""
    label = (label or "").strip().strip("/")
    if not base:
        return label
    if not label:
        return base
    return base.rstrip("/") + "/" + label
