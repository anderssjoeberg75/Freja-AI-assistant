"""File operations on the user's computer for the `manage_files` tool.

The counterpart of Windows-Use's file_tool, with Freja's guard rails:
  - Only paths inside the user's home folder (the resolved real path, so symlinks and
    junctions cannot lead outside it). Relative paths are relative to the home folder.
  - Never Freja's own project folder (its keys, database and code go through the
    read_project_file / codex tools), hidden folders (.ssh, .aws, ...), AppData (browser
    profiles, saved credentials) or files whose name marks them as secrets.
  - No network (UNC) paths, URI schemes or NTFS alternate data streams.
  - Bounded reads, writes and listings; delete removes files and EMPTY folders only.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
from pathlib import Path

logger = logging.getLogger("freja.files")

MAX_READ_BYTES = 200_000
MAX_WRITE_CHARS = 1_000_000
MAX_LIST_ENTRIES = 300
MAX_COPY_BYTES = 500_000_000

FILE_ACTIONS = ("read", "write", "append", "list", "exists", "info", "mkdir", "delete", "move", "copy")
# Actions that change the disk. They are gated separately from the read-only ones
# (see SEPARATELY_GATED_ACTIONS in backend/routes/tools.py).
MUTATING_FILE_ACTIONS = ("write", "append", "mkdir", "delete", "move", "copy")

_BLOCKED_DIR_NAMES = {"appdata", "application data", "local settings", "ntuser.dat"}
_SECRET_NAME_MARKERS = ("secret", "token", "credential", "password", "passwd", "apikey", "api_key",
                        "id_rsa", "id_ed25519", "id_ecdsa", "keys.db")
_SECRET_SUFFIXES = (".env", ".key", ".pem", ".p12", ".pfx", ".kdbx", ".ppk", ".keychain")
# Files Windows runs on their own or that a shell/PowerShell loads at start. Writing or
# copying them would plant code that runs outside every confirmation (#151).
_AUTORUN_SUFFIXES = (".ps1", ".psm1", ".psd1", ".ps1xml", ".psc1", ".bat", ".cmd", ".vbs", ".vbe",
                     ".js", ".jse", ".wsf", ".wsh", ".wsc", ".sct", ".hta", ".lnk", ".url", ".scr",
                     ".pif", ".com", ".exe", ".msi", ".reg", ".inf", ".scf", ".cpl", ".appref-ms",
                     ".settingcontent-ms", ".pyz", ".pyzw", ".pyc", ".xll", ".docm", ".xlsm",
                     # Linux: shell scripts, launchers (.desktop runs its Exec line), packages,
                     # self-running images and systemd units.
                     ".sh", ".bash", ".zsh", ".fish", ".ksh", ".csh", ".desktop", ".run",
                     ".appimage", ".service", ".timer", ".socket", ".path", ".so", ".deb",
                     ".rpm", ".snap", ".flatpakref", ".flatpak", ".bin")
_ALLOWED_ENCODINGS = frozenset({"utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "ascii"})
# Folders whose content runs automatically (PowerShell profiles, Startup).
_AUTORUN_DIR_NAMES = {"windowspowershell", "powershell", "startup", "start menu",
                      # Linux: ~/bin is on PATH (a file named 'ls' there shadows the real one),
                      # autostart/systemd folders run their contents at login.
                      "bin", "autostart", "systemd"}
_EXEC_BITS = 0o111
_URI_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]+:", re.IGNORECASE)
_DRIVE = re.compile(r"^[a-z]:", re.IGNORECASE)


class FileAccessError(Exception):
    pass


def home_dir() -> Path:
    return Path(os.path.realpath(os.path.expanduser("~")))


def _project_root() -> Path:
    from backend.config import PROJECT_ROOT
    return Path(os.path.realpath(PROJECT_ROOT))


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def resolve_user_path(raw: str) -> Path:
    """Resolves and vets a model-supplied path. Raises FileAccessError when refused."""
    text = (raw or "").strip().strip('"')
    if not text:
        raise FileAccessError("The 'path' parameter is required.")
    if "\x00" in text:
        raise FileAccessError("Invalid path.")
    normalized = text.replace("/", "\\")
    if normalized.startswith("\\\\"):
        raise FileAccessError("Network (UNC) and device paths are not allowed.")
    if _URI_SCHEME.match(text) and not _DRIVE.match(text):
        raise FileAccessError("Only local file paths are allowed.")
    # A ':' after the drive letter is an NTFS alternate data stream (file.txt:hidden).
    if ":" in (text[2:] if _DRIVE.match(text) else text):
        raise FileAccessError("Alternate data streams are not allowed.")

    # Reject trailing dots/spaces (Win32 strips them on creation) and 8.3 short (~) names.
    raw_parts = [p for p in normalized.split("\\") if p not in ("", ".", "..")]
    for idx, part in enumerate(raw_parts):
        if idx == 0 and (_DRIVE.match(part) or part == "~"):
            continue
        if part.endswith((".", " ")):
            raise FileAccessError(f"Path segment '{part}' cannot end with a dot or space.")
        if "~" in part:
            raise FileAccessError(f"Short (~) path segment '{part}' is not allowed.")
    home = home_dir()
    expanded = os.path.expanduser(text)
    candidate = Path(expanded) if os.path.isabs(expanded) or _DRIVE.match(expanded) else home / expanded
    resolved = Path(os.path.realpath(candidate))

    if not _is_within(resolved, home):
        raise FileAccessError(f"Access outside your home folder ({home}) is not allowed.")
    if _is_within(resolved, _project_root()):
        raise FileAccessError("Freja's own project folder is not available through manage_files.")
    for part in resolved.relative_to(home).parts:
        low = part.lower()
        if low.startswith(".") or low in _BLOCKED_DIR_NAMES:
            raise FileAccessError(f"'{part}' is a protected folder (hidden or application data).")
    name = resolved.name.lower()
    if any(m in name for m in _SECRET_NAME_MARKERS) or name.endswith(_SECRET_SUFFIXES):
        raise FileAccessError(f"'{resolved.name}' looks like a file holding secrets and is not accessible.")
    return resolved


def _check_writable(path: Path, *, check_executable: bool = True) -> None:
    """Extra checks for a path that will be created or changed (#151)."""
    if path.name.lower().endswith(_AUTORUN_SUFFIXES):
        raise FileAccessError(f"Writing script or executable files ('{path.name}') is not allowed.")
    try:
        parts = path.relative_to(home_dir()).parts
    except ValueError:
        parts = path.parts
    for part in parts[:-1]:
        if part.lower() in _AUTORUN_DIR_NAMES:
            raise FileAccessError(f"'{part}' holds start-up scripts and cannot be changed.")
    # Linux/macOS: an existing executable (a script or program without a telling extension)
    # must not be rewritten or appended to - the next run would execute the new content.
    if check_executable and os.name != "nt":
        try:
            if path.is_file() and path.stat().st_mode & _EXEC_BITS:
                raise FileAccessError(f"'{path.name}' is an executable file and cannot be changed.")
        except OSError:
            pass


def _strip_exec_bits(root: Path) -> None:
    """Copies must not create runnable files: on Linux/macOS copy2/copytree keep the source's
    mode, so a copied program or script would stay executable."""
    if os.name == "nt":
        return
    paths = [root] if root.is_file() else [Path(d) / f for d, _, files in os.walk(root) for f in files]
    for path in paths:
        try:
            mode = path.stat().st_mode
            if mode & _EXEC_BITS:
                os.chmod(path, mode & ~_EXEC_BITS)
        except OSError as exc:
            logger.warning("[FILES] Could not clear the executable bit on %s: %s", path, exc)


def _check_tree(root: Path, *, writable: bool) -> None:
    """Vets every entry under a folder that is copied or moved (#125, #139).

    Links and junctions are refused outright: copytree would otherwise copy the files they point
    at (a protected folder, Freja's project) into an allowed place. Every other entry must pass
    the same checks as a path the model named directly."""
    for current, dirs, files in os.walk(root, followlinks=False):
        for name in list(dirs) + files:
            entry = Path(current) / name
            is_junction = getattr(entry, "is_junction", lambda: False)()
            if entry.is_symlink() or is_junction:
                raise FileAccessError(f"'{entry}' is a link or junction; folders containing links cannot be copied or moved.")
            vetted = resolve_user_path(str(entry))
            if writable and vetted.is_file():
                # Sources are only read (copies lose the exec bit), so the "existing executable"
                # rule, which protects files being changed, does not apply to them.
                _check_writable(vetted, check_executable=False)


def _display(path: Path) -> str:
    return str(path)


def _entry(path: Path) -> dict:
    try:
        st = path.stat()
        return {"name": path.name, "type": "folder" if path.is_dir() else "file",
                "size": None if path.is_dir() else st.st_size}
    except OSError:
        return {"name": path.name, "type": "unknown", "size": None}


def _tree_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
            if total > MAX_COPY_BYTES:
                return total
    return total


def manage_file(action: str, path: str, destination: str = None, content: str = None,
                encoding: str = "utf-8", overwrite: bool = False) -> dict:
    action = (action or "").strip().lower()
    if action not in FILE_ACTIONS:
        return {"error": f"Unknown action '{action}'. Use one of: {', '.join(FILE_ACTIONS)}."}
    enc_norm = (encoding or "utf-8").strip().lower()
    if enc_norm not in _ALLOWED_ENCODINGS:
        return {"error": f"Security error: Encoding '{encoding}' is not allowed. Allowed: {', '.join(sorted(_ALLOWED_ENCODINGS))}."}
    try:
        target = resolve_user_path(path)
        result = _run(action, target, destination, content, enc_norm, overwrite)
        if action in MUTATING_FILE_ACTIONS:
            logger.info("[FILES] %s %s -> %s", action, target, result.get("message"))
        return result
    except FileAccessError as exc:
        logger.warning("[FILES] %s refused for %r: %s", action, path, exc)
        return {"error": f"Security error: {exc}"}
    except (OSError, UnicodeError, LookupError) as exc:
        return {"error": f"{action} failed: {type(exc).__name__}: {exc}"}


def _run(action, target: Path, destination, content, encoding, overwrite) -> dict:
    if action == "exists":
        return {"path": _display(target), "exists": target.exists(),
                "type": ("folder" if target.is_dir() else "file") if target.exists() else None}

    if action == "info":
        if not target.exists():
            return {"error": f"'{target}' does not exist."}
        st = target.stat()
        return {"path": _display(target), **_entry(target), "modified": int(st.st_mtime)}

    if action == "list":
        if not target.is_dir():
            return {"error": f"'{target}' is not a folder."}
        children = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        visible = [p for p in children if not p.name.startswith(".")]
        return {"path": _display(target), "entries": [_entry(p) for p in visible[:MAX_LIST_ENTRIES]],
                "total": len(visible), "truncated": len(visible) > MAX_LIST_ENTRIES}

    if action == "read":
        if not target.is_file():
            return {"error": f"'{target}' is not a file."}
        size = target.stat().st_size
        with open(target, "rb") as fh:
            raw = fh.read(MAX_READ_BYTES)
        if b"\x00" in raw[:4096]:
            return {"error": f"'{target.name}' is a binary file and cannot be read as text."}
        text = raw.decode(encoding, errors="replace")
        try:
            from backend.services.codex_service import redact_secrets
            text = redact_secrets(text)
        except Exception:
            pass
        return {"path": _display(target), "size": size, "content": text,
                "truncated": size > MAX_READ_BYTES}

    if action in ("write", "append"):
        _check_writable(target)
        if content is None:
            return {"error": f"'content' is required for {action}."}
        if len(content) > MAX_WRITE_CHARS:
            return {"error": f"'content' is larger than {MAX_WRITE_CHARS} characters."}
        if target.is_dir():
            return {"error": f"'{target}' is a folder."}
        if action == "write" and target.exists() and not overwrite:
            return {"error": f"'{target}' already exists. Set overwrite=true to replace it, or use append."}
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a" if action == "append" else "w", encoding=encoding, newline="") as fh:
            fh.write(content)
        verb = "Appended to" if action == "append" else "Wrote"
        return {"status": "success", "path": _display(target), "message": f"{verb} {target} ({len(content)} characters)."}

    if action == "mkdir":
        target.mkdir(parents=True, exist_ok=True)
        return {"status": "success", "path": _display(target), "message": f"Folder {target} is ready."}

    if action == "delete":
        if target == home_dir():
            return {"error": "Refusing to delete the home folder."}
        if not target.exists():
            return {"error": f"'{target}' does not exist."}
        if target.is_dir():
            if any(target.iterdir()):
                return {"error": f"'{target}' is not empty. Only files and empty folders can be deleted."}
            target.rmdir()
        else:
            target.unlink()
        return {"status": "success", "path": _display(target), "message": f"Deleted {target}."}

    # move / copy
    if not destination:
        return {"error": f"'destination' is required for {action}."}
    dest = resolve_user_path(destination)
    if not target.exists():
        return {"error": f"'{target}' does not exist."}
    if dest.is_dir():
        dest = dest / target.name
    # The final destination (after appending the source name) gets the same checks as a path
    # the model named itself; otherwise copying a folder called like Freja's project folder
    # into its parent merged into, and overwrote, Freja's own code (#139).
    dest = resolve_user_path(str(dest))
    _check_writable(dest)
    if target.is_dir():
        _check_tree(target, writable=True)
        if dest.exists():
            _check_tree(dest, writable=False)
    if dest.exists() and not overwrite:
        return {"error": f"'{dest}' already exists. Set overwrite=true to replace it."}
    if _is_within(dest, target):
        return {"error": "Cannot move or copy a folder into itself."}
    dest.parent.mkdir(parents=True, exist_ok=True)
    if action == "move":
        shutil.move(str(target), str(dest))
    elif target.is_dir():
        if _tree_size(target) > MAX_COPY_BYTES:
            return {"error": "The folder is too large to copy (limit 500 MB)."}
        shutil.copytree(target, dest, dirs_exist_ok=overwrite)
        _strip_exec_bits(dest)
    else:
        if target.stat().st_size > MAX_COPY_BYTES:
            return {"error": "The file is too large to copy (limit 500 MB)."}
        shutil.copy2(target, dest)
        _strip_exec_bits(dest)
    verb = "Moved" if action == "move" else "Copied"
    return {"status": "success", "path": _display(dest), "message": f"{verb} {target} to {dest}."}
