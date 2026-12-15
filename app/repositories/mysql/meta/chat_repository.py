import json
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class ChatRepository:
    """负责会话和消息的数据库读写。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_session(self, user_id: str) -> str:
        """创建一个新会话，并返回会话 ID。"""

        session_id = str(uuid4())

        sql = text(
            """
            INSERT INTO chat_session (
                id,
                user_id,
                title
            )
            VALUES (
                :session_id,
                :user_id,
                :title
            )
            """
        )

        await self.session.execute(
            sql,
            {
                "session_id": session_id,
                "user_id": user_id,
                "title": "新会话",
            },
        )

        return session_id

    async def list_sessions(self, user_id: str, limit: int = 100) -> list[dict]:
        """按最近活动时间读取当前用户的会话。"""

        sql = text(
            """
            SELECT id, title, created_at, updated_at
            FROM chat_session
            WHERE user_id = :user_id
            ORDER BY updated_at DESC, id DESC
            LIMIT :session_limit
            """
        )
        result = await self.session.execute(
            sql,
            {"user_id": user_id, "session_limit": limit},
        )
        return [dict(row) for row in result.mappings().all()]

    async def session_exists(
        self,
        session_id: str,
        user_id: str,
    ) -> bool:
        """判断会话是否存在，并检查所属用户。"""

        sql = text(
            """
            SELECT COUNT(*)
            FROM chat_session
            WHERE id = :session_id
              AND user_id = :user_id
            """
        )

        result = await self.session.execute(
            sql,
            {
                "session_id": session_id,
                "user_id": user_id,
            },
        )

        return result.scalar_one() > 0

    async def list_messages(
        self,
        session_id: str,
        limit: int = 20,
        *,
        include_presentation: bool = True,
    ) -> list[dict]:
        """读取某个会话最近的消息。"""

        fields = "id, session_id, turn_id, role, content, status, created_at"
        if include_presentation:
            fields += ", CAST(presentation_json AS CHAR CHARACTER SET utf8mb4) AS presentation"

        sql = text(
            f"""
            SELECT {fields}
            FROM chat_message
            WHERE session_id = :session_id
            -- 同一秒内优先聚合同一轮，并在倒序查询中将助手消息排在用户消息前。
            -- 反转后为用户在前、助手在后；不同轮次同秒无法还原真实先后。
            ORDER BY created_at DESC, turn_id DESC,
                     CASE WHEN role = 'assistant' THEN 1 ELSE 0 END DESC,
                     id DESC
            LIMIT :message_limit
            """
        )

        result = await self.session.execute(
            sql,
            {
                "session_id": session_id,
                "message_limit": limit,
            },
        )

        rows = [dict(row) for row in result.mappings().all()]
        if include_presentation:
            for row in rows:
                raw_presentation = row["presentation"]
                presentation = json.loads(raw_presentation) if raw_presentation is not None else None
                row["presentation"] = presentation if isinstance(presentation, dict) else None

        # 数据库按最新在前取出；返回前反转为较早消息在前
        return list(reversed(rows))

    async def save_result_snapshot(
        self, session_id: str, turn_id: str, payload_json: str | None
    ) -> None:
        await self.session.execute(
            text("""
                INSERT INTO chat_result_snapshot
                    (session_id, turn_id, payload_json)
                VALUES (:session_id, :turn_id, :payload_json)
                ON DUPLICATE KEY UPDATE
                    turn_id = :turn_id,
                    payload_json = :payload_json
            """),
            {
                "session_id": session_id,
                "turn_id": turn_id,
                "payload_json": payload_json,
            },
        )

    async def get_result_snapshot(self, session_id: str) -> dict | None:
        result = await self.session.execute(
            text(
                """
                SELECT turn_id,
                       CAST(payload_json AS CHAR CHARACTER SET utf8mb4) AS payload_json
                FROM chat_result_snapshot
                WHERE session_id = :session_id
                """
            ),
            {"session_id": session_id},
        )

        row = result.mappings().one_or_none()
        return dict(row) if row else None

    async def add_message(
        self,
        session_id: str,
        turn_id: str,
        role: str,
        content: str,
        status: str,
        *,
        presentation: dict | None = None,
    ) -> str:
        """新增一条消息。"""

        message_id = str(uuid4())

        sql = text(
            """
            INSERT INTO chat_message (
                id,
                session_id,
                turn_id,
                role,
                content,
                status,
                presentation_json
            )
            VALUES (
                :message_id,
                :session_id,
                :turn_id,
                :role,
                :content,
                :status,
                :presentation_json
            )
            """
        )

        await self.session.execute(
            sql,
            {
                "message_id": message_id,
                "session_id": session_id,
                "turn_id": turn_id,
                "role": role,
                "content": content,
                "status": status,
                "presentation_json": (
                    json.dumps(presentation, ensure_ascii=False, default=str)
                    if presentation is not None
                    else None
                ),
            },
        )

        # 消息与会话更新时间同事务写入；第一条用户问题用作列表标题。
        await self.session.execute(
            text(
                """
                UPDATE chat_session
                SET updated_at = CURRENT_TIMESTAMP,
                    title = CASE
                        WHEN :role = 'user' AND title = '新会话'
                        THEN LEFT(:content, 50)
                        ELSE title
                    END
                WHERE id = :session_id
                """
            ),
            {"session_id": session_id, "role": role, "content": content},
        )

        return message_id


    async def update_message_status(
        self,
        message_id: str,
        status: str,
    ) -> None:
        """根据消息ID，更新状态。"""

        sql = text(
            """
            UPDATE chat_message
            SET status = :status
            WHERE id = :message_id
            """
        )

        await self.session.execute(
            sql,
            {
                "message_id": message_id,
                "status": status,
            },
        )
