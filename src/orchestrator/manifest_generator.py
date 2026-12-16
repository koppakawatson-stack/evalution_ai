"""File manifest generator for cloned repositories.

Inspects repo files, filters out binaries and ignorable directories, calculates SHA-256 hashes,
determines language and category, and enforces 1 MB file size limits.
"""

import hashlib
import os
from pathlib import Path
from typing import Dict, Any, List, Optional

from src.common.config import settings

# Ignored directory names
IGNORED_DIRS = {
    ".git",
    ".github",
    "node_modules",
    "venv",
    ".venv",
    "env",
    ".env",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "dist",
    "build",
    ".idea",
    ".vscode",
}

# Common binary file extensions
BINARY_EXTENSIONS = {
    ".exe", ".dll", ".so", ".dylib", ".bin", ".iso", ".tar", ".gz", ".zip",
    ".7z", ".rar", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".mp4",
    ".mp3", ".wav", ".pyc", ".pyd", ".pyo", ".class", ".jar", ".o", ".a"
}

# Category classification by extension
EXTENSION_METADATA = {
    # Python
    ".py": ("Python", "source"),
    ".pyw": ("Python", "source"),
    # JavaScript / TypeScript
    ".js": ("JavaScript", "source"),
    ".jsx": ("JavaScript", "source"),
    ".ts": ("TypeScript", "source"),
    ".tsx": ("TypeScript", "source"),
    # Java / Kotlin
    ".java": ("Java", "source"),
    ".kt": ("Kotlin", "source"),
    # C / C++
    ".c": ("C", "source"),
    ".h": ("C", "source"),
    ".cpp": ("C++", "source"),
    ".hpp": ("C++", "source"),
    ".cc": ("C++", "source"),
    # Go / Rust
    ".go": ("Go", "source"),
    ".rs": ("Rust", "source"),
    # Docs / Config
    ".md": ("Markdown", "documentation"),
    ".txt": ("Text", "documentation"),
    ".rst": ("reStructuredText", "documentation"),
    ".json": ("JSON", "configuration"),
    ".yaml": ("YAML", "configuration"),
    ".yml": ("YAML", "configuration"),
    ".toml": ("TOML", "configuration"),
    ".xml": ("XML", "configuration"),
    ".ini": ("INI", "configuration"),
    ".env.example": ("Config", "configuration"),
    ".dockerignore": ("Docker", "configuration"),
    "Dockerfile": ("Docker", "configuration"),
}


def is_binary_content(file_path: Path) -> bool:
    """Heuristic check for binary content (null bytes in first 8KB)."""
    try:
        with open(file_path, "rb") as f:
            chunk = f.read(8192)
            if b"\x00" in chunk:
                return True
        return False
    except OSError:
        return True


def compute_sha256(file_path: Path) -> str:
    """Computes SHA-256 checksum of a file."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def generate_manifest(repo_dir: str | Path, max_file_size_kb: Optional[int] = None) -> Dict[str, Any]:
    """Generates a comprehensive file manifest skipping ignored paths, binaries, and oversized files (>1MB)."""
    repo_root = Path(repo_dir).resolve()
    max_bytes = (max_file_size_kb or settings.MAX_FILE_SIZE_KB) * 1024

    manifest_files: List[Dict[str, Any]] = []
    total_bytes = 0
    skipped_count = 0

    for root, dirs, files in os.walk(repo_root, topdown=True):
        # Prune ignored directories in-place
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]

        for file in files:
            full_path = Path(root, file)

            if full_path.is_symlink():
                continue

            try:
                st = full_path.stat()
                file_size = st.st_size
            except OSError:
                skipped_count += 1
                continue

            # Skip oversized files (over 1 MB)
            if file_size > max_bytes:
                skipped_count += 1
                continue

            # Check binary extensions or binary content
            ext = full_path.suffix.lower()
            if ext in BINARY_EXTENSIONS or is_binary_content(full_path):
                skipped_count += 1
                continue

            rel_path = str(full_path.relative_to(repo_root)).replace("\\", "/")
            language, category = EXTENSION_METADATA.get(ext, ("Other", "source"))
            
            # Special check for filenames like Dockerfile
            if full_path.name == "Dockerfile":
                language, category = "Docker", "configuration"
            elif "test" in rel_path.lower():
                category = "test"

            sha256 = compute_sha256(full_path)
            total_bytes += file_size

            manifest_files.append({
                "path": rel_path,
                "size": file_size,
                "sha256": sha256,
                "language": language,
                "category": category,
            })

    return {
        "total_files": len(manifest_files),
        "total_bytes": total_bytes,
        "skipped_files": skipped_count,
        "files": manifest_files,
    }
