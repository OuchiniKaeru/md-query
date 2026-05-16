import argparse
import os
import sqlite3
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Tuple, List, Dict, Any


APP_DIRNAME = ".mdq"
DB_FILENAME = "index.sqlite"
DEFAULT_GLOB = "**/*.md"


def norm_rel_path(vault: Path, p: Path) -> str:
    """DBキーは vault 相対で / 区切りに統一"""
    rel = p.relative_to(vault).as_posix()
    return rel


def db_path_for_vault(vault: Path) -> Path:
    return vault / APP_DIRNAME / DB_FILENAME


def ensure_app_dir(vault: Path) -> Path:
    app_dir = vault / APP_DIRNAME
    app_dir.mkdir(parents=True, exist_ok=True)
    return app_dir


def connect_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS files (
          path    TEXT PRIMARY KEY,
          mtime   INTEGER NOT NULL,
          size    INTEGER NOT NULL,
          deleted INTEGER NOT NULL DEFAULT 0
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS content_fts USING fts5(
          path UNINDEXED,
          body,
          tokenize = 'unicode61 remove_diacritics 2'
        );

        CREATE INDEX IF NOT EXISTS idx_files_deleted ON files(deleted);
        CREATE INDEX IF NOT EXISTS idx_files_mtime ON files(mtime);
        """
    )


def iter_markdown_files(vault: Path, pattern: str = DEFAULT_GLOB) -> Iterable[Path]:
    # デフォで .mdq や .obsidian は無視（最短の安全策）
    skip_dirs = {APP_DIRNAME, ".obsidian", ".trash", ".git", "node_modules", "__pycache__"}
    for p in vault.glob(pattern):
        if not p.is_file():
            continue
        parts = set(p.relative_to(vault).parts)
        if parts & skip_dirs:
            continue
        yield p


def safe_read_text(p: Path) -> Optional[str]:
    # Obsidian vault の多くは UTF-8。ダメならエラー回避してスキップ。
    try:
        return p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        try:
            return p.read_text(encoding="utf-8-sig")
        except Exception:
            return None
    except Exception:
        return None


def get_stat(p: Path) -> Tuple[int, int]:
    st = p.stat()
    mtime = int(st.st_mtime)
    size = int(st.st_size)
    return mtime, size


def upsert_file(conn: sqlite3.Connection, path: str, mtime: int, size: int, body: str) -> None:
    # files
    conn.execute(
        """
        INSERT INTO files(path, mtime, size, deleted)
        VALUES(?, ?, ?, 0)
        ON CONFLICT(path) DO UPDATE SET
          mtime=excluded.mtime,
          size=excluded.size,
          deleted=0
        """,
        (path, mtime, size),
    )
    # content_fts: path単位で入れ替え（確実＆簡単）
    conn.execute("DELETE FROM content_fts WHERE path=?", (path,))
    conn.execute("INSERT INTO content_fts(path, body) VALUES(?, ?)", (path, body))


def mark_deleted_and_purge_fts(conn: sqlite3.Connection, missing_paths: List[str]) -> None:
    # 論理削除 + FTSから削除
    conn.executemany("UPDATE files SET deleted=1 WHERE path=?", [(p,) for p in missing_paths])
    conn.executemany("DELETE FROM content_fts WHERE path=?", [(p,) for p in missing_paths])


def reindex(vault: Path, pattern: str = DEFAULT_GLOB) -> None:
    ensure_app_dir(vault)
    db_path = db_path_for_vault(vault)
    conn = connect_db(db_path)
    init_schema(conn)

    # 既存path一覧（削除検出用）
    existing = {
        row["path"]: (row["mtime"], row["size"])
        for row in conn.execute("SELECT path, mtime, size FROM files WHERE deleted=0")
    }

    seen_paths: set[str] = set()
    updated = 0
    skipped = 0

    t0 = time.time()
    conn.execute("BEGIN IMMEDIATE;")
    try:
        for fp in iter_markdown_files(vault, pattern):
            rel = norm_rel_path(vault, fp)
            seen_paths.add(rel)

            mtime, size = get_stat(fp)
            prev = existing.get(rel)
            if prev is not None and prev[0] == mtime and prev[1] == size:
                skipped += 1
                continue

            text = safe_read_text(fp)
            if text is None:
                # 読めないファイルはスキップしつつ、deleted扱いにしない
                print(f"[warn] cannot read: {rel}", file=sys.stderr)
                continue

            upsert_file(conn, rel, mtime, size, text)
            updated += 1

        # 削除されたファイル検出
        missing = [p for p in existing.keys() if p not in seen_paths]
        if missing:
            mark_deleted_and_purge_fts(conn, missing)

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    dt = time.time() - t0
    print(f"reindex done: updated={updated}, skipped={skipped}, time={dt:.2f}s, db={db_path}")


def fts_query_sanitize(q: str) -> str:
    """
    MVP向けの雑サニタイズ。
    - MATCH は記号でエラーになりやすいので、空白区切りの単語として扱いやすくする。
    - まずはダブルクォートで囲まず、ユーザーがクォート指定した場合は尊重…などの高度化は後で。
    """
    # よく事故る文字を空白へ
    bad = ['\x00', '\n', '\r', '\t']
    for b in bad:
        q = q.replace(b, " ")
    q = q.strip()
    return q


def search(vault: Path, query: str, limit: int = 30, as_json: bool = False) -> None:
    db_path = db_path_for_vault(vault)
    if not db_path.exists():
        print(f"[error] index not found: {db_path}. Run: mdq reindex --vault <PATH>", file=sys.stderr)
        sys.exit(1)

    conn = connect_db(db_path)
    init_schema(conn)

    q = fts_query_sanitize(query)
    if not q:
        print("[error] empty query", file=sys.stderr)
        sys.exit(1)

    rows = conn.execute(
        """
        SELECT
          c.path AS path,
          bm25(content_fts) AS score,
          snippet(content_fts, 1, '[', ']', '…', 12) AS snippet
        FROM content_fts c
        JOIN files f ON f.path = c.path
        WHERE f.deleted=0
          AND content_fts MATCH ?
        ORDER BY score
        LIMIT ?;
        """,
        (q, limit),
    ).fetchall()

    if as_json:
        import json
        out: List[Dict[str, Any]] = []
        for r in rows:
            out.append({"path": r["path"], "score": r["score"], "snippet": r["snippet"]})
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            print(f"{r['path']}\t{r['score']:.3f}\t{r['snippet']}")

    conn.close()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mdq", description="Obsidian-like Markdown vault search (SQLite FTS5).")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_re = sub.add_parser("reindex", help="Build/update index.")
    p_re.add_argument("--vault", required=True, help="Path to vault directory.")
    p_re.add_argument("--glob", default=DEFAULT_GLOB, help='Glob pattern (default: "**/*.md").')

    p_s = sub.add_parser("search", help="Full-text search.")
    p_s.add_argument("query", help="FTS query (MVP: whitespace words).")
    p_s.add_argument("--vault", required=True, help="Path to vault directory.")
    p_s.add_argument("--limit", type=int, default=30, help="Max results.")
    p_s.add_argument("--json", action="store_true", help="Output JSON.")

    return p


def main(argv: Optional[List[str]] = None) -> None:
    args = build_parser().parse_args(argv)

    vault = Path(args.vault).expanduser().resolve()
    if not vault.exists() or not vault.is_dir():
        print(f"[error] vault not found: {vault}", file=sys.stderr)
        sys.exit(1)

    if args.cmd == "reindex":
        reindex(vault, pattern=args.glob)
    elif args.cmd == "search":
        search(vault, query=args.query, limit=args.limit, as_json=args.json)
    else:
        raise SystemExit(2)


if __name__ == "__main__":
    main()