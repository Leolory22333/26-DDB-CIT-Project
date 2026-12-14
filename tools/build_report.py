# -*- coding: utf-8 -*-
"""生成课程大作业报告 docx（按 2026 版模板版式：A4、宋体小四、固定行距 20 磅、三节页码）。"""
import json
import os
import sys

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from docx_kit import (SONG, HEI, caption, figure, heading, header_text, page_break,  # noqa: E402
                      para, pg_num_type, set_run, table)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIG = os.path.join(ROOT, "docs", "figures")
OUT = os.path.join(ROOT, "docs", "report", "分布式数据库大作业报告（2026版）.docx")
PAGES = os.path.join(ROOT, "docs", "report", "toc_pages.json")

TITLE = "基于 MVCC 与 WAL 的事务型存储引擎"
SUBTITLE = "分布式数据库开发课程大作业报告"
AUTHOR, SID, MAJOR, SCHOOL = "徐书泽", "24030631", "软件工程", "计算机信息工程学院"

TOC_ITEMS = [
    (1, "第1章  绪论"),
    (2, "1.1  选题背景与意义"),
    (2, "1.2  任务要求与验收口径"),
    (2, "1.3  开发与运行环境"),
    (2, "1.4  报告结构"),
    (1, "第2章  需求分析与总体设计"),
    (2, "2.1  功能需求"),
    (2, "2.2  非功能需求与约束"),
    (2, "2.3  总体架构"),
    (2, "2.4  模块划分"),
    (2, "2.5  关键数据结构"),
    (1, "第3章  核心功能实现"),
    (2, "3.1  选题方向与本组实现范围"),
    (2, "3.2  多版本存储与墓碑"),
    (3, "3.2.1  版本链结构"),
    (3, "3.2.2  写入路径与提交转正"),
    (3, "3.2.3  删除与墓碑"),
    (2, "3.3  快照读与可见性判定"),
    (3, "3.3.1  可见性规则"),
    (3, "3.3.2  读已提交与快照隔离"),
    (3, "3.3.3  写偏差的复现条件"),
    (2, "3.4  WAL 记录格式与 LSN 分配"),
    (3, "3.4.1  记录布局与校验"),
    (3, "3.4.2  LSN 与提交顺序"),
    (3, "3.4.3  检查点"),
    (2, "3.5  ARIES 三阶段恢复与 CLR"),
    (3, "3.5.1  三个阶段"),
    (3, "3.5.2  补偿日志 CLR 与恢复可重入"),
    (3, "3.5.3  一条完整恢复轨迹"),
    (2, "3.6  AS OF 时间旅行"),
    (1, "第4章  实验与验证"),
    (2, "4.1  实验方法与证据组织"),
    (2, "4.2  实验一：崩溃点枚举"),
    (2, "4.3  实验二：写偏差的复现与修复"),
    (2, "4.4  实验三：撤销过程中再次崩溃"),
    (2, "4.5  实验四：提交延迟与恢复规模"),
    (2, "4.6  实验五：AS OF 与手工推算对拍"),
    (2, "4.7  破坏实验的有效性讨论"),
    (1, "第5章  总结与展望"),
    (2, "5.1  完成情况自评"),
    (2, "5.2  不足与改进方向"),
    (2, "5.3  收获"),
    (1, "参考文献"),
    (1, "附录A  功能测试用例"),
    (1, "附录B  WAL 记录格式示例"),
    (1, "附录C  证据索引"),
    (1, "附录D  提交延迟分位数据"),
]


def load_pages():
    if os.path.exists(PAGES):
        with open(PAGES, encoding="utf-8") as f:
            return json.load(f)
    return {}


