"""Desktop control tools, modelled on Windows-Use. They drive the computer Freja runs on:
Windows through UI Automation, Linux (X11) through AT-SPI + xdotool/wmctrl
(see desktop_service.py and desktop_linux.py).

  desktop_state      - read the screen: active window, open windows, numbered elements
  desktop_action     - one GUI action: click, type, scroll, drag, shortcut, apps, ...
  run_desktop_agent  - an autonomous multi-step task in desktop apps
  run_powershell     - one PowerShell command on Windows (always confirmed per call)
  run_shell          - one bash command on Linux (always confirmed per call)
  manage_files       - files and folders in the user's home folder

Every tool is off by default and goes through the permission gate in backend/routes/tools.py.
"""

from ._registry import registry

_POINT = {"type": "ARRAY", "items": {"type": "INTEGER"}}

_TARGET_HELP = (
    "Target: 'element' (the number from desktop_state, preferred) or 'loc' ([x, y] screen pixels)."
)


@registry.register(
    name="desktop_state",
    description=(
        "Reads the user's desktop (Windows through UI Automation, Linux through the AT-SPI "
        "accessibility API): the active window, all open windows and a numbered list of "
        "interactive elements (buttons, text fields, links, menu and list items, taskbar "
        "buttons) with their screen position. Call this before "
        "desktop_action and again after actions to see the result. Optionally attaches a "
        "screenshot."
    ),
    permission_key="freja_tool_desktop_state_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "include_screenshot": {
                "type": "BOOLEAN",
                "description": "Also attach a screenshot of the screen (default false).",
            },
        },
    },
)
async def exec_desktop_state(args):
    from backend.services.desktop_service import DesktopError, desktop_controller, format_desktop_state

    try:
        state = await desktop_controller.get_state(include_screenshot=bool(args.get("include_screenshot")))
    except DesktopError as exc:
        return {"error": str(exc)}
    result = {"ok": True, "state": format_desktop_state(state), "element_count": len(state["elements"])}
    if state.get("attach_image"):
        result["attach_image"] = state["attach_image"]
    return result


@registry.register(
    name="desktop_action",
    description=(
        "Performs one action on the user's desktop (Windows or Linux): click, type, scroll, move (hover), "
        "drag, shortcut (keyboard), wait, multi_select, multi_edit, launch_app, switch_app, "
        "resize_app or virtual_desktop. " + _TARGET_HELP + " Call desktop_state first. For "
        "tasks needing many steps, use run_desktop_agent instead."
    ),
    permission_key="freja_tool_desktop_action_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["click", "type", "scroll", "move", "drag", "shortcut", "wait",
                         "multi_select", "multi_edit", "launch_app", "switch_app",
                         "resize_app", "virtual_desktop"],
                "description": "The action to perform.",
            },
            "element": {"type": "INTEGER", "description": "Element number from desktop_state."},
            "loc": {**_POINT, "description": "[x, y] screen point (if no element). For resize_app: the window's new top-left corner."},
            "button": {"type": "STRING", "enum": ["left", "right", "middle"], "description": "click: mouse button (default left)."},
            "clicks": {"type": "INTEGER", "description": "click: 0 = hover, 1 = single (default), 2 = double click (open)."},
            "text": {"type": "STRING", "description": "type: the text to type."},
            "clear": {"type": "BOOLEAN", "description": "type: replace existing text instead of appending."},
            "press_enter": {"type": "BOOLEAN", "description": "type: press Enter afterwards."},
            "caret_position": {"type": "STRING", "enum": ["start", "end", "idle"], "description": "type: move the caret first."},
            "direction": {"type": "STRING", "enum": ["up", "down", "left", "right"], "description": "scroll: direction (default down)."},
            "wheel_times": {"type": "INTEGER", "description": "scroll: wheel notches, 1-25 (default 3)."},
            "from_loc": {**_POINT, "description": "drag: start point (default: current mouse position)."},
            "shortcut": {"type": "STRING", "description": "shortcut: keys joined with '+', e.g. 'ctrl+s', 'alt+tab', 'win'."},
            "seconds": {"type": "NUMBER", "description": "wait: seconds, up to 30."},
            "targets": {"type": "ARRAY", "items": {"type": "INTEGER"}, "description": "multi_select: element numbers to click in order."},
            "press_ctrl": {"type": "BOOLEAN", "description": "multi_select: hold Ctrl to build a multi-selection."},
            "fields": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "element": {"type": "INTEGER"},
                        "loc": _POINT,
                        "text": {"type": "STRING"},
                    },
                },
                "description": "multi_edit: fields to fill, each {element or loc, text}.",
            },
            "name": {"type": "STRING", "description": "launch_app: name in the Start menu (Windows) or application menu (Linux). switch_app/resize_app: window title."},
            "size": {**_POINT, "description": "resize_app: [width, height]."},
            "operation": {"type": "STRING", "enum": ["create", "next", "previous", "close"], "description": "virtual_desktop: what to do."},
        },
        "required": ["action"],
    },
)
async def exec_desktop_action(args):
    from backend.services.desktop_service import desktop_controller

    args = dict(args)
    action = args.pop("action", "")
    return await desktop_controller.perform(action, args)


