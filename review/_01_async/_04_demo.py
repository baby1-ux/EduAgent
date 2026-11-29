#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author  : Vincent
@Time    : 2026/9/4 15:19
@File    : _04_demo.py
@Function :
"""
import asyncio
import time


def heavy_sync_work(n):  # 一个阻塞的同步函数（模拟本地模型推理）
    print("同步重活开始……")
    time.sleep(2)  # 故意阻塞 2 秒
    print("同步重活结束")
    return n * n


async def main():
    loop = asyncio.get_running_loop()  # 拿到当前事件循环
    # 第一个参数 None 表示用默认线程池；后面依次是「要执行的函数」和「它的参数」
    result = await loop.run_in_executor(None, heavy_sync_work, 10)
    print("结果：", result)


asyncio.run(main())
