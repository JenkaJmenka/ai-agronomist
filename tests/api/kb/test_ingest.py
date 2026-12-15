"""Ingest of knowledge-base files into kb_chunks on SQLite (ADR-066 sections 6.3, 6.4; task KB-2)."""

from __future__ import annotations

import asyncio
import datetime
import shutil
from pathlib import Path

import pytest
from sqlalchemy import func, select

from src.api.services.kb import ingest as ingest_module
from src.api.services.kb.chunk_format import KbFormatError
from src.api.services.kb.embedder import HashTestEmbedder
from src.api.services.kb.ingest import ingest_directory
from src.db.models import KB_EMBEDDING_DIM, KbChunk

FIXTURES = Path(__file__).parent / "fixtures"
PLAYBOOK = "alert_playbooks/humidity_flat.md"
CLIMATE = "crop_climate/night_temperature.md"
SHARED_IDS = {
    "alert_playbooks/humidity_flat#rest-at-limit",
    "alert_playbooks/humidity_flat#flat-at-night",
    "crop_climate/night_temperature#night-band",
}


class CountingEmbedder(HashTestEmbedder):
    """The hash-test embedder that records every embed_documents call."""

    def __init__(self, model_id: str = "hash-test") -> None:
        self.model_id = model_id
        self.calls: list[list[str]] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return super().embed_documents(texts)

    @property
    def texts(self) -> list[str]:
        return [text for call in self.calls for text in call]


@pytest.fixture
def kb_dir(tmp_path: Path) -> Path:
    target = tmp_path / "kb"
    shutil.copytree(FIXTURES / "valid", target)
    return target


@pytest.fixture
def site_dir(tmp_path: Path) -> Path:
    target = tmp_path / "site"
    shutil.copytree(FIXTURES / "per_site", target)
    return target


async def rows(session, **filters) -> dict[str, KbChunk]:
    stmt = select(KbChunk).execution_options(populate_existing=True)
    for key, value in filters.items():
        stmt = stmt.where(getattr(KbChunk, key) == value)
    return {row.chunk_id + "@" + row.scope_key: row for row in (await session.scalars(stmt)).all()}


async def shared_rows(session) -> dict[str, KbChunk]:
    return {row.chunk_id: row for row in (await rows(session, scope_key="shared")).values()}


async def row_count(session) -> int:
    return await session.scalar(select(func.count()).select_from(KbChunk))


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def verdict_row(scope_key: str, tenant_id, greenhouse_id, chunk_id: str) -> KbChunk:
    return KbChunk(
        scope_key=scope_key, chunk_id=chunk_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        collection="operator_verdicts", title="Fixture verdict", body="Fixture verdict text.",
        source="test fixture", licence="own", licence_status="checked", text_origin="own",
        language="en", version=1, review_status="unreviewed", stale_review=False,
        content_hash="0" * 64, text_hash="0" * 64,
    )


async def test_first_run_adds_and_embeds_shared_chunks(db_session, kb_dir):
    embedder = CountingEmbedder()
    report = await ingest_directory(db_session, kb_dir, embedder=embedder)

    assert (report.files, report.chunks) == (2, 3)
    assert (report.added, report.changed, report.unchanged, report.retired) == (3, 0, 0, 0)
    assert report.embedded == 3
    assert len(embedder.calls) == 1 and len(embedder.calls[0]) == 3

    stored = await shared_rows(db_session)
    assert set(stored) == SHARED_IDS
    for row in stored.values():
        assert row.tenant_id is None and row.greenhouse_id is None
        assert row.embedding_model == "hash-test"
        assert len(row.embedding) == KB_EMBEDDING_DIM
        assert row.retired_at is None
        assert len(row.content_hash) == 64 and len(row.text_hash) == 64
    playbook = stored["alert_playbooks/humidity_flat#rest-at-limit"]
    assert playbook.source_path == PLAYBOOK
    assert playbook.source == "test fixture"
    assert playbook.title == "Fixture chunk at the limit"
    assert playbook.detector == "stuck_tolerant"
    assert playbook.sensor_type == "relative_humidity"
    assert playbook.embedding == HashTestEmbedder().embed_query(
        f"{playbook.title}\n\n{playbook.body}")


async def test_second_run_is_unchanged_and_embeds_nothing(db_session, kb_dir):
    await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    before = {k: (r.updated_at, r.content_hash) for k, r in (await shared_rows(db_session)).items()}

    embedder = CountingEmbedder()
    report = await ingest_directory(db_session, kb_dir, embedder=embedder)

    assert (report.added, report.changed, report.unchanged, report.retired) == (0, 0, 3, 0)
    assert report.embedded == 0
    assert embedder.texts == []
    after = {k: (r.updated_at, r.content_hash) for k, r in (await shared_rows(db_session)).items()}
    assert after == before


