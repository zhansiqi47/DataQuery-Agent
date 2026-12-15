import argparse
import asyncio
import re
from getpass import getpass
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.clients.mysql_client_manager import meta_mysql_client_manager
from app.core.auth import USERNAME_PATTERN, hash_password


async def create_user(username: str, password_hash: str) -> None:
    meta_mysql_client_manager.init()
    try:
        async with meta_mysql_client_manager.session_factory() as db:
            async with db.begin():
                await db.execute(
                    text(
                        """
                        INSERT INTO app_user (id, username, password_hash)
                        VALUES (:id, :username, :password_hash)
                        """
                    ),
                    {
                        "id": str(uuid4()),
                        "username": username,
                        "password_hash": password_hash,
                    },
                )
    finally:
        await meta_mysql_client_manager.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("username")
    args = parser.parse_args()

    if not re.fullmatch(USERNAME_PATTERN, args.username):
        parser.error("用户名须为 3 到 32 位小写字母、数字或下划线")

    password = getpass("设置登录密码：")
    if not 12 <= len(password) <= 128:
        parser.error("密码须为 12 到 128 个字符")
    if password != getpass("再次输入密码："):
        parser.error("两次密码不一致")

    try:
        asyncio.run(create_user(args.username, hash_password(password)))
    except IntegrityError as exc:
        if exc.orig.args[:1] == (1062,):
            raise SystemExit("用户名已存在") from None
        raise

    print(f"已创建用户 {args.username}")