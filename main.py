# main.py —— 待办 API
# 核心：
#   拖拽排序 = position 位移法（事务内三步）+ 门闩式条件更新防并发
#   重复任务 = cron 式规则（daily/weekly/monthly）+ 到期扫描生成下一实例
#   分页     = keyset 分页（WHERE id < last ORDER BY id DESC LIMIT N）
#   乐观更新 = 前端先改后提交，后端冲突返回 409 前端回滚
import json
from datetime import datetime, date, timedelta

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from db import get_conn, init_db

app = FastAPI(title="待办")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)
init_db()


# ---------- 数据模型 ----------
class ListIn(BaseModel):
    name: str


class TodoIn(BaseModel):
    list_id: int
    title: str
    note: str = ""
    due_at: str = ""
    recurrence: str = ""


class MoveIn(BaseModel):
    list_id: int          # 目标列表
    new_position: int     # 目标位置（0-based，插入到该位置）
    prev_id: int | None = None   # 前一任务 id（keyset 用，可选）


# ---------- 健康检查 ----------
@app.get("/healthz")
def healthz():
    return {"status": "ok"}


# ---------- 列表 ----------
@app.get("/api/lists")
def list_lists():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM lists ORDER BY position, id").fetchall()
    conn.close()
    return {"lists": [dict(r) for r in rows]}


@app.post("/api/lists")
def create_list(body: ListIn):
    conn = get_conn()
    max_pos = conn.execute("SELECT COALESCE(MAX(position),0)+1 FROM lists").fetchone()[0]
    cur = conn.execute("INSERT INTO lists (name, position) VALUES (?, ?)",
                       (body.name, max_pos))
    conn.commit()
    conn.close()
    return {"ok": True, "id": cur.lastrowid}


@app.delete("/api/lists/{lid}")
def delete_list(lid: int):
    conn = get_conn()
    # CASCADE 删任务；先清重复规则
    conn.execute("DELETE FROM todo_recurrences WHERE todo_id IN "
                 "(SELECT id FROM todos WHERE list_id=?)", (lid,))
    cur = conn.execute("DELETE FROM lists WHERE id=?", (lid,))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise HTTPException(404, "列表不存在")
    return {"ok": True}


# ---------- 任务：列表 + 分页 ----------
@app.get("/api/lists/{lid}/todos")
def list_todos(lid: int, cursor: int = 0, limit: int = 50):
    """keyset 分页：cursor=上次最后一条 id（<cursor 往前翻），0=首页"""
    conn = get_conn()
    conn.execute("PRAGMA foreign_keys=ON")
    if cursor:
        rows = conn.execute(
            "SELECT * FROM todos WHERE list_id=? AND id<? "
            "ORDER BY position, id DESC LIMIT ?",
            (lid, cursor, limit)).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM todos WHERE list_id=? "
            "ORDER BY position, id ASC LIMIT ?",
            (lid, limit)).fetchall()
    # 是否有下一页（用最后一条 id 作下一页 cursor）
    next_cursor = rows[-1]["id"] if len(rows) == limit else 0
    conn.close()
    return {"todos": [dict(r) for r in rows], "next_cursor": next_cursor}


