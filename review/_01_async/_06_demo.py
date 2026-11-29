#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author  : Vincent
@Time    : 2026/9/4 15:21
@File    : _06_demo.py
@Function :
"""
import asyncio
from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan():
    print("【启动】加载模型 / 建立数据库连接")
    yield  # yield 之前 = 启动逻辑；之后 = 关闭逻辑
    print("【关闭】释放资源 / 清理缓存")


async def main():
    async with lifespan():
        print("应用运行中，处理请求……")


asyncio.run(main())
