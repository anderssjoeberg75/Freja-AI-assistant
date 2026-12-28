"""Project workspace manager for F.R.E.J.A.

Organizes persistent per-project folders under `<PROJECT_ROOT>/projects/<project_name>/`
with dedicated subdirectories (`notes/`, `browser/`, `artifacts/`) and a per-project
`chat_history.jsonl` + `project.json` metadata file.
"""

import json
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import PROJECT_ROOT

logger = logging.getLogger("freja.projects")


# Caps for get_project_context(): the web agent adds a screenshot per navigation and a note
# per run, so an uncapped dump grew every prompt and every GET /api/projects (#36).
CONTEXT_MAX_FILES = 40
CONTEXT_MAX_TOTAL_CHARS = 60_000
# How many web-agent artifacts are kept per project before the oldest are deleted.
MAX_BROWSER_SCREENSHOTS = 30
MAX_BROWSER_NOTES = 50


# Windows device names open a device instead of a file, whatever the extension (#65, #66).
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def _sanitize_name(name: str, fallback: str = "default") -> str:
    """Sanitize a project or file name so it is safe for filesystem paths.

    Only a single path component survives: separators, drive colons, `~` and every other
    character outside the allowlist are removed, leading/trailing dots and spaces are stripped
    (so `..` collapses to nothing), and Windows device names are refused (#65, #66)."""
    cleaned = re.sub(r"[^a-zA-Z0-9_\-\såäöÅÄÖ.]", "", (name or "").strip())
    cleaned = re.sub(r"\s+", "-", cleaned).strip(".- ")
    cleaned = re.sub(r"\.{2,}", ".", cleaned)
    if cleaned.split(".")[0].lower() in _WINDOWS_RESERVED:
        cleaned = ""
    return cleaned[:64].rstrip(".- ") if cleaned else fallback


