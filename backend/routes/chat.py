import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, text
from backend.database import get_db_session
from backend.models import User, ChatHistory
from backend.routes.auth import get_current_user, require_admin
from backend.services import converse_service
from backend.errors import internal_error

router = APIRouter()

class ChatMessage(BaseModel):
    sender: str
    content: str = Field(max_length=50_000)
    channel: str = "web"

class ConverseRequest(BaseModel):
    text: str = Field(min_length=1, max_length=50_000)
    channel: str = "android"
    image_base64: str | None = Field(default=None, max_length=12_000_000)

@router.get("/api/chat/history")
def get_chat_history(
    limit: int = Query(50, ge=1, le=500, description="Number of messages to fetch"),
    current_user: User = Depends(get_current_user)
):
    try:
        with get_db_session() as db:
            if current_user.id == 1:
                user_filter = (ChatHistory.user_id == 1) | (ChatHistory.user_id.is_(None))
            else:
                user_filter = (ChatHistory.user_id == current_user.id)
            messages = db.query(ChatHistory)\
                .filter(user_filter)\
                .order_by(ChatHistory.id.desc())\
                .limit(limit)\
                .all()

        messages.reverse()
        return [
            {
                "sender": m.sender,
                "content": m.content,
                "timestamp": m.timestamp,
                "channel": m.channel
            }
            for m in messages
        ]
    except Exception as e:
        raise internal_error("chat.get_chat_history", e, 500)

@router.post("/api/chat/message")
def save_chat_message(
    message: ChatMessage,
    current_user: User = Depends(get_current_user)
):
    try:
        timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with get_db_session() as db:
            msg = ChatHistory(
                user_id=current_user.id,
                sender=message.sender,
                content=message.content,
                timestamp=timestamp,
                channel=message.channel
            )
            db.add(msg)
            db.commit()
        return {"status": "success", "message": "Message saved to history."}
    except Exception as e:
        raise internal_error("chat.save_chat_message", e, 500)

@router.post("/api/chat/converse")
async def converse(
    req: ConverseRequest,
    # Admin only: the turn runs the full tool loop (screen capture, web agent, projects,
    # coding helpers) and reads the shared chat history, exactly like /api/tools/execute.
    current_user: User = Depends(require_admin)
):
    try:
        reply = await converse_service.generate_freja_reply(
            req.text, channel=req.channel, image_base64=req.image_base64, user_id=current_user.id
        )
        return {"reply": reply}
    except converse_service.ProviderUnavailable as e:
        raise internal_error("chat.converse", e, 503, public_message="No language model provider is available right now.")
    except Exception as e:
        msg = str(e)
        low = msg.lower()
        if "429" in msg or "resource_exhausted" in low or "spending cap" in low or "quota" in low:
            raise HTTPException(
                status_code=503,
                detail="Gemini-kvoten är slut just nu (spending cap). Bildanalys pausad tills kvoten återställs.",
            )
        raise internal_error("chat.converse", e, 500, public_message="Converse failed.")

@router.post("/api/chat/clear")
def clear_chat_history(current_user: User = Depends(get_current_user)):
    try:
        with get_db_session() as db:
            owned = ChatHistory.user_id == current_user.id
            if current_user.id == 1:
                # The admin also owns legacy rows stored without a user_id (old converse turns),
                # so "clear" must remove those too (#30).
                owned = or_(owned, ChatHistory.user_id.is_(None))
            db.query(ChatHistory).filter(owned).delete(synchronize_session=False)
            db.commit()
        return {"status": "success", "message": "Chat history cleared."}
    except Exception as e:
        raise internal_error("chat.clear_chat_history", e, 500)