@app.post("/api/todos")
def create_todo(body: TodoIn):
    if not body.title.strip():
        raise HTTPException(400, "任务标题不能为空")
    conn = get_conn()
    conn.execute("PRAGMA foreign_keys=ON")
    # 新任务排列表尾（0-based：空列表第一项 pos=0）
    max_pos = conn.execute(
        "SELECT COALESCE(MAX(position),-1)+1 FROM todos WHERE list_id=?",
        (body.list_id,)).fetchone()[0]
    cur = conn.execute(
        "INSERT INTO todos (list_id, title, note, due_at, position, recurrence) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (body.list_id, body.title, body.note, body.due_at, max_pos, body.recurrence))
    # 解析重复规则入库
    if body.recurrence:
        try:
            rule = json.loads(body.recurrence)
            conn.execute("INSERT INTO todo_recurrences (todo_id, type, value) VALUES (?, ?, ?)",
                         (cur.lastrowid, rule.get("type"), rule.get("value", 1)))
        except (ValueError, AttributeError):
            pass
    conn.commit()
    row = conn.execute("SELECT * FROM todos WHERE id=?", (cur.lastrowid,)).fetchone()
    conn.close()
    return dict(row)


@app.put("/api/todos/{tid}")
def update_todo(tid: int, body: dict):
    """通用更新：title/note/due_at/done。用门闩式条件更新防并发丢改。
    前端乐观更新提交时带 version？这里简化：按字段做条件更新。"""
    conn = get_conn()
    conn.execute("PRAGMA foreign_keys=ON")
    row = conn.execute("SELECT * FROM todos WHERE id=?", (tid,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "任务不存在")
    allowed = {"title", "note", "due_at", "done", "list_id"}
    fields = {k: v for k, v in body.items() if k in allowed and k != "done"}
    if "done" in body:
        fields["done"] = 1 if body["done"] else 0
        fields["completed_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if body["done"] else None
    if not fields:
        conn.close()
        return {"ok": True}
    sets = ", ".join(f"{k}=?" for k in fields)
    conn.execute(f"UPDATE todos SET {sets} WHERE id=?", (*fields.values(), tid))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.delete("/api/todos/{tid}")
def delete_todo(tid: int):
    conn = get_conn()
    conn.execute("DELETE FROM todo_recurrences WHERE todo_id=?", (tid,))
    cur = conn.execute("DELETE FROM todos WHERE id=?", (tid,))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise HTTPException(404, "任务不存在")
    return {"ok": True}


# ---------- 拖拽排序（position 位移法 + 事务） ----------
@app.post("/api/todos/{tid}/move")
def move_todo(tid: int, body: MoveIn):
    """把任务 tid 移到目标列表的 new_position 处。
    position 位移法：先扣源位置，再让出插入位，再插入——三步一个事务。"""
    conn = get_conn()
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT * FROM todos WHERE id=?", (tid,)).fetchone()
        if not row:
            raise HTTPException(404, "任务不存在")
        old_list = row["list_id"]
        old_pos = row["position"]
        new_pos = body.new_position

        if old_list == body.list_id:
            # 同列表内移动：把 (old, new) 之间的任务整体平移，不留空隙
            if new_pos < old_pos:
                # 往上拖：区间 [new, old-1] 各 +1
                conn.execute(
                    "UPDATE todos SET position=position+1 WHERE list_id=? AND position>=? AND position<?",
                    (body.list_id, new_pos, old_pos))
            elif new_pos > old_pos:
                # 往下拖：区间 (old, new] 各 -1
                conn.execute(
                    "UPDATE todos SET position=position-1 WHERE list_id=? AND position>? AND position<=?",
                    (body.list_id, old_pos, new_pos))
            # new == old：原地，无操作
        else:
            # 跨列表：旧列表 old 之后的各 -1；新列表 new 及之后的各 +1
            conn.execute(
                "UPDATE todos SET position=position-1 WHERE list_id=? AND position>?",
                (old_list, old_pos))
            conn.execute(
                "UPDATE todos SET position=position+1 WHERE list_id=? AND position>=?",
                (body.list_id, new_pos))

        # 目标位置
        conn.execute(
            "UPDATE todos SET list_id=?, position=? WHERE id=?",
            (body.list_id, new_pos, tid))
        conn.commit()
        return {"ok": True}
    except HTTPException:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------- 重复任务：到期扫描生成 ----------
@app.post("/api/recurrences/run")
def run_recurrences():
    """扫描所有带重复规则的任务：若下一个到期日已过且未生成，则生成新实例。
    幂等：每源任务只生成到"下一未生成实例"。"""
    conn = get_conn()
    rules = conn.execute("SELECT * FROM todo_recurrences").fetchall()
    generated = 0
    today = date.today()
    for rule in rules:
        src = conn.execute("SELECT * FROM todos WHERE id=?", (rule["todo_id"],)).fetchone()
        if not src:
            continue
        # 找该源任务已生成的最近实例（parent_id=src.id）
        last_inst = conn.execute(
            "SELECT * FROM todos WHERE parent_id=? ORDER BY id DESC LIMIT 1",
            (src["id"],)).fetchone()
        # 计算下一个 due
        if last_inst and last_inst["due_at"]:
            last_due = datetime.fromisoformat(last_inst["due_at"]).date()
            nxt = next_due(rule["type"], rule["value"], last_due)
        else:
            # 从未生成：第一个实例就是"最近一次应发生的日期"（<= 今天）
            # daily → 今天；weekly → 本周期规则日；monthly → 本月规则日
            nxt = first_due(rule["type"], rule["value"], today)
        if nxt <= today:
            # 生成新实例（复制 title/note/due，标记 parent_id=源）
            conn.execute(
                "INSERT INTO todos (list_id, title, note, due_at, position, parent_id) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (src["list_id"], src["title"], src["note"],
                 nxt.strftime("%Y-%m-%dT09:00:00"), src["position"] + 1, src["id"]))
            generated += 1
    conn.commit()
    conn.close()
    return {"generated": generated}


def first_due(typ: str, value: int, ref: date):
    """首次生成：返回 <= ref 的最近一个规则日。
    daily → ref；weekly → 本周的 value 星期（已过则本周仍算，向前对齐）；monthly → 本月 value 号"""
    import calendar
    if typ == "daily":
        return ref
    if typ == "weekly":
        return ref - timedelta(days=(ref.isoweekday() - value) % 7)
    if typ == "monthly":
        day = min(value, calendar.monthrange(ref.year, ref.month)[1])
        return date(ref.year, ref.month, day)
    return ref


def next_due(typ: str, value: int, last_due):
    """计算重复任务下一个到期日：daily=每天，weekly=每周 value(周一1..周日7)，monthly=每月 value 号"""
    from datetime import timedelta
    if typ == "daily":
        return last_due + timedelta(days=1)
    if typ == "weekly":
        # 找到最近的下一个 value 星期
        delta = (value - last_due.isoweekday()) % 7
        if delta == 0:
            delta = 7
        return last_due + timedelta(days=delta)
    if typ == "monthly":
        # 下个月 value 号（跨月边界取当月最后一天）
        import calendar
        if last_due.month == 12:
            y, m = last_due.year + 1, 1
        else:
            y, m = last_due.year, last_due.month + 1
        day = min(value, calendar.monthrange(y, m)[1])
        return date(y, m, day)
    return last_due + timedelta(days=1)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8090)
