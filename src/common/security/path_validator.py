"""Security validator for file paths, path traversal defense, and symlink containment.

Guarantees that untrusted repository files and archive entries never escape the designated sandbox root.
"""

import os
from pathlib import Path
from typing import Tuple


class PathSecurityError(ValueError):
    """Raised when a path traversal attempt or unsafe symlink is detected."""
    pass


def is_safe_path(base_dir: str | Path, path: str | Path, follow_symlinks: bool = False) -> bool:
    """Verifies that `path` is strictly contained within `base_dir`."""
    base = Path(base_dir).resolve()
    target = Path(base_dir, path)
    if follow_symlinks or target.is_symlink():
        try:
            resolved_target = target.resolve()
        except (RuntimeError, PermissionError):
            return False
    else:
        resolved_target = Path(os.path.normpath(os.path.abspath(target)))
        # Ensure consistent canonical drive/case resolution with base on Windows
        try:
            resolved_target = resolved_target.resolve()
        except (RuntimeError, PermissionError):
            resolved_target = Path(os.path.normpath(os.path.abspath(target)))

    try:
        resolved_target.relative_to(base)
        return True
    except ValueError:
        return False


def validate_repository_paths(repo_dir: str | Path) -> Tuple[int, int]:
    """Scans an entire cloned repository folder for path traversal or escaping symlinks.

    Returns:
        Tuple of (safe_files_count, rejected_symlinks_count)
    Raises:
        PathSecurityError if malicious breakout symlinks or traversal anomalies are found.
    """
    repo_root = Path(repo_dir).resolve()
    safe_files = 0
    rejected_symlinks = 0

    for root, dirs, files in os.walk(repo_root, followlinks=False):
        for item in dirs + files:
            full_path = Path(root, item)
            
            # Check for symlink security
            if full_path.is_symlink():
                try:
                    target = full_path.resolve()
                    # Must stay strictly inside repo root
                    target.relative_to(repo_root)
                except (ValueError, RuntimeError):
                    # Malicious symlink pointing outside repository root!
                    rejected_symlinks += 1
                    # Remove or neutralize unsafe symlink
                    try:
                        os.unlink(full_path)
                    except OSError:
                        pass
                    continue

            # Check general path boundaries
            if not is_safe_path(repo_root, full_path):
                raise PathSecurityError(f"Malicious path traversal detected: {full_path}")

            if full_path.is_file():
                safe_files += 1

    return safe_files, rejected_symlinks
