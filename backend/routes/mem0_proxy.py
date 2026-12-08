"""Mem0 API secure proxy route."""

import re
import httpx
from backend.services.http_client import shared_client
from fastapi import APIRouter, Depends, HTTPException, Request, Response, Query
from backend.database import get_api_key
from backend.models import User
from backend.routes.auth import require_admin
from backend.errors import internal_error

router = APIRouter()

# mem0 memory IDs are UUIDs. Validating against that shape (rather than trusting the raw path
# param verbatim) closes off a crafted value like "abc?foo=bar" appending attacker-chosen
# query parameters to the outbound mem0.ai request when spliced into an f-string URL.
_MEMORY_ID_PATTERN = re.compile(r'^[A-Za-z0-9_-]+$')

def get_mem0_api_key():
    return get_api_key('freja_mem0_apikey') or ""

async def _forward_mem0_post(endpoint_path: str, request: Request) -> Response:
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    api_key = get_mem0_api_key()
    if not api_key:
        raise HTTPException(status_code=400, detail="Mem0 API key is not configured on the server.")

    headers = {
        "Authorization": f"Token {api_key}",
        "Content-Type": "application/json"
    }

    try:
        async with shared_client() as client:
            response = await client.post(f"https://api.mem0.ai/v3/memories/{endpoint_path}", json=payload, headers=headers, timeout=30.0)
            return Response(content=response.content, status_code=response.status_code, media_type="application/json")
    except httpx.RequestError as e:
        raise internal_error("mem0_proxy._forward_mem0_post", e, 500, public_message="Failed to communicate with Mem0 API.")

@router.post("/api/mem0/add")
async def proxy_mem0_add(request: Request, _admin: User = Depends(require_admin)):
    return await _forward_mem0_post("add/", request)

@router.post("/api/mem0/search")
async def proxy_mem0_search(request: Request, _admin: User = Depends(require_admin)):
    return await _forward_mem0_post("search/", request)

@router.post("/api/mem0/all")
async def proxy_mem0_all(request: Request, _admin: User = Depends(require_admin)):
    return await _forward_mem0_post("", request)

@router.delete("/api/mem0/delete/{memory_id}")
async def proxy_mem0_delete(memory_id: str, _admin: User = Depends(require_admin)):
    api_key = get_mem0_api_key()
    if not api_key:
        raise HTTPException(status_code=400, detail="Mem0 API key is not configured on the server.")
    if not _MEMORY_ID_PATTERN.match(memory_id):
        raise HTTPException(status_code=400, detail="Invalid memory_id.")

    headers = {
        "Authorization": f"Token {api_key}"
    }

    try:
        async with shared_client() as client:
            response = await client.delete(f"https://api.mem0.ai/v3/memories/{memory_id}/", headers=headers, timeout=30.0)
            return Response(content=response.content, status_code=response.status_code, media_type="application/json")
    except httpx.RequestError as e:
        raise internal_error("mem0_proxy.proxy_mem0_delete", e, 500, public_message="Failed to communicate with Mem0 API.")

@router.delete("/api/mem0/wipe")
async def proxy_mem0_wipe(user_id: str = Query(..., description="User ID to wipe memories for"), _admin: User = Depends(require_admin)):
    api_key = get_mem0_api_key()
    if not api_key:
        raise HTTPException(status_code=400, detail="Mem0 API key is not configured on the server.")

    headers = {
        "Authorization": f"Token {api_key}"
    }

    try:
        async with shared_client() as client:
            # Passed via params= (not spliced into an f-string URL) so httpx percent-encodes
            # it - a raw f-string previously let a crafted user_id inject extra query params
            # into the outbound mem0.ai request.
            response = await client.delete(
                "https://api.mem0.ai/v1/memories/", params={"user_id": user_id}, headers=headers, timeout=30.0
            )
            return Response(content=response.content, status_code=response.status_code, media_type="application/json")
    except httpx.RequestError as e:
        raise internal_error("mem0_proxy.proxy_mem0_wipe", e, 500, public_message="Failed to communicate with Mem0 API.")

