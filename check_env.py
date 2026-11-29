"""
检查环境安装的脚本
* 检查postgresql 服务和配置
* 检查milvus服务端连接
"""
import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
# from pymilvus import connections, utility
from pymilvus import MilvusClient

DB_URL = "postgresql+asyncpg://eduagent_user:123456@localhost:5433/eduagent"


async def check_postgres():
    engine = create_async_engine(DB_URL)
    async with engine.connect() as conn:
        r = await conn.execute(text("SELECT 1"))
        print("✅ PostgreSQL 连通：", r.scalar())
    await engine.dispose()


def check_milvus():
    # connections.connect(alias="default", host="localhost", port="19531")
    client = MilvusClient(uri="http://localhost:19531")
    print("✅ Milvus 连通，已有集合：", client.list_collections())


async def main():
    await check_postgres()
    check_milvus()


asyncio.run(main())
