from pathlib import Path


def assert_path_allowed(path: Path, allowed_roots: list[Path]) -> Path:
    """Giới hạn đọc/ghi dữ liệu trong các thư mục được phép (zero-trust tối thiểu cho agent)."""
    resolved = path.resolve()
    for root in allowed_roots:
        try:
            resolved.relative_to(root.resolve())
            return resolved
        except ValueError:
            continue
    roots = ", ".join(str(r) for r in allowed_roots)
    raise PermissionError(f"Path outside allowed roots ({roots}): {resolved}")