class ProjectManager:
    """Manages project workspaces on disk and tracks the currently active project."""

    SUBFOLDERS = ("notes", "browser", "artifacts")

    def __init__(self, workspace_root: Optional[str | Path] = None):
        self.workspace_root = Path(workspace_root or PROJECT_ROOT)
        self.projects_dir = self.workspace_root / "projects"
        self.state_file = self.projects_dir / ".active_project.json"
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self._ensure_project_dirs("default", description="Default Freja workspace")
        self.current_project = self._load_active_project()

    def _load_active_project(self) -> str:
        try:
            if self.state_file.exists():
                data = json.loads(self.state_file.read_text(encoding="utf-8"))
                candidate = _sanitize_name(data.get("active_project", "default"))
                if (self.projects_dir / candidate).is_dir():
                    return candidate
        except Exception:
            pass
        return "default"

    def _save_active_project(self, name: str) -> None:
        try:
            self.state_file.write_text(
                json.dumps({"active_project": name, "updated_at": time.time()}, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning("[PROJECT-MANAGER] Warning: could not persist active project: %s", e)

    def _ensure_project_dirs(self, safe_name: str, description: str = "") -> Path:
        project_path = self.projects_dir / safe_name
        project_path.mkdir(parents=True, exist_ok=True)
        for sub in self.SUBFOLDERS:
            (project_path / sub).mkdir(exist_ok=True)
        meta_path = project_path / "project.json"
        if not meta_path.exists():
            meta = {
                "name": safe_name,
                "description": description or f"Project workspace {safe_name}",
                "created_at": time.time(),
            }
            meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        return project_path

    def _contained(self, path: Path) -> Path:
        """Defence in depth on top of _sanitize_name: the resolved path must stay inside
        projects/ (guards against odd names, symlinks or future sanitizer changes)."""
        root = self.projects_dir.resolve()
        resolved = path.resolve()
        if resolved != root and root not in resolved.parents:
            raise ValueError(f"Path escapes the projects directory: {path}")
        return resolved

    def get_active_project(self) -> str:
        self.current_project = self._load_active_project()
        return self.current_project

    def get_project_path(self, name: Optional[str] = None, create: bool = True) -> Path:
        target = _sanitize_name(name or self.get_active_project())
        path = self._contained(self.projects_dir / target)
        if not path.exists():
            if not create:
                raise FileNotFoundError(f"Project '{target}' does not exist.")
            path = self._ensure_project_dirs(target)
        return path

    def create_project(self, name: str, description: str = "", switch_to: bool = True) -> Dict[str, Any]:
        safe_name = _sanitize_name(name, fallback="")
        if not safe_name:
            return {"ok": False, "error": "Invalid project name."}
        project_path = self.projects_dir / safe_name
        already_existed = project_path.exists()
        self._ensure_project_dirs(safe_name, description=description)
        if switch_to:
            self.current_project = safe_name
            self._save_active_project(safe_name)
        return {
            "ok": True,
            "project": safe_name,
            "active_project": self.current_project,
            "already_existed": already_existed,
            "path": str(project_path),
            "message": f"Project '{safe_name}' is ready and active." if switch_to else f"Project '{safe_name}' created.",
        }

    def switch_project(self, name: str) -> Dict[str, Any]:
        safe_name = _sanitize_name(name, fallback="")
        if not safe_name:
            return {"ok": False, "error": "Project name is required."}
        project_path = self.projects_dir / safe_name
        if not project_path.exists():
            return {"ok": False, "error": f"Project '{safe_name}' does not exist."}
        self.current_project = safe_name
        self._save_active_project(safe_name)
        return {
            "ok": True,
            "active_project": self.current_project,
            "message": f"Switched active workspace to '{safe_name}'.",
        }

    def delete_project(self, name: str) -> Dict[str, Any]:
        safe_name = _sanitize_name(name, fallback="")
        # casefold: NTFS is case-insensitive, so "Default" is the default workspace too (#60).
        if not safe_name or safe_name.casefold() == "default":
            return {"ok": False, "error": "Cannot delete the default project workspace."}
        project_path = self.projects_dir / safe_name
        if not project_path.exists():
            return {"ok": False, "error": f"Project '{safe_name}' not found."}
        shutil.rmtree(project_path, ignore_errors=True)
        if self.get_active_project().casefold() == safe_name.casefold():
            self.current_project = "default"
            self._save_active_project("default")
        return {"ok": True, "deleted": safe_name, "active_project": self.current_project}

    def list_projects(self) -> List[Dict[str, Any]]:
        active = self.get_active_project()
        items: List[Dict[str, Any]] = []
        for entry in sorted(self.projects_dir.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            meta = {"name": entry.name, "description": "", "created_at": entry.stat().st_ctime}
            meta_file = entry / "project.json"
            if meta_file.exists():
                try:
                    loaded = json.loads(meta_file.read_text(encoding="utf-8"))
                    meta.update(loaded)
                except Exception:
                    pass
            files = self.list_project_files(entry.name)
            items.append({
                "name": entry.name,
                "description": meta.get("description", ""),
                "created_at": meta.get("created_at"),
                "file_count": len(files),
                "is_active": entry.name == active,
            })
        return items

    def list_project_files(self, project_name: Optional[str] = None) -> List[Dict[str, Any]]:
        try:
            # Read-only: listing an unknown project must not create a folder for it.
            project_path = self.get_project_path(project_name, create=False)
        except FileNotFoundError:
            return []
        results: List[Dict[str, Any]] = []
        for root, _, filenames in os.walk(project_path):
            for fname in sorted(filenames):
                if fname == "project.json":
                    continue
                fpath = Path(root) / fname
                rel = fpath.relative_to(project_path).as_posix()
                try:
                    stat = fpath.stat()
                    results.append({
                        "path": rel,
                        "name": fname,
                        "size": stat.st_size,
                        "modified_at": stat.st_mtime,
                    })
                except OSError:
                    continue
        return results

    SAVEABLE_EXTENSIONS = {"md", "txt", "json", "csv"}

    def save_project_file(
        self,
        filename: str,
        content: str,
        subfolder: str = "notes",
        project_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        project_path = self.get_project_path(project_name)
        safe_sub = subfolder if subfolder in self.SUBFOLDERS else "notes"
        safe_fname = _sanitize_name(filename, fallback=f"note-{int(time.time())}.md")
        if "." not in safe_fname:
            safe_fname += ".md"
        # Only inert document types. manage_projects runs without a prompt, so a planted
        # conftest.py / script / pytest args file must not be writable here (#118, #140).
        ext = safe_fname.rsplit(".", 1)[-1].lower()
        if ext not in self.SAVEABLE_EXTENSIONS:
            safe_fname = f"{safe_fname}.txt" if ext not in ("py", "pyw") else f"{safe_fname.rsplit('.', 1)[0]}.txt"
        target_dir = self._contained(project_path / safe_sub)
        target_dir.mkdir(parents=True, exist_ok=True)
        file_path = self._contained(target_dir / safe_fname)
        file_path.write_text(content or "", encoding="utf-8")
        return {
            "ok": True,
            "project": project_path.name,
            "file": file_path.relative_to(project_path).as_posix(),
            "size": len(content or ""),
        }

    def log_chat(self, sender: str, text: str, project_name: Optional[str] = None) -> None:
        try:
            project_path = self.get_project_path(project_name)
            log_file = project_path / "chat_history.jsonl"
            entry = {"timestamp": time.time(), "sender": sender, "text": text}
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as e:
            logger.warning("[PROJECT-MANAGER] Chat log write warning: %s", e)

    def prune_artifacts(self, folder: Path, pattern: str, keep: int) -> int:
        """Deletes all but the `keep` newest files matching `pattern` in `folder` (#36)."""
        try:
            files = sorted(folder.glob(pattern), key=lambda f: f.stat().st_mtime, reverse=True)
        except OSError:
            return 0
        removed = 0
        for old in files[keep:]:
            try:
                old.unlink()
                removed += 1
            except OSError as e:
                logger.warning("[PROJECT-MANAGER] Could not remove old artifact %s: %s", old.name, e)
        return removed

    def get_project_context(
        self,
        project_name: Optional[str] = None,
        max_file_size: int = 8000,
        max_files: int = CONTEXT_MAX_FILES,
        max_total_chars: int = CONTEXT_MAX_TOTAL_CHARS,
    ) -> str:
        """Text dump of the workspace for the LLM, newest files first, with hard caps on the
        number of files and total size so the prompt can't grow without bound (#36)."""
        try:
            project_path = self.get_project_path(project_name, create=False)
        except FileNotFoundError:
            return ""
        context_lines = [f"=== Active Project Workspace: '{project_path.name}' ==="]
        text_exts = {".md", ".txt", ".json", ".py", ".js", ".html", ".css", ".csv", ".jsonl"}
        all_files = []
        for root, _, files in os.walk(project_path):
            for file in files:
                # The chat log is the user's conversation, not workspace content: putting it
                # into a context any prompt-injected turn can read handed the whole history to
                # whatever outbound tool came next (#121).
                if file in ("project.json", "chat_history.jsonl"):
                    continue
                fpath = Path(root) / file
                try:
                    all_files.append((fpath.stat().st_mtime, fpath))
                except OSError:
                    continue
        all_files.sort(key=lambda item: item[0], reverse=True)

        total = 0
        shown = 0
        for _, fpath in all_files:
            if shown >= max_files or total >= max_total_chars:
                break
            rel_path = fpath.relative_to(project_path).as_posix()
            if fpath.suffix.lower() in text_exts:
                try:
                    raw = fpath.read_text(encoding="utf-8", errors="replace")
                    limit = min(max_file_size, max_total_chars - total)
                    if len(raw) > limit:
                        raw = raw[:limit] + "\n... (truncated)"
                    entry = f"\n--- File: {rel_path} ---\n{raw}"
                except Exception:
                    entry = f"\n--- File: {rel_path} (unreadable) ---"
            else:
                entry = f"\n--- Binary Artifact: {rel_path} ---"
            context_lines.append(entry)
            total += len(entry)
            shown += 1
        if shown < len(all_files):
            context_lines.append(f"\n... ({len(all_files) - shown} older files not shown)")
        return "\n".join(context_lines)


project_manager = ProjectManager()

