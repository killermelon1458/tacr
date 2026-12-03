"""POSIX SQLite adapter using rollback-journal transactions and incremental BLOB I/O."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import sqlite3

from .chunks import check_range
from .records import RECEIVE_ACTIVE, RECEIVE_DATA, RECOVER, SUCCESS, TERMINAL, Phase, Record
from .storage import FileSource, RetryableIO, SourceChanged
from .wire import Kind, bitmap_bytes, decode, layout_for, parse_manifest, parse_message

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS records (
        context TEXT NOT NULL, id BLOB NOT NULL, phase TEXT NOT NULL,
        sender INTEGER NOT NULL, length INTEGER NOT NULL, size INTEGER NOT NULL,
        budget INTEGER NOT NULL, binding BLOB NOT NULL, manifest BLOB NOT NULL,
        recovery BLOB NOT NULL, progress BLOB NOT NULL, revision INTEGER NOT NULL,
        tag BLOB NOT NULL, digest BLOB NOT NULL, reason TEXT,
        PRIMARY KEY(context, id)
    )""",
    """CREATE TABLE IF NOT EXISTS destinations (
        binding BLOB NOT NULL UNIQUE, data BLOB NOT NULL, sealed INTEGER NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS sources (
        binding BLOB PRIMARY KEY, path BLOB NOT NULL, identity TEXT NOT NULL
    )""",
)

_COLUMNS = ("phase", "sender", "length", "size", "budget", "binding", "manifest",
            "recovery", "progress", "revision", "tag", "digest", "reason")
_FIELDS = ", ".join(_COLUMNS)
_ASSIGN = ", ".join(name + " = ?" for name in _COLUMNS)
_INSERT = ", ".join("?" for _ in range(len(_COLUMNS) + 2))


class StoreError(OSError):
    """Persistent store is inaccessible or failed record validation."""


def _io(error):
    code = getattr(error, "sqlite_errorcode", 0) or 0
    if code & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_FULL):
        return RetryableIO(str(error))
    return StoreError(str(error))