@registry.register(
    name="run_desktop_agent",
    description=(
        "Lets F.R.E.J.A. carry out a multi-step task in desktop apps on her own, on Windows or "
        "Linux (e.g. 'open Notepad / Text Editor, write a shopping list and save it on the "
        "Desktop as lista.txt'). She repeatedly reads the screen through the accessibility API "
        "and clicks, types and uses shortcuts "
        "until the task is done. Returns what was achieved and the steps taken."
    ),
    permission_key="freja_tool_run_desktop_agent_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "task": {"type": "STRING", "description": "A complete description of what to do on the computer."},
            "max_steps": {"type": "INTEGER", "description": "Maximum number of actions, 1-30 (default 15)."},
        },
        "required": ["task"],
    },
)
async def exec_run_desktop_agent(args, progress_callback=None):
    from backend.services.desktop_agent_service import desktop_agent

    return await desktop_agent.run(
        task=args.get("task", ""),
        max_steps=args.get("max_steps") or 15,
        progress_callback=progress_callback,
    )


@registry.register(
    name="run_powershell",
    description=(
        "Runs one PowerShell command on the user's Windows computer (in the home folder) and "
        "returns its output and exit code. Use for system queries and automation that is easier "
        "on the command line. The user must approve every single call."
    ),
    permission_key="freja_tool_run_powershell_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "command": {"type": "STRING", "description": "The PowerShell command, e.g. 'Get-Process | Sort-Object CPU -Descending | Select-Object -First 5'."},
            "timeout": {"type": "INTEGER", "description": "Seconds to wait, 1-120 (default 30)."},
        },
        "required": ["command"],
    },
)
async def exec_run_powershell(args):
    from backend.services.desktop_service import run_powershell

    return await run_powershell(args.get("command", ""), args.get("timeout") or 30)


@registry.register(
    name="run_shell",
    description=(
        "Runs one bash command on the user's Linux computer (in the home folder) and returns "
        "its output and exit code. Use for system queries and automation that is easier on the "
        "command line. Linux only (on Windows use run_powershell). The user must approve every "
        "single call."
    ),
    permission_key="freja_tool_run_shell_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "command": {"type": "STRING", "description": "The bash command, e.g. 'df -h' or 'ps aux --sort=-%cpu | head -5'."},
            "timeout": {"type": "INTEGER", "description": "Seconds to wait, 1-120 (default 30)."},
        },
        "required": ["command"],
    },
)
async def exec_run_shell(args):
    from backend.services.desktop_service import run_shell

    return await run_shell(args.get("command", ""), args.get("timeout") or 30)


@registry.register(
    name="manage_files",
    description=(
        "Reads, writes and organizes files and folders in the user's home folder on their "
        "computer (e.g. 'Desktop\\notes.txt', 'Documents\\Reports'). Actions: read, write, "
        "append, list, exists, info, mkdir, delete (files and empty folders), move, copy. "
        "Hidden folders, AppData, secret files and Freja's own project folder are off limits."
    ),
    permission_key="freja_tool_manage_files_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["read", "write", "append", "list", "exists", "info", "mkdir", "delete", "move", "copy"],
                "description": "The file operation.",
            },
            "path": {"type": "STRING", "description": "Path relative to the home folder, or absolute inside it."},
            "destination": {"type": "STRING", "description": "move/copy: target path (a folder keeps the name)."},
            "content": {"type": "STRING", "description": "write/append: the text to write."},
            "overwrite": {"type": "BOOLEAN", "description": "write/move/copy: replace an existing file (default false)."},
            "encoding": {"type": "STRING", "description": "Text encoding (default utf-8)."},
        },
        "required": ["action", "path"],
    },
)
async def exec_manage_files(args):
    import asyncio
    from backend.services.desktop_files import manage_file

    return await asyncio.to_thread(
        manage_file,
        args.get("action", ""),
        args.get("path", ""),
        args.get("destination"),
        args.get("content"),
        args.get("encoding") or "utf-8",
        bool(args.get("overwrite")),
    )
