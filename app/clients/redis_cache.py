import asyncio
import json
import os

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.log import logger


class RedisCache:
    def __init__(self):
        self.client: Redis | None = None

    def init(self):
        password = os.getenv("SHOPKEEPER_REDIS_PASSWORD")
        if not password:
            logger.warning("未配置 Redis 密码，缓存未启用")
            return

        self.client = Redis(
            host="127.0.0.1",
            port=6379,
            username="shopkeeper",
            password=password,
            protocol=2,
            decode_responses=True,
            socket_connect_timeout=0.4,
            socket_timeout=0.4,
            lib_name=None,
            lib_version=None,
        )

    async def get_json(self, key: str):
        if self.client is None:
            return None
        try:
            async with asyncio.timeout(0.6):
                value = await self.client.get(key)
            return json.loads(value) if value is not None else None
        except (RedisError, TimeoutError, ValueError) as exc:
            logger.warning("Redis 读取失败，回源：{}", type(exc).__name__)
            return None

    async def set_json(self, key: str, value, ttl: int) -> bool:
        if self.client is None:
            return False
        try:
            payload = json.dumps(
                value, ensure_ascii=False, default=str, allow_nan=False
            )
            async with asyncio.timeout(0.6):
                return bool(await self.client.set(key, payload, ex=ttl))
        except (RedisError, TimeoutError, TypeError, ValueError) as exc:
            logger.warning("Redis 写入失败：{}", type(exc).__name__)
            return False

    async def close(self):
        if self.client is not None:
            await self.client.aclose()
            self.client = None


redis_cache = RedisCache()

                
                