"""Bounded, resumable transport helpers for official FNS historical ZIPs.

The transport does not attest publication timestamps, contents or licensing.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from http.client import IncompleteRead

from requests.exceptions import RequestException
from urllib3.exceptions import HTTPError as Urllib3HTTPError

import json
import time
import zipfile


def checkpoint_key(url: str, snapshot: str, inns: set[str]) -> str:
    identifier = json.dumps([url, snapshot, sorted(inns)], ensure_ascii=False)
    return sha256(identifier.encode('utf-8')).hexdigest()


def load_checkpoint(path: Path, key: str) -> dict:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding='utf-8'))
    if payload.get('key') != key:
        raise ValueError('Контрольная точка относится к другому архиву или набору ИНН.')
    return payload.get('scan_state', {})


def save_checkpoint(path: Path, key: str, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    target = path.with_name(path.name + '.tmp')
    target.write_text(json.dumps({'key': key, 'scan_state': state}, ensure_ascii=False), encoding='utf-8')
    target.replace(path)


class RetryRemoteZip:
    """Retry failed Range reads with a new remote ZIP handle.

    Retrying a whole member is safe because no member is marked processed until
    the read and parse succeed. A new handle also discards a broken HTTP stream.
    """
    def __init__(self, url: str, *, factory=None, timeout=90, attempts=3, sleep=time.sleep):
        if attempts < 1:
            raise ValueError('Необходимо не менее одной попытки.')
        if factory is None:
            from services.fns_auto_service import _get_remotezip
            factory = _get_remotezip()
        self.url = url
        self.factory = factory
        self.timeout = timeout
        self.attempts = attempts
        self.sleep = sleep
        self.handle = None

    def _reset(self):
        if self.handle is not None:
            try:
                self.handle.close()
            except Exception:
                pass
        self.handle = None

    def _call(self, method, *args):
        for index in range(self.attempts):
            try:
                if self.handle is None:
                    self.handle = self.factory(self.url, timeout=self.timeout)
                return getattr(self.handle, method)(*args)
            except (OSError, TimeoutError, ConnectionError, IncompleteRead, RequestException, Urllib3HTTPError) as exc:
                self._reset()
                if index == self.attempts - 1:
                    raise OSError(f'Не удалось прочитать архив ФНС после {self.attempts} попыток: {exc}') from exc
                self.sleep(min(2 ** index, 8))

    def infolist(self):
        return self._call('infolist')

    def read(self, filename):
        return self._call('read', filename)

    def close(self):
        self._reset()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def open_local_zip(path: Path):
    if not path.is_file():
        raise FileNotFoundError(f'Локальный ZIP не найден: {path}')
    return zipfile.ZipFile(path, 'r')