async def test_changed_body_updates_row_and_embeds_only_that_chunk(db_session, kb_dir):
    await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    old = {k: (r.content_hash, r.text_hash, list(r.embedding))
           for k, r in (await shared_rows(db_session)).items()}

    edit(kb_dir / PLAYBOOK, "Fixture text two.", "Fixture text two, edited.")
    embedder = CountingEmbedder()
    report = await ingest_directory(db_session, kb_dir, embedder=embedder)

    target = "alert_playbooks/humidity_flat#flat-at-night"
    assert (report.added, report.changed, report.unchanged, report.retired) == (0, 1, 2, 0)
    assert report.embedded == 1
    assert len(embedder.texts) == 1 and "edited" in embedder.texts[0]
    stored = await shared_rows(db_session)
    assert "Fixture text two, edited." in stored[target].body
    assert stored[target].content_hash != old[target][0]
    assert stored[target].text_hash != old[target][1]
    assert stored[target].embedding != old[target][2]
    for key in SHARED_IDS - {target}:
        assert (stored[key].content_hash, stored[key].text_hash, stored[key].embedding) == old[key]


async def test_removed_chunk_is_retired_not_deleted(db_session, kb_dir):
    await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    (kb_dir / CLIMATE).unlink()

    report = await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())

    assert (report.unchanged, report.retired) == (2, 1)
    stored = await shared_rows(db_session)
    assert set(stored) == SHARED_IDS
    assert stored["crop_climate/night_temperature#night-band"].retired_at is not None
    assert all(stored[k].retired_at is None for k in SHARED_IDS
               if k != "crop_climate/night_temperature#night-band")


async def test_reappearing_chunk_is_revived(db_session, kb_dir, tmp_path):
    await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    parked = tmp_path / "parked.md"
    shutil.move(kb_dir / CLIMATE, parked)
    await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    shutil.move(parked, kb_dir / CLIMATE)

    embedder = CountingEmbedder()
    report = await ingest_directory(db_session, kb_dir, embedder=embedder)

    assert (report.changed, report.unchanged, report.retired) == (1, 2, 0)
    assert report.embedded == 0 and embedder.texts == []
    stored = await shared_rows(db_session)
    assert stored["crop_climate/night_temperature#night-band"].retired_at is None


async def test_invalid_file_writes_nothing(db_session, kb_dir, tmp_path):
    invalid = tmp_path / "invalid"
    shutil.copytree(FIXTURES / "invalid", invalid)
    embedder = CountingEmbedder()
    with pytest.raises(KbFormatError) as info:
        await ingest_directory(db_session, invalid, embedder=embedder)
    assert info.value.rule == "empty_source"
    assert await row_count(db_session) == 0
    assert embedder.calls == []

    # With rows present: a valid edit next to an invalid file changes nothing either.
    await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    before = {k: (r.body, r.content_hash, r.retired_at)
              for k, r in (await shared_rows(db_session)).items()}
    edit(kb_dir / PLAYBOOK, "Fixture text one.", "Fixture text one, edited.")
    (kb_dir / CLIMATE).unlink()
    (kb_dir / "crop_climate" / "broken.md").write_text("no front matter\n")
    with pytest.raises(KbFormatError) as info:
        await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    assert info.value.rule == "no_front_matter"
    after = {k: (r.body, r.content_hash, r.retired_at)
             for k, r in (await shared_rows(db_session)).items()}
    assert after == before


async def test_dry_run_writes_nothing(db_session, kb_dir):
    embedder = CountingEmbedder()
    report = await ingest_directory(db_session, kb_dir, embedder=embedder, dry_run=True)
    assert report.dry_run is True
    assert (report.added, report.embedded) == (3, 3)
    assert await row_count(db_session) == 0
    assert embedder.calls == []

    await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    edit(kb_dir / PLAYBOOK, "Fixture text one.", "Fixture text one, edited.")
    (kb_dir / CLIMATE).unlink()
    report = await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder(), dry_run=True)
    assert (report.changed, report.retired) == (1, 1)
    stored = await shared_rows(db_session)
    assert "edited" not in stored["alert_playbooks/humidity_flat#rest-at-limit"].body
    assert all(row.retired_at is None for row in stored.values())


