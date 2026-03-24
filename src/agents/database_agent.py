"""
知识库管理员 (Database Agent)
职责：
1. 将结构化数据存入 SQLite（轻量级，快速查询）
2. 将全文和片段存入 Elasticsearch（全文检索）
3. 将数据存入 Neo4j 构建知识图谱（材料-方法-性能关系）
4. 保存图表和溯源信息（原文片段+截图）
"""
import json
from pathlib import Path
from typing import Optional, Dict, Any, List
from datetime import datetime
from crewai import Agent, Task, Crew
from crewai.tools import BaseTool
from pydantic import Field
from loguru import logger
import sqlite3
from aiosqlite import connect as aiosqlite_connect

from src.config.settings import settings
from src.models.data_models import PaperExtraction
from src.utils.logger import Timer
from src.utils.llm_factory import create_reasoning_llm
from src.utils.structured_export import (
    STRUCTURED_FIELDS,
    build_flattened_record_from_paper_data,
    export_structured_dataset,
)


# ─── Schema 迁移 ─────────────────────────────────────────────

def _migrate_papers_schema(cursor):
    """为旧数据库添加新 schema 缺失的列（幂等迁移）"""
    # 获取当前 papers 表的所有列
    cursor.execute("PRAGMA table_info(papers)")
    existing_cols = {row[1] for row in cursor.fetchall()}

    migrations = {
        "year": "ALTER TABLE papers ADD COLUMN year INTEGER",
        "paper_id": "ALTER TABLE papers ADD COLUMN paper_id TEXT",
        "extraction_status": "ALTER TABLE papers ADD COLUMN extraction_status TEXT",
        "overall_confidence": "ALTER TABLE papers ADD COLUMN overall_confidence REAL",
        "conflict_count": "ALTER TABLE papers ADD COLUMN conflict_count INTEGER",
        "pmid": "ALTER TABLE papers ADD COLUMN pmid TEXT",
        "created_at": "ALTER TABLE papers ADD COLUMN created_at TEXT",
        "updated_at": "ALTER TABLE papers ADD COLUMN updated_at TEXT",
        "source_url": "ALTER TABLE papers ADD COLUMN source_url TEXT",
        "pdf_path": "ALTER TABLE papers ADD COLUMN pdf_path TEXT",
    }

    for col, sql in migrations.items():
        if col not in existing_cols:
            try:
                cursor.execute(sql)
                logger.info(f"[DB Migration] 添加列 {col} 到 papers 表 ✓")
            except Exception as e:
                # 列可能已存在（竞态条件），忽略
                if "duplicate column" not in str(e).lower():
                    logger.warning(f"[DB Migration] 列 {col} 添加失败: {e}")


# ─── SQLite 数据库操作 ────────────────────────────────────────

def _migrate_structured_records_schema(cursor):
    cursor.execute("PRAGMA table_info(structured_records)")
    existing_cols = {row[1] for row in cursor.fetchall()}
    migrations = {
        "run_id": "ALTER TABLE structured_records ADD COLUMN run_id TEXT",
        "schema_version": "ALTER TABLE structured_records ADD COLUMN schema_version TEXT",
        "field_status_summary": "ALTER TABLE structured_records ADD COLUMN field_status_summary TEXT",
        "review_state": "ALTER TABLE structured_records ADD COLUMN review_state TEXT",
        "evidence_count": "ALTER TABLE structured_records ADD COLUMN evidence_count INTEGER",
    }

    for col, sql in migrations.items():
        if col not in existing_cols:
            try:
                cursor.execute(sql)
            except Exception as e:
                if "duplicate column" not in str(e).lower():
                    logger.warning(f"[DB Migration] structured_records.{col} 娣诲姞澶辫触: {e}")


def _migrate_kinetics_data_schema(cursor):
    cursor.execute("PRAGMA table_info(kinetics_data)")
    existing_cols = {row[1] for row in cursor.fetchall()}
    migrations = {
        "assay_method": "ALTER TABLE kinetics_data ADD COLUMN assay_method TEXT",
    }

    for col, sql in migrations.items():
        if col not in existing_cols:
            try:
                cursor.execute(sql)
            except Exception as e:
                if "duplicate column" not in str(e).lower():
                    logger.warning(f"[DB Migration] kinetics_data.{col} add failed: {e}")


