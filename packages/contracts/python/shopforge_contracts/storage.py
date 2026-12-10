"""Content-addressed, job-scoped object storage.

Milestone 1 ships a local-filesystem backend. Keys are scoped by job:
    jobs/{job_id}/artifacts/{sha256}.{ext}
The S3-compatible backend (MinIO / private bucket) implements the same three
methods; it is not built yet.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from pathlib import Path


def sha256_file(path: str | os.PathLike) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class LocalObjectStore:
    def __init__(self, root: str | os.PathLike):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def key_for(self, job_id: str, sha: str, ext: str) -> str:
        return f"jobs/{job_id}/artifacts/{sha}.{ext}"

    def put_file(self, job_id: str, src: str | os.PathLike, ext: str) -> tuple[str, str, int]:
        sha = sha256_file(src)
        key = self.key_for(job_id, sha, ext)
        dest = self.root / key
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=dest.parent)
            os.close(fd)
            shutil.copyfile(src, tmp)
            os.replace(tmp, dest)  # atomic publish
        return sha, key, dest.stat().st_size

    def put_bytes(self, job_id: str, data: bytes, sha: str, ext: str, area: str = "captures") -> tuple[str, int]:
        """Store already-hashed bytes at jobs/{job}/{area}/{sha}.{ext}; atomic and idempotent."""
        key = f"jobs/{job_id}/{area}/{sha}.{ext}"
        dest = self.root / key
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=dest.parent)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, dest)
        return key, dest.stat().st_size

    def path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError("key escapes store root")
        return p
