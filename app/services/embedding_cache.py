from hashlib import sha256

from app.clients.redis_cache import redis_cache
from app.conf.app_config import app_config
from app.core.log import logger

SHARED_TERMS = frozenset({
    "销售额", "成交总额", "订单金额", "订单数",
    "GMV", "华北", "华南", "华东", "华中", "月份",
})
EMBED_REV = "v1"
EMBED_TTL = 24 * 60 * 60

async def get_cached_embedding(embedding_client, keyword: str) -> list[float]:
    if keyword not in SHARED_TERMS:
        return await embedding_client.aembed_query(keyword)

    source = f"{app_config.embedding.model}|query|{keyword}"
    digest = sha256(source.encode("utf-8")).hexdigest()
    key = f"shopkeeper:cache:v1:embedding:{EMBED_REV}:{digest}"

    cached = await redis_cache.get_json(key)
    if (
        isinstance(cached, list)
        and len(cached) == app_config.qdrant.embedding_size
        and all(type(item) in (int, float) for item in cached)
    ):
        logger.info("embedding_cache HIT,关键词={}", keyword)
        return cached

    logger.info("embedding_cache MISS，调用 TEI，关键词={}", keyword)
    vector = await embedding_client.aembed_query(keyword)
    await redis_cache.set_json(key, vector, ttl=EMBED_TTL)
    return vector
