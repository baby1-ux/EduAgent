#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author  : Vincent
@Time    : 2026/9/4 15:12
@File    : _01_demo.py
@Function :
同步请求代码
"""
import time


def fetch(name, seconds):
    print(f"开始 {name}")
    time.sleep(seconds)  # 模拟一次耗时的网络请求
    print(f"完成 {name}")


start = time.time()
fetch("请求A", 2)
fetch("请求B", 2)
fetch("请求C", 2)
print(f"总耗时：{time.time() - start:.1f} 秒")
