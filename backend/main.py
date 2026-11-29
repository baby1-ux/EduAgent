# backend/main.py

import os
import sys

# Windows conda 专用：把 base 的 Library/bin 加入 DLL 搜索路径，
# 让 _lzma.pyd 能找到 liblzma.dll（非 Windows 跳过，不影响 Linux/Mac）
if sys.platform == "win32":
    _conda_base_lib_bin = os.path.normpath(
        os.path.join(os.path.dirname(sys.executable), "..", "..", "Library", "bin")
    )
    if os.path.isdir(_conda_base_lib_bin):
        os.add_dll_directory(_conda_base_lib_bin)

import re
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.config import get_settings  # 配置（第 3 章）
from backend.core.logger import configure_logging, get_logger  # 日志（3.3）
from backend.api.router import api_router  # 8.6.1 聚合的总路由

settings = get_settings()

# MCP Sub-Apps（第 5.11 章实现）在 lifespan 定义前创建，
# 这样 lifespan 与下面的 mount 共享同一实例
from backend.mcp.knowledge_base_server import mcp as kb_mcp  # 知识库 MCP（5.11）
from backend.mcp.web_search_server import mcp as ws_mcp  # 联网搜索 MCP（5.11）

_kb_app = kb_mcp.streamable_http_app()  # 把 MCP 变成 ASGI 子应用
_ws_app = ws_mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()  # 初始化结构化日志（3.3）
    logger = get_logger(__name__)
    logger.info("app.starting | env=%s port=%s", settings.app_env, settings.app_port)

    # ① DB Schema 自动迁移（幂等，每次启动执行）—— 第 3 章的建表/迁移
    try:
        from backend.db.migrations import run_migrations
        await run_migrations()
    except Exception as e:
        logger.warning("app.migrations_failed | error=%s", e)  # 迁移失败只告警，不拦启动

    # ② 并行预热三个本地模型（首次加载慢，提前热好，避免首个请求卡顿）
    import asyncio
    try:
        from backend.core.reranker import BGEReranker  # 重排序模型（5.8）
        from backend.core.query_classifier import QueryClassifier  # 意图分类器（5.9）
        from backend.core.knowledge_base import BGEMEmbedder  # BGE-M3 嵌入（5.4）

        loop = asyncio.get_running_loop()
        await asyncio.gather(  # 三个模型并行加载（各跑在线程池里）
            loop.run_in_executor(None, BGEReranker.get_instance),
            loop.run_in_executor(None, QueryClassifier.get_instance),
            loop.run_in_executor(None, BGEMEmbedder.get_instance),
        )
        logger.info("app.local_models_warmed_up")
    except Exception as e:
        logger.warning("app.local_models_warmup_failed | error=%s", e)  # 预热失败也不拦启动

    # ③ 驱动 MCP Server 的 lifespan（mount 不会自动调用子应用的 lifespan，需手动嵌套进入）
    async with _kb_app.router.lifespan_context(_kb_app):
        async with _ws_app.router.lifespan_context(_ws_app):
            logger.info("app.started")
            yield  # ← 应用运行期间停在这里

            # ── 关闭时执行 ──
            logger.info("app.shutting_down")
            from backend.core.llm_factory import LLMFactory  # LLM 工厂（3.4）
            LLMFactory.clear_cache()  # 清缓存
            logger.info("app.shutdown_complete")


app = FastAPI(
    title="EduAgent API",
    description="AI 助教智能体系统 API",
    version="1.0.0",
    docs_url="/docs",  # Swagger 文档
    redoc_url="/redoc",  # ReDoc 文档
    lifespan=lifespan,  # 挂上面的生命周期钩子
)

# CORS：允许前端开发端口跨域访问（3000/5173/8080）
_CORS_ORIGINS = [
    "http://localhost:3000", "http://localhost:5173", "http://localhost:8080",
    "http://127.0.0.1:3000", "http://127.0.0.1:5173", "http://127.0.0.1:8080",
]
# 兜底：Vite 的 port 被占用时会自动漂移到 3001/3002…，正则匹配本机任意端口，
# 避免"白名单写死端口 → 前端换个端口就整站登录失败"。生产环境请改成显式域名列表。
_CORS_ORIGIN_REGEX = r"http://(localhost|127\.0\.0\.1):\d+"

app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_origin_regex=_CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_ALLOWED_ORIGIN_RE = re.compile(rf"^(?:{'|'.join(re.escape(o) for o in _CORS_ORIGINS)}|{_CORS_ORIGIN_REGEX})$")


# 兜底：未捕获异常返回的 500 也要带 CORS 头。
# 背景：Starlette 的 ServerErrorMiddleware 在整条中间件链最外层，接口里抛未捕获异常时
# 它返回的 500 根本不经过 CORSMiddleware，浏览器只会报
# "No 'Access-Control-Allow-Origin' header is present"，把真正的报错（如 SQL 异常）
# 掩盖成"CORS 问题"，非常难排查。这个中间件补上 CORS 头，让前端能拿到真实错误信息。
# 用纯 ASGI 中间件（不用 BaseHTTPMiddleware）：正常请求零开销，
# 也不会给 SSE（面试流式对话）这类长连接响应套一层包裹流。
class CORSOnUnhandledErrorMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_wrapper(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:  # 兜住所有未捕获异常
            if response_started:  # 响应头已经发出去了，没法再改状态码
                raise
            get_logger(__name__).error(
                "app.unhandled_exception",
                path=scope.get("path", ""),
                error=f"{type(exc).__name__}: {exc}",
                exc_info=True,
            )
            response = JSONResponse(
                status_code=500,
                content={"detail": f"服务器内部错误：{type(exc).__name__}: {exc}"},
                headers=_cors_headers_of(scope),
            )
            await response(scope, receive, send)


def _cors_headers_of(scope) -> dict[str, str]:
    """按请求的 Origin 生成 CORS 响应头（只对本机开发端口放行）。"""
    origin = ""
    for key, value in scope.get("headers") or []:
        if key == b"origin":
            origin = value.decode("latin-1")
            break
    if origin and _ALLOWED_ORIGIN_RE.match(origin):
        return {
            "Access-Control-Allow-Origin":      origin,
            "Access-Control-Allow-Credentials": "true",
            "Vary":                             "Origin",
        }
    return {}


# 后 add 的中间件在更外层：这样 500 响应也经过它，能补上 CORS 头
app.add_middleware(CORSOnUnhandledErrorMiddleware)

app.include_router(api_router, prefix="/api/v1")  # 挂总路由（8.6.1），所有业务接口在 /api/v1 下

app.mount("/mcp/kb", _kb_app)  # 挂知识库 MCP 子应用（5.11）
app.mount("/mcp/web-search", _ws_app)  # 挂联网搜索 MCP 子应用（5.11）


@app.get("/health", tags=["系统"])  # 健康检查（运维探活用）
async def health_check():
    return {"status": "ok", "env": settings.app_env}


if __name__ == '__main__':
    # 启动测试代码
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