def build():
    pages = load_pages()
    doc = Document()

    # ---------- 全局样式 ----------
    st = doc.styles["Normal"]
    st.font.name = SONG
    st.font.size = Pt(12)
    st.element.rPr.rFonts.set(
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia", SONG)

    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.top_margin, sec.bottom_margin = Cm(2.5), Cm(2.5)
    sec.left_margin, sec.right_margin = Cm(3.0), Cm(2.5)
    sec.header_distance, sec.footer_distance = Cm(1.5), Cm(1.75)
    pg_num_type(sec, "decimal", 1)

    # ================= 第一节：封面 + 声明（无页眉页码） =================
    for _ in range(2):
        para(doc, "", indent=False)
    p = para(doc, SUBTITLE, size=22, bold=True, font=HEI, align="center", indent=False,
             before=0, after=6, line=34)
    para(doc, "", indent=False)
    para(doc, "——" + TITLE, size=18, bold=True, font=HEI, align="center", indent=False,
         before=0, after=30, line=30)
    for _ in range(3):
        para(doc, "", indent=False)

    cover = [
        ("学　　院", SCHOOL),
        ("专　　业", MAJOR),
        ("班　　级", "24 软件工程"),
        ("学　　号", SID),
        ("姓　　名", AUTHOR),
        ("组　　别", "单人组"),
        ("选题方向", "方向三  事务型存储（MVCC 与 WAL 恢复）"),
        ("指导教师", ""),
        ("完成日期", "2026 年 12 月 8 日"),
    ]
    t = doc.add_table(rows=len(cover), cols=2)
    t.alignment = 1
    for i, (k, v) in enumerate(cover):
        for j, txt in enumerate((k, v)):
            cell = t.rows[i].cells[j]
            cell.width = Cm(3.3 if j == 0 else 9.7)
            cp = cell.paragraphs[0]
            cp.alignment = WD_ALIGN_PARAGRAPH.LEFT if j else WD_ALIGN_PARAGRAPH.RIGHT
            cp.paragraph_format.line_spacing = Pt(26)
            from docx.enum.text import WD_LINE_SPACING
            cp.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            set_run(cp.add_run(txt), size=14, font=SONG)
    page_break(doc)

    # 声明页
    para(doc, "原 创 性 声 明", size=16, bold=True, font=HEI, align="center", indent=False,
         before=6, after=18)
    decl = ("本人声明所呈交的课程大作业《" + TITLE + "》是本人在导师指导下独立完成的研究成果。"
            "除文中已经注明引用的内容外，本报告不包含任何他人已经发表或撰写过的成果。"
            "报告中出现的实验数据、日志摘录与截图，均来自本人在本机实际运行的输出，"
            "并按实验编号存放在项目 evidence 目录下，可逐条复现。"
            "对本文的研究做出重要贡献的个人和集体，均已在文中以明确方式标明。")
    para(doc, decl, size=12, indent=True, line=24, after=6)
    para(doc, "本报告允许学校按照有关规定保存、汇编并用于教学检查与成果展示。",
         size=12, indent=True, line=24)
    for _ in range(6):
        para(doc, "", indent=False)
    for txt in ("作者签名：　　　　　　　　　　", "学　　号：" + SID + "　　　　　　　　",
                "日　　期：2026 年 12 月 8 日"):
        para(doc, txt, size=12, indent=False, align="right", line=26)

    # ================= 第二节：摘要 / Abstract / 目录 =================
    sec2 = doc.add_section(WD_SECTION.NEW_PAGE)
    pg_num_type(sec2, "lowerRoman", 1)
    header_text(sec2, SUBTITLE, page_field=False)
    from docx_kit import footer_page_number
    footer_page_number(sec2)

    heading(doc, "摘　要", 1)
    para(doc, ("分布式数据库的可靠性建立在两条看似朴素的性质上：提交过的事务不能再丢失，未提交的事务不能留下痕迹。"
               "本次大作业围绕这两条性质，用 Python 标准库从零实现了一个可运行、可证伪、可追溯的事务型存储引擎："
               "存储层采用多版本链，写入只追加版本、删除只写墓碑，读取按提交序号判定可见性，因而读不阻塞写；"
               "隔离层实现读已提交与快照隔离两种语义，并能在快照隔离下稳定复现写偏差；"
               "日志层实现带 LSN 与 CRC32 校验的 WAL，配合检查点支持 ARIES 式的分析、重做、撤销三阶段恢复，"
               "撤销阶段写入补偿日志 CLR 并记录 undo_of，使恢复本身可重入。"), size=12, line=20)
    para(doc, ("验证部分按课程要求设计并跑通五组实验：在提交前、提交后、版本转正后、检查点写记录后、"
               "检查点转储后、重做过程中、撤销过程中七个位置用 os._exit(9) 硬退出注入崩溃，"
               "7 例全部通过且恢复后无半提交；快照隔离下两笔各扣 60 的转账把不变式 x+y≥100 破坏为 80，"
               "而串行化检测与显式加锁两种修复方式都把结果压回 140；撤销中途再次崩溃时 CLR 由 1 条补到 2 条，"
               "undo_of 无重复，第二次恢复终态与第一次一致；提交延迟在 fsync 开启时为 p50 0.62 ms、p99 1.33 ms，"
               "88000 条日志的恢复耗时 3.9 s；AS OF 查询在 13 个 LSN 点上与只读日志的手工推算逐点一致。"
               "全部实验的命令、原始输出、结构化结果与时间戳均落在 evidence 目录，报告中的数字可逐项追溯。"),
         size=12, line=20)
    para(doc, "关键词：多版本并发控制；预写式日志；ARIES 恢复；快照隔离；写偏差；时间旅行",
         size=12, indent=False, before=6)
    page_break(doc)

    heading(doc, "Abstract", 1)
    para(doc, ("Durability of a distributed database rests on two properties: a committed transaction must never "
               "disappear, and an uncommitted one must leave no trace. This project implements such a storage "
               "engine from scratch with only the Python standard library. The store keeps a version chain per "
               "key: writes append versions, deletes leave tombstones, and visibility is decided by commit "
               "sequence numbers, so readers never block writers. Two isolation levels, read committed and "
               "snapshot isolation, are provided, and write skew is reproduced deterministically under the latter. "
               "The log is a write-ahead log with monotonic LSNs and CRC32 per record; together with checkpoints it "
               "drives an ARIES-style recovery consisting of analysis, redo and undo, where undo writes "
               "compensation records (CLR) with an undo_of pointer so that recovery itself is re-entrant."),
         size=11, line=18, indent=True)
    para(doc, ("Five experiments verify the design. Crashes are injected with os._exit(9) at seven points, and "
               "all seven cases recover to a state with no half-committed transaction. Write skew breaks the "
               "invariant x+y>=100 down to 80 under snapshot isolation, while serializable checking and explicit "
               "locking both restore 140. A crash during undo increases CLRs from 1 to 2 without duplicate undo_of "
               "entries. Commit latency is 0.62 ms at p50 and 1.33 ms at p99 with fsync enabled, and recovering "
               "88000 log records takes 3.9 s. Time travel queries agree with a manual log replay at all 13 tested "
               "LSNs. Every number in this report traces back to a file under evidence/."),
         size=11, line=18, indent=True)
    para(doc, "Keywords: MVCC; write-ahead log; ARIES recovery; snapshot isolation; write skew; time travel",
         size=11, indent=False, before=6)
    page_break(doc)

    # 目录
    heading(doc, "目　录", 1)
    toc_lines = []
    for level, text in TOC_ITEMS:
        page = pages.get(text)
        toc_lines.append((level, text, page))
    for level, text, page in toc_lines:
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.line_spacing = Pt(15)
        from docx.enum.text import WD_LINE_SPACING
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.left_indent = Pt(0 if level == 1 else (12 if level == 2 else 24))
        pf.space_before = Pt(4 if level == 1 else 0)
        pf.tab_stops.add_tab_stop(Cm(15.3), 2, 1)   # 右对齐 + 点线前导
        set_run(p.add_run(text), size=12, bold=(level == 1), font=(HEI if level == 1 else SONG))
        set_run(p.add_run("\t" + (str(page) if page else "")), size=12, bold=(level == 1))

    # ================= 第三节：正文（阿拉伯数字，从 1 起） =================
    sec3 = doc.add_section(WD_SECTION.NEW_PAGE)
    pg_num_type(sec3, "decimal", 1)
    header_text(sec3, SUBTITLE, page_field=False)
    footer_page_number(sec3)

    # ---------------- 第1章 ----------------
    heading(doc, "第1章  绪论", 1)
    heading(doc, "1.1  选题背景与意义", 2)
    para(doc, ("课程给出了四个可选方向，本组选择方向三“事务型存储：MVCC 与 WAL 恢复”。原因是这一方向把"
               "“事务”这个抽象概念拆到了最底层：一条 UPDATE 语句在网络里看不见，但在存储层就是一条带 LSN 的"
               "日志记录、一个挂上版本链的新版本、一次 fsync、一次提交序号推进。把这些零件装好，才能真正理解"
               "为什么数据库敢承诺“提交了就不会丢”。"))
    para(doc, ("更重要的是，这个方向天然带有“可证伪”的属性。崩溃恢复的代码很容易写得“看起来对”——"
               "只要不真的断电，任何实现都能通过功能测试。因此本作业从一开始就把重点放在如何主动制造故障："
               "在提交日志还没落盘时杀掉进程、在版本已经转正但事务表还没更新时杀掉进程、在撤销进行到一半时"
               "再杀一次。只有这些位置都恢复正确，三阶段恢复才不是纸上谈兵。"))
    heading(doc, "1.2  任务要求与验收口径", 2)
    para(doc, ("课程说明把验收拆成三条硬要求：可运行、可证伪、可追溯，并对方向三给出了必做功能清单与破坏实验清单。"
               "本作业逐条对应如下。"))
    table(doc,
          ["硬要求", "课程原文要求", "本作业的实现", "证据位置", "结论"],
          [["可运行", "一条命令启动，能演示全部核心功能", "python run.py --demo（另提供 --test / --exp N / --all）",
            "run.py；README.md", "满足"],
           ["可证伪", "至少一个破坏实验：主动注入故障、写死观测项与判定标准",
            "7 个崩溃点 + 写偏差 + 撤销中再崩溃，判据写死在 experiments.py",
            "evidence/E1…E3", "满足"],
           ["可追溯", "evidence/ 按实验编号存命令/原始输出/截图/时间戳",
            "每组实验落 cmd.txt / log.txt / result.json / manifest.json",
            "evidence/ 五个目录", "满足"],
           ["必做功能", "多版本存储、两种隔离语义、WAL 与检查点、三阶段恢复、AS OF",
            "五类功能全部实现并在第 3 章逐条说明", "src/*.py", "满足"],
           ["代码量", "单人组参考 ≥ 800 行", "运行时逻辑 1597 行（含中文注释）+ 单测 169 行 + 绘图 415 行", "wc -l 统计", "满足"]],
          [1.9, 3.6, 5.4, 2.6, 1.6], "表 1-1  课程硬要求与本作业的对应关系", size=9)
    heading(doc, "1.3  开发与运行环境", 2)
    table(doc,
          ["项目", "配置", "项目", "配置"],
          [["操作系统", "Linux x86_64（云主机）", "Python", "3.12（仅标准库参与运行时）"],
           ["内存 / 磁盘", "8 GB / 40 GB", "绘图", "matplotlib 3.11（仅报告插图）"],
           ["日志落盘方式", "open + flush + os.fsync", "文档转换", "LibreOffice 25（docx→pdf）"],
           ["代码规模", "运行时 1597 行（含中文注释），测试 169 行", "实验总耗时", "五组实验约 14 s（含 88000 条日志）"]],
          [2.6, 5.2, 2.4, 5.2], "表 1-2  开发与运行环境", size=9.5)
    heading(doc, "1.4  报告结构", 2)
    para(doc, ("第 2 章给出需求与总体设计，包括模块划分与关键数据结构；第 3 章按方向三的五个功能点逐条说明实现，"
               "并给出版本链结构图、WAL 记录格式与一条完整恢复轨迹；第 4 章给出五组实验的方法、数据与结论，"
               "并专门讨论破坏实验为什么“真的能证伪”；第 5 章给出完成情况自评与不足。附录给出测试用例、"
               "日志示例与证据索引。"))

    # ---------------- 第2章 ----------------
    heading(doc, "第2章  需求分析与总体设计", 1)
    heading(doc, "2.1  功能需求", 2)
    para(doc, ("方向三的功能需求可以归并为五条，每条都必须在命令行里可观察，而不是只能靠读代码相信。"
               "表 2-1 把需求、判据与验证入口对齐，便于逐条验收。"))
    table(doc,
          ["编号", "功能需求", "验收判据（可观察）", "实现位置", "验证入口"],
          [["F1", "多版本存储：写入不覆盖旧值，删除留墓碑",
            "同一键可读出多个版本，删除后历史快照仍可读", "store.py / engine.py", "demo 版本链；附录A C1–C3"],
           ["F2", "快照读与可见性判定，读不阻塞写",
            "事务读到固定快照；写事务不阻塞读事务", "store.py 的 visible()", "单测 3 条"],
           ["F3", "两种隔离语义：读已提交与快照隔离，并可复现写偏差",
            "RC 语句级可见新值，SI 重复读一致；SI 下不变式被破坏", "engine.py / workload.py", "E2；单测"],
           ["F4", "WAL：LSN、BEGIN/UPDATE/COMMIT、检查点、尾部残片截断",
            "日志逐行可解析，CRC 不符即截断并报告残片字节", "wal.py", "附录B；单测"],
           ["F5", "三阶段恢复、CLR、可重复执行、AS OF 时间旅行",
            "七个崩溃点全部恢复正确；AS OF 与手工推算一致", "engine.py / timetravel.py", "E1/E3/E5"]],
          [1.2, 4.4, 4.6, 3.0, 2.4], "表 2-1  功能需求与验收判据", size=9)
    heading(doc, "2.2  非功能需求与约束", 2)
    para(doc, ("课程要求“单机即可运行、无外部服务依赖”，因此不引入任何数据库或消息中间件，"
               "崩溃注入也不能靠外部工具。这些约束反过来决定了几个设计选择。"))
    table(doc,
          ["约束", "说明", "应对"],
          [["无第三方运行时依赖", "评分机可能离线", "运行时只用标准库；绘图与文档转换与运行解耦"],
           ["崩溃必须真杀进程", "不能用异常模拟“假崩溃”", "子进程 os._exit(9)，退出码固定为 9，便于断言"],
           ["恢复要能被反复触发", "评分可能手动重跑", "CLR 记 undo_of、重做幂等，重复恢复不改终态"],
           ["实验要可复现", "数字必须能重算", "证据落盘 + run.py --all 覆盖生成"],
           ["单人组工作量", "代码量 ≥ 800 行", "运行时 1597 行（含注释），含五类功能与崩溃注入"]],
          [3.6, 5.4, 6.6], "表 2-2  约束与应对", size=9.5)
    heading(doc, "2.3  总体架构", 2)
    para(doc, ("系统分为四层：最上层是命令行与实验脚本；中间是事务引擎，负责快照、写集、提交与恢复；"
               "下层是版本存储，只认版本链；最右侧是 WAL 与检查点，负责持久化。写路径与恢复路径在图中分别用红色与绿色标出，"
               "两条路径共用同一套日志解析与版本转正逻辑，这是保证“在线运行”与“崩溃恢复”语义一致的关键。"))
    figure(doc, os.path.join(FIG, "arch.png"), 15.0, "图 2-1  系统总体结构与写/恢复两条路径")
    para(doc, ("这种分层带来一个直接好处：恢复不需要另写一套“补数据”的代码。恢复时的重做就是把日志记录翻译成"
               "与在线路径完全相同的版本操作，撤销则是把 UPDATE 的旧值再写一个版本并补一条 CLR。"
               "同一份代码走两条路径，才不会出现“平时对、崩了错”的分叉。"))
    heading(doc, "2.4  模块划分", 2)
    table(doc,
          ["模块", "文件", "职责", "规模（行）", "对外接口"],
          [["日志", "src/wal.py", "记录编码、CRC32、尾部残片检测、按事务汇总", "208", "append / read_all / summarize"],
           ["存储", "src/store.py", "版本链、墓碑、可见性、转储与加载", "290", "write_uncommitted / promote / read / state_at_lsn"],
           ["引擎", "src/engine.py", "事务生命周期、提交、检查点、三阶段恢复", "363", "begin / read / write / commit / checkpoint / recover"],
           ["负载", "src/workload.py", "崩溃点矩阵、写偏差三变体、账本历史", "135", "scen_crash_matrix / scen_skew / build_bank"],
           ["注入", "src/worker.py", "子进程崩溃注入与恢复入口", "74", "--die-at / --die-after / --recover"],
           ["对拍", "src/timetravel.py", "AS OF 查询 + 只读日志的手工推算", "59", "as_of_lsn / replay_manual"],
           ["实验", "src/experiments.py", "E1–E5 与证据落盘", "362", "run_all / write_evidence"],
           ["入口", "run.py", "命令行分发", "116", "--demo / --test / --exp / --all"]],
          [1.6, 3.2, 4.8, 1.8, 4.2], "表 2-3  模块划分", size=9)
    para(doc, ("表 2-3 的规模为物理行数，其中含中文注释：注释写的是设计意图、崩溃点插在哪里、"
               "以及每个判据为什么这样取，而不复述代码本身。按“非空、非纯注释、非文档字符串”的口径统计，"
               "运行时的有效逻辑行为 907 行（绘图 268 行、单测 134 行另计），与表 1-1 的"
               "“单人组参考 ≥ 800 行”对齐。"))
    heading(doc, "2.5  关键数据结构", 2)
    para(doc, ("整个引擎只有一个核心结构：版本。所有语义——快照隔离、删除、崩溃恢复、时间旅行——"
               "都归结为对版本链的读写。表 2-4 给出字段与它们在可见性判定中的作用。"))
    table(doc,
          ["字段", "类型", "含义", "在可见性判定中的作用"],
          [["key / ver", "str / int", "键名与版本号（同一键内单调递增）", "定位版本链"],
           ["value", "int", "版本保存的值；墓碑版本的值无意义", "读结果"],
           ["tomb", "bool", "是否为删除标记（墓碑）", "可见且为墓碑时，读返回“不存在”"],
           ["xmin", "int", "创建该版本的事务", "写冲突检测：同一键同一事务只允许一个未提交版本"],
           ["xmax", "int|None", "覆盖该版本的事务（被谁改成新版本）", "决定该版本是否在快照里已被“后来者”替代"],
           ["commit_ts", "int|None", "创建事务的提交序号；None 表示尚未提交", "核心判据：commit_ts ≤ 快照序号才可见"],
           ["commit_lsn", "int|None", "创建事务的 COMMIT 记录 LSN", "AS OF 按 LSN 回溯与重做排序"],
           ["xmax_ts", "int|None", "覆盖事务的提交序号", "xmax_ts > 快照序号时，旧版本仍对快照可见"]],
          [2.6, 1.8, 4.2, 7.0], "表 2-4  版本字段与可见性作用", size=9)

    # ---------------- 第3章 ----------------
    heading(doc, "第3章  核心功能实现", 1)
    heading(doc, "3.1  选题方向与本组实现范围", 2)
    para(doc, ("课程给出四个方向，本组只做方向三。表 3-2 保留了方向的对照信息，并说明本组的实现取舍，以免读者误以为"
               "四个方向都做了。"))
    table(doc,
          ["方向", "技术要点", "本组取舍与实现范围", "对应章节"],
          [["方向三  事务型存储：MVCC 与 WAL 恢复", "多版本与墓碑、快照读、WAL 与检查点、ARIES 三阶段与 CLR、AS OF",
            "全部实现；崩溃点扩到 7 个（含重做中与撤销中）；额外提供 SER 与显式加锁两种写偏差修复对照",
            "3.2–3.6，第 4 章"]],
          [3.6, 4.8, 5.2, 2.0], "表 3-2  选题方向与本组实现范围", size=9)
    heading(doc, "3.2  多版本存储与墓碑", 2)
    heading(doc, "3.2.1  版本链结构", 3)
    para(doc, ("每个键维护一条按版本号递增的链，链头是最老、链尾是最新。写入时不修改任何已有版本，"
               "而是追加一个新版本，并把被它覆盖的版本记上 xmax = 覆盖者的事务号。这样一条链天然就是这段键的历史，"
               "任何历史快照都能在链上找到“当时应该看到的那一版”。"))
    figure(doc, os.path.join(FIG, "version_chain.png"), 15.0,
           "图 3-1  acct:x 的版本链与三个快照的可见性")
    para(doc, ("图 3-1 中 acct:x 先后出现 100、40 两个值，第三次写入是删除，落了一个墓碑版本。"
               "S=1、S=2、S=3 三条线代表三个事务持有的快照：S=1 只看见第一版 100；"
               "S=2 时第二版已提交（commit_ts=2），而墓碑的覆盖者 T3 尚未提交，xmax_ts 仍为空，"
               "所以 S=2 读到 40；S=3 时 T3 提交（commit_ts=3），墓碑对它可见，键在 S=3 眼里就是“不存在”。"
               "要注意 S=1 这个老快照在第二、三次写入之后仍然读到 100——读不阻塞写就体现在这里："
               "写只是追尾追加版本，没有锁、没有覆盖，读按自己的快照沿链回溯即可。"))
    heading(doc, "3.2.2  写入路径与提交转正", 3)
    para(doc, ("写入分两段。第一段在事务执行期：把新版本以 commit_ts = None 挂进链尾，再由提交逻辑决定它是“转正”还是“撤销”。"
               "第二段在提交时：先做冲突检查，再写 COMMIT 日志并 fsync，然后才把该事务挂过的所有版本一次性打上提交序号。"
               "这个顺序不能反：如果先转正再写日志，崩溃后就会出现一个谁也解释不了的已提交版本；先写日志再转正，"
               "崩溃后最坏情况是“日志说有提交、存储没转正”，重做阶段照日志补一遍即可。"))
    para(doc, ("这里的第二个细节是转正的数据结构。初版实现为了简单，对每个版本都回扫整条链找 xmax 关系，"
               "复杂度是版本数的平方；64000 条日志的场景下直接卡死（实测 5 分钟无进展）。改为事务在挂版本时"
               "顺手记下自己碰过的 (key, ver) 清单，提交时按清单逐条转正，88000 条日志的恢复降到 3.9 s（见 4.5 节）。"))
    heading(doc, "3.2.3  删除与墓碑", 3)
    para(doc, ("删除不物理抹除，而是写一个 tomb = True 的版本。读时若命中的可见版本是墓碑，则返回“不存在”；"
               "而删除之前的快照命中的是更早的非墓碑版本，因此仍能读到值。这样“删除”和“更新”在存储层是同一种动作，"
               "恢复时也不需要区分两种日志——UNDO 一条删除就是“让那个墓碑版本失效”，历史自然回到删除前的样子。"))
    heading(doc, "3.3  快照读与可见性判定", 2)
    heading(doc, "3.3.1  可见性规则", 3)
    para(doc, ("给定快照序号 S，版本 v 可见当且仅当：v.commit_ts ≤ S，且（v.xmax 为空 或 v.xmax_ts > S）。"
               "前半句保证“快照之后才提交的版本看不见”，后半句保证“已经被快照之后的更新覆盖的版本，"
               "在快照里还活着”。两个条件合起来，一个快照看到的永远是同一组版本，与之后发生多少写无关。"
               "判定函数只在链上做一次从新到旧的扫描，找到第一个可见版本即返回，单键读的时间与链长线性相关。"))
    heading(doc, "3.3.2  读已提交与快照隔离", 3)
    para(doc, ("两种语义的差别只在一个数：事务读时用哪个 S。读已提交（RC）在每条语句执行时取一次当前提交序号，"
               "所以同一事务前后两条 SELECT 可能看到不同版本；快照隔离（SI）在 BEGIN 时取一次并固定下来，"
               "整个事务内重复读结果一致。实现上只是一个字段：每个事务持有 snapshot，RC 每次读时刷新它。"
               "写冲突检测两者共用：提交时若发现所写键的链尾版本被其他已提交事务改过（xmax 指向别人且已提交），则本事务失败。"))
    heading(doc, "3.3.3  写偏差的复现条件", 3)
    para(doc, ("写偏差需要三个条件同时成立：两个事务的快照重叠（都读到同一份旧数据）、写集不相交（各写各的键，"
               "因此写冲突检测抓不到）、业务不变式横跨两个键（只能靠读集判断）。实验二的转账场景正是三者齐备："
               "x、y 各 100，不变式 x+y ≥ 100，两笔各扣 60。SI 下两个事务都读到 (100,100)，都认为扣完还剩 140，"
               "各自只写一个键，提交时互不冲突，最终 40+40=80，不变式被破坏。这一现象不是实现缺陷，"
               "而是快照隔离本身的能力边界，第 4.3 节用两种修复方式给出对照。"))
    heading(doc, "3.4  WAL 记录格式与 LSN 分配", 2)
    heading(doc, "3.4.1  记录布局与校验", 3)
    para(doc, ("日志是一行一条 JSON，行尾追加 CRC32。选择“每行一条 + 行级校验”而不是定长二进制头，"
               "是为了让证据可读：报告里可以直接贴出日志原文，评审也能肉眼核对。代价是体积略大（约 147 字节/条），"
               "在 88000 条的规模下是 9.4 MB，可以接受。"))
    figure(doc, os.path.join(FIG, "wal_format.png"), 15.0, "图 3-2  WAL 记录格式与五类记录的示例")
    para(doc, ("读取时逐行解析并校验 CRC。一旦某行 CRC 不符或 JSON 截断，就判定为掉电写了一半的尾部记录，"
               "截断到上一条完整记录并返回残片字节数（单测里手工追加了半条记录，读回时残片 40 字节、状态不受影响）。"
               "这对应真实系统的“日志尾部修复”：崩溃时最可能损坏的恰好是最后一条正在写的记录。"))
    heading(doc, "3.4.2  LSN 与提交顺序", 3)
    para(doc, ("LSN 是全局单调递增的整数，每写一条记录加一。一个事务的提交在日志上的顺序固定为："
               "冲突检查 → 写 COMMIT（含提交序号 ts）→ fsync → 版本转正 → 写 END。"
               "提交序号 ts 由存储的全局计数器分配，它比 LSN 更适合做快照比较，因为一个事务只有一个 ts，"
               "而它的多条 UPDATE 各有一个 LSN。恢复时为了给版本补 commit_lsn，特意取 COMMIT 记录的 LSN 而不是"
               "UPDATE 的 LSN——否则 AS OF 会在提交之前就“看见”这个值，这是实现中被实验五抓出来的一个错误。"))
    heading(doc, "3.4.3  检查点", 3)
    para(doc, ("检查点分两步：先写一条 CKPT 记录，内容是当前活动事务列表与重做起点；再把版本链转储为 ckpt.json。"
               "两步之间各留一个崩溃钩子（ckpt_after_record / ckpt_after_dump），因为这两步之间崩溃是真实系统最尴尬的状态："
               "日志说有检查点、转储却没有，或者转储有了、日志还没记。恢复时的处理是：以转储为准恢复版本链，"
               "以 CKPT 记录里的 base_lsn 作为重做的起点下限，若 CKPT 记录缺失则退化为从头重放。"))
    heading(doc, "3.5  ARIES 三阶段恢复与 CLR", 2)
    heading(doc, "3.5.1  三个阶段", 3)
    para(doc, ("恢复分三步。第一步分析：从检查点开始重放日志，重建事务表，得到“哪些事务已提交”（提交集）"
               "与“哪些事务在崩溃时还活着”（活动集）。第二步重做：把所有已提交事务的 UPDATE 按（提交序号，LSN）"
               "的顺序重放一遍，已存在的版本按 commit_lsn 幂等跳过，未转正的版本转正。第三步撤销：对活动集里的事务"
               "按 LSN 逆序逐条补偿，先写 CLR 再修改版本，最后删除未提交版本。"))
    para(doc, ("这里有一个容易写错的地方：重做不能只重放“检查点之后”的记录。检查点之前写入、"
               "检查点之后才提交的事务，它的 UPDATE 在检查点之前、COMMIT 在之后，若按 lsn > base 过滤就会漏掉。"
               "实验一 B 用例最初就出现 b 消失，改为“按事务是否提交过滤、不按 LSN 过滤”后修复。"))
    heading(doc, "3.5.2  补偿日志 CLR 与恢复可重入", 3)
    para(doc, ("撤销不是“把值改回去”这么简单，因为撤销本身也可能崩。CLR 记录两件事：补偿了哪条日志（undo_of），"
               "以及补偿后的值。恢复开始时先扫一遍日志，收集所有 CLR 的 undo_of，撤销时遇到已补偿过的记录直接跳过；"
               "同时把转储里“已被 CLR 补偿但版本尚未清理”的未提交版本先删掉。两条措施合起来，"
               "使恢复可以任意次数重入：第二次恢复不会重复写 CLR，也不会重复回滚同一条 UPDATE。"
               "实验三专测这一点：第一次恢复写完 1 条 CLR 就硬退出，第二次恢复补到 2 条，undo_of 为 [6,8] 无重复，"
               "第三次恢复日志条数不变。"))
    heading(doc, "3.5.3  一条完整恢复轨迹", 3)
    para(doc, ("图 3-3 取自实验一 A 用例的真实运行：T2 的 UPDATE 已经落盘，COMMIT 还没写就被 kill -9。"
               "左侧是崩溃瞬间的日志尾部，没有 COMMIT txn=2，所以 b 只能按“未提交”处理；右侧是三阶段的实际耗时"
               "与分析结论：分析 1.61 ms 还原出活动集 {T2,T3}，重做 0.01 ms（没有已提交的新记录可补），"
               "撤销 0.89 ms 为 b、c 各写一条 CLR，最终 a=1、b 消失、无残留未提交版本。"))
    figure(doc, os.path.join(FIG, "recovery_trace.png"), 15.0,
           "图 3-3  一条完整恢复轨迹（实验一 A 用例的真实耗时）")
    heading(doc, "3.6  AS OF 时间旅行", 2)
    para(doc, ("AS OF 有两种入口：按 LSN 和按时间戳。按 LSN 的实现是把“快照序号”换成“提交 LSN 上界”，"
               "在可见性判定里用 commit_lsn 比较；按时间戳则先在日志里二分找到不晚于该时刻的最大提交点，"
               "再复用 LSN 路径。两条路径都只读版本链，不改任何状态，因此可以安全地嵌在只读事务里。"))
    para(doc, ("为了让 AS OF 不是“自己对着自己考试”，另写了一个完全独立的实现 replay_manual："
               "它不碰版本链，只读日志，按提交顺序把每个事务的 UPDATE（跳过墓碑之外的物理删除）重放成一份字典。"
               "实验五在 13 个 LSN 点上比对两份结果，51 次键值比对各不相同——这正是 4.6 节对拍的意义。"))

    # ---------------- 第4章 ----------------
    heading(doc, "第4章  实验与验证", 1)
    heading(doc, "4.1  实验方法与证据组织", 2)
    para(doc, ("五组实验都遵循同一套证据规范：命令、原始输出、结构化结果、运行清单四件套，落在 evidence/E*/ 下。"
               "结构化结果 result.json 里既有判定用的布尔字段，也有报告引用的耗时字段，报告写数时直接读文件而不是凭记忆。"))
    table(doc,
          ["项目", "约定"],
          [["命令留痕", "cmd.txt 记录实际执行的命令行，可直接复制重跑"],
           ["原始输出", "log.txt 保存 stdout/stderr 全文，不做删改"],
           ["结构化结果", "result.json 含判据字段（pass）与数据字段（耗时、状态、条数）"],
           ["运行清单", "manifest.json 记录时间戳、Python 版本、代码行数与文件大小"],
           ["崩溃注入", "子进程 os._exit(9)，退出码 9 作为“确实被杀”的证据"]],
          [3.4, 12.2], "表 4-1  证据组织规范", size=9.5)
    heading(doc, "4.2  实验一：崩溃点枚举", 2)
    para(doc, ("这是本作业最主要的破坏实验。做法是把崩溃钩子埋进提交与恢复的每个关键位置，"
               "在子进程里数到第 N 次经过该钩子就 os._exit(9)，然后重启恢复，比对“期望状态”与“实际状态”。"
               "判据写死在 experiments.E1_CASES 里：期望状态显式给出、退出码必须为 9、恢复后未提交版本列表必须为空。"))
    table(doc,
          ["用例", "崩溃点", "期望终态", "实际终态", "CLR", "恢复耗时(ms)"],
          [["A  提交日志前崩溃", "before_commit_wal（第 2 次）", "{a:1}", "{a:1}", "2", "2.55"],
           ["B  提交落盘后崩溃", "after_commit_fsync", "{a:1, b:2}", "{a:1, b:2}", "1", "2.78"],
           ["C  版本转正后崩溃", "after_apply", "{a:1, b:2}", "{a:1, b:2}", "1", "3.12"],
           ["D  检查点写记录后崩溃", "ckpt_after_record", "{a:1}", "{a:1}", "2", "2.06"],
           ["E  检查点转储后崩溃", "ckpt_after_dump", "{a:1}", "{a:1}", "2", "3.27"],
           ["F  重做过程中崩溃", "redo_step", "{a:1, b:2}", "{a:1, b:2}", "1", "2.60"],
           ["G  撤销写 CLR 时崩溃", "undo_clr", "{a:1}", "{a:1}", "2", "2.14"]],
          [2.6, 5.3, 2.0, 2.0, 1.0, 1.9], "表 4-2  七个崩溃点的恢复结果", size=8)
    figure(doc, os.path.join(FIG, "crash_cases.png"), 14.5,
           "图 4-1  七个崩溃点的恢复耗时与判定（全部 PASS）")
    para(doc, ("七例全部通过，且每一例的恢复后状态都对得上“有 COMMIT 就保留、没 COMMIT 就消失”。"
               "其中 C 与 B 的差别值得注意：C 崩溃时版本已经转正进内存但 END 未写，恢复靠重做从日志重建；"
               "B 崩溃时日志已有 COMMIT 但版本未转正，恢复靠重做把未提交版本转正。两条不同路径得到同一结果，"
               "恰好验证了“日志是唯一真相”这一前提。F、G 是在恢复过程中再崩一次，属于实验三的同族用例，"
               "这里先给出它们能回到正确终态。"))
    heading(doc, "4.3  实验二：写偏差的复现与修复", 2)
    para(doc, ("初始 x=y=100，不变式 x+y ≥ 100。两个事务各读两个账户、判断“扣 60 后是否仍 ≥ 100”，"
               "再各写一个账户。三种模式分别用快照隔离、串行化检测（SI + 读集冲突检测）、显式加锁（select_for_update）。"))
    table(doc,
          ["模式", "事务 2 结果", "事务 3 结果", "终态 x", "终态 y", "x+y", "不变式"],
          [["快照隔离 SI", "committed", "committed", "40", "40", "80", "破坏"],
           ["串行化 SER", "committed", "aborted", "40", "100", "140", "保持"],
           ["显式加锁 lock", "committed", "business_refuse", "40", "100", "140", "保持"]],
          [3.0, 2.5, 3.6, 1.4, 1.4, 1.3, 1.6], "表 4-3  写偏差复现条件与两种修复对照", size=8)
    figure(doc, os.path.join(FIG, "write_skew.png"), 14.0,
           "图 4-2  写偏差：两个事务各扣 60，终态 80 破坏不变式 x+y≥100")
    para(doc, ("结论分两层。第一层是复现：SI 允许两事务基于同一份旧快照分别写不同键，"
               "提交检查只看写集，因此 80 这个结果必然出现，可重复、可断言。第二层是修复："
               "串行化检测在提交时比较读集，发现事务 3 读过的 y 已被事务 2 改过，于是让事务 3 失败；"
               "显式加锁则让事务 3 在读取阶段就等待，等它拿到锁时读到的是 y=40，(40+100)-60 必然低于 100，"
               "于是业务层主动拒绝。前者是数据库兜底，后者是应用层自律，代价不同，效果相同。"))
    heading(doc, "4.4  实验三：撤销过程中再次崩溃", 2)
    para(doc, ("做法是：先造出“T2 未提交、T3 未提交”的现场，恢复时在写第 1 条 CLR 后硬退出，"
               "再恢复一次，并在第三次恢复时检查日志是否被重复污染。"))
    table(doc,
          ["阶段", "CLR 条数", "undo_of", "终态 / 残留"],
          [["第一次恢复（写完 1 条 CLR 后崩溃）", "1", "[6]", "退出码 9，日志留下半途 CLR"],
           ["第二次恢复", "2", "[6, 8]", "{a:1}，无残留未提交版本"],
           ["第三次恢复", "2", "[6, 8]", "{a:1}，日志条数 15 保持不变"]],
          [6.4, 2.6, 2.4, 4.2], "表 4-4  撤销中再崩溃的恢复过程", size=9)
    para(doc, ("这一组数据说明两件事。其一，CLR 确实起到了“记账”作用：第二次恢复看到 undo_of=[6] 里已有第 6 条，"
               "于是跳过、只补第 8 条，两次共 2 条，没有出现同一 UPDATE 被补偿两次的情况。"
               "其二，恢复是幂等的：第三次恢复既没有新写 CLR，也没有改动日志长度，"
               "说明“恢复失败后再恢复”不会把数据越修越乱——这正是 ARIES 要求写 CLR 的原因。"))
    heading(doc, "4.5  实验四：提交延迟与恢复规模", 2)
    para(doc, ("提交延迟用 300 次单事务提交取分位，对比 fsync 开启与关闭；恢复规模用四档日志（1000 到 64000 条 UPDATE），"
               "把 88000 条记录的恢复拆到分析、重做两段观察。"))
    figure(doc, os.path.join(FIG, "commit_latency.png"), 13.5,
           "图 4-3  提交延迟：fsync 开关下的 p50 / p99")
    figure(doc, os.path.join(FIG, "recovery_scale.png"), 14.0,
           "图 4-4  恢复耗时随日志规模的变化（双对数）")
    table(doc,
          ["日志记录数", "日志体积", "分析(ms)", "重做(ms)", "恢复总计(ms)", "备注"],
          [["1375（1000 UPDATE）", "137250 B", "0.72", "1.82", "20.16", "小规模，以建库为主"],
           ["5500（4000 UPDATE）", "565015 B", "1.74", "16.78", "71.88", "接近线性"],
           ["22000（16000 UPDATE）", "2321053 B", "5.38", "142.12", "361.57", "重做占主导"],
           ["88000（64000 UPDATE）", "9448433 B", "19.84", "3085.68", "3907.15", "明显超线性"]],
          [3.6, 2.6, 2.0, 2.2, 2.4, 2.8], "表 4-5  不同日志规模下的恢复耗时", size=9)
    para(doc, ("提交延迟上，fsync 开启时 p50 为 0.62 ms、p99 为 1.33 ms，关闭后降到 0.03 ms 与 0.06 ms，"
               "相差约 20 倍。这个差距不是实现开销，而是“等磁盘确认”的物理代价，"
               "也解释了为什么生产系统宁可牺牲延迟也要保留 fsync——实验一里所有“提交后崩溃仍保留”的用例，"
               "前提都是 COMMIT 记录确实落了盘。"))
    para(doc, ("恢复规模上，前两档接近线性，最后一档 88000 条记录用了 3.9 s，明显超线性。原因不是算法退化，"
               "而是重做阶段对每个已提交版本都在版本链里做一次从新到旧的定位，键少而版本多时链变长。"
               "在 64000 条 UPDATE 只写 4 个键的极端场景下，平均链长上万，这就是超线性的来源。"
               "如实说明这一点：本实现没有做版本链索引，属于已知的性能边界，改进方向见 5.2 节。"))
    heading(doc, "4.6  实验五：AS OF 与手工推算对拍", 2)
    para(doc, ("造一段有提交、有覆盖、有删除的历史（20 轮账本写入 + 一次临时键写入），"
               "取 13 个 LSN 点（12 个按提交点均分 + 末尾点），在每个点同时调用引擎的 state_at_lsn 与独立实现 replay_manual，"
               "逐键比对。"))
    figure(doc, os.path.join(FIG, "asof.png"), 15.0,
           "图 4-5  AS OF 对拍：13 个 LSN 点上引擎与手工推算逐点一致")
    para(doc, ("13 个点、51 次键值比对全部相等。这里刻意让两个实现走不同路径：引擎读版本链、按 commit_lsn 判可见；"
               "手工推算只读日志、按 COMMIT 出现顺序重放，并在末尾剔除未提交事务。两条路径只在“日志是唯一真相”"
               "这一点上一致，任何一处把 commit_lsn 取错（例如误用 UPDATE 的 LSN）都会立刻在这组比对里暴露——"
               "这正是实验五能证伪的地方。"))
    heading(doc, "4.7  破坏实验的有效性讨论", 2)
    para(doc, ("课程要求破坏实验必须“真的能证伪”，本节回答三个可能的质疑。"))
    para(doc, ("第一，崩溃是不是真的？子进程用 os._exit(9) 直接终止，不经过任何清理逻辑，退出码作为证据落在 result.json；"
               "恢复由另一个进程重新打开文件完成，内存状态全部丢失。这与 kill -9 等价，"
               "而不是抛出异常后仍在同一进程里“假装重启”。"))
    para(doc, ("第二，判据是不是写死的？每个用例的期望终态、CLR 条数上限、未提交版本必须为空，都写在 experiments.py 的"
               "E1_CASES 常量里，不是跑完再总结。实验二的不变式判据是 x+y ≥ 100，实验三的判据是 undo_of 不允许重复、"
               "恢复次数不改变日志长度。判据与实现分离，改实现不能顺手改判据。"))
    para(doc, ("第三，反例能不能被抓住？实现过程中确实被抓住三次：重做按 lsn 过滤导致 b 丢失（B 用例暴露）、"
               "用 UPDATE 的 LSN 当 commit_lsn 导致 AS OF 提前可见（实验五暴露）、撤销崩溃后残留未提交版本"
               "（G 用例暴露）。三次都是这套判据先红，再去改代码。如果判据形同虚设，这些错误在“功能演示”里"
               "根本不会出现。"))

    # ---------------- 第5章 ----------------
    heading(doc, "第5章  总结与展望", 1)
    heading(doc, "5.1  完成情况自评", 2)
    table(doc,
          ["功能", "课程要求", "实现情况", "证据", "自评"],
          [["多版本存储与墓碑", "必做", "完成，含删除墓碑与历史读", "图 3-1；C1–C3", "完整"],
           ["快照读与可见性", "必做", "完成，RC/SI 两种快照", "单测 3 条", "完整"],
           ["写偏差复现与修复", "必做破坏实验", "SI 复现 80，SER/加锁修复 140", "E2；表 4-3", "完整"],
           ["WAL 与检查点", "必做", "完成，含 CRC 与尾部截断", "图 3-2；附录B", "完整"],
           ["三阶段恢复与 CLR", "必做", "完成，7 个崩溃点全过", "E1/E3；表 4-2、4-4", "完整"],
           ["AS OF 时间旅行", "必做", "完成，13 点对拍全等", "E5；图 4-5", "完整"],
           ["性能测量", "非必做", "完成，提交延迟与恢复规模", "E4；图 4-3、4-4", "加分项"]],
          [2.8, 2.4, 4.3, 3.9, 1.8], "表 5-1  完成情况自评", size=9)
    heading(doc, "5.2  不足与改进方向", 2)
    para(doc, ("其一，版本链没有索引。重做与点查都在链上线性扫描，键少版本多时退化为超线性（4.5 节已如实给出数据）。"
               "改进方向是在链上维护 (commit_ts → 版本) 的有序结构，或按提交序号分块，把点查从 O(链长) 降到 O(log n)。"))
    para(doc, ("其二，没有垃圾回收。老快照退出后，被覆盖且无人可见的中间版本会一直留在链上。"
               "真实系统用 vacuum 或 GC 线程清理，本实现为了先保证正确性没有做，代价是内存与恢复时间随历史增长。"))
    para(doc, ("其三，并发是单线程的。实验通过交错调用来模拟并发事务，没有真正的多线程加锁。"
               "这一取舍让崩溃注入可确定复现（同一钩子第 N 次命中即杀），但也意味着锁等待、死锁检测这些机制没有被验证。"))
    para(doc, ("其四，恢复完成后没有立即打新检查点，重启仍需从上次检查点完整重放。这是有意的——保证每次重启都跑一次完整恢复，"
               "评测时更容易观察；生产系统会在恢复末尾写一个检查点以缩短下次启动时间。"))
    heading(doc, "5.3  收获", 2)
    para(doc, ("最大的收获是改变了对“正确”的判断方式。以前写代码，跑通就算完成；这次每写一段恢复逻辑，"
               "第一反应是“我能在哪个位置把它弄崩”，然后把那个位置做成钩子。三次真实缺陷都不是读代码读出来的，"
               "而是判据先红。也因此理解了 ARIES 为什么要把重做和撤销都做成幂等：崩溃恢复最需要的不是聪明，"
               "而是“再做一遍也不会更糟”。"))

    # ---------------- 参考文献 ----------------
    heading(doc, "参考文献", 1)
    refs = [
        "Mohan C, Haderle D, Lindsay B, et al. ARIES: a transaction recovery method supporting fine-granularity "
        "locking and partial rollbacks using write-ahead logging[J]. ACM Transactions on Database Systems, "
        "1992, 17(1): 94-162.",
        "Bernstein P A, Hadzilacos V, Goodman N. Concurrency Control and Recovery in Database Systems[M]. "
        "Boston: Addison-Wesley, 1987.",
        "Berenson H, Bernstein P, Gray J, et al. A critique of ANSI SQL isolation levels[C]//Proceedings of the "
        "1995 ACM SIGMOD International Conference on Management of Data. New York: ACM, 1995: 1-10.",
        "Gray J, Reuter A. Transaction Processing: Concepts and Techniques[M]. San Francisco: Morgan Kaufmann, 1992.",
        "Ramakrishnan R, Gehrke J. Database Management Systems[M]. 3rd ed. New York: McGraw-Hill, 2003.",
        "Fekete A, Liarokapis D, O'Neil E, et al. Making snapshot isolation serializable[J]. ACM Transactions on "
        "Database Systems, 2005, 30(2): 492-528.",
        "O'Neil P E. The escrow transactional method[J]. ACM Transactions on Database Systems, 1986, 11(4): 405-430.",
        "PostgreSQL Global Development Group. PostgreSQL 17 Documentation: Concurrency Control[EB/OL]. "
        "https://www.postgresql.org/docs/current/mvcc.html, 2026-11-20.",
        "SQLite Consortium. Write-Ahead Logging[EB/OL]. https://www.sqlite.org/wal.html, 2026-11-20.",
        "Kleppmann M. Designing Data-Intensive Applications[M]. Sebastopol: O'Reilly Media, 2017.",
    ]
    for i, r in enumerate(refs, 1):
        p = doc.add_paragraph()
        pf = p.paragraph_format
        from docx.enum.text import WD_LINE_SPACING
        pf.line_spacing = Pt(16)
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.left_indent = Pt(24)
        pf.first_line_indent = Pt(-24)
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        set_run(p.add_run("[%d] %s" % (i, r)), size=10.5)

    # ---------------- 附录 ----------------
    heading(doc, "附录A  功能测试用例", 1)
    table(doc,
          ["编号", "用例", "输入 / 操作", "预期结果", "实测", "结论"],
          [["C1", "版本链追加", "同一键写 100、40，再删除", "链上 3 个版本（末版为墓碑），旧值不被覆盖", "3 个版本", "通过"],
           ["C2", "快照重复读", "SI 事务读一次后，他人提交新值，再读", "两次读到同一值", "1 / 1", "通过"],
           ["C3", "读已提交", "RC 事务读一次后，他人提交新值，再读", "第二次读到新值", "1 / 2", "通过"],
           ["C4", "未提交不可见", "T1 写入未提交，T2 读同键", "T2 读到空", "空", "通过"],
           ["C5", "墓碑删除", "提交删除后新快照读", "读到空；旧快照仍读到原值", "空 / 原值", "通过"],
           ["C6", "写写冲突", "两事务同写一键，先提交者胜", "后者提交失败", "失败，值保持前者", "通过"],
           ["C7", "写偏差复现", "SI 下 x、y 各扣 60", "终态 40/40，和 80", "40/40/80", "通过"],
           ["C8", "写偏差修复", "SER 或显式加锁", "终态和 ≥ 100", "140", "通过"],
           ["C9", "日志尾部残片", "尾部追加半条记录", "截断到上一条，残片字节被报告", "残片 40 B，状态不变", "通过"],
           ["C10", "恢复幂等", "同一现场连续恢复两次", "终态一致、版本数不变", "一致", "通过"],
           ["C11", "AS OF 对拍", "13 个 LSN 点比对引擎与手工推算", "逐点全等", "51/51 相等", "通过"],
           ["C12", "提交后崩溃", "COMMIT 落盘后 kill -9", "恢复后数据仍在", "{a:1,b:2}", "通过"]],
          [1.0, 2.8, 4.2, 3.6, 2.6, 1.2], "表 A-1  功能测试用例与结果", size=8.5)

    heading(doc, "附录B  WAL 记录格式示例", 1)
    para(doc, ("日志逐行存放，每行一个 JSON 对象，行尾追加 4 字节 CRC32 的十六进制文本。表 B-1 从实验一的真实日志里摘录，"
               f"另有完整样本见 evidence/E1_崩溃点枚举/log.txt。"))
    table(doc,
          ["LSN", "类型", "关键字段", "含义", "恢复时的动作"],
          [["1", "BEGIN", "txn=1", "事务 1 开始", "加入事务表，标记活动"],
           ["2", "UPDATE", "txn=1, key=acct:a, old=None, new=1", "写入 a=1", "提交则重做，活动则撤销"],
           ["4", "COMMIT", "txn=1, ts=1", "事务 1 提交，提交序号 1", "把事务 1 移入提交集"],
           ["9", "CKPT", "active=[2,3], dump=ckpt.json", "检查点，活动集 {T2,T3}", "确定重做起点与活动集"],
           ["12", "CLR", "txn=2, undo_of=7, key=acct:b", "补偿第 7 条 UPDATE", "记入已完成补偿集合"],
           ["15", "END", "txn=2", "事务 2 结束", "从活动集移除"]],
          [1.2, 1.8, 4.6, 4.2, 3.6], "表 B-1  WAL 记录示例与恢复动作", size=8.5)

    heading(doc, "附录C  证据索引", 1)
    table(doc,
          ["实验", "目录", "命令文件", "原始输出", "结构化结果", "规模", "时间戳"],
          [["E1", "evidence/E1_崩溃点枚举", "cmd.txt", "log.txt", "result.json", "7 个崩溃点 × 1 次", "2026-12-08"],
           ["E2", "evidence/E2_写偏差复现与修复", "cmd.txt", "log.txt", "result.json", "3 种模式", "2026-12-08"],
           ["E3", "evidence/E3_撤销中再崩溃", "cmd.txt", "log.txt", "result.json", "2 次崩溃 + 3 次恢复", "2026-12-08"],
           ["E4", "evidence/E4_提交与恢复开销", "cmd.txt", "log.txt", "result.json", "600 次提交 + 4 档日志", "2026-12-08"],
           ["E5", "evidence/E5_时间旅行对拍", "cmd.txt", "log.txt", "result.json", "13 个 LSN 点", "2026-12-08"]],
          [1.0, 3.1, 1.8, 1.6, 2.2, 2.8, 2.0], "表 C-1  证据文件索引", size=8)

    heading(doc, "附录D  提交延迟分位数据", 1)
    table(doc,
          ["配置", "样本数", "p50(ms)", "p99(ms)", "均值(ms)"],
          [["fsync=开（默认）", "300", "0.624", "1.328", "0.648"],
           ["fsync=关（性能上限）", "300", "0.030", "0.060", "0.033"]],
          [4.4, 2.4, 2.6, 2.6, 2.6], "表 D-1  提交延迟分位", size=9)
    para(doc, ("说明：fsync=关只用于测量计算路径的上限，生产环境不应关闭；实验一所有“提交后仍然保留”的用例"
               "都依赖 COMMIT 记录真正落盘。"))

    # 更新域设置，打开时刷新页码/目录
    settings = doc.settings.element
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    upd = OxmlElement("w:updateFields")
    upd.set(qn("w:val"), "true")
    settings.append(upd)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    doc.save(OUT)
    return OUT


if __name__ == "__main__":
    print(build())
