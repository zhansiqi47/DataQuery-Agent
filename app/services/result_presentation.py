import asyncio
import json
import math
from datetime import date
from decimal import Decimal

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import PromptTemplate

from app.agent.llm import llm
from app.core.log import logger

EXPLAIN_SQL = PromptTemplate.from_template(
    """
    用中文向业务用户解释一次问数。使用两到三句话。
    先说明实际 SQL 的筛选范围、分组维度和计算方式，再说明结果中每行代表什么。
    指标定义是参考资料。实际计算方式以 SQL 为准。
    如果 SQL 和指标定义不一致，明确指出差异。
    不推断未提供的数值、排名、趋势或原因。

    问题：{query}
    实际执行的 SQL：{sql}
    参考指标定义：{metrics}
    返回列：{columns}
    返回行数：{row_count}
    """
)

async def explain_sql_result(query, sql, metric_infos, rows):
    metrics = [
        {"name": item["name"], "description": item["description"]}
        for item in metric_infos
    ]
    columns = list(rows[0]) if rows else []
    row_summary = f"查询返回 {len(rows)} 行。" if rows else "本次查询没有返回数据。"
    summary = row_summary

    try:
        chain = EXPLAIN_SQL | llm | StrOutputParser()
        text = await asyncio.wait_for(
            chain.ainvoke(
                {
                    "query": query,
                    "sql": sql,
                    "metrics": json.dumps(metrics, ensure_ascii=False),
                    "columns": json.dumps(columns, ensure_ascii=False),
                    "row_count": len(rows),
                }
            ),
            timeout=8,
        )

        if text.strip():
            summary = f"{row_summary}\n{text.strip()}"
    except Exception as exc:
        logger.warning("结果解释暂时不可用：{}", type(exc).__name__)

    return {"summary": summary, "metrics": metrics}

def is_time_label(label: str) -> bool:
    try:
        if len(label) == 7:
            return date.fromisoformat(label + "-01").isoformat()[:7] == label
        return date.fromisoformat(label).isoformat() == label
    except ValueError:
        return False

def build_chart(rows):
    if not 2 <= len(rows) <= 60 or len(rows[0]) != 2:
        return None

    columns = list(rows[0])
    for x_axis, y_axis in (columns, columns[::-1]):
        labels = []
        values = []
        for row in rows:
            label = row.get(x_axis)
            value = row.get(y_axis)
            if not isinstance(label, (str, date)) or not str(label).strip():
                break
            if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
                break
            number = float(value)
            if not math.isfinite(number):
                break
            labels.append(label.strftime("%Y-%m-%d") if isinstance(label, date) else label)
            values.append(number)

        if len(labels) != len(rows) or len(set(labels)) != len(labels):
            continue

        kinds = ["bar"]
        if len({len(label) for label in labels}) == 1 and all(map(is_time_label, labels)):
            points = sorted(zip(labels, values))
            labels = [label for label, _ in points]
            values = [value for _, value in points]
            kinds = ["line", "bar"]

        return {
            "kinds": kinds,
            "x_axis": x_axis,
            "y_axis": y_axis,
            "labels": labels,
            "values": values,
        }

    return None