"""Original files on disk, by content: {root}/{tenant}/source/{sha256}{suffix}.

The tenant comes first, so a tenant's files are one folder. The same file uploaded twice by one tenant is stored
once; two tenants never share a file. The suffix stays, since the parser tells PDF from DOCX by it."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

SHA256 = re.compile(r"^[0-9a-f]{64}$")
TENANT = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")  # as the tenants table allows
SUFFIX = re.compile(r"^\.[a-z0-9]{1,8}$")


class LocalBlobStore:
    def __init__(self, root: Path):
        self.root = root

    def put(self, tenant_id: str, data: bytes, suffix: str) -> str:
        """Stores ``data`` and returns its sha256. Written to a temporary file first, so a crash never leaves a
        half-written file under its final name."""
        sha = hashlib.sha256(data).hexdigest()
        path = self.path(tenant_id, sha, suffix)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".upload-")
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        return sha

    def path(self, tenant_id: str, sha256: str, suffix: str) -> Path:
        if not (TENANT.match(tenant_id) and SHA256.match(sha256) and SUFFIX.match(suffix)):
            raise ValueError(f"not a stored file: {tenant_id}/{sha256}{suffix}")  # never a path outside the store
        return self.root / tenant_id / "source" / f"{sha256}{suffix}"

    def delete(self, tenant_id: str, sha256: str, suffix: str) -> None:
        self.path(tenant_id, sha256, suffix).unlink(missing_ok=True)
