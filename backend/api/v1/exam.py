# backend/api/v1/exam.py

import asyncio
import json
import os
import tempfile
import uuid

from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException, status
from pydantic import BaseModel
from langgraph.types import Command
from sqlalchemy import text

from backend.agents.exam.graph import build_exam_graph
from backend.dependencies import get_current_user, AsyncSessionLocal
from backend.core.memory import build_config
from backend.core.logger import get_logger

router = APIRouter()
logger = get_logger(__name__)

# 模块级编译图（只执行一次，避免每次请求重新编译）
_graph = build_exam_graph()

# 持有 background task 引用，防止 asyncio GC 回收未完成的任务
_background_tasks: set[asyncio.Task] = set()


@router.post("/submit", status_code=202)
async def submit_exam(
    exam_id: str      = Form(...),
    file:    UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """
    学员提交作答 Word 试卷，触发 AI 三轨批改（异步后台）。
    立即返回 202 和 submission_id，批改在后台异步完成。
    """
    if not (file.filename or "").endswith(".docx"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="仅支持 .docx 格式",
        )

    # ── 先校验 exam_id 是否是合法 UUID ───────────────────────────
    # exams.id 是 UUID 列，传入 "2" 这类非 UUID 时 asyncpg 会抛 DataError，
    # 未捕获 → 500 → 浏览器只看到 CORS 报错。这里提前拦下，给出可读的 400。
    exam_id = (exam_id or "").strip()
    try:
        uuid.UUID(exam_id)
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"试卷 ID 格式不正确（收到：{exam_id!r}），必须是 UUID，"
                "例如 e0000001-0000-0000-0000-000000000001。"
                "可在页面的「试卷」下拉框里直接选择。"
            ),
        )

    submission_id = str(uuid.uuid4())
    student_id    = current_user["user_id"]
    tmp_path      = os.path.join(tempfile.gettempdir(), f"{submission_id}.docx")

    # 把上传文件保存到临时目录
    content = await file.read()
    with open(tmp_path, "wb") as f:
        f.write(content)

    # ── 验证试卷 ID 是否存在 ─────────────────────────────────────
    async with AsyncSessionLocal() as session:
        exam_row = (await session.execute(
            text("SELECT id FROM exams WHERE id = :exam_id AND tenant_id = :tenant_id"),
            {"exam_id": exam_id, "tenant_id": current_user["tenant_id"]},
        )).fetchone()

    if not exam_row:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"试卷 ID 不存在（{exam_id}）。"
                "本地开发环境请先运行 python scripts/seed_data.py。"
            ),
        )

    # ── 检查是否已有提交记录（同一学员同一试卷只能有一份）────────
    existing_id: str | None = None
    async with AsyncSessionLocal() as session:
        row = (await session.execute(
            text("""
                SELECT id, status FROM exam_submissions
                WHERE exam_id = :exam_id AND student_id = :student_id
            """),
            {"exam_id": exam_id, "student_id": student_id},
        )).fetchone()

    if row:
        _existing_id, _existing_status = str(row[0]), row[1]
        if _existing_status in ("pending_review", "reviewed", "published"):
            # 已有待确认或已发布的结果，拒绝重新提交
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="该试卷已有待确认或已发布的批改结果，无法重新提交。",
            )
        # ai_processing 或 submitted 状态：允许重提（删旧记录）
        existing_id = _existing_id

    # ── 写入提交记录 ─────────────────────────────────────────────
    async with AsyncSessionLocal() as session:
        async with session.begin():
            if existing_id:
                await session.execute(
                    text("DELETE FROM exam_submissions WHERE id = :id"),
                    {"id": existing_id},
                )
            await session.execute(
                text("""
                    INSERT INTO exam_submissions
                        (id, tenant_id, exam_id, student_id, status, submitted_at)
                    VALUES
                        (:id, :tenant_id, :exam_id, :student_id, 'ai_processing', NOW())
                """),
                {
                    "id":         submission_id,
                    "tenant_id":  current_user["tenant_id"],
                    "exam_id":    exam_id,
                    "student_id": student_id,
                },
            )

    config = build_config(current_user["user_id"], submission_id)
    print(f'config: {config}')

    initial_state = {
        "messages":           [],
        "student_id":         current_user["user_id"],
        "tenant_id":          current_user["tenant_id"],
        "session_id":         submission_id,
        "exam_id":            exam_id,
        "submission_id":      submission_id,
        "word_file_path":     tmp_path,
        "parsed_questions":   [],
        "objective_results":  [],
        "subjective_results": [],
        "code_results":       [],
        "pre_review_summary": {},
        "weak_points":        [],
        "weak_points_summary": "",
        "teacher_decision":   None,
        "final_results":      [],
        "structured_output":  None,
        "fallback_used":      False,
        "teacher_notified":   False,
        "published":          False,
    }

    # ── 后台任务的 done callback ──────────────────────────────
    def _on_task_done(t: asyncio.Task):
        _background_tasks.discard(t)   # 从 set 移除，允许 GC
        task_failed = not t.cancelled() and t.exception() is not None

        if task_failed:
            logger.error(
                "exam.background_task_failed",
                submission_id=submission_id,
                error=str(t.exception()),
                exc_info=t.exception(),
            )

        async def _cleanup():
            if task_failed:
                # 批改失败时，把状态回滚为 submitted，允许学员重新提交
                try:
                    async with AsyncSessionLocal() as db_sess:
                        async with db_sess.begin():
                            await db_sess.execute(
                                text("""
                                    UPDATE exam_submissions
                                    SET status = 'submitted', updated_at = NOW()
                                    WHERE id = :sid AND status = 'ai_processing'
                                """),
                                {"sid": submission_id},
                            )
                except Exception as db_err:
                    logger.warning(
                        "exam.status_reset_failed",
                        submission_id=submission_id,
                        error=str(db_err),
                    )
            # 无论成败都清理临时文件
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

        cleanup_task = asyncio.ensure_future(_cleanup())
        _background_tasks.add(cleanup_task)
        cleanup_task.add_done_callback(_background_tasks.discard)

    # ── 启动后台批改任务 ──────────────────────────────────────
    # graph.ainvoke 会在 teacher_review_node 处 interrupt，自动返回
    # 此时 task 完成，_on_task_done 被调用；图状态存在 MemorySaver 里等待恢复
    task = asyncio.create_task(_graph.ainvoke(initial_state, config=config))
    _background_tasks.add(task)
    task.add_done_callback(_on_task_done)

    logger.info(
        "exam.submitted",
        submission_id=submission_id,
        student_id=current_user["user_id"],
        exam_id=exam_id,
    )

    return {
        "submission_id": submission_id,
        "status":        "ai_processing",
        "message":       "试卷已提交，AI 正在批改中，完成后等待教师确认。",
    }


