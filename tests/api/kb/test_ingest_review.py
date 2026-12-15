"""A page decision and a later ingest (ADR-066 section 15.4; task KB-5).

SQLite test database (``db_session`` of tests/api/conftest.py) and the KB-2
fixtures under tests/api/kb/fixtures/valid. A page decision is made with
``review.decide``; the files are then edited and ingested again.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from sqlalchemy import select

from src.api.services.kb.embedder import HashTestEmbedder
from src.api.services.kb.ingest import ingest_directory
from src.api.services.kb.review import decide
from src.db.models import KbChunk, KbChunkReview

FIXTURES = Path(__file__).parent / "fixtures"
PLAYBOOK = "alert_playbooks/humidity_flat.md"
TARGET = "alert_playbooks/humidity_flat#rest-at-limit"
SIBLING = "alert_playbooks/humidity_flat#flat-at-night"
TENANT = "tenant_a"
REVIEWER = "agronomist@example.org"


@pytest.fixture
def kb_dir(tmp_path: Path) -> Path:
    target = tmp_path / "kb"
    shutil.copytree(FIXTURES / "valid", target)
    return target


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


async def shared_row(session, chunk_id: str) -> KbChunk:
    session.expire_all()
    return (
        await session.scalars(
            select(KbChunk)
            .where(KbChunk.scope_key == "shared", KbChunk.chunk_id == chunk_id)
            .execution_options(populate_existing=True)
        )
    ).one()


async def records(session) -> list[KbChunkReview]:
    session.expire_all()
    return list(
        (
            await session.scalars(
                select(KbChunkReview)
                .order_by(KbChunkReview.created_at)
                .execution_options(populate_existing=True)
            )
        ).all()
    )


async def ingest(session, kb_dir: Path, **kwargs):
    return await ingest_directory(session, kb_dir, embedder=HashTestEmbedder(), **kwargs)


async def approve(session, chunk_id: str) -> KbChunk:
    row = await shared_row(session, chunk_id)
    decided, _ = await decide(
        session,
        tenant_id=TENANT,
        row_id=row.id,
        decision="approve",
        text_hash=row.text_hash,
        reviewer_id=REVIEWER,
        credential_key_id="key-1",
        credential_name="kb-reviewer",
        note=None,
    )
    assert decided.review_status == "reviewed"
    return decided


async def test_unchanged_file_keeps_page_decision(db_session, kb_dir):
    await ingest(db_session, kb_dir)
    decided = await approve(db_session, TARGET)

    report = await ingest(db_session, kb_dir)

    assert (report.changed, report.unchanged, report.reviews_reset) == (0, 3, 0)
    row = await shared_row(db_session, TARGET)
    assert row.review_status == "reviewed"
    assert row.reviewed_by == REVIEWER
    assert row.reviewed_text_hash == decided.text_hash
    assert row.review_date == decided.review_date
    assert [r.action for r in await records(db_session)] == ["approve"]


async def test_licence_only_change_keeps_page_decision(db_session, kb_dir):
    await ingest(db_session, kb_dir)
    decided = await approve(db_session, TARGET)
    old = (decided.content_hash, decided.text_hash, decided.review_date)

    edit(kb_dir / PLAYBOOK, "licence: own\nlicence_status: checked",
         "licence: CC-BY-4.0\nlicence_status: unchecked")
    report = await ingest(db_session, kb_dir)

    assert (report.changed, report.reviews_reset) == (2, 0)
    row = await shared_row(db_session, TARGET)
    # The file's licence fields were written ...
    assert (row.licence, row.licence_status) == ("CC-BY-4.0", "unchecked")
    assert row.content_hash != old[0]
    assert row.text_hash == old[1]
    # ... and the page decision held, although the file says unreviewed.
    assert row.review_status == "reviewed"
    assert row.reviewed_by == REVIEWER
    assert row.review_date == old[2]
    assert row.reviewed_text_hash == old[1]
    assert row.stale_review is False
    assert [r.action for r in await records(db_session)] == ["approve"]


async def test_text_change_resets_page_decision_marks_stale_and_records_ingest_reset(
    db_session, kb_dir
):
    await ingest(db_session, kb_dir)
    decided = await approve(db_session, TARGET)
    old_text_hash = decided.text_hash

    edit(kb_dir / PLAYBOOK, "Fixture text one.", "Fixture text one, revised.")
    report = await ingest(db_session, kb_dir)

    assert report.reviews_reset == 1
    assert report.changed == 1
    row = await shared_row(db_session, TARGET)
    assert row.text_hash != old_text_hash
    assert "revised" in row.body
    assert row.review_status == "unreviewed"
    assert row.reviewed_by is None and row.review_date is None
    assert row.reviewed_text_hash is None
    assert row.stale_review is True
    row_id, new_text_hash = row.id, row.text_hash

    stored = await records(db_session)
    assert [r.action for r in stored] == ["approve", "ingest_reset"]
    reset = stored[1]
    assert reset.chunk_row_id == row_id
    assert reset.reviewer_id == "ingest"
    assert (reset.previous_status, reset.new_status) == ("reviewed", "unreviewed")
    assert reset.text_hash == new_text_hash
    assert reset.credential_key_id is None and reset.credential_name is None


async def test_row_without_page_decision_follows_the_file(db_session, kb_dir):
    await ingest(db_session, kb_dir)
    before = await shared_row(db_session, TARGET)
    assert before.reviewed_text_hash is None
    old_text_hash = before.text_hash

    edit(kb_dir / PLAYBOOK, "Fixture text one.", "Fixture text one, revised.")
    report = await ingest(db_session, kb_dir)

    assert (report.changed, report.reviews_reset) == (1, 0)
    row = await shared_row(db_session, TARGET)
    assert row.text_hash != old_text_hash
    assert "revised" in row.body
    assert row.review_status == "unreviewed"
    assert row.stale_review is False  # the file's value; no page decision to reset
    assert row.reviewed_text_hash is None
    assert await records(db_session) == []


async def test_dry_run_writes_no_ingest_reset_record(db_session, kb_dir):
    await ingest(db_session, kb_dir)
    decided = await approve(db_session, TARGET)

    edit(kb_dir / PLAYBOOK, "Fixture text one.", "Fixture text one, revised.")
    report = await ingest(db_session, kb_dir, dry_run=True)

    assert report.dry_run is True
    assert report.reviews_reset == 1  # what a real run would reset
    assert [r.action for r in await records(db_session)] == ["approve"]
    row = await shared_row(db_session, TARGET)
    assert row.review_status == "reviewed"
    assert row.reviewed_text_hash == decided.text_hash
    assert row.stale_review is False
    assert "revised" not in row.body
