"""Bounded JSON-item loading for table consumers; canonical snapshots stay intact."""
from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, TextIO

AUDIT_ONLY_EXTRA = frozenset({'merge_conflicts', 'merged_sources', 'merged_origins'})


class _Reader:
    def __init__(self, handle: TextIO, chunk: int):
        self.handle, self.chunk = handle, chunk
        self.buffer, self.position, self.eof = '', 0, False
        self.decoder = json.JSONDecoder()

    def more(self) -> None:
        tail = self.handle.read(self.chunk)
        self.buffer = self.buffer[self.position:] + tail
        self.position = 0
        self.eof = not tail
        if len(self.buffer) > 8 * 1024 * 1024:
            raise ValueError('snapshot JSON value exceeds the 8MiB consumer budget')

    def peek(self) -> str:
        while True:
            while self.position < len(self.buffer) and self.buffer[self.position].isspace():
                self.position += 1
            if self.position < len(self.buffer):
                return self.buffer[self.position]
            if self.eof:
                return ''
            self.more()

    def expect(self, token: str) -> None:
        if self.peek() != token:
            raise ValueError(f'invalid snapshot JSON: expected {token}')
        self.position += 1

    def value(self) -> Any:
        self.peek()
        while True:
            try:
                result, end = self.decoder.raw_decode(self.buffer, self.position)
            except json.JSONDecodeError:
                if self.eof:
                    raise
                self.more()
                continue
            # A scalar at a chunk boundary may still have further digits.
            if end == len(self.buffer) and not self.eof:
                self.more()
                continue
            self.position = end
            return result

    def array(self) -> Iterator[Any]:
        self.expect('[')
        if self.peek() == ']':
            self.position += 1
            return
        while True:
            yield self.value()
            if self.peek() == ']':
                self.position += 1
                return
            self.expect(',')


def iter_snapshot_items(path: Path, *, chunk: int = 65536) -> Iterator[Mapping[str, Any]]:
    with path.open(encoding='utf-8') as handle:
        reader = _Reader(handle, chunk)
        if reader.peek() == '[':
            for row in reader.array():
                if isinstance(row, Mapping):
                    yield row
        else:
            reader.expect('{')
            found = False
            while reader.peek() != '}':
                key = reader.value()
                if not isinstance(key, str):
                    raise ValueError('snapshot object key must be a string')
                reader.expect(':')
                if key == 'items':
                    if found:
                        raise ValueError('ambiguous duplicate items key')
                    found = True
                    if reader.peek() != '[':
                        raise ValueError('snapshot items must be an array')
                    for row in reader.array():
                        if isinstance(row, Mapping):
                            yield row
                else:
                    reader.value()
                if reader.peek() != '}':
                    reader.expect(',')
            reader.expect('}')
            if not found:
                raise ValueError('snapshot has no items array')
        if reader.peek():
            raise ValueError('unexpected trailing snapshot content')


def consumer_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """Omit only merge-audit history unused by table mappers and daily counts.

    Primary values, notes, alternate links, filters, dates and IDs are retained.
    No source file is modified; full merge history remains in exported JSON.
    """
    result = dict(row)
    extra = row.get('extra')
    if isinstance(extra, Mapping):
        result['extra'] = {key: value for key, value in extra.items() if key not in AUDIT_ONLY_EXTRA}
    return result


def read_consumer_items(path: Path) -> list[Mapping[str, Any]]:
    return [consumer_row(row) for row in iter_snapshot_items(path)]


def iter_mapping_member(path: Path, member: str) -> Iterator[tuple[str, Any]]:
    """Read one ledger map without a second complete JSON text/dict copy."""
    with path.open(encoding='utf-8') as handle:
        reader = _Reader(handle, 65536)
        reader.expect('{')
        found = False
        while reader.peek() != '}':
            key = reader.value()
            if not isinstance(key, str):
                raise ValueError('ledger key must be a string')
            reader.expect(':')
            if key == member:
                if found:
                    raise ValueError('duplicate ledger member')
                found = True
                reader.expect('{')
                while reader.peek() != '}':
                    entry_key = reader.value()
                    if not isinstance(entry_key, str):
                        raise ValueError('ledger entry key must be a string')
                    reader.expect(':')
                    yield entry_key, reader.value()
                    if reader.peek() != '}':
                        reader.expect(',')
                reader.expect('}')
            else:
                reader.value()
            if reader.peek() != '}':
                reader.expect(',')
        reader.expect('}')
        if reader.peek():
            raise ValueError('unexpected trailing ledger content')