@router.get("/exams")
async def list_available_exams(
    current_user: dict = Depends(get_current_user),
):
    """列出当前租户下的可用试卷（供前端下拉选择，避免手输 UUID）。"""
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            text("""
                SELECT id, title, description
                FROM exams
                WHERE tenant_id = :tenant_id AND is_active = TRUE
                ORDER BY created_at DESC
            """),
            {"tenant_id": current_user["tenant_id"]},
        )).mappings().all()

    return {
        "items": [
            {
                "exam_id":     str(r["id"]),
                "title":       r["title"] or "",
                "description": r["description"] or "",
            }
            for r in rows
        ]
    }


@router.get("/my-submissions")
async def list_my_submissions(
    current_user: dict = Depends(get_current_user),
):
    """学员查询自己所有的试卷提交记录"""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT es.id AS submission_id, e.title AS exam_title,
                       es.exam_id, es.status, es.submitted_at
                FROM exam_submissions es
                LEFT JOIN exams e ON e.id = es.exam_id
                WHERE es.student_id = :student_id
                ORDER BY es.submitted_at DESC
                LIMIT 20
            """),
            {"student_id": current_user["user_id"]},
        )
        rows = result.mappings().all()

    return {
        "items": [
            {
                "submission_id": str(r["submission_id"]),
                "exam_id":       str(r["exam_id"]),
                "exam_title":    r["exam_title"] or "",
                "status":        r["status"],
                "submitted_at":  r["submitted_at"].isoformat() if r["submitted_at"] else None,
            }
            for r in rows
        ]
    }


@router.get("/my-submissions/{submission_id}")
async def get_my_submission(
    submission_id: str,
    current_user:  dict = Depends(get_current_user),
):
    """
    学员查询批改状态与结果。
    - 未发布（ai_processing / pending_review）：只返回状态，等待
    - 已发布（published）：返回完整批改结果（逐题 + 薄弱点）
    """
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT id, status, weak_points, weak_points_summary
                FROM exam_submissions
                WHERE id = :sid AND student_id = :student_id
            """),
            {"sid": submission_id, "student_id": current_user["user_id"]},
        )
        row = result.mappings().fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="提交记录不存在")

    # 未发布：只返回状态，让学员继续轮询
    if row["status"] != "published":
        return {"submission_id": submission_id, "status": row["status"]}

    # 已发布：从 exam_reviews 读取完整结果
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT er.question_id, er.question_type, er.knowledge_tag,
                       er.student_answer, er.ai_score, er.ai_feedback,
                       er.teacher_score, er.teacher_comment, er.final_score,
                       er.needs_review, er.ai_raw_result,
                       q.question_no, q.content, q.correct_answer, q.score AS full_score
                FROM exam_reviews er
                JOIN questions q ON q.id = er.question_id
                WHERE er.submission_id = :sid
                ORDER BY q.question_no
            """),
            {"sid": submission_id},
        )
        reviews = result.mappings().all()

    by_question      = []
    total_score      = 0
    full_score_total = 0

    for r in reviews:
        import json as _json
        raw = r["ai_raw_result"] or {}
        if isinstance(raw, str):
            try:
                raw = _json.loads(raw)
            except Exception:
                raw = {}
        final = r["final_score"] if r["final_score"] is not None else r["ai_score"]
        by_question.append({
            "question_id":       str(r["question_id"]),
            "question_no":       r["question_no"],
            "question_type":     r["question_type"],
            "full_score":        r["full_score"],
            "score":             r["ai_score"],
            "final_score":       final,
            "student_answer":    r["student_answer"] or "",
            "correct_answer":    r["correct_answer"] or "",
            "ai_feedback":       r["ai_feedback"] or "",
            "teacher_comment":   r["teacher_comment"] or "",
            "needs_review":      r["needs_review"],
            "point_results":     raw.get("point_results", []),
            "quality_feedback":  raw.get("quality_feedback", []),
        })
        total_score      += final or 0
        full_score_total += r["full_score"] or 0

    weak_points         = row["weak_points"] if isinstance(row["weak_points"], list) else []
    weak_points_summary = row["weak_points_summary"] or ""

    return {
        "submission_id": submission_id,
        "status":        "published",
        "pre_review_summary": {
            "total_score": total_score,
            "full_score":  full_score_total,
            "score_rate":  round(total_score / full_score_total, 4) if full_score_total else 0,
            "by_question": by_question,
        },
        "weak_points":         weak_points,
        "weak_points_summary": weak_points_summary,
    }



@router.get("/submissions/{submission_id}/review")
async def get_submission_review(
    submission_id: str,
    current_user:  dict = Depends(get_current_user),
):
    """
    教师获取 AI 预批改详情。

    优先从 MemorySaver 读取图暂停时的 State；MemorySaver 是进程内存储，
    服务重启 / 种子数据（如 e0000002-…-0002）里没有对应 checkpoint，
    此时回退到数据库 exam_reviews 拼出同样的结构，避免教师端一直 404。
    """
    config = {"configurable": {"thread_id": await _get_thread_id(submission_id)}}

    snapshot = None
    try:
        snapshot = await _graph.aget_state(config)
    except Exception as e:
        logger.warning("exam.review_state_read_failed", submission_id=submission_id, error=str(e))

    sv = snapshot.values if snapshot else None
    if sv and sv.get("pre_review_summary"):
        return {
            "submission_id":       submission_id,
            "student_id":          sv.get("student_id", ""),
            "status":              "pending_review",
            "pre_review_summary":  sv.get("pre_review_summary", {}),
            "weak_points":         sv.get("weak_points", []),
            "weak_points_summary": sv.get("weak_points_summary", ""),
        }

    fallback = await _load_review_from_db(submission_id)
    if fallback:
        return fallback

    raise HTTPException(status_code=404, detail="批改尚未完成或记录不存在")


async def _load_review_from_db(submission_id: str) -> dict | None:
    """DB 兜底：用 exam_reviews 拼出与图 State 相同结构的预批改详情。"""
    import json as _json

    async with AsyncSessionLocal() as session:
        sub = (await session.execute(
            text("""
                SELECT student_id, status, weak_points, weak_points_summary
                FROM exam_submissions
                WHERE id = :sid
            """),
            {"sid": submission_id},
        )).mappings().fetchone()
        if not sub:
            return None

        reviews = (await session.execute(
            text("""
                SELECT er.question_id, er.question_type, er.knowledge_tag,
                       er.student_answer, er.ai_score, er.ai_feedback,
                       er.teacher_score, er.teacher_comment, er.final_score,
                       er.needs_review, er.ai_raw_result,
                       q.question_no, q.content, q.correct_answer, q.score AS full_score
                FROM exam_reviews er
                JOIN questions q ON q.id = er.question_id
                WHERE er.submission_id = :sid
                ORDER BY q.question_no
            """),
            {"sid": submission_id},
        )).mappings().all()

    by_question      = []
    total_score      = 0
    full_score_total = 0
    needs_review_cnt = 0

    for r in reviews:
        raw = r["ai_raw_result"] or {}
        if isinstance(raw, str):
            try:
                raw = _json.loads(raw)
            except Exception:
                raw = {}
        score = r["teacher_score"] if r["teacher_score"] is not None else r["ai_score"]
        by_question.append({
            "question_id":      str(r["question_id"]),
            "question_no":      r["question_no"],
            "question_type":    r["question_type"],
            "knowledge_tag":    r["knowledge_tag"] or "",
            "full_score":       r["full_score"],
            "score":            r["ai_score"],
            "final_score":      r["final_score"],
            "content":          r["content"] or "",
            "student_answer":   r["student_answer"] or "",
            "correct_answer":   r["correct_answer"] or "",
            "ai_feedback":      r["ai_feedback"] or "",
            "teacher_comment":  r["teacher_comment"] or "",
            "needs_review":     bool(r["needs_review"]),
            "point_results":    raw.get("point_results", []),
            "quality_feedback": raw.get("quality_feedback", []),
        })
        total_score      += score or 0
        full_score_total += r["full_score"] or 0
        if r["needs_review"]:
            needs_review_cnt += 1

    return {
        "submission_id": submission_id,
        "student_id":    str(sub["student_id"] or ""),
        "status":        sub["status"],
        "pre_review_summary": {
            "total_score":        total_score,
            "full_score":         full_score_total,
            "score_rate":         round(total_score / full_score_total, 4) if full_score_total else 0,
            "needs_review_count": needs_review_cnt,
            "by_question":        by_question,
        },
        "weak_points":         sub["weak_points"] if isinstance(sub["weak_points"], list) else [],
        "weak_points_summary": sub["weak_points_summary"] or "",
    }

# ── 辅助函数：从 DB 获取 thread_id ───────────────────────────

async def _get_thread_id(submission_id: str) -> str:
    """从 exam_submissions 读 student_id，拼出 MemorySaver 的 thread_id"""
    from backend.core.memory import build_thread_id
    try:
        async with AsyncSessionLocal() as session:
            result = await session.execute(
                text("SELECT student_id FROM exam_submissions WHERE id = :sid"),
                {"sid": submission_id},
            )
            row = result.fetchone()
            if row:
                return build_thread_id(str(row[0]), submission_id)
    except Exception as e:
        logger.warning("exam.get_thread_id_failed", submission_id=submission_id, error=str(e))
    return f"student_unknown_session_{submission_id}"


@router.get("/pending-reviews")
async def get_pending_reviews(
    current_user: dict = Depends(get_current_user),
):
    """教师获取所有待确认的提交（status=pending_review）"""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT
                    es.id           AS submission_id,
                    es.student_id,
                    u.username      AS student_name,
                    e.title         AS exam_title,
                    es.submitted_at
                FROM exam_submissions es
                JOIN users u ON u.id = es.student_id
                JOIN exams e ON e.id = es.exam_id
                WHERE es.tenant_id = :tenant_id
                  AND es.status    = 'pending_review'
                ORDER BY es.submitted_at DESC
            """),
            {"tenant_id": current_user["tenant_id"]},
        )
        rows = result.mappings().all()

    items = []
    for row in rows:
        submission_id = str(row["submission_id"])
        pre_review    = {"total_score": 0, "full_score": 0, "needs_review_count": 0}
        weak_points   = []

        # 从 MemorySaver 读取 AI 预批改结果（图暂停时保存的 State）
        try:
            thread_id = await _get_thread_id(submission_id)
            config    = {"configurable": {"thread_id": thread_id}}
            snapshot  = await _graph.aget_state(config)
            if snapshot and snapshot.values:
                sv         = snapshot.values
                summary    = sv.get("pre_review_summary", {})
                pre_review = {
                    "total_score":        summary.get("total_score", 0),
                    "full_score":         summary.get("full_score", 0),
                    "needs_review_count": summary.get("needs_review_count", 0),
                }
                weak_points = sv.get("weak_points", [])
        except Exception as _e:
            logger.warning("exam.pending_review_state_read_failed",
                           submission_id=submission_id, error=str(_e))

        items.append({
            "submission_id": submission_id,
            "student_name":  row["student_name"],
            "exam_title":    row["exam_title"],
            "submitted_at":  row["submitted_at"].isoformat() if row["submitted_at"] else None,
            "pre_review":    pre_review,
            "weak_points":   weak_points[:3],  # 列表只显示前3条
        })

    return {"items": items, "total": len(items)}


