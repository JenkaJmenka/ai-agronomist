"""The search command ``python -m src.api.services.kb.search`` (ADR-066 section 8; KB-3)."""

from __future__ import annotations

import datetime
import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services.kb import search as search_module
from src.api.services.kb.embedder import HashTestEmbedder
from src.db.models import Base, KbChunk

T_A = "tenant_a"
T_B = "tenant_b"


def chunk(chunk_id: str, collection: str, *, tenant_id=None, greenhouse_id=None, detector=None,
          embed: bool = False, licence_status: str = "checked") -> KbChunk:
    scope_key = "shared" if tenant_id is None else (
        f"t:{tenant_id}" if greenhouse_id is None else f"t:{tenant_id}|g:{greenhouse_id}"
    )
    return KbChunk(
        scope_key=scope_key, chunk_id=chunk_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        collection=collection, title=f"title {chunk_id}", body=f"body {chunk_id}",
        source="test fixture", licence="own", licence_status=licence_status, text_origin="own",
        language="en", detector=detector, version=3, review_status="reviewed",
        reviewed_by="reviewer", review_date=datetime.date(2026, 12, 1), stale_review=False,
        content_hash="a" * 64, text_hash="0" * 64,
        embedding=HashTestEmbedder().embed_documents([chunk_id])[0] if embed else None,
        embedding_model="hash-test" if embed else None,
    )


@pytest.fixture
def session_factory(tmp_path):
    """A file-backed SQLite database with seeded chunks; main() runs its own event loop."""
    import asyncio

    url = f"sqlite+aiosqlite:///{tmp_path / 'kb.db'}"

    async def seed() -> None:
        engine = create_async_engine(url)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            session.add_all([
                chunk("alert_playbooks/flat#rest", "alert_playbooks", detector="humidity_flatline"),
                chunk("sensor_relations/rh#night", "sensor_relations", embed=True),
                chunk("greenhouse_profile/house#one", "greenhouse_profile", tenant_id=T_A,
                      greenhouse_id="gh_1"),
                chunk("greenhouse_profile/house#b", "greenhouse_profile", tenant_id=T_B,
                      greenhouse_id="gh_1"),
            ])
            await session.commit()
        await engine.dispose()

    asyncio.run(seed())
    engines = []

    def factory():
        engine = create_async_engine(url)
        engines.append(engine)
        return async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)()

    yield factory, url

    async def dispose() -> None:
        for engine in engines:
            await engine.dispose()

    asyncio.run(dispose())


def count_rows(url: str) -> int:
    import asyncio

    async def count() -> int:
        engine = create_async_engine(url)
        async with engine.connect() as conn:
            value = await conn.scalar(select(func.count()).select_from(KbChunk))
        await engine.dispose()
        return value

    return asyncio.run(count())


def test_cli_prints_one_json_object_with_citations(session_factory, capsys):
    factory, url = session_factory
    code = search_module.main(
        ["--tenant-id", T_A, "--greenhouse-id", "gh_1", "--detector", "humidity_flatline",
         "--sensor-type", "relative_humidity", "--period", "night", "--embedder", "hash-test",
         "-k", "3"],
        session_factory=factory,
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    payload = json.loads(captured.out)  # the whole of stdout is one JSON object
    assert isinstance(payload, dict)
    assert captured.out.count("\n") == 1
    citations = [item["citation"] for item in payload["items"]]
    assert citations == [
        "alert_playbooks/flat#rest@3",
        "greenhouse_profile/house#one@3",
        "sensor_relations/rh#night@3",
    ]
    by_id = {item["chunk_id"]: item for item in payload["items"]}
    assert by_id["alert_playbooks/flat#rest"]["distance"] is None
    assert isinstance(by_id["sensor_relations/rh#night"]["distance"], float)
    for field in ("version", "content_hash", "collection", "title", "body", "source", "licence",
                  "licence_status", "review_status", "stale_review"):
        assert field in by_id["alert_playbooks/flat#rest"]
    assert count_rows(url) == 4  # it only reads


def test_cli_requires_tenant(session_factory, capsys):
    factory, _ = session_factory
    with pytest.raises(SystemExit) as exc_info:
        search_module.main(["--detector", "humidity_flatline", "--embedder", "hash-test"],
                           session_factory=factory)
    assert exc_info.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "--tenant-id" in captured.err

    with pytest.raises(SystemExit) as exc_info:
        search_module.main(["--tenant-id", "", "--detector", "humidity_flatline",
                            "--embedder", "hash-test"], session_factory=factory)
    assert exc_info.value.code == 2
    assert capsys.readouterr().out == ""


def test_cli_include_unchecked_licence_flag_reaches_the_search(session_factory, capsys):
    import asyncio

    factory, url = session_factory
    unchecked = "alert_playbooks/flat#unchecked"

    async def seed_unchecked() -> None:
        engine = create_async_engine(url)
        session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        async with session_maker() as session:
            session.add(chunk(unchecked, "alert_playbooks", detector="humidity_flatline",
                              licence_status="unchecked"))
            await session.commit()
        await engine.dispose()

    asyncio.run(seed_unchecked())
    base = ["--tenant-id", T_A, "--greenhouse-id", "gh_1", "--detector", "humidity_flatline",
            "--embedder", "hash-test"]

    def chunk_ids(*flags: str) -> list[str]:
        code = search_module.main([*base, *flags], session_factory=factory)
        captured = capsys.readouterr()
        assert code == 0, captured.err
        return [item["chunk_id"] for item in json.loads(captured.out)["items"]]

    without_flag = chunk_ids()
    assert "alert_playbooks/flat#rest" in without_flag  # the search itself returns rows
    assert unchecked not in without_flag
    assert unchecked not in chunk_ids("--include-unreviewed")
    with_flag = chunk_ids("--include-unchecked-licence")
    assert unchecked in with_flag
    assert "alert_playbooks/flat#rest" in with_flag
