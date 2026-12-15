from uuid import UUID

from fastapi import APIRouter, HTTPException

from app.clients.mysql_client_manager import meta_mysql_client_manager
from app.repositories.mysql.meta.chat_repository import ChatRepository

from app.api.routers.auth_router import CurrentUser

session_router = APIRouter()



@session_router.post("/api/sessions")
async def create_session(current_user: CurrentUser):
    """创建新会话。"""

    async with meta_mysql_client_manager.session_factory() as session:
        async with session.begin():
            repository = ChatRepository(session)

            session_id = await repository.create_session(
                user_id=current_user.id
            )

    return {"session_id": session_id}


@session_router.get("/api/sessions")
async def list_sessions(current_user: CurrentUser):
    """读取当前用户最近的会话。"""

    async with meta_mysql_client_manager.session_factory() as session:
        repository = ChatRepository(session)
        sessions = await repository.list_sessions(user_id=current_user.id)

    return {"sessions": sessions}


@session_router.get("/api/sessions/{session_id}/messages")
async def get_session_messages(session_id: UUID, current_user: CurrentUser):
    """读取指定会话的历史消息。"""

    async with meta_mysql_client_manager.session_factory() as session:
        repository = ChatRepository(session)

        exists = await repository.session_exists(
            session_id=str(session_id),
            user_id=current_user.id,
        )

        if not exists:
            raise HTTPException(
                status_code=404,
                detail="会话不存在",
            )

        messages = await repository.list_messages(
            session_id=str(session_id),
        )

    return {"messages": messages}