async def test_per_site_run_sets_tenant_and_never_embeds(db_session, site_dir):
    embedder = CountingEmbedder()
    report = await ingest_directory(
        db_session, site_dir, embedder=embedder, tenant_id="t1", greenhouse_id="g1")

    assert (report.added, report.embedded) == (2, 0)
    assert embedder.calls == []
    stored = await rows(db_session)
    assert set(stored) == {
        "greenhouse_profile/house_a#layout@t:t1|g:g1",
        "greenhouse_profile/house_a#heating@t:t1|g:g1",
    }
    for row in stored.values():
        assert (row.tenant_id, row.greenhouse_id) == ("t1", "g1")
        assert row.embedding is None and row.embedding_model is None

    report = await ingest_directory(db_session, site_dir, embedder=embedder, tenant_id="t2")
    assert report.added == 2 and embedder.calls == []
    t2 = await rows(db_session, scope_key="t:t2")
    assert {(r.tenant_id, r.greenhouse_id, r.embedding) for r in t2.values()} == {("t2", None, None)}

    with pytest.raises(ValueError):
        await ingest_directory(db_session, site_dir, embedder=embedder, greenhouse_id="g1")


async def test_per_site_run_does_not_retire_shared_or_other_tenant_rows(
        db_session, kb_dir, site_dir, tmp_path):
    await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    await ingest_directory(db_session, site_dir, embedder=CountingEmbedder(),
                           tenant_id="t1", greenhouse_id="g1")
    await ingest_directory(db_session, site_dir, embedder=CountingEmbedder(),
                           tenant_id="t2", greenhouse_id="g1")
    await ingest_directory(db_session, site_dir, embedder=CountingEmbedder(), tenant_id="t1")

    empty = tmp_path / "empty_site"
    empty.mkdir()
    report = await ingest_directory(db_session, empty, embedder=CountingEmbedder(),
                                    tenant_id="t1", greenhouse_id="g1")

    assert report.retired == 2
    for key, row in (await rows(db_session)).items():
        expect_retired = row.scope_key == "t:t1|g:g1"
        assert (row.retired_at is not None) == expect_retired, key

    # A shared run with no files retires shared rows only.
    report = await ingest_directory(db_session, empty, embedder=CountingEmbedder())
    assert report.retired == 3
    assert all(r.retired_at is None for r in (await rows(db_session, scope_key="t:t2|g:g1")).values())
    assert all(r.retired_at is None for r in (await rows(db_session, scope_key="t:t1")).values())


async def test_file_cannot_set_tenant(db_session, site_dir, kb_dir):
    edit(site_dir / "greenhouse_profile/house_a.md", "version: 1\n",
         "version: 1\ntenant_id: other_tenant\n")
    with pytest.raises(KbFormatError) as info:
        await ingest_directory(db_session, site_dir, embedder=CountingEmbedder(),
                               tenant_id="t1", greenhouse_id="g1")
    assert info.value.rule == "forbidden_key"

    edit(kb_dir / CLIMATE, "version: 1\n", "version: 1\ngreenhouse_id: g9\n")
    with pytest.raises(KbFormatError) as info:
        await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    assert info.value.rule == "forbidden_key"
    assert await row_count(db_session) == 0


async def test_model_change_reembeds_all_shared_rows(db_session, kb_dir):
    await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    old = {k: list(r.embedding) for k, r in (await shared_rows(db_session)).items()}

    class OtherModel(CountingEmbedder):
        def _vector(self, text: str) -> list[float]:
            return super()._vector("other model:" + text)

    embedder = OtherModel(model_id="hash-test-other")
    report = await ingest_directory(db_session, kb_dir, embedder=embedder)

    assert (report.unchanged, report.embedded) == (3, 3)
    assert len(embedder.calls) == 1 and len(embedder.texts) == 3
    for key, row in (await shared_rows(db_session)).items():
        assert row.embedding_model == "hash-test-other"
        assert row.embedding != old[key]

    # A row whose embedding was lost is embedded again on the next run.
    stored = await shared_rows(db_session)
    stored["crop_climate/night_temperature#night-band"].embedding = None
    await db_session.commit()
    embedder = OtherModel(model_id="hash-test-other")
    report = await ingest_directory(db_session, kb_dir, embedder=embedder)
    assert report.embedded == 1 and len(embedder.texts) == 1


async def test_operator_verdict_rows_are_never_retired(db_session, site_dir, kb_dir, tmp_path):
    db_session.add(verdict_row("t:t1|g:g1", "t1", "g1", "operator_verdicts/ep1#verdict"))
    db_session.add(verdict_row("shared", None, None, "operator_verdicts/ep2#verdict"))
    await db_session.commit()

    empty = tmp_path / "empty"
    empty.mkdir()
    await ingest_directory(db_session, site_dir, embedder=CountingEmbedder(),
                           tenant_id="t1", greenhouse_id="g1")
    report = await ingest_directory(db_session, empty, embedder=CountingEmbedder(),
                                    tenant_id="t1", greenhouse_id="g1")
    assert report.retired == 2
    await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    report = await ingest_directory(db_session, empty, embedder=CountingEmbedder())
    assert report.retired == 3

    verdicts = await rows(db_session, collection="operator_verdicts")
    assert len(verdicts) == 2
    assert all(row.retired_at is None for row in verdicts.values())


