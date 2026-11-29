"""
把「业务闭环」需要的历史数据灌进数据库，让前端各页面（试卷批改 / 简历审查 / 模拟面试 /
智能问答 / 教师待办）一打开就有内容可看。

前置：先跑 _04_seed_data.py（测试账号）和 _05_seed_standard_exam.py（标准卷）。
本脚本运行时会自动查询真实的 users.id，不硬编码学生 UUID。

幂等：按固定 id 先删后插，可重复执行。
用法：
    python scripts/_06_seed_business_data.py
"""
import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from backend.dependencies import AsyncSessionLocal

TENANT = "tenant_default"

# ── 固定 ID（幂等 + 便于测试脚本引用）──────────────────────────
EXAM_ID = "e0000001-0000-0000-0000-000000000001"  # _05 灌入的标准卷

# 题目 ID，与 _05 保持一致
Q = {
    1: "e0000001-0000-0000-0000-0000000000a1",
    2: "e0000001-0000-0000-0000-0000000000a2",
    3: "e0000001-0000-0000-0000-0000000000a3",
    4: "e0000001-0000-0000-0000-0000000000a4",
    5: "e0000001-0000-0000-0000-0000000000a5",
}

SUB_PUBLISHED = "e0000002-0000-0000-0000-000000000001"  # student01 已发布
SUB_PENDING = "e0000002-0000-0000-0000-000000000002"  # student02 待教师复核
SUB_REVIEWED = "e0000002-0000-0000-0000-000000000003"  # student01 已批改未发布

# 第二份小试卷：exam_submissions 有 (exam_id, student_id) 唯一约束，
# 同一学生对同一份卷只能交一次，所以「已批改未发布」那条要挂在另一份卷上
EXAM2_ID = "e0000007-0000-0000-0000-000000000001"
QQ = {1: "e0000007-0000-0000-0000-0000000000b1"}  # 第二份卷只有一道单选

# 交卷记录 → 题目 ID 映射表（决定 exam_reviews 里的 question_id 落在哪份卷）
QMAP = {SUB_PUBLISHED: Q, SUB_PENDING: Q, SUB_REVIEWED: QQ}

RESUME_DONE = "e0000003-0000-0000-0000-000000000001"
RESUME_PROCESSING = "e0000003-0000-0000-0000-000000000002"

IQ = {i: f"e0000004-0000-0000-0000-00000000000{i}" for i in range(1, 6)}  # 面试题库

SESSION_FINISHED = "e0000005-0000-0000-0000-000000000001"
SESSION_ONGOING = "e0000005-0000-0000-0000-000000000002"

QA1 = "e0000006-0000-0000-0000-000000000001"
QA2 = "e0000006-0000-0000-0000-000000000002"


def js(obj) -> str:
    """中文不转义地序列化，交给 SQL 里的 CAST(... AS jsonb)"""
    return json.dumps(obj, ensure_ascii=False)