class SQLiteStore:
    """Exclusive POSIX store. Each Engine must own its store for its lifetime."""

    max_object = 64 * 1024**2
    max_frame = 1024**2
    max_records = 256
    max_storage = 1024**3
    max_metadata = 64 * 1024**2

    def __init__(self, path):
        self.path = Path(path).resolve()
        self._lock_file = open(str(self.path) + ".lock", "a+b")
        self._db = None
        try:
            fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._db = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
            self._db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, self.max_object + 16384)
            self._db.execute("PRAGMA cache_size = -2048")
            self._db.execute("PRAGMA mmap_size = 0")
            self._db.execute("PRAGMA trusted_schema = OFF")
            if self._db.execute("PRAGMA journal_mode = DELETE").fetchone() != ("delete",):
                raise StoreError("cannot enable rollback journal")
            self._db.execute("PRAGMA synchronous = EXTRA")
            if self._db.execute("PRAGMA synchronous").fetchone() != (3,):
                raise StoreError("cannot enable EXTRA synchronization")
            version, = self._db.execute("PRAGMA user_version").fetchone()
            if version not in (0, 1):
                raise StoreError("unsupported checkpoint version")
            if version == 0:
                if self._db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                    raise StoreError("unrecognized database")
                with self._transaction():
                    for statement in _SCHEMA:
                        self._db.execute(statement)
                    self._db.execute("PRAGMA user_version = 1")
                directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        except BaseException as error:
            self.close()
            if isinstance(error, sqlite3.Error):
                raise _io(error) from error
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        try:
            if self._db is not None:
                self._db.close()
        finally:
            self._db = None
            self._lock_file.close()

    def _commit(self):
        self._db.commit()

    @contextmanager
    def _transaction(self):
        try:
            self._db.execute("BEGIN IMMEDIATE")
            yield
            self._commit()
        except BaseException as error:
            try:
                self._db.rollback()
            except sqlite3.Error as rollback_error:
                # An uncertain transaction cannot safely continue in this session.
                self.close()
                raise StoreError("rollback failed; reopen the store") from rollback_error
            if isinstance(error, sqlite3.Error):
                raise _io(error) from error
            raise

    def _query(self, statement, parameters=()):
        if self._db is None:
            raise StoreError("store is closed")
        try:
            return self._db.execute(statement, parameters)
        except sqlite3.Error as error:
            raise _io(error) from error

    def _row(self, record):
        progress = (record.valid.to_bytes(bitmap_bytes(record.count), "little")
                    if record.phase in RECEIVE_ACTIVE else b"")
        return (record.phase.value, int(record.sender), record.length, record.size,
                record.budget, record.binding, record.manifest.frame if record.manifest else b"",
                record.recovery.frame if record.recovery else b"", progress,
                record.revision, record.tag, record.digest, record.reason)

    def _validate_row(self, row):
        context, transfer_id, phase, sender, length, size, budget, binding, raw, recovery_raw, bitmap, revision, tag, digest, reason = row
        phase = Phase(phase)
        if (type(context) is not str or not 0 < len(context) <= 128
                or type(transfer_id) is not bytes or len(transfer_id) != 16
                or type(sender) is not int or sender not in (0, 1)
                or type(revision) is not int or revision < 0
                or any(type(value) is not bytes for value in (binding, raw, recovery_raw, bitmap, tag, digest))
                or len(binding) not in (0, 16)
                or (reason is not None and (type(reason) is not str or not 0 < len(reason) <= 64))):
            raise ValueError("invalid checkpoint fields")
        layout = layout_for(length, size, budget)
        if length > self.max_object or budget > self.max_frame:
            raise ValueError("checkpoint exceeds store capability")
        if phase not in TERMINAL and (not binding or reason is not None):
            raise ValueError("invalid active storage binding or reason")
        if ((phase in RECEIVE_ACTIVE | SUCCESS and sender) or
                (phase in {Phase.PREPARING, Phase.OFFERED, Phase.SENT_COMPLETE} and not sender)):
            raise ValueError("invalid phase for role")
        if phase in {Phase.ABANDONED, Phase.FAILED, Phase.VERIFIED_UNCONFIRMED_EXPIRED} and reason is None:
            raise ValueError("missing terminal reason")
        if phase in SUCCESS | RECEIVE_ACTIVE | {Phase.SENT_COMPLETE, Phase.OFFERED}:
            if len(tag) != 32 or len(digest) != 32:
                raise ValueError("missing digest binding")
        elif len(tag) != len(digest) or len(tag) not in (0, 32) or (phase is Phase.PREPARING and tag):
            raise ValueError("invalid digest binding")
        manifest = None
        recovery = None
        valid = 0
        if phase in RECEIVE_ACTIVE | {Phase.OFFERED}:
            manifest = parse_manifest(decode(raw, self.max_frame))
            if ((manifest.transfer_id, manifest.layout, manifest.budget, manifest.tag, manifest.digest)
                    != (transfer_id, layout, budget, tag, digest)):
                raise ValueError("checkpoint manifest mismatch")
        elif raw:
            raise ValueError("unexpected manifest")
        if phase in RECEIVE_ACTIVE:
            if len(bitmap) != bitmap_bytes(layout.count):
                raise ValueError("invalid checkpoint bitmap size")
            valid = int.from_bytes(bitmap, "little")
            if valid.bit_length() > layout.count:
                raise ValueError("invalid checkpoint bitmap padding")
            complete = valid.bit_count() == layout.count
            if (phase in RECEIVE_DATA and complete
                    or phase in {Phase.VERIFY_NORMAL, Phase.VERIFY_REPAIR} and not complete):
                raise ValueError("inconsistent checkpoint progress")
        elif bitmap:
            raise ValueError("unexpected checkpoint bitmap")
        if phase in RECOVER:
            envelope = decode(recovery_raw, self.max_frame)
            if envelope.kind is not Kind.RECOVERY_MANIFEST:
                raise ValueError("wrong checkpoint recovery type")
            recovery = parse_message(envelope, manifest)
        elif recovery_raw:
            raise ValueError("unexpected recovery metadata")
        return (context, transfer_id), Record(phase, bool(sender), length, size, budget, binding,
                                              manifest, recovery, valid, revision, tag, digest, reason)

    def load(self):
        # Inspect SQL lengths before materializing local checkpoint blobs in Python.
        bounds = self._query(
            """SELECT count(*), coalesce(sum(length(manifest) + length(recovery) +
                   length(progress)), 0)
               FROM records"""
        ).fetchone()
        if bounds[0] > self.max_records or bounds[1] > self.max_metadata:
            raise StoreError("checkpoint collection exceeds store capability")
        oversized = self._query(
            """SELECT 1 FROM records WHERE
               length(CAST(context AS BLOB)) > 512 OR length(id) > 16 OR length(phase) > 40
               OR length(binding) > 16 OR length(manifest) > ? OR length(recovery) > ?
               OR length(progress) > ? OR length(tag) > 32 OR length(digest) > 32
               OR length(CAST(reason AS BLOB)) > 256 LIMIT 1""",
            (self.max_frame, self.max_frame, bitmap_bytes(self.max_frame // 32)),
        ).fetchone()
        if oversized:
            raise StoreError("checkpoint fields exceed storage bounds")
        result = {}
        bindings = set()
        send_ids = set()
        try:
            rows = self._query(f"SELECT context, id, {_FIELDS} FROM records ORDER BY rowid")
            for row in rows:
                key, record = self._validate_row(row)
                if key in result or (record.binding and record.binding in bindings):
                    raise ValueError("duplicate local checkpoint")
                if record.sender:
                    if key[1] in send_ids:
                        raise ValueError("duplicate originated transfer ID")
                    send_ids.add(key[1])
                if record.binding:
                    bindings.add(record.binding)
                result[key] = record
        except (TypeError, ValueError) as error:
            raise StoreError("invalid checkpoint record") from error
        except sqlite3.Error as error:
            raise _io(error) from error
        return result

    def check_limits(self, limits):
        if (limits.object > self.max_object or limits.frame > self.max_frame
                or limits.records > self.max_records or limits.storage > self.max_storage
                or limits.metadata > self.max_metadata):
            raise ValueError("engine limits exceed SQLite store capabilities")

    def install(self, key, record, *, source=None, destination=None):
        if record.sender:
            if not isinstance(source, FileSource):
                raise ValueError("SQLiteStore requires an application-owned FileSource")
            if source.length != record.length:
                raise SourceChanged("source length changed before binding")
        elif destination is not None:
            raise ValueError("SQLiteStore creates and owns its receiver destination")
        with self._transaction():
            if record.sender:
                path, identity = source.binding
                self._query("INSERT INTO sources VALUES (?, ?, ?)",
                            (record.binding, os.fsencode(path), json.dumps(identity)))
            else:
                self._query("INSERT INTO destinations VALUES (?, zeroblob(?), 0)",
                            (record.binding, record.length))
            self._query(f"INSERT INTO records (context, id, {_FIELDS}) VALUES ({_INSERT})",
                        (*key, *self._row(record)))

    def _update(self, key, record):
        if self._query(f"UPDATE records SET {_ASSIGN} WHERE context = ? AND id = ?",
                       (*self._row(record), *key)).rowcount != 1:
            raise StoreError("missing checkpoint")

    def save(self, key, record):
        with self._transaction():
            self._update(key, record)

    def source(self, record):
        row = self._query(
            "SELECT path, identity FROM sources WHERE binding = ? AND "
            "length(path) <= 4096 AND length(identity) <= 256", (record.binding,)
        ).fetchone()
        if row is None:
            raise StoreError("missing or invalid source binding")
        path, raw = row
        try:
            identity = json.loads(raw)
            if (type(path) is not bytes or not path or b"\0" in path or not os.path.isabs(path)
                    or type(identity) is not list or len(identity) != 5
                    or any(type(value) is not int for value in identity)
                    or identity[2] != record.length):
                raise ValueError("invalid file binding")
        except (TypeError, ValueError) as error:
            raise StoreError("invalid source binding") from error
        return FileSource.reopen(os.fsdecode(path), identity)

    def destination(self, record):
        row = self._query(
            """SELECT rowid, length(data), sealed FROM destinations
               WHERE binding = ? AND typeof(data) = 'blob'""", (record.binding,)
        ).fetchone()
        if row is None or row[1] != record.length or row[2] not in (0, 1):
            raise StoreError("missing or invalid destination")
        if bool(row[2]) != (record.phase in SUCCESS):
            raise StoreError("destination seal does not match checkpoint")
        return _BlobDestination(self, record.binding, row[1])

    def seal_and_save(self, key, record, destination):
        with self._transaction():
            if self._query("UPDATE destinations SET sealed = 1 WHERE binding = ? AND sealed = 0",
                           (destination.binding,)).rowcount != 1:
                raise StoreError("destination cannot be sealed")
            self._update(key, record)

    def cleanup(self, key, record):
        with self._transaction():
            old = self._query("SELECT binding FROM records WHERE context = ? AND id = ?", key).fetchone()
            if old is None:
                raise StoreError("missing checkpoint")
            table = "sources" if record.sender else "destinations"
            # Update ownership and delete the exact incarnation in one recoverable unit.
            self._update(key, record)
            self._query(f"DELETE FROM {table} WHERE binding = ?", old)

    def purge(self, key):
        with self._transaction():
            if self._query("DELETE FROM records WHERE context = ? AND id = ?", key).rowcount != 1:
                raise StoreError("missing checkpoint")


class _BlobDestination:
    def __init__(self, store, binding, length):
        self._store = store
        self.binding = binding
        self._length = length

    @property
    def length(self):
        return self._length

    def _row(self):
        result = self._store._query("SELECT rowid, sealed FROM destinations WHERE binding = ?",
                                    (self.binding,)).fetchone()
        if result is None:
            raise StoreError("destination has been released")
        return result

    @contextmanager
    def _blob(self, rowid, *, readonly):
        try:
            with self._store._db.blobopen("destinations", "data", rowid, readonly=readonly) as blob:
                if len(blob) != self.length:
                    raise StoreError("destination length changed")
                yield blob
        except sqlite3.Error as error:
            raise _io(error) from error

    def read(self, offset, length):
        check_range(self.length, offset, length)
        rowid, _ = self._row()
        if length == 0:
            return b""
        with self._blob(rowid, readonly=True) as blob:
            blob.seek(offset)
            return blob.read(length)

    def write(self, offset, data):
        check_range(self.length, offset, len(data))
        # The data transaction itself is the barrier. Progress publishes later.
        with self._store._transaction():
            rowid, sealed = self._row()
            if sealed:
                raise StoreError("sealed destination")
            with self._blob(rowid, readonly=False) as blob:
                blob.seek(offset)
                blob.write(data)

    def sync(self):
        # All writes have crossed the data commit barrier before returning.
        self._row()
