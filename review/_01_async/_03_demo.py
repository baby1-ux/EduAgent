#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author  : Vincent
@Time    : 2026/9/4 15:17
@File    : _03_demo.py
@Function :
"""
import asyncio
import time


async def fetch(name, seconds):
    print(f"开始 {name}")
    await asyncio.sleep(seconds)  # 注意：换成异步 sleep
    print(f"完成 {name}")
    return f"{name} 的结果"


async def main():
    start = time.time()
    results = await asyncio.gather(  # 三个任务同时开始，一起等
        fetch("请求A", 2),
        fetch("请求B", 2),
        fetch("请求C", 2),
    )
    print("所有结果：", results)
    print(f"总耗时：{time.time() - start:.1f} 秒")


asyncio.run(main())
