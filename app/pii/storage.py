"""Object storage boundary. Production uses the platform OSS adapter, tests use the mock."""
from __future__ import annotations

import threading
from typing import Protocol


class ObjectStorage(Protocol):
    def delete(self, key: str) -> bool: ...
    def exists(self, key: str) -> bool: ...
    def list_keys(self, prefix: str = "") -> list[str]: ...


class MockObjectStorage:
    """In-memory object storage used by tests and local runs.

    delete() is idempotent: deleting a missing key returns False and never raises,
    which is what the purge job needs when an attachment was already removed.
    """

    def __init__(self, keys: list[str] | None = None) -> None:
        self._objects: set[str] = set(keys or [])
        self._lock = threading.Lock()
        self.delete_calls: list[str] = []

    def put(self, key: str) -> None:
        with self._lock:
            self._objects.add(key)

    def delete(self, key: str) -> bool:
        with self._lock:
            self.delete_calls.append(key)
            if key in self._objects:
                self._objects.remove(key)
                return True
            return False

    def exists(self, key: str) -> bool:
        with self._lock:
            return key in self._objects

    def list_keys(self, prefix: str = "") -> list[str]:
        with self._lock:
            return sorted(k for k in self._objects if k.startswith(prefix))

    def __len__(self) -> int:
        with self._lock:
            return len(self._objects)


_storage: ObjectStorage | None = None


def get_storage() -> ObjectStorage:
    """Process-wide storage used by the scheduler and the admin API.

    OBJECT_STORAGE_BACKEND=mock keeps everything in memory; a deployment wires its own
    adapter here (for example an S3-compatible OSS client) and keeps the same protocol.
    """
    global _storage
    if _storage is None:
        _storage = MockObjectStorage()
    return _storage


def set_storage(storage: ObjectStorage) -> None:
    global _storage
    _storage = storage
