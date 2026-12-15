"""
问数查询服务。

主要负责：

1. 读取当前会话的历史消息。
2. 保存本轮用户问题。
3. 创建 Agent State 和 Context。
4. 执行 LangGraph 工作流。
5. 保存结果，并通过 SSE 返回事件。
"""

import asyncio
import json
from uuid import uuid4

from langchain_huggingface import HuggingFaceEndpointEmbeddings

from app.agent.context import DataAgentContext
from app.agent.graph import graph
from app.agent.state import DataAgentState
from app.clients.mysql_client_manager import meta_mysql_client_manager
from app.repositories.es.value_es_repository import ValueESRepository
from app.repositories.mysql.dw.dw_mysql_repository import DWMySQLRepository
from app.repositories.mysql.meta.chat_repository import ChatRepository
from app.repositories.mysql.meta.meta_mysql_repository import MetaMySQLRepository
from app.repositories.qdrant.column_qdrant_repository import (
    ColumnQdrantRepository,
)
from app.repositories.qdrant.metric_qdrant_repository import (
    MetricQdrantRepository,
)
from app.services.result_calculation import (
    PREVIOUS_SUM,
    encode_snapshot,
    sum_snapshot,
)

from app.clients.redis_cache import redis_cache
from app.services.hot_result_cache import (
    HOT_KEY,
    HOT_SQL,
    HOT_TTL,
    is_hot_question,
    load_hot_result,
)
from app.services.result_presentation import build_chart

def format_sse(event: dict) -> str:
    payload = json.dumps(
        event,
        ensure_ascii=False,
        default=str,
        indent=2 if event.get("type") == "result" else None,
    )
    return "".join(f"data: {line}\n" for line in payload.split("\n")) + "\n"

