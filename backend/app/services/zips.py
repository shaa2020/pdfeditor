"""ZIP archive creation with unique, readable file names."""

from __future__ import annotations

import io
import zipfile

from app.models import DocumentVersion
from app.services.documents import read_version, unique_name


def build_zip(entries: list[tuple[str, str, DocumentVersion]]) -> bytes:
    """entries: (folder, filename, version). Duplicate names get a numeric suffix."""
    buf = io.BytesIO()
    used: dict[str, set[str]] = {}
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for folder, name, version in entries:
            names = used.setdefault(folder, set())
            final = unique_name(name, names)
            path = f"{folder}/{final}" if folder else final
            zf.writestr(path, read_version(version))
    return buf.getvalue()