async def test_licence_status_change_rewrites_row_and_keeps_text_hash(db_session, kb_dir):
    await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    key = "crop_climate/night_temperature#night-band"
    before = (await shared_rows(db_session))[key]
    old_text_hash, old_content_hash = before.text_hash, before.content_hash
    assert before.licence_status == "unchecked"

    edit(kb_dir / CLIMATE, "licence: unknown\nlicence_status: unchecked\n",
         "licence: CC-BY-4.0\nlicence_status: checked\n")
    report = await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())

    assert (report.changed, report.unchanged) == (1, 2)
    after = (await shared_rows(db_session))[key]
    assert after.licence == "CC-BY-4.0"
    assert after.licence_status == "checked"
    assert after.text_hash == old_text_hash
    assert after.content_hash != old_content_hash


async def test_report_counts_unchecked_licence(db_session, kb_dir):
    report = await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder())
    assert report.unchecked_licence == 1
    assert report.unreviewed == 3
    assert report.stale_reviews == 0
    assert "unchecked_licence=1" in report.render()

    edit(kb_dir / PLAYBOOK, "licence_status: checked", "licence_status: unchecked")
    report = await ingest_directory(db_session, kb_dir, embedder=CountingEmbedder(), dry_run=True)
    assert report.unchecked_licence == 3


def test_check_command_exit_codes(capsys):
    assert ingest_module.main(["--check", str(FIXTURES / "valid")]) == 0
    out = capsys.readouterr().out
    assert "files=2" in out and "chunks=3" in out

    assert ingest_module.main(["--check", str(FIXTURES / "invalid")]) == 1
    out = capsys.readouterr().out
    assert "rule=empty_source" in out
    assert "night_temperature.md" in out

    # The valid shared content is not valid as per-site content.
    assert ingest_module.main(["--check", str(FIXTURES / "valid"), "--per-site"]) == 1
    assert "rule=scope_mismatch" in capsys.readouterr().out
    assert ingest_module.main(["--check", str(FIXTURES / "per_site"), "--per-site"]) == 0
    capsys.readouterr()

    assert ingest_module.main(["--print-hash", str(FIXTURES / "valid" / PLAYBOOK)]) == 0
    printed = capsys.readouterr().out.strip()
    assert len(printed) == 64 and int(printed, 16) >= 0


# ADR-067 D8: an error rolls back and re-raises; a cancel propagates and awaits nothing more.


class RaisingEmbedder(CountingEmbedder):
    """Raises ``error`` from embed_documents, after the rows were added to the session."""

    def __init__(self, error: BaseException) -> None:
        super().__init__()
        self.error = error

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        raise self.error


class AwaitSpy:
    """Wraps an async session method and counts the awaits."""

    def __init__(self, method) -> None:
        self.method = method
        self.awaited = 0

    async def __call__(self, *args, **kwargs):
        self.awaited += 1
        return await self.method(*args, **kwargs)


async def test_embedder_error_rolls_back_and_writes_nothing(db_session, kb_dir, monkeypatch):
    rollback = AwaitSpy(db_session.rollback)
    commit = AwaitSpy(db_session.commit)
    monkeypatch.setattr(db_session, "rollback", rollback)
    monkeypatch.setattr(db_session, "commit", commit)
    embedder = RaisingEmbedder(RuntimeError("embedder down"))

    with pytest.raises(RuntimeError, match="embedder down"):
        await ingest_directory(db_session, kb_dir, embedder=embedder)

    assert len(embedder.calls) == 1  # the rows were built before the embedder failed
    assert (rollback.awaited, commit.awaited) == (1, 0)
    # A new query on the same session (it autoflushes) finds no row.
    assert await row_count(db_session) == 0
    assert await rows(db_session) == {}


async def test_cancellation_propagates_without_rollback_or_commit(db_session, kb_dir, monkeypatch):
    real_rollback = db_session.rollback
    rollback = AwaitSpy(real_rollback)
    commit = AwaitSpy(db_session.commit)
    monkeypatch.setattr(db_session, "rollback", rollback)
    monkeypatch.setattr(db_session, "commit", commit)
    embedder = RaisingEmbedder(asyncio.CancelledError())

    with pytest.raises(asyncio.CancelledError):
        await ingest_directory(db_session, kb_dir, embedder=embedder)

    assert len(embedder.calls) == 1
    assert (rollback.awaited, commit.awaited) == (0, 0)
    # The session's owner discards the transaction; here the test is the owner.
    await real_rollback()
    assert await row_count(db_session) == 0
