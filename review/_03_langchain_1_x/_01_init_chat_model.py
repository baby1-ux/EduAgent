#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author  : Vincent
@Time    : 2026/9/7 09:29
@File    : _01_init_chat_model.py
@Function :
"""
import asyncio
import os

from langchain.chat_models import init_chat_model
from langchain_core.messages import SystemMessage, HumanMessage

llm = init_chat_model(
    model="deepseek-chat",
    model_provider="openai",
    api_key=os.getenv("DS_API_KEY"),
    base_url="https://api.deepseek.com/v1",
    temperature=0,
)


# print(llm.invoke("你好"))


async def main():
    messages = [
        SystemMessage(content="你是一位专业的 Python 讲师，用一句话回答。"),
        HumanMessage(content="什么是装饰器？"),
    ]
    response = await llm.ainvoke(messages)  # 异步调用，返回一个 AIMessage
    print(response.content)  # 用 .text 取出文本（属性，不加括号！）
    print("*" * 80)
    print(response.text)  # 用 .text 取出文本（属性，不加括号！）


asyncio.run(main())
