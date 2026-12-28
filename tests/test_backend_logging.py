"""Tests ensuring runtime backend modules use structured logging instead of bare print()."""

import ast
import logging
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
# Standalone subprocess entry point that writes CLI usage to stderr.
CLI_SCRIPTS = {
    BACKEND_DIR / "services" / "codex_sandbox_runner.py",
}


def _find_bare_prints(py_file: Path) -> list[int]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"))
    lines = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "print"
        ):
            lines.append(node.lineno)
    return sorted(lines)


def test_backend_runtime_modules_use_logging_not_print():
    """Issue #215: Runtime backend services/routes must use logging instead of bare print()."""
    offenders = {}
    for py_file in sorted(BACKEND_DIR.rglob("*.py")):
        if py_file in CLI_SCRIPTS or "__pycache__" in py_file.parts:
            continue
        lines = _find_bare_prints(py_file)
        if lines:
            offenders[str(py_file.relative_to(REPO_ROOT))] = lines
    assert offenders == {}, f"Bare print() calls remain in backend modules: {offenders}"


def test_sync_status_logs_warning_on_persist_failure(monkeypatch, caplog, capsys):
    """Issue #215: sync_status.set_sync_state should log a warning on DB failure instead of printing."""
    from backend import database
    from backend.services import sync_status

    def _boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(database, "set_api_key", _boom)
    with caplog.at_level(logging.WARNING, logger="freja.sync_status"):
        sync_status.set_sync_state("google_calendar", "success", user_id=999)

    assert capsys.readouterr().out == ""
    assert any(
        rec.levelno == logging.WARNING
        and "google_calendar" in rec.message
        and "disk full" in rec.message
        for rec in caplog.records
    )


@pytest.mark.asyncio
async def test_tool_registry_logs_error_when_tool_raises(caplog, capsys):
    """Issue #215: execute_tool_for_loop should log an error when a tool raises instead of printing."""
    from backend.services import tool_registry

    async def _failing_runner(name, args):
        raise ValueError("boom")

    executed = []
    with caplog.at_level(logging.ERROR, logger="freja.tools"):
        result = await tool_registry.execute_tool_for_loop(
            "_test_logging_boom", {}, executed, runner=_failing_runner
        )

    assert "error" in result
    assert executed == ["_test_logging_boom"]
    assert capsys.readouterr().out == ""
    assert any(
        rec.levelno == logging.ERROR and "_test_logging_boom" in rec.message
        for rec in caplog.records
    )


def test_tools_route_logs_warning_on_missing_permission_key(caplog, capsys):
    """Issue #215: is_tool_execution_authorized should log a warning for unknown tools."""
    from backend.routes import tools as tools_route

    with caplog.at_level(logging.WARNING, logger="freja.tools"):
        allowed = tools_route.is_tool_execution_authorized("_nonexistent_tool_for_test", {})

    assert allowed is False
    assert capsys.readouterr().out == ""
    assert any(
        rec.levelno == logging.WARNING and "_nonexistent_tool_for_test" in rec.message
        for rec in caplog.records
    )


@pytest.mark.asyncio
async def test_telegram_empty_reply_logs_warning(monkeypatch, caplog, capsys):
    """Issue #215: send_telegram_message should log a warning when reply text is empty."""
    from backend.services import telegram_service

    async def _fake_chunk(*args, **kwargs):
        return True

    monkeypatch.setattr(telegram_service, "_send_telegram_chunk", _fake_chunk)
    with caplog.at_level(logging.WARNING, logger="freja.telegram"):
        ok = await telegram_service.send_telegram_message("tok", "123", "   ")

    assert ok is True
    assert capsys.readouterr().out == ""
    assert any(
        rec.levelno == logging.WARNING and "empty" in rec.message.lower()
        for rec in caplog.records
    )


def test_project_service_logs_warning_on_persist_failure(tmp_path, monkeypatch, caplog, capsys):
    """Issue #215: ProjectManager._save_active_project should log a warning instead of printing."""
    from backend.services import project_service

    pm = project_service.ProjectManager(workspace_root=tmp_path)

    def _boom(*args, **kwargs):
        raise OSError("read-only")

    monkeypatch.setattr(Path, "write_text", _boom)
    with caplog.at_level(logging.WARNING, logger="freja.projects"):
        pm._save_active_project("default")

    assert capsys.readouterr().out == ""
    assert any(
        rec.levelno == logging.WARNING and "read-only" in rec.message
        for rec in caplog.records
    )
