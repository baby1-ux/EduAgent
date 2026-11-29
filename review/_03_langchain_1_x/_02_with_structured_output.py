#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author  : Vincent
@Time    : 2026/9/7 09:32
@File    : _02_with_structured_output.py
@Function :
"""
import asyncio
from pydantic import BaseModel, Field
from langchain.chat_models import init_chat_model
from langchain_core.messages import SystemMessage, HumanMessage
import os

llm = init_chat_model(
    model="deepseek-chat",
    model_provider="openai",
    api_key=os.getenv("DS_API_KEY"),
    base_url="https://api.deepseek.com/v1",
    temperature=0,
)


# ① 定义期望的输出结构（回顾 2.2：description 就是给大模型的填空指令）
class PersonInfo(BaseModel):
    name: str = Field(description="姓名")
    age: int = Field(description="年龄（整数）")
    city: str = Field(description="所在城市")


# ② 把模型绑定上去，得到一个「结构化输出版」的 llm
structured_llm = llm.with_structured_output(PersonInfo, method="function_calling")


async def main():
    messages = [
        SystemMessage(content="你负责从文本中抽取人物信息。"),
        HumanMessage(content="我叫小明，今年 25 岁，住在上海。"),
    ]
    # ③ 调用后直接返回 PersonInfo 对象，不是文本！
    result: PersonInfo = await structured_llm.ainvoke(messages)
    print(type(result))  # <class '__main__.PersonInfo'>
    print(result.name)  # 小明
    print(result.age)  # 25
    print(result.city)  # 上海


asyncio.run(main())