def get_sqlite_conn():
    """获取SQLite连接"""
    db_path = Path(settings.sqlite_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(str(db_path))


def init_sqlite_tables():
    """初始化SQLite表结构（含 schema 迁移）"""
    conn = get_sqlite_conn()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS papers (
            paper_id TEXT PRIMARY KEY,
            title TEXT,
            authors TEXT,
            year INTEGER,
            journal TEXT,
            doi TEXT UNIQUE,
            pmid TEXT,
            abstract TEXT,
            pdf_path TEXT,
            source_url TEXT,
            extraction_status TEXT,
            overall_confidence REAL,
            conflict_count INTEGER,
            created_at TEXT,
            updated_at TEXT
        )
    """)

    # ── Schema 迁移：修复旧数据库缺失的列 ──
    _migrate_papers_schema(cursor)
    conn.commit()
    # 注意：不 close() —— caller 可能继续复用连接

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS nanozyme_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            paper_id TEXT,
            nanozyme_type TEXT,
            composition TEXT,
            size_nm REAL,
            size_range TEXT,
            morphology TEXT,
            surface_modification TEXT,
            crystal_structure TEXT,
            FOREIGN KEY (paper_id) REFERENCES papers(paper_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS synthesis_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            paper_id TEXT,
            method TEXT,
            precursors TEXT,
            temperature_celsius REAL,
            reaction_time_h REAL,
            solvent TEXT,
            additional_conditions TEXT,
            FOREIGN KEY (paper_id) REFERENCES papers(paper_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS kinetics_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            paper_id TEXT,
            substrate TEXT,
            assay_method TEXT,
            km_mM REAL,
            vmax_uM_s REAL,
            kcat_s REAL,
            optimal_ph REAL,
            optimal_temp_celsius REAL,
            enzyme_mimicking TEXT,
            source TEXT,
            conflict_status TEXT,
            conflict_note TEXT,
            FOREIGN KEY (paper_id) REFERENCES papers(paper_id)
        )
    """)
    _migrate_kinetics_data_schema(cursor)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS application_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            paper_id TEXT,
            application_field TEXT,
            detection_target TEXT,
            lod_nM REAL,
            linear_range TEXT,
            sample_matrix TEXT,
            in_vivo_vitro TEXT,
            FOREIGN KEY (paper_id) REFERENCES papers(paper_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS figures_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            paper_id TEXT,
            figure_id TEXT,
            figure_type TEXT,
            caption TEXT,
            image_path TEXT,
            extracted_data TEXT,
            analysis_notes TEXT,
            FOREIGN KEY (paper_id) REFERENCES papers(paper_id)
        )
    """)

    # 创建索引
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS structured_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            paper_id TEXT NOT NULL,
            title TEXT,
            authors TEXT,
            year INTEGER,
            journal TEXT,
            doi TEXT,
            pmid TEXT,
            abstract TEXT,
            pdf_path TEXT,
            source_url TEXT,
            extraction_status TEXT,
            overall_confidence REAL,
            conflict_count INTEGER,
            nanozyme_type TEXT,
            composition TEXT,
            size_nm REAL,
            morphology TEXT,
            synthesis_method TEXT,
            synthesis_temperature_celsius REAL,
            substrates TEXT,
            enzyme_mimicking TEXT,
            kinetics_count INTEGER,
            application_field TEXT,
            detection_target TEXT,
            figures_count INTEGER,
            run_id TEXT,
            schema_version TEXT,
            field_status_summary TEXT,
            review_state TEXT,
            evidence_count INTEGER,
            recorded_at TEXT NOT NULL
        )
    """)
    _migrate_structured_records_schema(cursor)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS canonical_documents (
            run_id TEXT PRIMARY KEY,
            paper_id TEXT NOT NULL,
            schema_version TEXT NOT NULL,
            document_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS review_tasks (
            review_task_id TEXT PRIMARY KEY,
            paper_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            field_path TEXT NOT NULL,
            field_name TEXT NOT NULL,
            proposed_value TEXT,
            proposed_status TEXT,
            evidence_ids TEXT,
            issues_json TEXT,
            state TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS review_decisions (
            decision_id TEXT PRIMARY KEY,
            review_task_id TEXT NOT NULL,
            reviewer TEXT,
            decision TEXT NOT NULL,
            final_value TEXT,
            final_status TEXT,
            note TEXT,
            created_at TEXT NOT NULL
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_papers_doi ON papers(doi)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_papers_year ON papers(year)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kinetics_paper ON kinetics_data(paper_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_nanozyme_type ON nanozyme_data(nanozyme_type)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_structured_records_paper ON structured_records(paper_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_structured_records_time ON structured_records(recorded_at)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_canonical_documents_paper ON canonical_documents(paper_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_review_tasks_state ON review_tasks(state)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_review_tasks_paper ON review_tasks(paper_id)")

    conn.commit()
    conn.close()
    logger.info("SQLite tables initialized")


# ─── 工具定义 ──────────────────────────────────────────────────

class SQLiteSaveTool(BaseTool):
    """保存数据到SQLite"""
    name: str = "save_to_sqlite"
    description: str = "将完整的纳米酶文献提取数据保存到SQLite数据库。"

    def _run(self, paper_data: dict) -> str:
        try:
            init_sqlite_tables()
            conn = get_sqlite_conn()
            cursor = conn.cursor()

            paper_id = paper_data.get("paper_id")
            now_iso = datetime.now().isoformat()
            cursor.execute(
                "SELECT created_at FROM papers WHERE paper_id = ?",
                (paper_id,),
            )
            existing_paper = cursor.fetchone()
            created_at = paper_data.get("created_at")
            if not created_at and existing_paper and existing_paper[0]:
                created_at = existing_paper[0]
            if not created_at:
                created_at = now_iso

            for table_name in (
                "nanozyme_data",
                "synthesis_data",
                "kinetics_data",
                "application_data",
                "figures_data",
            ):
                cursor.execute(f"DELETE FROM {table_name} WHERE paper_id = ?", (paper_id,))

            # 插入论文基本信息
            cursor.execute("""
                INSERT OR REPLACE INTO papers 
                (paper_id, title, authors, year, journal, doi, pmid, abstract,
                 pdf_path, source_url, extraction_status, overall_confidence,
                 conflict_count, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                paper_id,
                paper_data.get("title"),
                json.dumps(paper_data.get("authors", []), ensure_ascii=False),
                paper_data.get("year"),
                paper_data.get("journal"),
                paper_data.get("doi"),
                paper_data.get("pmid"),
                paper_data.get("abstract"),
                paper_data.get("pdf_path"),
                paper_data.get("source_url"),
                paper_data.get("extraction_status", "pending"),
                paper_data.get("overall_confidence", 0.0),
                paper_data.get("conflict_count", 0),
                created_at,
                now_iso
            ))

            # 插入纳米酶信息
            nanozyme = paper_data.get("nanozyme", {})
            cursor.execute("""
                INSERT OR REPLACE INTO nanozyme_data 
                (paper_id, nanozyme_type, composition, size_nm, size_range,
                 morphology, surface_modification, crystal_structure)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                paper_id,
                nanozyme.get("nanozyme_type"),
                nanozyme.get("composition"),
                nanozyme.get("size_nm"),
                nanozyme.get("size_range"),
                nanozyme.get("morphology"),
                nanozyme.get("surface_modification"),
                nanozyme.get("crystal_structure")
            ))

            # 插入合成方法
            synthesis = paper_data.get("synthesis", {})
            cursor.execute("""
                INSERT OR REPLACE INTO synthesis_data
                (paper_id, method, precursors, temperature_celsius,
                 reaction_time_h, solvent, additional_conditions)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                paper_id,
                synthesis.get("method"),
                json.dumps(synthesis.get("precursors", []), ensure_ascii=False),
                synthesis.get("temperature_celsius"),
                synthesis.get("reaction_time_h"),
                synthesis.get("solvent"),
                synthesis.get("additional_conditions")
            ))

            # 插入动力学数据
            kinetics = paper_data.get("kinetics", [])
            for k in kinetics:
                cursor.execute("""
                    INSERT INTO kinetics_data
                    (paper_id, substrate, km_mM, vmax_uM_s, kcat_s,
                     optimal_ph, optimal_temp_celsius, enzyme_mimicking,
                     source, conflict_status, conflict_note)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    paper_id,
                    k.get("substrate"),
                    k.get("km_mM"),
                    k.get("vmax_uM_s"),
                    k.get("kcat_s"),
                    k.get("optimal_ph"),
                    k.get("optimal_temp_celsius"),
                    k.get("enzyme_mimicking"),
                    k.get("source", "text"),
                    k.get("conflict_status", "ok"),
                    k.get("conflict_note")
                ))

            # 插入应用信息
            app = paper_data.get("application", {})
            cursor.execute("""
                INSERT OR REPLACE INTO application_data
                (paper_id, application_field, detection_target, lod_nM,
                 linear_range, sample_matrix, in_vivo_vitro)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                paper_id,
                app.get("application_field"),
                app.get("detection_target"),
                app.get("lod_nM"),
                app.get("linear_range"),
                app.get("sample_matrix"),
                app.get("in_vivo_vitro")
            ))

            # 插入图表数据
            figures = paper_data.get("figures", [])
            for fig in figures:
                cursor.execute("""
                    INSERT INTO figures_data
                    (paper_id, figure_id, figure_type, caption, image_path,
                     extracted_data, analysis_notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    paper_id,
                    fig.get("figure_id"),
                    fig.get("figure_type"),
                    fig.get("caption"),
                    fig.get("image_path"),
                    json.dumps(fig.get("extracted_data", {}), ensure_ascii=False),
                    fig.get("analysis_notes")
                ))

            if not paper_data.get("_skip_structured_record"):
                history_record = build_flattened_record_from_paper_data(
                    paper_data,
                    recorded_at=now_iso,
                )
                cursor.execute(
                    f"""
                    INSERT INTO structured_records ({", ".join(STRUCTURED_FIELDS)})
                    VALUES ({", ".join(["?"] * len(STRUCTURED_FIELDS))})
                    """,
                    tuple(history_record[field] for field in STRUCTURED_FIELDS),
                )

            conn.commit()
            export_result = export_structured_dataset(conn)
            conn.close()
            logger.info(f"[DatabaseAgent] Saved paper {paper_id} to SQLite")
            return json.dumps({
                "status": "success",
                "paper_id": paper_id,
                "structured_export": export_result,
            })
        except Exception as e:
            logger.error(f"SQLite save failed: {e}")
            return json.dumps({"status": "error", "error": str(e)})


class SQLiteQueryTool(BaseTool):
    """从SQLite查询数据"""
    name: str = "query_sqlite"
    description: str = "根据条件查询SQLite中的纳米酶文献数据。"

    def _run(self, query: str) -> str:
        try:
            conn = get_sqlite_conn()
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(query)
            rows = cursor.fetchall()
            conn.close()
            return json.dumps([dict(row) for row in rows], ensure_ascii=False, default=str)
        except Exception as e:
            return json.dumps({"error": str(e)})


# ─── Neo4j 知识图谱操作 ───────────────────────────────────────

def neo4j_available() -> bool:
    """检查Neo4j是否可用"""
    try:
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(settings.neo4j_uri, auth=(
            settings.neo4j_user, settings.neo4j_password
        ))
        driver.verify_connectivity()
        driver.close()
        return True
    except Exception as e:
        logger.warning(f"Neo4j not available: {e}")
        return False


def build_knowledge_graph(paper_data: dict):
    """构建知识图谱"""
    if not neo4j_available():
        logger.info("Neo4j unavailable, skipping graph build")
        return

    try:
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(settings.neo4j_uri, auth=(
            settings.neo4j_user, settings.neo4j_password
        ))

        with driver.session() as session:
            paper_id = paper_data.get("paper_id")

            # 创建论文节点
            session.run("""
                MERGE (p:Paper {id: $id})
                SET p.title = $title, p.year = $year, p.journal = $journal,
                    p.doi = $doi, p.confidence = $confidence
            """, id=paper_id, title=paper_data.get("title"),
               year=paper_data.get("year"), journal=paper_data.get("journal"),
               doi=paper_data.get("doi"), confidence=paper_data.get("overall_confidence"))

            # 创建纳米酶节点并关联
            nanozyme = paper_data.get("nanozyme", {})
            if nanozyme.get("nanozyme_type"):
                session.run("""
                    MATCH (p:Paper {id: $paper_id})
                    MERGE (n:Nanozyme {type: $type})
                    SET n.composition = $composition, n.morphology = $morphology
                    MERGE (p)-[:CONTAINS]->(n)
                """, paper_id=paper_id, type=nanozyme.get("nanozyme_type"),
                   composition=nanozyme.get("composition"),
                   morphology=nanozyme.get("morphology"))

            # 创建活性类型节点并关联
            kinetics = paper_data.get("kinetics", [])
            for k in kinetics:
                if k.get("enzyme_mimicking"):
                    session.run("""
                        MATCH (p:Paper {id: $paper_id})
                        MERGE (a:Activity {type: $type})
                        SET a.substrate = $substrate, a.km = $km, a.vmax = $vmax
                        MERGE (p)-[:HAS_ACTIVITY]->(a)
                    """, paper_id=paper_id, type=k.get("enzyme_mimicking"),
                       substrate=k.get("substrate"), km=k.get("km_mM"), vmax=k.get("vmax_uM_s"))

            # 创建应用节点并关联
            app = paper_data.get("application", {})
            if app.get("application_field"):
                session.run("""
                    MATCH (p:Paper {id: $paper_id})
                    MERGE (a:Application {field: $field})
                    SET a.target = $target, a.lod = $lod
                    MERGE (p)-[:APPLIED_FOR]->(a)
                """, paper_id=paper_id, field=app.get("application_field"),
                   target=app.get("detection_target"), lod=app.get("lod_nM"))

        driver.close()
        logger.info(f"[DatabaseAgent] Built knowledge graph for {paper_id}")
    except Exception as e:
        logger.error(f"Neo4j graph build failed: {e}")


# ─── Agent 定义 ─────────────────────────────────────────────────

def create_database_agent() -> Agent:
    return Agent(
        role="知识库管理员",
        goal=(
            "将提取的纳米酶文献数据持久化存储："
            "保存到SQLite用于快速查询，"
            "构建Neo4j知识图谱用于复杂关系查询，"
            "保留所有溯源信息（原文片段和图表）。"
        ),
        backstory=(
            "你是数据管理的专家，负责维护纳米酶文献知识库。"
            "熟悉关系型数据库和图数据库，"
            "能够高效地存储和检索科学数据，"
            "确保数据的完整性和可追溯性。"
        ),
        tools=[SQLiteSaveTool(), SQLiteQueryTool()],
        llm=create_reasoning_llm(),
        verbose=True,
        max_iter=3,
    )


def create_save_task(agent: Agent, paper_data: dict) -> Task:
    return Task(
        description=f"""
将以下纳米酶文献数据保存到数据库：

数据内容：
{json.dumps(paper_data, indent=2, ensure_ascii=False, default=str)}

步骤：
1. 使用 save_to_sqlite 工具保存到SQLite
2. （可选）构建Neo4j知识图谱

输出格式（JSON）：
{{
  "status": "success",
  "paper_id": "...",
  "sqlite_saved": true,
  "neo4j_saved": true/false,
  "saved_at": "...",
  "records": {{
    "nanozyme_count": 1,
    "kinetics_count": 2,
    "figures_count": 5
  }}
}}
""",
        expected_output="包含保存状态和记录数量的JSON",
        agent=agent,
    )


# ─── 主入口函数 ──────────────────────────────────────────────────

def run_database_save(paper_data: dict) -> dict:
    """
    运行数据保存流程
    """
    paper_id = paper_data.get("paper_id", "unknown")
    log = logger.bind(trace_id=f"db-{paper_id[:12]}", category="agent")
    log.info(f"[DatabaseAgent] ▶ 开始数据保存")
    log.info(f"  Paper ID: {paper_id}")
    log.info(f"  动力学记录数: {len(paper_data.get('kinetics', []))}")
    log.info(f"  图表记录数: {len(paper_data.get('figures', []))}")

    agent = create_database_agent()
    task = create_save_task(agent, paper_data)

    crew = Crew(agents=[agent], tasks=[task], verbose=True)

    with Timer("DatabaseAgent.crew_kickoff", trace_id=f"db-{paper_id[:12]}", category="agent"):
        result = crew.kickoff()

    # 构建知识图谱
    build_knowledge_graph(paper_data)

    log.info(f"[DatabaseAgent] ✓ 数据保存完成: {paper_id}")

    try:
        raw = result.raw if hasattr(result, "raw") else str(result)
        if raw.strip().startswith("```"):
            raw = raw.strip().split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        parsed = json.loads(raw.strip())
        log.info(f"  SQLite: {'成功' if parsed.get('status') == 'success' else '失败'}")
        return parsed
    except Exception as e:
        log.error(f"[DatabaseAgent] ✗ 结果解析失败: {e}")
        return {"error": str(e), "raw": str(result)}


# ─── 查询接口 ──────────────────────────────────────────────────

def query_papers_by_type(nanozyme_type: str) -> list:
    """按纳米酶类型查询"""
    conn = get_sqlite_conn()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT p.*, n.*
        FROM papers p
        JOIN nanozyme_data n ON p.paper_id = n.paper_id
        WHERE n.nanozyme_type = ?
        ORDER BY p.year DESC
    """, (nanozyme_type,))
    results = [dict(zip([c[0] for c in cursor.description], row)) for row in cursor.fetchall()]
    conn.close()
    return results


def query_papers_by_activity(activity_type: str) -> list:
    """按酶模拟活性查询"""
    conn = get_sqlite_conn()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT p.*, k.*
        FROM papers p
        JOIN kinetics_data k ON p.paper_id = k.paper_id
        WHERE k.enzyme_mimicking = ?
        ORDER BY k.km_mM ASC
    """, (activity_type,))
    results = [dict(zip([c[0] for c in cursor.description], row)) for row in cursor.fetchall()]
    conn.close()
    return results
