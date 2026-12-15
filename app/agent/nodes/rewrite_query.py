import json

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import PromptTemplate
from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.llm import llm
from app.agent.state import DataAgentState

async def rewrite_query(
    state: DataAgentState,
    runtime: Runtime[DataAgentContext],
):
    """根据会话历史，把追问改写成可以独立理解的问题。"""

    writer = runtime.stream_writer
    step = "理解上下文"

    writer(
        {
            "type": "progress",
            "step": step,
            "status": "running",
        }
    )

    original_query = state["original_query"]
    history = state.get("history", [])

    # 新会话没有历史时，直接使用用户原问题。
    if not history:
        writer(
            {
                "type": "progress",
                "step": step,
                "status": "success",
            }
        )

        return {"query": original_query}

    try:
        prompt = PromptTemplate.from_template(
            """
你是一个电商数据问数助手。

请结合最近的对话历史，把用户当前问题改写为一个可以独立理解的完整问题。

要求：
1. 如果当前问题是对上一轮的追问，补充上下文中明确存在的指标、时间和筛选条件。
2. 如果当前问题已经完整，保持原意，不要强行引用历史。
3. 不要编造历史和当前问题中没有提供的信息。
4. 只输出改写后的问题，不要输出解释。

最近对话：
{history}

当前问题：
{query}

改写后的问题：
"""
        )

        chain = prompt | llm | StrOutputParser()

        rewritten_query = await chain.ainvoke(
            {
                "history": json.dumps(
                    history,
                    ensure_ascii=False,
                    default=str,
                ),
                "query": original_query,
            }
        )

        rewritten_query = rewritten_query.strip()

        if not rewritten_query:
            raise ValueError("问题改写结果为空")

        writer(
            {
                "type": "progress",
                "step": step,
                "status": "success",
            }
        )

        return {"query": rewritten_query}

    except Exception:
        writer(
            {
                "type": "progress",
                "step": step,
                "status": "error",
            }
        )

        raise
