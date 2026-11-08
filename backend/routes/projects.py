"""REST API routes for F.R.E.J.A. Project Workspaces."""

from typing import Optional
from fastapi import APIRouter, HTTPException, Depends

from backend.routes.auth import require_admin
from pydantic import BaseModel

from backend.services.project_service import project_manager

# Admin-only: screen capture, biometric data, workspace files and a remote-controlled
# browser are all sensitive. require_admin also rejects non-admin JWT users.
router = APIRouter(prefix="/api/projects", tags=["Projects"], dependencies=[Depends(require_admin)])


class CreateProjectRequest(BaseModel):
    name: str
    description: Optional[str] = ""
    switch_to: bool = True


class SwitchProjectRequest(BaseModel):
    name: str


class SaveProjectFileRequest(BaseModel):
    filename: str
    content: str
    subfolder: str = "notes"
    project_name: Optional[str] = None


@router.get("")
async def get_projects(project: Optional[str] = None):
    """Returns all project workspaces, the active project, and files in the selected/active project."""
    active = project_manager.get_active_project()
    target = project or active
    return {
        "active_project": active,
        "projects": project_manager.list_projects(),
        "files": project_manager.list_project_files(target),
        "context_preview": project_manager.get_project_context(target, max_file_size=1500),
    }


@router.post("/create")
async def create_project_route(req: CreateProjectRequest):
    result = project_manager.create_project(req.name, description=req.description or "", switch_to=req.switch_to)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Failed to create project"))
    return result


@router.post("/switch")
async def switch_project_route(req: SwitchProjectRequest):
    result = project_manager.switch_project(req.name)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("error", "Project not found"))
    return result


@router.post("/files")
async def save_project_file_route(req: SaveProjectFileRequest):
    result = project_manager.save_project_file(
        filename=req.filename,
        content=req.content,
        subfolder=req.subfolder,
        project_name=req.project_name,
    )
    return result


@router.delete("/{name}")
async def delete_project_route(name: str):
    result = project_manager.delete_project(name)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Cannot delete project"))
    return result

