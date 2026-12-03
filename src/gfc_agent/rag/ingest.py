"""知识库入库 CLI。

用法：
    uv run python -m gfc_agent.rag.ingest --path ./knowledge
    uv run python -m gfc_agent.rag.ingest --path ./knowledge --dry-run
    uv run python -m gfc_agent.rag.ingest --path ./knowledge --prune
    uv run python -m gfc_agent.rag.ingest --path ./knowledge --rebuild

幂等：source（相对路径）唯一，内容 hash 不变则跳过；变了就 version+1 且整篇替换切片。
并发：写入事务里取 pg_advisory_xact_lock，两个 ingest 不打架。
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from gfc_agent.config import Settings, get_settings
from gfc_agent.observability import metrics
from gfc_agent.rag.chunker import chunk_document
from gfc_agent.rag.embedding import Embedder, get_embedder
from gfc_agent.rag.parsers import parse_markdown
from gfc_agent.rag.pgvector import to_pgvector
from gfc_agent.storage.db import Database
from gfc_agent.storage.repos import knowledge


@dataclass(slots=True)
class IngestStats:
    documents: int = 0
    skipped: int = 0
    failed: int = 0
    chunks: int = 0


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _title_of(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
        if stripped:
            break
    return ""


def discover(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*.md") if path.is_file())


async def ingest_path(
    root: Path,
    *,
    settings: Settings,
    embedder: Embedder,
    dry_run: bool = False,
    prune: bool = False,
    rebuild: bool = False,
) -> IngestStats:
    stats = IngestStats()
    files = discover(root)
    if not files and not prune:
        print(f"未找到 .md 文件：{root}")
        return stats

    database = Database(settings)
    await database.connect()
    try:
        sources = [path.relative_to(root).as_posix() for path in files]
        for path, source in zip(files, sources, strict=True):
            await _ingest_one(
                database,
                path,
                source,
                settings=settings,
                embedder=embedder,
                stats=stats,
                dry_run=dry_run,
                rebuild=rebuild,
            )
        if prune:
            if dry_run:
                missing = await knowledge.list_missing_sources(database.pool, sources)
                detail = "、".join(missing) if missing else "无"
                print(f"prune(dry): 将删除 {len(missing)} 篇：{detail}")
            else:
                removed = await knowledge.delete_missing_sources(database.pool, sources)
                print(f"prune: 删除 {removed} 篇已不存在的文档")
    finally:
        await database.close()
    return stats


async def _ingest_one(
    database: Database,
    path: Path,
    source: str,
    *,
    settings: Settings,
    embedder: Embedder,
    stats: IngestStats,
    dry_run: bool,
    rebuild: bool,
) -> None:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        stats.failed += 1
        print(f"fail  {source}: 读文件失败 {exc}")
        return

    content_hash = _sha256(raw)
    existing = await knowledge.get_doc(database.pool, source)
    if existing is not None and not rebuild and existing["content_hash"] == content_hash:
        stats.skipped += 1
        print(f"skip  {source}（内容未变）")
        return

    text = raw.decode("utf-8", errors="replace")
    title = _title_of(text) or path.stem
    chunks = chunk_document(
        parse_markdown(text, title=title),
        max_chars=settings.chunk_max_chars,
        min_chars=settings.chunk_min_chars,
        overlap=settings.chunk_overlap,
    )
    if not chunks:
        stats.skipped += 1
        print(f"skip  {source}（无有效内容）")
        return

    if dry_run:
        stats.documents += 1
        stats.chunks += len(chunks)
        print(f"dry   {source}  chunks={len(chunks)}  chars={len(text)}")
        return

    try:
        vectors = await embedder.embed([chunk.text for chunk in chunks])
    except Exception as exc:  # 单篇失败不拖垮整次入库
        stats.failed += 1
        print(f"fail  {source}: embedding 失败 {exc}")
        return

    payload = [
        (chunk.heading or None, chunk.text, to_pgvector(vector))
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
    try:
        async with database.pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext('kb:ingest'))")
            doc_id = await knowledge.upsert_doc(
                conn,
                source=source,
                title=title,
                content_hash=content_hash,
                char_count=len(text),
                chunk_count=len(chunks),
            )
            await knowledge.replace_chunks(conn, doc_id, payload)
    except Exception as exc:
        stats.failed += 1
        print(f"fail  {source}: 写库失败 {exc}")
        return

    metrics.inc("kb_ingest_docs_total")
    stats.documents += 1
    stats.chunks += len(chunks)
    print(f"ok    {source}  chunks={len(chunks)}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="知识库入库")
    parser.add_argument("--path", default="./knowledge", help="知识库目录（默认 ./knowledge）")
    parser.add_argument("--dry-run", action="store_true", help="只解析和切片，不调模型、不写库")
    parser.add_argument("--prune", action="store_true", help="删除磁盘上已不存在的文档")
    parser.add_argument("--rebuild", action="store_true", help="忽略 hash，强制重新向量化")
    return parser


async def _run(args: argparse.Namespace) -> IngestStats:
    root = Path(str(args.path)).resolve()
    if not root.is_dir():
        raise SystemExit(f"目录不存在：{root}")
    settings = get_settings()
    embedder = get_embedder(settings)
    print(f"ingest start path={root} model={settings.embedding_model} dry_run={bool(args.dry_run)}")
    return await ingest_path(
        root,
        settings=settings,
        embedder=embedder,
        dry_run=bool(args.dry_run),
        prune=bool(args.prune),
        rebuild=bool(args.rebuild),
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    stats = asyncio.run(_run(args))
    print(
        f"ingest done docs={stats.documents} skipped={stats.skipped} "
        f"failed={stats.failed} chunks={stats.chunks}"
    )
    return 1 if stats.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
