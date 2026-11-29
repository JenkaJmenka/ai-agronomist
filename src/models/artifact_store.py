"""DB-backed checkpoint store: `db://model_artifacts/<key>` paths.

The worker trains, the API serves — with no shared filesystem on Railway,
checkpoints cross the boundary as ModelArtifact rows. `resolve_checkpoint`
turns a db:// path into a local cached file (content-addressed by sha256),
and passes plain filesystem paths through untouched, so existing local
checkpoints keep working everywhere.
"""

from __future__ import annotations

import hashlib
import logging
import os

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import ModelArtifact

logger = logging.getLogger(__name__)

DB_SCHEME = "db://model_artifacts/"
LOCAL_CACHE_DIR = os.environ.get(
    "ARTIFACT_CACHE_DIR", "models/checkpoints/artifact_cache"
)

_DIALECT_INSERTS = {
    "postgresql": postgresql.insert,
    "sqlite": sqlite.insert,
}


def is_artifact_path(checkpoint_path: str | None) -> bool:
    return bool(checkpoint_path) and checkpoint_path.startswith(DB_SCHEME)


def artifact_key(checkpoint_path: str) -> str:
    return checkpoint_path[len(DB_SCHEME):]


async def put_checkpoint(db: AsyncSession, key: str, local_path: str) -> str:
    """Upload a local checkpoint under `key` (upsert); returns the db:// path."""
    with open(local_path, "rb") as fh:
        blob = fh.read()
    digest = hashlib.sha256(blob).hexdigest()

    dialect_name = db.bind.dialect.name
    insert_fn = _DIALECT_INSERTS.get(dialect_name)
    if insert_fn is None:
        raise NotImplementedError(f"Unsupported dialect {dialect_name!r}")
    stmt = insert_fn(ModelArtifact).values(
        key=key, data=blob, sha256=digest, size_bytes=len(blob)
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["key"],
        set_={"data": stmt.excluded.data, "sha256": stmt.excluded.sha256,
              "size_bytes": stmt.excluded.size_bytes},
    )
    await db.execute(stmt)
    await db.commit()
    logger.info("Stored checkpoint artifact %s (%d bytes)", key, len(blob))
    return f"{DB_SCHEME}{key}"


async def delete_artifact(db: AsyncSession, checkpoint_path: str | None) -> bool:
    """Remove a db:// artifact if present. Returns True when a row was deleted."""
    if not is_artifact_path(checkpoint_path):
        return False
    key = artifact_key(checkpoint_path)
    result = await db.execute(select(ModelArtifact).where(ModelArtifact.key == key))
    artifact = result.scalar_one_or_none()
    if artifact is None:
        return False
    await db.delete(artifact)
    await db.commit()
    logger.info("Deleted checkpoint artifact %s", key)
    return True


async def resolve_checkpoint(
    db: AsyncSession, checkpoint_path: str | None, *, suffix: str = ".pt"
) -> str | None:
    """db:// path → local cached file path; anything else passes through.

    *suffix* is the extension of the local cache file (``.pt`` for checkpoints,
    ``.csv`` for upload blobs) so a resolved artifact carries the right type on
    disk for downstream readers (torch vs pandas).
    """
    if not is_artifact_path(checkpoint_path):
        return checkpoint_path

    key = artifact_key(checkpoint_path)
    result = await db.execute(select(ModelArtifact).where(ModelArtifact.key == key))
    artifact = result.scalar_one_or_none()
    if artifact is None:
        raise FileNotFoundError(f"Model artifact {key!r} not found in database")

    os.makedirs(LOCAL_CACHE_DIR, exist_ok=True)
    # Content-addressed cache file: a re-uploaded key gets a fresh local path,
    # which also keeps the detector LRU from serving a stale instance.
    local_path = os.path.join(
        LOCAL_CACHE_DIR, f"{key.replace('/', '__')}.{artifact.sha256[:12]}{suffix}"
    )
    if not os.path.exists(local_path):
        tmp_path = f"{local_path}.tmp"
        with open(tmp_path, "wb") as fh:
            fh.write(artifact.data)
        os.replace(tmp_path, local_path)
        logger.info("Cached artifact %s -> %s", key, local_path)
    return local_path


# ---------------------------------------------------------------------------
# Upload-CSV blobs — the same model_artifacts bytea mechanism, keyed
# ``uploads/<job_id>``, used to hand a freshly-uploaded CSV from the API to the
# worker (Railway services share no filesystem). Deleted as soon as the worker
# has enqueued portions; see the upload-prepare handler and stale sweep.
# ---------------------------------------------------------------------------


async def put_upload_blob(db: AsyncSession, key: str, local_path: str) -> str:
    """Store an uploaded CSV under `key` (e.g. ``uploads/<job_id>``).

    Returns the ``db://model_artifacts/<key>`` reference the worker resolves.
    """
    return await put_checkpoint(db, key, local_path)


async def resolve_upload_blob(db: AsyncSession, blob_path: str | None) -> str | None:
    """db:// upload-blob path → local cached ``.csv`` file for CSVAdapter/pandas."""
    return await resolve_checkpoint(db, blob_path, suffix=".csv")


async def delete_upload_blob(db: AsyncSession, blob_path: str | None) -> bool:
    """Remove an upload-CSV blob if present. Returns True when a row was deleted."""
    return await delete_artifact(db, blob_path)


# ---------------------------------------------------------------------------
# Insert-only writes for version-scoped keys (shadow retrain, B5 rollout).
# ``put_checkpoint`` above is an upsert, so it replaces the bytes every
# model_version row on that key points at (BACKLOG-9). The functions below
# never update an existing row.
# ---------------------------------------------------------------------------


class ArtifactKeyExistsError(FileExistsError):
    """An insert-only write found the key already present."""


async def get_artifact_digest(db: AsyncSession, key: str) -> tuple[str, int] | None:
    """Return ``(sha256, size_bytes)`` of the artifact at *key*, or ``None``.

    Reads only the digest columns, never the blob.

    Args:
        db: An open session.
        key: The artifact key (no ``db://model_artifacts/`` prefix).

    Returns:
        The digest pair, or ``None`` when no row has that key.
    """
    result = await db.execute(
        select(ModelArtifact.sha256, ModelArtifact.size_bytes).where(ModelArtifact.key == key)
    )
    row = result.first()
    return None if row is None else (str(row[0]), int(row[1]))


async def put_new_checkpoint(db: AsyncSession, key: str, local_path: str) -> str:
    """Store a local checkpoint under a key that must not exist yet.

    A plain INSERT: an existing key raises instead of being overwritten, both
    on the pre-check and, for a concurrent writer, on the unique constraint.

    Args:
        db: An open session. Committed on success, rolled back on conflict.
        key: The new artifact key.
        local_path: The checkpoint file to store.

    Returns:
        The ``db://model_artifacts/<key>`` path.

    Raises:
        ArtifactKeyExistsError: The key is already present.
    """
    from sqlalchemy.exc import IntegrityError

    if await get_artifact_digest(db, key) is not None:
        raise ArtifactKeyExistsError(f"Model artifact {key!r} already exists")
    with open(local_path, "rb") as fh:
        blob = fh.read()
    digest = hashlib.sha256(blob).hexdigest()
    db.add(ModelArtifact(key=key, data=blob, sha256=digest, size_bytes=len(blob)))
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ArtifactKeyExistsError(f"Model artifact {key!r} already exists") from exc
    logger.info("Stored new checkpoint artifact %s (%d bytes)", key, len(blob))
    return f"{DB_SCHEME}{key}"