class ConfirmRequest(BaseModel):
    action:        str
    modifications: list[dict] = []


@router.post("/submissions/{submission_id}/confirm")
async def confirm_review(
    submission_id: str,
    req:           ConfirmRequest,
    current_user:  dict = Depends(get_current_user),
):
    """
    教师确认批改结果，恢复 interrupt，触发 apply_teacher_decision → publish_results。
    """
    if req.action not in ("approve", "modify"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="action 只能为 approve 或 modify",
        )

    thread_id = await _get_thread_id(submission_id)
    config    = {"configurable": {"thread_id": thread_id}}

    decision = {
        "action":        req.action,
        "modifications": req.modifications,
        "teacher_id":    current_user["user_id"],
    }

    # MemorySaver 里没有图状态（服务重启 / 种子数据）→ 无法 resume，直接用 DB 发布
    snapshot = None
    try:
        snapshot = await _graph.aget_state(config)
    except Exception as e:
        logger.warning("exam.confirm_state_read_failed", submission_id=submission_id, error=str(e))

    if not snapshot or not snapshot.values:
        return await _publish_from_db(submission_id, req, current_user)

    try:
        # Command(resume=decision) 让图从 teacher_review_node 的 interrupt() 处继续
        result = await _graph.ainvoke(Command(resume=decision), config=config)
    except Exception as e:
        logger.error("exam.confirm_failed", submission_id=submission_id, error=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"发布失败：{e}",
        )

    structured = result.get("structured_output", {}) or {}

    logger.info(
        "exam.published",
        submission_id=submission_id,
        teacher_id=current_user["user_id"],
        final_score=structured.get("final_score", 0),
    )

    return {
        "submission_id":       submission_id,
        "status":              "published",
        "final_score":         structured.get("final_score", 0),
        "full_score":          structured.get("full_score", 0),
        "score_rate":          structured.get("score_rate", 0),
        "weak_points":         structured.get("weak_points", []),
        "weak_points_summary": structured.get("weak_points_summary", ""),
    }


