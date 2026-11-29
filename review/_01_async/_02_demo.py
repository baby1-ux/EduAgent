#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author  : Vincent
@Time    : 2026/9/4 15:13
@File    : _02_demo.py
@Function :
"""
import asyncio


async def say_hello():
    print("Hello")
    await asyncio.sleep(1)  # 异步地等 1 秒（不阻塞事件循环）
    print("Async")
    return "完成"


async def main():
    result = await say_hello()  # 用 await 等它跑完并拿到返回值
    print("拿到结果：", result)


asyncio.run(main())  # 从同步世界进入异步世界的唯一入口
