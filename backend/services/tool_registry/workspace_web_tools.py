"""Workspace, Visual Web Agent, and Screen Capture tools for F.R.E.J.A.:
- `run_web_agent`: Visual Playwright Browser Agent for autonomous web navigation & interaction
- `manage_projects`: Create, switch, list, read, and save files in project workspaces
- `capture_screen`: Capture a live snapshot of the user's desktop screen
"""

from ._registry import registry


@registry.register(
    name="run_web_agent",
    description=(
        "Opens F.R.E.J.A.'s visual Playwright browser agent and performs an interactive web task "
        "(navigating to websites, clicking buttons, filling forms, scrolling, and extracting information) "
        "while streaming live viewport screenshots to the HUD Browser Window."
    ),
    permission_key="freja_tool_run_web_agent_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "prompt": {
                "type": "STRING",
                "description": "Detailed instructions for what the visual browser agent should do or find.",
            },
            "url": {
                "type": "STRING",
                "description": "Optional starting URL (e.g. 'https://example.com').",
            },
            "max_steps": {
                "type": "INTEGER",
                "description": "Maximum number of autonomous browser steps (1 to 6, default 4).",
            },
        },
        "required": ["prompt"],
    },
)
async def exec_run_web_agent(args: dict) -> dict:
    from backend.services.web_agent_service import web_agent_service

    prompt = (args.get("prompt") or "").strip()
    if not prompt:
        return {"error": "Missing 'prompt' for run_web_agent."}
    url = (args.get("url") or "").strip() or None
    max_steps = int(args.get("max_steps") or 4)
    state = await web_agent_service.run_autonomous_task(
        prompt=prompt,
        start_url=url,
        max_steps=max(1, min(6, max_steps)),
    )
    return {
        "ok": state.get("ok", True),
        "url": state.get("url"),
        "title": state.get("title"),
        "steps_taken": state.get("steps_taken", 1),
        "summary": state.get("summary") or state.get("text_excerpt", ""),
        "active_project": state.get("active_project"),
        "screenshot_b64": state.get("screenshot_b64"),
    }


@registry.register(
    name="manage_projects",
    description=(
        "Manages F.R.E.J.A.'s project workspaces (create a new project, switch the active project, "
        "list existing projects, read the active project's files/context, or save a note/artifact file "
        "into the active project)."
    ),
    permission_key="freja_tool_manage_projects_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action to perform: 'list', 'create', 'switch', 'context', or 'save_file'.",
            },
            "name": {
                "type": "STRING",
                "description": "Project name (for 'create', 'switch', or 'context').",
            },
            "description": {
                "type": "STRING",
                "description": "Optional project description when creating a new project.",
            },
            "filename": {
                "type": "STRING",
                "description": "File name when action is 'save_file' (e.g. 'design-spec.md').",
            },
            "content": {
                "type": "STRING",
                "description": "Text content to write when action is 'save_file'.",
            },
        },
        "required": ["action"],
    },
)
async def exec_manage_projects(args: dict) -> dict:
    from backend.services.project_service import project_manager

    action = (args.get("action") or "list").strip().lower()
    name = (args.get("name") or "").strip()

    if action == "create":
        return project_manager.create_project(name=name, description=args.get("description") or "")
    if action == "switch":
        return project_manager.switch_project(name=name)
    if action == "save_file":
        return project_manager.save_project_file(
            filename=args.get("filename") or "note.md",
            content=args.get("content") or "",
            project_name=name or None,
        )
    if action == "context":
        return {
            "ok": True,
            "active_project": project_manager.get_active_project(),
            "context": project_manager.get_project_context(name or None, max_file_size=4000),
        }
    return {
        "ok": True,
        "active_project": project_manager.get_active_project(),
        "projects": project_manager.list_projects(),
    }


@registry.register(
    name="capture_screen",
    description=(
        "Captures a live screenshot of the user's desktop screen so F.R.E.J.A. can inspect "
        "what is currently displayed on the monitor."
    ),
    permission_key="freja_tool_capture_screen_allowed",
    parameters={
        "type": "OBJECT",
        "properties": {},
    },
)
async def exec_capture_screen(args: dict) -> dict:
    from backend.routes.optics import capture_desktop_jpeg_b64

    snap = capture_desktop_jpeg_b64()
    if not snap.get("ok"):
        return {"ok": False, "error": snap.get("error")}
    return {
        "ok": True,
        "width": snap.get("width"),
        "height": snap.get("height"),
        "message": "Desktop screenshot captured; the image is attached for you to look at.",
        # Tool loops turn this into an image part for the model (see split_attached_image).
        "attach_image": {"mimeType": "image/jpeg", "data": snap.get("image_b64", "")},
    }

