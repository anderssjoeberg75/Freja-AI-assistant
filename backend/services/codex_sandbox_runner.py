"""Runs one execute_codex_code Python file behind a CPython audit hook (local sandbox mode).

Usage: python -I -S codex_sandbox_runner.py <sandbox_dir> <code_file>

The AST check in codex_service.verify_safe_python_code is a denylist, and allowed modules
re-export dangerous ones (dataclasses.inspect.getmembers(contextlib)['o'+'s'].system ...),
so on its own it cannot stop host code execution when Docker is missing. This runner adds a
second boundary that does not depend on how the code reaches an OS function: an audit hook
(PEP 578, cannot be removed from Python code) refuses process creation, native code, sockets,
the registry, file writes outside the sandbox folder and file reads outside the sandbox
folder and the Python installation.

The code is compiled before the hook is armed; everything it does afterwards is audited.
"""
import os
import sys


def _main() -> int:
    if len(sys.argv) != 3:
        print("usage: codex_sandbox_runner.py <sandbox_dir> <code_file>", file=sys.stderr)
        return 2
    sandbox_dir = os.path.realpath(sys.argv[1])
    code_file = os.path.realpath(sys.argv[2])
    with open(code_file, "r", encoding="utf-8") as fh:
        source = fh.read()
    code_obj = compile(source, code_file, "exec")

    # Pre-import every module the AST check allows, so the import machinery's own directory
    # listings happen before the hook is armed.
    preload = (
        'math', 'cmath', 'decimal', 'fractions', 'numbers', 'random', 'statistics',
        'datetime', 'calendar', 'time', 'zoneinfo', 'json', 're', 'string', 'textwrap',
        'unicodedata', 'difflib', 'pprint', 'reprlib', 'collections', 'itertools', 'functools',
        'heapq', 'bisect', 'array', 'copy', 'enum', 'dataclasses', 'typing', 'abc', 'contextlib',
        'hashlib', 'hmac', 'base64', 'binascii', 'uuid', 'struct', 'zlib', 'csv', 'html',
        'ipaddress', 'secrets', 'encodings.idna', 'encodings.utf_8',
    )
    for name in preload:
        try:
            __import__(name)
        except Exception:  # noqa: BLE001 - a missing optional module just isn't preloaded
            pass

    read_roots = tuple(
        os.path.realpath(p) + os.sep
        for p in {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix,
                  os.path.dirname(os.__file__)}
        if p
    ) + (sandbox_dir + os.sep,)
    write_roots = (sandbox_dir + os.sep,)

    def _inside(path, roots) -> bool:
        if isinstance(path, int):  # an already-open file descriptor
            return True
        try:
            full = os.path.realpath(os.fsdecode(path))
        except Exception:  # noqa: BLE001
            return False
        return any((full + os.sep).startswith(root) for root in roots)

    blocked_prefixes = (
        "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork", "os.startfile",
        "os.kill", "os.putenv", "os.unsetenv", "os.remove", "os.rename", "os.rmdir",
        "os.mkdir", "os.chmod", "os.chown", "os.symlink", "os.link", "os.truncate",
        "os.utime", "os.chdir", "os.chflags", "os.add_dll_directory", "os.mkfifo", "os.mknod",
        "os.setxattr", "os.removexattr",
        "subprocess.", "_posixsubprocess.", "_winapi.", "winreg.", "msvcrt.", "ctypes.",
        "socket.", "ssl.", "shutil.", "webbrowser.", "urllib.", "http.", "ftplib.", "smtplib.",
        "poplib.", "imaplib.", "nntplib.", "telnetlib.", "sqlite3.", "mmap.", "pty.",
        "resource.", "syslog.", "fcntl.", "signal.", "sys.settrace", "sys.setprofile",
        "sys._current_frames", "sys.remote_exec", "cpython.remote_debugger_script",
        "_thread.start_new_thread", "marshal.load", "pickle.find_class",
    )

    def _hook(event, args):
        if event.startswith(blocked_prefixes):
            raise PermissionError(f"Sandbox: '{event}' is blocked.")
        if event == "open":
            path, mode, flags = (tuple(args) + (None, None, None))[:3]
            writing = False
            if isinstance(mode, str) and any(c in mode for c in "wax+"):
                writing = True
            if isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC):
                writing = True
            if not _inside(path, write_roots if writing else read_roots):
                raise PermissionError("Sandbox: file access outside the sandbox folder is blocked.")
        elif event in ("os.listdir", "os.scandir"):
            if args and args[0] is not None and not _inside(args[0], read_roots):
                raise PermissionError("Sandbox: listing folders outside the sandbox is blocked.")
        elif event == "import":
            module = str(args[0] or "")
            top = module.split(".")[0]
            if top in ("os", "nt", "posix", "subprocess", "ctypes", "_ctypes", "socket", "_socket",
                       "winreg", "_winapi", "msvcrt", "importlib", "runpy", "pty", "multiprocessing",
                       "_posixsubprocess", "signal", "threading", "_thread", "asyncio", "shutil"):
                raise PermissionError(f"Sandbox: importing '{module}' is blocked.")

    sys.addaudithook(_hook)
    namespace = {"__name__": "__main__", "__file__": code_file, "__builtins__": __builtins__}
    exec(code_obj, namespace)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
