import threading
from pathlib import Path

from .atomic import atomic_copy
from .store import Store


class Cache:
    """Content-addressed files. A published file is replaced only by atomic rename."""

    def __init__(self, root: Path, limit_bytes: int, store: Store):
        self.root = Path(root)
        self.limit_bytes = limit_bytes
        self.store = store
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        for kind in ("clips", "frames", "chunks"):
            (self.root / kind).mkdir(parents=True, exist_ok=True)

    def lock(self, digest: str) -> threading.Lock:
        with self._guard:
            if digest not in self._locks:
                self._locks[digest] = threading.Lock()
            return self._locks[digest]

    def path(self, kind: str, digest: str, suffix: str) -> Path:
        return self.root / kind / f"{digest}{suffix}"

    def has(self, kind: str, digest: str, suffix: str, minimum: int = 1) -> Path | None:
        found = self.path(kind, digest, suffix)
        if found.is_file() and found.stat().st_size >= minimum:
            self.store.cache_upsert(kind, digest, str(found), found.stat().st_size)
            return found
        return None

    def publish(self, kind: str, digest: str, suffix: str, src: Path) -> Path:
        dest = self.path(kind, digest, suffix)
        atomic_copy(src, dest)
        self.store.cache_upsert(kind, digest, str(dest), dest.stat().st_size)
        self.evict()
        return dest

    def evict(self) -> None:
        stats = self.store.cache_stats()
        while stats["bytes"] > self.limit_bytes and stats["entries"] > 1:
            oldest = self.store.cache_oldest()
            if oldest is None:
                return
            path = Path(oldest["path"])
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            path.with_suffix(".wav").unlink(missing_ok=True)
            self.store.cache_delete(oldest["kind"], oldest["hash"])
            stats = self.store.cache_stats()
