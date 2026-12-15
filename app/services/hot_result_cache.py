from decimal import Decimal, InvalidOperation

from app.clients.redis_cache import redis_cache
from app.core.log import logger

HOT_QUESTION = "按月统计2025年成交总额"
HOT_TTL = 120
HOT_KEY = (
    "shopkeeper:cache:v1:result:"
    "shared-dw:dw-v1:gmv-v1:monthly:2025"
)

HOT_SQL = """
SELECT CONCAT(d.year, '-', LPAD(d.month, 2, '0')) AS 月份,
       SUM(f.order_amount) AS 销售额
FROM fact_order AS f
JOIN dim_date AS d ON f.date_id = d.date_id
WHERE d.year = 2025
GROUP BY d.year, d.month
ORDER BY d.year, d.month
""".strip()


def is_hot_question(query: str) -> bool:
    normalized = "".join(query.split()).rstrip("。？?")
    return normalized == HOT_QUESTION

def restore_rows(payload) -> list[dict] | None:
    if not isinstance(payload, list) or len(payload) > 12:
        return None

    rows = []

    try:
        for item in payload:
            if not isinstance(item, dict):
                return None
            month = item["月份"]
            raw = item["销售额"]
            if not isinstance(month, str) or isinstance(raw, bool):
                return None
            amount = Decimal(str(raw)) if raw is not None else None
            if amount is not None and not amount.is_finite():
                return None
            rows.append({"月份": month, "销售额": amount})
    except (KeyError, InvalidOperation, TypeError, ValueError):
        return None

    return rows


async def load_hot_result(dw_repository) -> tuple[list[dict], bool]:
    rows = restore_rows(await redis_cache.get_json(HOT_KEY))
    if rows is not None:
        logger.info("hot_result_cache HIT，monthly_gmv_2025")
        return rows, True

    logger.info("hot_result_cache MISS，查询 dw，monthly_gmv_2025")
    rows = restore_rows(await dw_repository.run(HOT_SQL))
    if rows is None:
        raise ValueError("热点查询返回了不符合约定的结果")
    return rows, False