async def _publish_from_db(
    submission_id: str,
    req:           ConfirmRequest,
    current_user:  dict,
) -> dict:
    """
    DB 兜底发布：MemorySaver 里没有图状态时（种子数据 / 服务重启），
    把教师的改分决定直接写回 exam_reviews，并把提交置为 published。
    """
    async with AsyncSessionLocal() as session:
        async with session.begin():
            # ① 应用教师改分
            for mod in req.modifications:
                qid = mod.get("question_id")
                if not qid:
                    continue
                try:
                    uuid.UUID(str(qid))
                except (ValueError, AttributeError, TypeError):
                    continue  # 非法题目 ID 直接跳过，不影响整体发布
                await session.execute(
                    text("""
                        UPDATE exam_reviews
                        SET teacher_score   = COALESCE(:score, teacher_score),
                            teacher_comment = COALESCE(:comment, teacher_comment),
                            final_score     = COALESCE(:score, final_score, ai_score),
                            reviewed_by     = :teacher_id,
                            reviewed_at     = NOW(),
                            updated_at      = NOW()
                        WHERE submission_id = :sid AND question_id = :qid
                    """),
                    {
                        "sid":        submission_id,
                        "qid":        str(qid),
                        "score":      mod.get("new_score"),
                        "comment":    mod.get("comment"),
                        "teacher_id": current_user["user_id"],
                    },
                )

            # ② 教师没改的题：final_score 兜底取 AI 分
            await session.execute(
                text("""
                    UPDATE exam_reviews
                    SET final_score = ai_score, updated_at = NOW()
                    WHERE submission_id = :sid AND final_score IS NULL
                """),
                {"sid": submission_id},
            )

            # ③ 汇总得分
            summary = (await session.execute(
                text("""
                    SELECT COALESCE(SUM(er.final_score), 0) AS total,
                           COALESCE(SUM(q.score), 0)        AS full
                    FROM exam_reviews er
                    JOIN questions q ON q.id = er.question_id
                    WHERE er.submission_id = :sid
                """),
                {"sid": submission_id},
            )).mappings().fetchone()

            total = int(summary["total"] or 0)
            full  = int(summary["full"] or 0)

            # ④ 失分题按知识点聚合薄弱点
            weak_rows = (await session.execute(
                text("""
                    SELECT COALESCE(er.knowledge_tag, q.knowledge_tag) AS tag,
                           COUNT(*) AS wrong_count
                    FROM exam_reviews er
                    JOIN questions q ON q.id = er.question_id
                    WHERE er.submission_id = :sid
                      AND COALESCE(er.final_score, er.ai_score, 0) < q.score
                      AND COALESCE(er.knowledge_tag, q.knowledge_tag) IS NOT NULL
                    GROUP BY COALESCE(er.knowledge_tag, q.knowledge_tag)
                    ORDER BY wrong_count DESC
                """),
                {"sid": submission_id},
            )).mappings().all()

            weak_points = [
                {"tag": r["tag"], "wrong_count": int(r["wrong_count"]), "suggestion": ""}
                for r in weak_rows
            ]
            weak_summary = "；".join(
                f"{p['tag']}（错 {p['wrong_count']} 题）" for p in weak_points
            )

            # ⑤ 提交记录置为已发布
            await session.execute(
                text("""
                    UPDATE exam_submissions
                    SET status              = 'published',
                        published_at        = NOW(),
                        weak_points         = CAST(:wp AS jsonb),
                        weak_points_summary = :wps,
                        updated_at          = NOW()
                    WHERE id = :sid
                """),
                {
                    "sid": submission_id,
                    "wp":  json.dumps(weak_points, ensure_ascii=False),
                    "wps": weak_summary,
                },
            )

    logger.info(
        "exam.published_from_db",
        submission_id=submission_id,
        teacher_id=current_user["user_id"],
        final_score=total,
    )

    return {
        "submission_id":       submission_id,
        "status":              "published",
        "final_score":         total,
        "full_score":          full,
        "score_rate":          round(total / full, 4) if full else 0,
        "weak_points":         weak_points,
        "weak_points_summary": weak_summary,
    }
