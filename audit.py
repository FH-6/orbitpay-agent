import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from fcntl import LOCK_EX, flock
from typing import Iterator, TextIO

from stellar_client import ROOT

LOG = ROOT / 'audit.jsonl'


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def locked() -> Iterator[TextIO]:
    with LOG.open('a+', encoding='utf8') as stream:
        flock(stream, LOCK_EX)
        stream.seek(0)
        yield stream


def append(stream: TextIO, record: dict) -> dict:
    record = dict(record, timestamp=now())
    stream.write(json.dumps(record) + '\n')
    stream.flush()
    os.fsync(stream.fileno())
    return record


def history() -> list[dict]:
    with locked() as stream:
        return [json.loads(line) for line in stream]


def spent_today(stream: TextIO) -> Decimal:
    day = now()[:10]
    reserved = {}
    for line in stream:
        entry = json.loads(line)
        if entry['timestamp'][:10] == day and entry['status'] in ('pending', 'submitted', 'unknown'):
            reserved[entry['tx_hash']] = Decimal(entry['intent']['amount'])
    return sum(reserved.values(), Decimal(0))
