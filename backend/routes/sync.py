"""Device sync status query route."""

from fastapi import APIRouter, Depends
from backend.models import User
from backend.routes.auth import get_current_user
from backend.services.sync_status import get_sync_states

router = APIRouter()

@router.get("/api/sync/status")
async def get_sync_status(current_user: User = Depends(get_current_user)):
    """Fetches the caller's own sync states (#149)."""
    return get_sync_states(current_user.id)
