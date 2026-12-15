"""
问数查询接口路由。

接收用户问题和会话 ID，检查会话是否存在，
再通过 SSE 返回 Agent 的执行过程和结果。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from starlette.responses import StreamingResponse

from app.api.dependencies import get_query_service
from app.api.schemas.query_schema import QuerySchema
from app.clients.mysql_client_manager import meta_mysql_client_manager
from app.repositories.mysql.meta.chat_repository import ChatRepository
from app.services.query_service import QueryService

from app.api.routers.auth_router import CurrentUser


query_router = APIRouter()



@query_router.post("/api/query")
async def query_handler(
    query: QuerySchema,
    current_user: CurrentUser,
    query_service: Annotated[
        QueryService,
        Depends(get_query_service),
    ],
):
    """接收用户问题，并通过 SSE 返回执行结果。"""

    # 从请求体中取出会话 ID。
    session_id = str(query.session_id)

    # 在开始返回 SSE 之前，先确认会话存在。
    async with meta_mysql_client_manager.session_factory() as session:
        repository = ChatRepository(session)

        exists = await repository.session_exists(
            session_id=session_id,
            user_id=current_user.id,
        )

    if not exists:
        raise HTTPException(
            status_code=404,
            detail="会话不存在",
        )

    # 会话存在后，执行问数流程并流式返回结果。
    return StreamingResponse(
        query_service.query(
            session_id=session_id,
            query=query.query,
        ),
        media_type="text/event-stream",
    )

