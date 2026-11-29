#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author  : Vincent
@Time    : 2026/9/4 15:20
@File    : _05_demo.py
@Function :
"""
import asyncio

# 模块级集合：持有所有后台任务的强引用，防止被 GC 提前回收
_background_tasks: set[asyncio.Task] = set()


async def grade_exam(exam_id):
    print(f"开始批改试卷 {exam_id}……")
    await asyncio.sleep(2)  # 模拟耗时的批改过程
    print(f"试卷 {exam_id} 批改完成")


async def submit():
    task = asyncio.create_task(grade_exam("EX-001"))  # 丢到后台
    _background_tasks.add(task)  # 关键①：强引用，防 GC
    task.add_done_callback(_background_tasks.discard)  # 关键②：跑完自动移除
    print("接口立即返回：已收到，正在后台批改")


async def main():
    await submit()
    await asyncio.sleep(3)  # 模拟服务持续运行，给后台任务跑完的时间
    print("当前后台任务数：", len(_background_tasks))


asyncio.run(main())
