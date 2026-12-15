"""
问数接口请求体定义

集中声明 API 层输入输出的数据结构，让路由函数只处理业务流程，
字段校验和 OpenAPI 文档生成交给 Pydantic 与 FastAPI 完成。
"""

from pydantic import BaseModel, Field, field_validator
from uuid import UUID


class QuerySchema(BaseModel):
    """`/api/query` 请求体，承载用户输入的自然语言问题"""

    # 前端请求体中的 query 字段，例如 {"query": "统计华北地区销售额"}
    query: str = Field(min_length=1, max_length=2000, description="用户输入的自然语言问题")
    # 多用户场景下，还需验证“当前用户是否拥有该会话”
    session_id: UUID = Field(description="会话 ID，用于区分不同用户的查询上下文")

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        """去掉首尾空格并验证 query 字段的合法性"""
        value = value.strip()
        if not value:
            raise ValueError("query 不能为空或仅包含空白字符")
        return value