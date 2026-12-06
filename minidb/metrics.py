"""Compteurs de lecture locaux au thread de chaque requête."""

import threading

_state = threading.local()


def reset() -> None:
    _state.lines_read = 0
    _state.bytes_read = 0
    _state.index_bytes_read = 0


def count(line: bytes) -> None:
    _state.lines_read = getattr(_state, "lines_read", 0) + 1
    _state.bytes_read = getattr(_state, "bytes_read", 0) + len(line)


def count_index(data: bytes) -> None:
    _state.index_bytes_read = getattr(_state, "index_bytes_read", 0) + len(data)


def report() -> dict[str, int]:
    return {
        "lines_read": getattr(_state, "lines_read", 0),
        "bytes_read": getattr(_state, "bytes_read", 0),
        "index_bytes_read": getattr(_state, "index_bytes_read", 0),
    }
