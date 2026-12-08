"""Codex tool aliases: executors that live in backend.services.codex_service, registered
here via registry.add(...) since there is no local `def` to decorate."""

from backend.services.codex_service import (
    execute_codex_code_impl,
    codex_git_ops_impl,
    codex_audit_codebase_impl,
    codex_run_and_fix_impl,
    antigravity_coding_help_impl,
)
from ._registry import registry

# ---------------------------------------------------------------------------
# 3. IMPORTED / ALIASED EXECUTORS
#
# These executors live in other modules (codex_service).
# They are registered explicitly since there is no local `def` to decorate.
# ---------------------------------------------------------------------------
_CODEX_CODE_PARAMS = {
    "type": "OBJECT",
    "properties": {
        "language": {
            "type": "STRING",
            "description": "The language to run: 'python' or 'shell'.",
            "enum": ["python", "shell"]
        },
        "code": {
            "type": "STRING",
            "description": "The code or command to execute."
        }
    },
    "required": ["language", "code"]
}

registry.add(
    name="execute_codex_code",
    description="Runs Python code or shell commands locally on the host machine. Used to run scripts, tests or system administration tasks.",
    executor=execute_codex_code_impl,
    permission_key="freja_tool_execute_codex_code_allowed",
    parameters=_CODEX_CODE_PARAMS,
)
registry.add(
    name="codex_git_ops",
    description="Performs git operations in the local source directory (e.g. status, log, diff, branch, pull, commit, push, checkout).",
    executor=codex_git_ops_impl,
    permission_key="freja_tool_codex_git_ops_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "The git action: 'status', 'log', 'diff', 'branch', 'pull', 'push', 'checkout' (existing local branches only), 'clone' (https only, clones to separate workspace) or 'commit'.",
                "enum": ["status", "log", "diff", "branch", "pull", "push", "checkout", "clone", "commit"]
            },
            "argument": {
                "type": "STRING",
                "description": "Argument for the action (e.g. branch name, commit message or https repository URL)."
            }
        },
        "required": ["action"]
    },
)
registry.add(
    name="codex_audit_codebase",
    description="Performs a self-analysis (audit) of the source code to identify bugs, performance problems and code improvements, and saves a detailed report.",
    executor=codex_audit_codebase_impl,
    permission_key="freja_tool_codex_audit_codebase_allowed",
    parameters={"type": "OBJECT", "properties": {}},
)
registry.add(
    name="codex_run_and_fix",
    description="Runs a command and automatically tries to repair the source code in the given file if the command/test fails.",
    executor=codex_run_and_fix_impl,
    permission_key="freja_tool_codex_run_and_fix_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "command": {
                "type": "STRING",
                "description": "The test command to run, without a shell. Only 'pytest [flags] [paths]', 'python -m pytest ...' or 'python <file.py>' are accepted, e.g. 'pytest -q tests/test_file.py'. Allowed pytest flags: -q -v -vv -x -s -l --lf --ff --no-header --tb=... --maxfail=N -k EXPR."
            },
            "file_path": {
                "type": "STRING",
                "description": "Relative path to the file to auto-repair on failure, e.g. 'backend/routes/sync.py'."
            },
            "max_retries": {
                "type": "INTEGER",
                "description": "Maximum number of auto-repair attempts (default 3, capped at 5)."
            }
        },
        "required": ["command", "file_path"]
    },
)
registry.add(
    name="antigravity_coding_help",
    description="Gets expert coding assistance, debugging, refactoring, or code generation using Antigravity paired with OmniRoute (http://192.168.107.15:20128/v1) with automatic quota-aware fallback so coding tasks never pause.",
    executor=antigravity_coding_help_impl,
    permission_key="freja_tool_antigravity_coding_help_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "task": {
                "type": "STRING",
                "description": "Detailed description of the coding task, bug, question, or feature Freja needs help with."
            },
            "file_path": {
                "type": "STRING",
                "description": "Optional relative path to a project file to include as context (e.g. 'backend/routes/settings.py')."
            },
            "engine": {
                "type": "STRING",
                "description": "Routing mode: 'auto' (Antigravity first with automatic OmniRoute fallback), 'antigravity', or 'omniroute'.",
                "enum": ["auto", "antigravity", "omniroute"]
            }
        },
        "required": ["task"]
    },
)


