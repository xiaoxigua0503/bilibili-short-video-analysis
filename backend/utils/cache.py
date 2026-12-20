"""Bounded, single-flight cache for read-only dashboards; never crawler decisions."""

from collections import OrderedDict
from datetime import UTC, datetime
from threading import Event, Lock
from time import monotonic

_values = OrderedDict()
_pending = {}
_lock = Lock()


def read_cached(db, key, compute, ttl=30):
    if db.get_bind().get_execution_options().get("schema_translate_map"):
        return compute()
    while True:
        with _lock:
            found = _values.get(key)
            if found and monotonic() - found[0] < ttl:
                _values.move_to_end(key)
                return found[1]
            pending = _pending.get(key)
            if pending is None:
                _pending[key] = Event()
                break
        # Identical dashboard requests share one calculation rather than contending
        # for database connections and CPU. Exceptions release all waiting readers.
        pending.wait()
    try:
        value = compute()
        if isinstance(value, dict):
            value = {**value, "as_of": datetime.now(UTC).isoformat()}
        with _lock:
            _values[key] = (monotonic(), value)
            _values.move_to_end(key)
            while len(_values) > 64:
                _values.popitem(last=False)
        return value
    finally:
        with _lock:
            _pending.pop(key).set()