async def main():
    async with AsyncSessionLocal() as session:
        # ── 取真实用户 ID（不硬编码，换库也能跑）──────────────────
        rows = (await session.execute(
            text("SELECT username, id FROM users WHERE tenant_id = :t"),
            {"t": TENANT},
        )).all()
        uid = {r[0]: str(r[1]) for r in rows}
        missing = {"student01", "student02", "teacher01"} - set(uid)
        if missing:
            raise SystemExit(f"缺少测试账号 {missing}，请先执行 scripts/_04_seed_data.py")

        s1, s2, t1 = uid["student01"], uid["student02"], uid["teacher01"]

        # ── 幂等清理（先删子表，再删主表）──────────────────────────
        await session.execute(
            text("DELETE FROM exam_reviews WHERE submission_id IN (:a, :b, :c)"),
            {"a": SUB_PUBLISHED, "b": SUB_PENDING, "c": SUB_REVIEWED},
        )
        await session.execute(
            text("DELETE FROM exam_submissions WHERE id IN (:a, :b, :c)"),
            {"a": SUB_PUBLISHED, "b": SUB_PENDING, "c": SUB_REVIEWED},
        )
        await session.execute(  # 第二份小卷（题目靠外键级联清理）
            text("DELETE FROM exams WHERE id = :id"), {"id": EXAM2_ID},
        )
        await session.execute(
            text("DELETE FROM resume_reviews WHERE id IN (:a, :b)"),
            {"a": RESUME_DONE, "b": RESUME_PROCESSING},
        )
        await session.execute(
            text("DELETE FROM interview_questions WHERE id IN (:i1, :i2, :i3, :i4, :i5)"),
            {"i1": IQ[1], "i2": IQ[2], "i3": IQ[3], "i4": IQ[4], "i5": IQ[5]},
        )
        await session.execute(
            text("DELETE FROM interview_sessions WHERE id IN (:a, :b)"),
            {"a": SESSION_FINISHED, "b": SESSION_ONGOING},
        )
        await session.execute(
            text("DELETE FROM qa_sessions WHERE id IN (:a, :b)"),
            {"a": QA1, "b": QA2},
        )
        await session.execute(
            text("DELETE FROM knowledge_pending_queue WHERE tenant_id = :t AND question IN (:q1, :q2, :q3)"),
            {
                "t": TENANT,
                "q1": "Spring Boot 自动配置的原理是什么？",
                "q2": "HashMap 的扩容机制能详细讲讲吗？",
                "q3": "Redis 缓存穿透的解决方案有哪些？",
            },
        )

        # ── 0. 第二份小试卷（给「已批改未发布」的交卷挂靠）────────
        await session.execute(
            text("""
                 INSERT INTO exams (id, tenant_id, title, description, is_active, created_by)
                 VALUES (:id, :tenant, :title, :desc, TRUE, :creator)
                 """),
            {
                "id": EXAM2_ID, "tenant": TENANT, "creator": t1,
                "title": "Spring 专项测验（第 3 章）",
                "desc": "单选 1 题，共 10 分，用于批改流程演示",
            },
        )
        await session.execute(
            text("""
                 INSERT INTO questions
                     (id, tenant_id, exam_id, question_no, question_type, content,
                      correct_answer, score, knowledge_tag)
                 VALUES (:id, :tenant, :exam_id, 1, 'single_choice', :content, 'B', 10, 'Spring IOC')
                 """),
            {
                "id": QQ[1], "tenant": TENANT, "exam_id": EXAM2_ID,
                "content": "Spring 中用于声明一个 Bean 的注解是（ ）\n"
                           "A. @Autowired\nB. @Component\nC. @RequestMapping\nD. @Transactional",
            },
        )

        # ── 1. 交卷记录（试卷批改列表页）──────────────────────────
        now = datetime.now(timezone.utc)  # 用绝对时间，避免 asyncpg 不接受 interval 字符串
        submissions = [
            {
                "id": SUB_PUBLISHED, "student": s1, "source": "online",
                "exam": EXAM_ID, "status": "published",
                "submitted": now - timedelta(days=3),
                "published": now - timedelta(days=2),
                "weak": {"Java集合": 0.62, "Spring IOC": 0.41},
                "weak_sum": "集合与 IOC 两个知识点偏弱，建议复习 HashMap 扩容机制与 Bean 生命周期。",
            },
            {
                "id": SUB_PENDING, "student": s2, "source": "word",
                "exam": EXAM_ID, "status": "pending_review",
                "submitted": now - timedelta(days=1),
                "published": None,
                "weak": None, "weak_sum": None,
            },
            {
                "id": SUB_REVIEWED, "student": s1, "source": "online",
                "exam": EXAM2_ID, "status": "reviewed",
                "submitted": now - timedelta(hours=6),
                "published": None,
                "weak": {"算法-递归": 0.55}, "weak_sum": "递归边界条件处理不严谨，建议补充非递归写法对比。",
            },
        ]
        for s in submissions:
            await session.execute(
                text("""
                     INSERT INTO exam_submissions
                         (id, tenant_id, exam_id, student_id, source, status,
                          submitted_at, published_at, weak_points, weak_points_summary)
                     VALUES (:id, :tenant, :exam_id, :student, :source, :status,
                             :submitted, :published,
                             CAST(:weak AS jsonb), :weak_sum)
                     """),
                {
                    "id": s["id"], "tenant": TENANT, "exam_id": s["exam"],
                    "student": s["student"], "source": s["source"], "status": s["status"],
                    "submitted": s["submitted"], "published": s["published"],
                    "weak": js(s["weak"]) if s["weak"] else None,
                    "weak_sum": s["weak_sum"],
                },
            )

        # ── 2. 逐题批改结果（批改详情页 / 教师 HitL 复核）──────────
        reviews = [
            # 已发布的那份：客观题教师确认过，主观题给反馈
            (SUB_PUBLISHED, 1, "single_choice", "Java基础", "A", 5, "final 变量不可重新赋值，选 A 正确。", 5, "确认无误", 5, False),
            (SUB_PUBLISHED, 2, "multi_choice", "Java集合", "ABD", 3,
             "漏选 C：HashMap 允许一个 null key，其余正确，按半分给分。", 3, "同意给 3 分", 3, False),
            (SUB_PUBLISHED, 3, "judge", "Java基础", "正确", 4, "判断正确，int 成员变量默认值为 0。", 4, None, 4, False),
            (SUB_PUBLISHED, 4, "short_answer", "Spring IOC",
             "IOC 就是控制反转，把对象的创建交给 Spring 容器，需要的时候注入进来，降低耦合。",
             7, "命中「控制反转」「容器管理对象」两个要点，缺少「便于测试与维护」的说明，扣 3 分。",
             8, "表达较口语化，但要点齐全，调整为 8 分", 8, True),
            (SUB_PUBLISHED, 5, "code", "算法-递归",
             "public int fib(int n){ if(n<=1) return n; return fib(n-1)+fib(n-2); }",
             6, "实现正确但未考虑 n<0 与重复计算，缺少记忆化优化，扣 4 分。",
             6, None, 6, True),
            # 待复核的那份：只答了 3 题
            (SUB_PENDING, 1, "single_choice", "Java基础", "B", 0, "final 修饰的方法不能被重写，选 B 错误，正确答案 A。", None, None, 0, False),
            (SUB_PENDING, 2, "multi_choice", "Java集合", "ACD", 6, "四个选项全部命中，给满分。", None, None, 6, False),
            (SUB_PENDING, 4, "short_answer", "Spring IOC",
             "IOC 是把控制权交给框架，Spring 帮我们管理 Bean。",
             5, "仅命中「容器管理对象」，未说明降低耦合的作用，按 5 分给。", None, None, 5, True),
            # 已批改未发布的那份：挂在第二份小卷上
            (SUB_REVIEWED, 1, "single_choice", "Spring IOC", "C", 0,
             "@Component 才是声明 Bean 的注解；@Autowired 用于注入，@RequestMapping 用于路由，选 C 错误。",
             None, None, 0, False),
        ]
        for sub_id, no, qtype, tag, answer, ai_score, feedback, t_score, t_comment, final, need in reviews:
            await session.execute(
                text("""
                     INSERT INTO exam_reviews
                         (id, submission_id, question_id, question_type, knowledge_tag, student_answer,
                          ai_score, ai_feedback, ai_raw_result, teacher_score, teacher_comment,
                          final_score, needs_review, reviewed_by, reviewed_at)
                     VALUES (:id, :sub, :qid, :qtype, :tag, :answer,
                             :ai_score, :feedback, CAST(:raw AS jsonb), :t_score, :t_comment,
                             :final, :need, :reviewer,
                             CASE WHEN CAST(:t_score AS integer) IS NULL THEN NULL
                                  ELSE NOW() - INTERVAL '2 day' END)
                     """),
                {
                    "id": str(uuid.uuid4()), "sub": sub_id, "qid": QMAP[sub_id][no],
                    "qtype": qtype, "tag": tag, "answer": answer,
                    "ai_score": ai_score, "feedback": feedback,
                    "raw": js({"model": "deepseek-v4-flash-0731", "confidence": 0.86}),
                    "t_score": t_score, "t_comment": t_comment,
                    "final": final, "need": need,
                    "reviewer": t1 if t_score is not None else None,
                },
            )

        # ── 3. 简历审查记录（简历页）──────────────────────────────
        await session.execute(
            text("""
                 INSERT INTO resume_reviews
                     (id, tenant_id, student_id, pdf_minio_path, structured_data,
                      scores, issues, summary, status)
                 VALUES (:id, :tenant, :student, :path,
                         CAST(:structured AS jsonb), CAST(:scores AS jsonb),
                         CAST(:issues AS jsonb), CAST(:summary AS jsonb), 'done')
                 """),
            {
                "id": RESUME_DONE, "tenant": TENANT, "student": s1,
                "path": f"resumes/{s1}/{RESUME_DONE}.pdf",
                "structured": js({
                    "name": "张同学",
                    "education": "本科 · 计算机科学与技术 · 2026 届",
                    "years": 1,
                    "skills": ["Java", "Spring Boot", "MySQL", "Redis", "MyBatis"],
                    "projects": [
                        {"name": "校园二手交易平台", "role": "后端开发",
                         "highlights": ["基于 Spring Boot 实现商品与订单模块", "用 Redis 缓存热点商品"]},
                        {"name": "在线考试系统", "role": "后端开发",
                         "highlights": ["实现自动组卷与判分", "引入消息队列削峰"]},
                    ],
                }),
                "scores": js({
                    "基础能力": 82, "项目经验": 75, "技术深度": 68,
                    "工程规范": 71, "表达清晰度": 80, "岗位匹配度": 78,
                    "total": 76,
                }),
                "issues": js([
                    {"level": "high", "dimension": "技术深度",
                     "desc": "项目描述停留在「用了什么」，缺少并发量、QPS、优化前后对比等量化指标"},
                    {"level": "medium", "dimension": "工程规范",
                     "desc": "未提及单元测试与 CI，简历中也没有 GitHub 链接"},
                    {"level": "low", "dimension": "表达清晰度",
                     "desc": "技能清单建议按「语言 / 框架 / 中间件 / 工具」分组"},
                ]),
                "summary": js({
                    "overall": "基础扎实、项目完整度不错，但技术深度与量化表达是主要短板。",
                    "suggestions": [
                        "每个项目补充 1-2 个量化指标（QPS、响应时间、缓存命中率）",
                        "挑一个项目深挖到底层原理，准备被面试官追问",
                        "补充 GitHub 链接与单元测试覆盖率",
                    ],
                }),
            },
        )
        await session.execute(
            text("""
                 INSERT INTO resume_reviews
                     (id, tenant_id, student_id, pdf_minio_path, status)
                 VALUES (:id, :tenant, :student, :path, 'processing')
                 """),
            {
                "id": RESUME_PROCESSING, "tenant": TENANT, "student": s2,
                "path": f"resumes/{s2}/{RESUME_PROCESSING}.pdf",
            },
        )

        # ── 4. 面试题库（面试出题来源）────────────────────────────
        questions = [
            (1, "请说明 JVM 内存模型，并解释对象在堆中的分配与回收过程。",
             "hard", ["JVM", "垃圾回收"], "Java 后端开发"),
            (2, "Spring 中 Bean 的生命周期包含哪些阶段？各扩展点分别解决什么问题？",
             "medium", ["Spring", "Bean 生命周期"], "Java 后端开发"),
            (3, "MySQL 索引为什么使用 B+ 树而不是 B 树或红黑树？",
             "medium", ["MySQL", "数据结构"], "Java 后端开发"),
            (4, "什么是缓存穿透、击穿、雪崩？分别如何解决？",
             "easy", ["Redis", "高并发"], "Java 后端开发"),
            (5, "线上接口响应突然从 50ms 涨到 2s，你会按什么顺序排查？",
             "hard", ["性能优化", "故障排查"], "Java 后端开发"),
        ]
        for no, content, diff, tags, position in questions:
            await session.execute(
                text("""
                     INSERT INTO interview_questions
                         (id, tenant_id, content, difficulty, tags, target_position, is_active, created_by)
                     VALUES (:id, :tenant, :content, :diff, CAST(:tags AS jsonb), :pos, TRUE, :creator)
                     """),
                {
                    "id": IQ[no], "tenant": TENANT, "content": content, "diff": diff,
                    "tags": js(tags), "pos": position, "creator": t1,
                },
            )

        # ── 5. 面试会话（面试记录页 / 面试报告）───────────────────
        await session.execute(
            text("""
                 INSERT INTO interview_sessions
                     (id, tenant_id, student_id, session_id, thread_id, target_position,
                      resume_review_id, summary, report, overall_score, status, finished_at)
                 VALUES (:id, :tenant, :student, :sid, :tid, :pos, :rid,
                         :summary, CAST(:report AS jsonb), :score, 'finished',
                         NOW() - INTERVAL '1 day')
                 """),
            {
                "id": SESSION_FINISHED, "tenant": TENANT, "student": s1,
                "sid": "sess-20261103-001", "tid": f"{s1}:sess-20261103-001",
                "pos": "Java 后端开发", "rid": RESUME_DONE,
                "summary": "整体表现中上，基础概念回答准确，工程实践与性能优化经验偏薄。",
                "report": js({
                    "stages": [
                        {"name": "自我介绍", "score": 78, "comment": "结构清晰，但缺少与技术栈相关的亮点"},
                        {"name": "基础知识", "score": 85, "comment": "JVM 与 Spring 生命周期回答准确"},
                        {"name": "项目深挖", "score": 66, "comment": "项目停留在使用层面，说不出量化收益"},
                        {"name": "场景设计", "score": 62, "comment": "高并发场景考虑不周，缺少降级与限流思路"},
                        {"name": "反问环节", "score": 80, "comment": "提问有质量，关注团队技术成长"},
                    ],
                    "strengths": ["基础概念扎实", "表达有条理"],
                    "weaknesses": ["项目深度不足", "缺少性能优化与故障排查经验"],
                    "suggestions": [
                        "为每个项目准备「背景-方案-结果」三段式讲述",
                        "补充限流、熔断、降级等可用性设计的实际案例",
                    ],
                }),
                "score": 74,
            },
        )
        await session.execute(
            text("""
                 INSERT INTO interview_sessions
                     (id, tenant_id, student_id, session_id, thread_id, target_position,
                      status)
                 VALUES (:id, :tenant, :student, :sid, :tid, :pos, 'in_progress')
                 """),
            {
                "id": SESSION_ONGOING, "tenant": TENANT, "student": s2,
                "sid": "sess-20261104-002", "tid": f"{s2}:sess-20261104-002",
                "pos": "Java 后端开发",
            },
        )

        # ── 6. 问答会话摘要（问答历史页）──────────────────────────
        await session.execute(
            text("""
                 INSERT INTO qa_sessions
                     (id, tenant_id, student_id, thread_id, summary, summary_version)
                 VALUES (:id, :tenant, :student, :tid, :summary, 1)
                 """),
            {
                "id": QA1, "tenant": TENANT, "student": s1,
                "tid": f"{s1}:qa-20261102-001",
                "summary": "学员围绕 Spring IOC 与 AOP 提问 8 轮，已解释控制反转、Bean 生命周期、"
                           "AOP 动态代理实现，并推荐继续学习事务传播机制。",
            },
        )
        await session.execute(
            text("""
                 INSERT INTO qa_sessions
                     (id, tenant_id, student_id, thread_id, summary, summary_version)
                 VALUES (:id, :tenant, :student, :tid, :summary, 1)
                 """),
            {
                "id": QA2, "tenant": TENANT, "student": s2,
                "tid": f"{s2}:qa-20261103-002",
                "summary": "学员咨询 Redis 缓存三大问题，已给出布隆过滤器、互斥锁、随机过期时间三套方案。",
            },
        )

        # ── 7. 待补充知识队列（教师工作台）────────────────────────
        pending = [
            ("Spring Boot 自动配置的原理是什么？", s1, 0.42, "pending", None, None),
            ("HashMap 的扩容机制能详细讲讲吗？", s2, 0.38, "resolved", t1, now - timedelta(days=1)),
            ("Redis 缓存穿透的解决方案有哪些？", s1, 0.51, "dismissed", t1, now - timedelta(days=2)),
        ]
        for question, student, conf, status, resolver, resolved in pending:
            await session.execute(
                text("""
                     INSERT INTO knowledge_pending_queue
                         (id, tenant_id, question, student_id, confidence, status,
                          resolved_by, resolved_at)
                     VALUES (:id, :tenant, :question, :student, :conf, :status,
                             :resolver, :resolved)
                     """),
                {
                    "id": str(uuid.uuid4()), "tenant": TENANT, "question": question,
                    "student": student, "conf": conf, "status": status,
                    "resolver": resolver, "resolved": resolved,
                },
            )

        await session.commit()

        # ── 自检：各表行数 ────────────────────────────────────────
        tables = [
            "users", "exams", "questions", "scoring_points",
            "exam_submissions", "exam_reviews", "resume_reviews",
            "interview_questions", "interview_sessions", "qa_sessions",
            "knowledge_pending_queue",
        ]
        counts = {}
        for t in tables:
            counts[t] = (await session.execute(text(f"SELECT COUNT(*) FROM {t}"))).scalar()

    print("✅ 业务测试数据灌入完成：")
    for t, c in counts.items():
        print(f"   {t:<24} {c} 行")
    print("\n   已发布交卷：", SUB_PUBLISHED, "（student01，含 5 题批改明细）")
    print("   待复核交卷：", SUB_PENDING, "（student02，可用于验证 HitL 教师确认）")


if __name__ == "__main__":
    asyncio.run(main())
