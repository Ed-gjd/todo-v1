# db.py —— 待办数据层
# 三张表：lists（列表）+ todos（任务）+ todo_recurrences（重复规则）
import os
import sqlite3

DB = os.path.join(os.path.dirname(__file__), "data", "todo.db")


def get_conn():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    conn = get_conn()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS lists (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        name       TEXT NOT NULL,
        position   INTEGER NOT NULL DEFAULT 0,   -- 列表排序
        created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    );

    CREATE TABLE IF NOT EXISTS todos (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        list_id    INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
        title      TEXT NOT NULL,
        note       TEXT DEFAULT '',
        due_at     TEXT DEFAULT '',        -- 截止时间 ISO；空=无期限
        position   INTEGER NOT NULL DEFAULT 0,   -- 列表内排序键
        done       INTEGER NOT NULL DEFAULT 0,
        recurrence TEXT DEFAULT '',        -- 重复规则 JSON：{"type":"daily|weekly|monthly","value":N}
        parent_id  INTEGER DEFAULT NULL,   -- 重复规则实例的"父任务"（重复生成时标来源）
        completed_at TEXT,
        created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    );
    CREATE INDEX IF NOT EXISTS idx_todos_list ON todos(list_id, position);
    CREATE INDEX IF NOT EXISTS idx_todos_due ON todos(due_at);

    CREATE TABLE IF NOT EXISTS todo_recurrences (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        todo_id    INTEGER NOT NULL,       -- 源任务
        type       TEXT NOT NULL,          -- daily / weekly / monthly
        value      INTEGER NOT NULL,       -- 每周几(1-7) 或 每月几号(1-31)；daily 忽略
        created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    );
    """)
    conn.commit()
    seed(conn)
    conn.close()


def seed(conn):
    if conn.execute("SELECT COUNT(*) FROM lists").fetchone()[0] > 0:
        return
    conn.execute("INSERT INTO lists (name, position) VALUES ('工作', 1)")
    conn.execute("INSERT INTO lists (name, position) VALUES ('生活', 2)")
    conn.execute("INSERT INTO lists (name, position) VALUES ('学习', 3)")
    work = conn.execute("SELECT id FROM lists WHERE name='工作'").fetchone()[0]
    life = conn.execute("SELECT id FROM lists WHERE name='生活'").fetchone()[0]
    seeds = [
        (work, "完成官网改版方案", "和设计对齐新首页", 0, 0),
        (work, "准备周报", "", 1, 0),
        (work, "跟进客户需求", "小明那单", 2, 1),
        (life, "买菜", "周末采购清单", 0, 0),
        (life, "健身 1 小时", "", 1, 0),
        (life, "约朋友吃饭", "", 2, 0),
    ]
    conn.executemany(
        "INSERT INTO todos (list_id, title, note, position, done) VALUES (?, ?, ?, ?, ?)",
        seeds)
    # 一条每周五重复的任务演示
    t = conn.execute("INSERT INTO todos (list_id, title, note, position, recurrence) "
                     "VALUES (?, '每周复盘', '周五做周复盘', 3, '{\"type\":\"weekly\",\"value\":5}')",
                     (work,)).lastrowid
    conn.execute("INSERT INTO todo_recurrences (todo_id, type, value) VALUES (?, 'weekly', 5)", (t,))
    conn.commit()