class QueryService:
    """封装一次问数查询所需的业务逻辑。"""

    def __init__(
        self,
        meta_mysql_repository: MetaMySQLRepository,
        embedding_client: HuggingFaceEndpointEmbeddings,
        dw_mysql_repository: DWMySQLRepository,
        column_qdrant_repository: ColumnQdrantRepository,
        metric_qdrant_repository: MetricQdrantRepository,
        value_es_repository: ValueESRepository,
    ):

        self.meta_mysql_repository = meta_mysql_repository
        self.dw_mysql_repository = dw_mysql_repository

        self.embedding_client = embedding_client
        self.column_qdrant_repository = column_qdrant_repository
        self.metric_qdrant_repository = metric_qdrant_repository
        self.value_es_repository = value_es_repository

    async def _load_history_and_save_user_message(
        self,
        session_id: str,
        turn_id: str,
        query: str,
    ) -> tuple[list[dict], str]:
        """
        读取历史消息，并保存本轮用户问题。

        返回：
        - history_for_model：后续交给改写节点的历史
        - user_message_id：本轮用户消息 ID
        """

        async with meta_mysql_client_manager.session_factory() as session:
            # 将“读取历史”和“保存当前问题”放在一个短事务中。
            async with session.begin():
                repository = ChatRepository(session)

                # 先读取历史，再写入本轮用户问题。
                # 否则当前问题也可能被当作历史传给模型。
                messages = await repository.list_messages(
                    session_id=session_id,
                    limit=10,
                    include_presentation=False,
                )

                history_for_model = [
                    {
                        "role": message["role"],
                        "content": message["content"],
                    }
                    for message in messages
                    if (
                        message["status"] == "success"
                        and message["content"] is not None
                    )
                ]

                user_message_id = await repository.add_message(
                    session_id=session_id,
                    turn_id=turn_id,
                    role="user",
                    content=query,
                    status="running",
                )

        # 离开 session.begin() 后事务提交，Session 也会关闭。
        return history_for_model, user_message_id

    async def _save_success_result(
        self,
        session_id: str,
        turn_id: str,
        user_message_id: str,
        result_event: dict,
    ) -> None:
        """保存该轮结果与展示信息，并把用户消息标记为成功。"""

        result_data = result_event["data"]
        presentation = {
            key: result_event[key]
            for key in ("explanation", "chart", "trace", "calculation")
            if key in result_event
        }
        # 把查询结果转换成 JSON 字符串，便于放进 TEXT 字段。
        result_text = json.dumps(
            result_data,
            ensure_ascii=False,
            default=str,
        )

        # 避免将过大的结果整段写入消息表和模型上下文。
        # 这里只是学习阶段的简单限制。
        if len(result_text) > 4000:
            result_text = result_text[:4000] + "...（结果已截断）"

        async with meta_mysql_client_manager.session_factory() as session:
            async with session.begin():
                repository = ChatRepository(session)

                # 先保存助手消息
                await repository.add_message(
                    session_id=session_id,
                    turn_id=turn_id,
                    role="assistant",
                    content=result_text,
                    status="success",
                    presentation=presentation or None,
                )

                # 再把本轮用户消息标记为成功
                await repository.update_message_status(
                    message_id=user_message_id,
                    status="success",
                )
                await repository.save_result_snapshot(
                    session_id=session_id,
                    turn_id=turn_id,
                    payload_json=encode_snapshot(result_data),
                )

    async def _mark_user_message_failed(
        self,
        user_message_id: str,
    ) -> None:
        """查询失败时，将本轮用户消息标记为 failed。"""

        async with meta_mysql_client_manager.session_factory() as session:
            async with session.begin():
                repository = ChatRepository(session)

                await repository.update_message_status(
                    message_id=user_message_id,
                    status="failed",
                )

    async def query(
        self,
        session_id: str,
        query: str,
    ):
        """
        执行一次问数工作流，并逐段返回 SSE 事件。

        参数：
        - session_id：当前会话 ID
        - query：用户本轮原始问题
        """

        # 一问一答共用一个 turn_id。
        turn_id = str(uuid4())

        # 在用户消息成功写入数据库之前，它还没有 ID。
        user_message_id = None

        # 判断图执行过程中是否真正收到了 result。
        result_saved = False

        try:
            # 1. 读取历史并保存用户问题。
            history, user_message_id = (
                await self._load_history_and_save_user_message(
                    session_id=session_id,
                    turn_id=turn_id,
                    query=query,
                )
            )

            match = PREVIOUS_SUM.fullmatch(query)
            if match:
                column = match.group(1).strip()

                async with meta_mysql_client_manager.session_factory() as session:
                    repository = ChatRepository(session)
                    snapshot = await repository.get_result_snapshot(session_id)

                if snapshot is None:
                    raise ValueError("这个会话还没有结果快照，请先完成一次新的问数。")
                if snapshot["payload_json"] is None:
                    raise ValueError("上一轮结果无法用于继续计算。")

                total = sum_snapshot(snapshot["payload_json"], column)
                result_data = [{f"{column}合计": total}]

                event = {
                    "type": "result",
                    "turn_id": turn_id,
                    "data": result_data,
                    "explanation": {
                        "summary": f"根据上一轮保存的结果，对「{column}」列求和，合计为 {total}。",
                        "metrics": [],
                    },
                    "chart": None,
                    "calculation": {
                        "source": "previous_result",
                        "source_turn_id": snapshot["turn_id"],
                        "operation": "sum",
                        "column": column,
                    },
                }
                await self._save_success_result(
                    session_id=session_id,
                    turn_id=turn_id,
                    user_message_id=user_message_id,
                    result_event=event,
                )
                result_saved = True

                yield format_sse(event)
                return

            if not history and is_hot_question(query):
                rows,cache_hit = await load_hot_result(self.dw_mysql_repository)
                source = "Redis 热点缓存" if cache_hit else "MySQL 数仓"
                event = {
                    "type": "result",
                    "turn_id": turn_id,
                    "data": rows,
                    "explanation": {
                        "summary": (
                            f"本轮从{source}取得 {len(rows)} 行结果。"
                            "每行是 2025 年一个月份的订单成交金额合计。"
                        ),
                        "metrics": [
                            {"name": "GMV", "description": "订单成交金额总和"}
                        ],
                    },
                    "chart": build_chart(rows),
                    "cache": {"layer": "hot_result", "hit": cache_hit},
                }
                if not cache_hit:
                    event["trace"] = {
                        "original_query": query,
                        "rewritten_query": query,
                        "executed_sql": HOT_SQL,
                    }
                await self._save_success_result(
                    session_id=session_id,
                    turn_id=turn_id,
                    user_message_id=user_message_id,
                    result_event=event,
                )
                result_saved = True

                if not cache_hit:
                    await redis_cache.set_json(HOT_KEY, rows, ttl=HOT_TTL)

                yield format_sse(event)
                return
            

            # 2. 创建本轮 Agent 状态。
            #
            # original_query：用户原话
            # query：初始时也是原话，后续可被改写节点更新
            # history：从 MySQL 读取的最近成功消息
            state = DataAgentState(
                original_query=query,
                query=query,
                history=history,
            )

            # 3. Context 继续保存工作流所需的外部依赖。
            context = DataAgentContext(
                column_qdrant_repository=self.column_qdrant_repository,
                embedding_client=self.embedding_client,
                metric_qdrant_repository=self.metric_qdrant_repository,
                value_es_repository=self.value_es_repository,
                meta_mysql_repository=self.meta_mysql_repository,
                dw_mysql_repository=self.dw_mysql_repository,
            )

            # 4. 执行图，并逐条处理图发出的自定义事件。
            async for chunk in graph.astream(
                input=state,
                context=context,
                stream_mode="custom",
            ):
                # 节点返回 result 时，先保存数据库，
                # 保存成功后再把 result 发送给前端。
                if chunk.get("type") == "result":
                    await self._save_success_result(
                        session_id=session_id,
                        turn_id=turn_id,
                        user_message_id=user_message_id,
                        result_event=chunk,
                    )

                    result_saved = True
                    chunk = {**chunk, "turn_id": turn_id}

                # 转成 SSE 格式。
                yield format_sse(chunk)

            # 图正常结束但没有 result 时，不能当作成功。
            if not result_saved:
                await self._mark_user_message_failed(
                    user_message_id=user_message_id,
                )

                error_event = {
                    "type": "error",
                    "message": "流程已结束，但没有返回查询结果。",
                }

                yield (
                    "data: "
                    + json.dumps(
                        error_event,
                        ensure_ascii=False,
                    )
                    + "\n\n"
                )

        except asyncio.CancelledError:
            # 请求被取消时，尽量把本轮标记为失败。
            #
            # 注意：浏览器断开后，底层任务是否立即取消，
            # 仍需要在实际环境中验证。
            if user_message_id is not None and not result_saved:
                try:
                    await self._mark_user_message_failed(
                        user_message_id=user_message_id,
                    )
                except Exception:
                    # 取消处理中的数据库错误不能替代原取消异常。
                    pass

            raise

        except Exception as exc:
            # 如果用户消息已经保存，尽量将状态更新为 failed。
            if user_message_id is not None and not result_saved:
                try:
                    await self._mark_user_message_failed(
                        user_message_id=user_message_id,
                    )
                except Exception:
                    # 学习阶段先避免状态更新失败遮住原异常。
                    # 实际项目中这里应记录详细日志。
                    pass

            error_event = {
                "type": "error",
                "message": f"本次查询失败：{exc}",
            }

            yield (
                "data: "
                + json.dumps(
                    error_event,
                    ensure_ascii=False,
                )
                + "\n\n"
            )
