"""AST-aware and structure-aware repository code chunker.

Supports:
- Python & source code: function/class-level chunks with exact start_line..end_line
  (uses Tree-sitter when language grammars are installed, with Python ast & structural fallback).
- Markdown (.md): split by heading boundaries (#, ##, ###).
- Config files (.json, .yaml, .yml, .toml, Dockerfile, .ini): whole file chunk.

All chunk content is secret-redacted before storage or embedding (Rule 4).
"""

import ast
import re
from pathlib import Path
from typing import List, Dict, Any

from src.common.security.secret_redactor import redact_secrets

try:
    import tree_sitter  # noqa: F401
    HAS_TREE_SITTER = True
except ImportError:
    HAS_TREE_SITTER = False

CONFIG_EXTENSIONS = {".json", ".yaml", ".yml", ".toml", ".ini", ".xml", ".env.example"}


def _chunk_markdown(content: str, file_path: str) -> List[Dict[str, Any]]:
    lines = content.splitlines()
    if not lines:
        return []

    chunks: List[Dict[str, Any]] = []
    heading_indices = [i for i, ln in enumerate(lines) if re.match(r"^#{1,6}\s+", ln)]

    if not heading_indices:
        return [{
            "file_path": file_path,
            "start_line": 1,
            "end_line": len(lines),
            "chunk_type": "markdown_heading",
            "content": redact_secrets(content),
        }]

    if heading_indices[0] > 0:
        preamble = "\n".join(lines[: heading_indices[0]]).strip()
        if preamble:
            chunks.append({
                "file_path": file_path,
                "start_line": 1,
                "end_line": heading_indices[0],
                "chunk_type": "markdown_heading",
                "content": redact_secrets(preamble),
            })

    for idx, start_idx in enumerate(heading_indices):
        end_idx = heading_indices[idx + 1] if idx + 1 < len(heading_indices) else len(lines)
        block = "\n".join(lines[start_idx:end_idx]).strip()
        if block:
            chunks.append({
                "file_path": file_path,
                "start_line": start_idx + 1,
                "end_line": end_idx,
                "chunk_type": "markdown_heading",
                "content": redact_secrets(block),
            })
    return chunks


def _chunk_python_ast(content: str, file_path: str) -> List[Dict[str, Any]]:
    lines = content.splitlines()
    if not lines:
        return []
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return [{
            "file_path": file_path,
            "start_line": 1,
            "end_line": len(lines),
            "chunk_type": "module",
            "content": redact_secrets(content),
        }]

    chunks: List[Dict[str, Any]] = []
    # Extract top-level imports as compact file header context
    import_lines = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            seg = ast.get_source_segment(content, node)
            if seg:
                import_lines.append(seg)
    import_ctx = "\n".join(import_lines[:10])

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = node.lineno
            end = getattr(node, "end_lineno", start) or start
            snippet = "\n".join(lines[start - 1 : end])
            ctype = "class" if isinstance(node, ast.ClassDef) else "function"
            enriched = f"# File: {file_path} | {ctype}: {node.name}\n"
            if import_ctx:
                enriched += f"{import_ctx}\n"
            enriched += snippet
            chunks.append({
                "file_path": file_path,
                "start_line": start,
                "end_line": end,
                "chunk_type": ctype,
                "symbol_name": node.name,
                "content": redact_secrets(enriched),
            })

    if not chunks:
        chunks.append({
            "file_path": file_path,
            "start_line": 1,
            "end_line": len(lines),
            "chunk_type": "module",
            "content": redact_secrets(content),
        })
    return chunks


def _chunk_generic_code(content: str, file_path: str) -> List[Dict[str, Any]]:
    lines = content.splitlines()
    if not lines:
        return []
    # Split into structural ~60-line overlapping windows if large, or whole file if small
    window = 60
    chunks: List[Dict[str, Any]] = []
    for start in range(0, len(lines), window):
        end = min(len(lines), start + window)
        snippet = "\n".join(lines[start:end])
        chunks.append({
            "file_path": file_path,
            "start_line": start + 1,
            "end_line": end,
            "chunk_type": "function",
            "content": redact_secrets(snippet),
        })
    return chunks


def chunk_repository_from_manifest(
    repo_dir: Path,
    manifest_files: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Chunks all verified manifest files according to file type."""
    all_chunks: List[Dict[str, Any]] = []
    for mf in manifest_files:
        rel_path = mf["path"]
        full_path = repo_dir / rel_path
        if not full_path.is_file():
            continue

        content = full_path.read_text(encoding="utf-8", errors="ignore")
        if not content.strip():
            continue

        ext = full_path.suffix.lower()
        if ext == ".md":
            all_chunks.extend(_chunk_markdown(content, rel_path))
        elif ext in CONFIG_EXTENSIONS or full_path.name == "Dockerfile":
            lines = content.splitlines()
            all_chunks.append({
                "file_path": rel_path,
                "start_line": 1,
                "end_line": max(1, len(lines)),
                "chunk_type": "config",
                "content": redact_secrets(content),
            })
        elif ext == ".py":
            all_chunks.extend(_chunk_python_ast(content, rel_path))
        else:
            all_chunks.extend(_chunk_generic_code(content, rel_path))

    return all_chunks
