#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author  : Vincent
@Time    : 2026/9/7 10:18
@File    : _02_condition_edge.py
@Function :
"""
from _01_base_concept import *
from langgraph.graph import StateGraph, START, END


def route_by_category(state: HelperState) -> str:
    """路由函数：返回一个字符串路标，决定下一步去哪个节点"""
    return state["category"]  # 返回 "concept" / "code" / "chat"


builder = StateGraph(HelperState)

builder.add_node("classify", classify_node)
builder.add_node("concept", answer_concept_node)
builder.add_node("code", answer_code_node)
builder.add_node("chat", answer_chat_node)

builder.add_edge(START, "classify")

# 条件边：分类后，根据 route_by_category 的返回值选择目标节点
builder.add_conditional_edges(
    "classify",  # 从哪个节点出发
    route_by_category,  # 路由函数
    {  # 路标 → 目标节点 的映射
        "concept": "concept",
        "code": "code",
        "chat": "chat",
    },
)

builder.add_edge("concept", END)
builder.add_edge("code", END)
builder.add_edge("chat", END)

graph = builder.compile()

# 试三种不同的问题，观察走了不同分支
for q in ["什么是装饰器", "这段代码报错怎么办", "今天天气不错"]:
    result = graph.invoke({"question": q, "category": "", "answer": ""})
    print(f"问题：{q}\n  → 分类：{result['category']}　回应：{result['answer']}\n")
