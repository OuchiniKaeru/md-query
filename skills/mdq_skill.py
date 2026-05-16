from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _repo_root() -> Path:
    """
    Assumption: this file is at ROOT/skills/mdq/mdq_skill.py
    """
    return Path(__file__).resolve().parents[2]


def _python_exe() -> str:
    return sys.executable


def _run_mdq(args: List[str]) -> Tuple[int, str, str]:
    """
    Run mdq via 'python -m mdq ...' from repo root to avoid install requirement.
    """
    root = _repo_root()
    cmd = [_python_exe(), "-m", "mdq"] + args
    p = subprocess.run(
        cmd,
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return p.returncode, p.stdout, p.stderr


def reindex(vault_path: str, glob: str = "**/*.md") -> Dict[str, Any]:
    """
    Build/update index for a given vault. Returns structured JSON.
    """
    vault = Path(vault_path).expanduser()
    if not vault.exists() or not vault.is_dir():
        return {"ok": False, "error": f"vault not found: {vault_path}"}

    code, out, err = _run_mdq(["reindex", "--vault", str(vault), "--glob", glob])

    # mdq v0 prints a single summary line; counts may not be reliably parseable.
    # Return raw output plus derived db_path if possible.
    db_path = str(vault / ".mdq" / "index.sqlite")
    result: Dict[str, Any] = {
        "ok": code == 0,
        "db_path": db_path,
        "stdout": out.strip(),
        "stderr": err.strip(),
    }
    if code != 0:
        result["error"] = "reindex failed"
    return result


def search(vault_path: str, query: str, limit: int = 30) -> Dict[str, Any]:
    """
    Full-text search (body only). Returns:
    {
      "ok": bool,
      "results": [ {path, score, snippet}, ... ],
      "stderr": "...(optional)"
    }
    """
    vault = Path(vault_path).expanduser()
    if not vault.exists() or not vault.is_dir():
        return {"ok": False, "error": f"vault not found: {vault_path}", "results": []}

    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "empty query", "results": []}

    code, out, err = _run_mdq(["search", q, "--vault", str(vault), "--limit", str(limit), "--json"])
    if code != 0:
        return {
            "ok": False,
            "error": "search failed",
            "results": [],
            "stdout": out.strip(),
            "stderr": err.strip(),
        }

    try:
        results = json.loads(out)
        if not isinstance(results, list):
            raise ValueError("mdq returned non-list JSON")
    except Exception as e:
        return {
            "ok": False,
            "error": f"failed to parse mdq JSON: {e}",
            "results": [],
            "stdout": out.strip(),
            "stderr": err.strip(),
        }

    return {"ok": True, "results": results, "stderr": err.strip()}


if __name__ == "__main__":
    # quick manual test:
    # python skills/mdq/mdq_skill.py D:/Vault "機械学習"
    if len(sys.argv) >= 3:
        v = sys.argv[1]
        q = " ".join(sys.argv[2:])
        print(json.dumps(search(v, q), ensure_ascii=False, indent=2))
    else:
        print("Usage: python skills/mdq/mdq_skill.py <vault_path> <query...>")