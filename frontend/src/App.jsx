import React, { useState, useEffect, useCallback } from 'react'

const api = async (path, method = 'GET', body) => {
  const res = await fetch(path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `HTTP ${res.status}`)
  }
  return res.json()
}

// 逾期判断：有 due_at 且未完成且已过今天
const isOverdue = (t) => !t.done && t.due_at && new Date(t.due_at.replace(' ', 'T')) < new Date(new Date().setHours(23, 59, 59))

export default function App() {
  const [lists, setLists] = useState([])
  const [todos, setTodos] = useState({})     // list_id -> todo[]
  const [toast, setToast] = useState('')
  const notify = (m) => { setToast(m); setTimeout(() => setToast(''), 2500) }

  const load = useCallback(async () => {
    try {
      const ls = (await api('/api/lists')).lists
      setLists(ls)
      const t = {}
      await Promise.all(ls.map(async l => { t[l.id] = (await api(`/api/lists/${l.id}/todos`)).todos }))
      setTodos(t)
    } catch (e) { notify(e.message) }
  }, [])

  useEffect(() => { load() }, [load])

  const newList = async () => {
    const name = prompt('新列表名称：')
    if (!name) return
    await api('/api/lists', 'POST', { name }).catch(e => notify(e.message))
    load()
  }

  const delList = async (id) => {
    if (!confirm('删除该列表及其任务？')) return
    await api(`/api/lists/${id}`, 'DELETE').catch(e => notify(e.message))
    load()
  }

  return (
    <div className="min-h-screen bg-slate-100">
      {toast && (
        <div className="fixed top-4 right-4 z-50 bg-slate-900 text-white px-4 py-3 rounded-lg shadow-lg text-sm">{toast}</div>
      )}
      <header className="bg-white border-b border-slate-200 sticky top-0 z-40">
        <div className="max-w-7xl mx-auto px-4 py-4 flex items-center justify-between">
          <div>
            <h1 className="text-xl font-bold text-slate-800">待办清单</h1>
            <p className="text-sm text-slate-500">拖拽排序 · 重复任务 · 逾期高亮</p>
          </div>
          <button onClick={newList} className="btn-primary">+ 新列表</button>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 py-6">
        <div className="flex gap-5 items-start overflow-x-auto pb-4">
          {lists.map(list => (
            <ListColumn key={list.id} list={list}
              items={todos[list.id] || []}
              onItem={load}
              allLists={lists}
              notify={notify}
              delList={delList} />
          ))}
        </div>
      </main>
    </div>
  )
}

/* ================= 列表列 ================= */
function ListColumn({ list, items, onItem, allLists, notify, delList }) {
  const [dragging, setDragging] = useState(null)
  const [overIdx, setOverIdx] = useState(-1)
  const [adding, setAdding] = useState(false)
  const [title, setTitle] = useState('')

  const addTodo = async (e) => {
    e.preventDefault()
    if (!title.trim()) return
    try {
      await api('/api/todos', 'POST', { list_id: list.id, title })
      setTitle(''); setAdding(false)
      onItem()
    } catch (err) { notify('❌ ' + err.message) }
  }

  // 乐观更新：本地先挪，提交失败回滚重载
  const handleDrop = async (e) => {
    e.preventDefault()
    const srcId = Number(e.dataTransfer.getData('text/plain'))
    setDragging(null); setOverIdx(-1)
    if (!srcId) return
    try {
      await api(`/api/todos/${srcId}/move`, 'POST', {
        list_id: list.id,
        new_position: overIdx >= 0 ? overIdx : items.length,
      })
      notify('已移动')
    } catch (err) { notify('❌ ' + err.message) }
    onItem()
  }

  return (
    <div className="w-72 shrink-0 bg-slate-200/70 rounded-xl p-3"
      onDragOver={e => { e.preventDefault() }}
      onDrop={handleDrop}>
      <div className="flex items-center justify-between mb-3 px-1">
        <h3 className="font-semibold text-slate-700">{list.name}
          <span className="ml-2 text-xs text-slate-400">{items.length}</span>
        </h3>
        <button onClick={() => delList(list.id)} className="text-slate-400 hover:text-red-500 text-sm">×</button>
      </div>

      <div className="space-y-2 min-h-8">
        {items.map((t, i) => (
          <div key={t.id} draggable
            onDragStart={e => { setDragging(t.id); e.dataTransfer.setData('text/plain', String(t.id)); e.dataTransfer.effectAllowed = 'move' }}
            onDragOver={e => { e.preventDefault(); setOverIdx(i) }}
            onDragLeave={() => setOverIdx(i)}
            className={`${overIdx === i && dragging !== t.id ? 'border-t-2 border-indigo-400' : ''} ${dragging === t.id ? 'opacity-40' : ''}`}>
            <TodoItem todo={t} onChange={onItem} notify={notify} />
          </div>
        ))}
      </div>

      {adding ? (
        <form onSubmit={addTodo} className="mt-3">
          <input autoFocus value={title} onChange={e => setTitle(e.target.value)}
            placeholder="任务内容…" className="inp w-full" />
        </form>
      ) : (
        <button onClick={() => setAdding(true)} className="mt-3 w-full text-sm text-slate-500 hover:text-slate-700 py-1 rounded hover:bg-slate-300/50">
          + 添加任务
        </button>
      )}
    </div>
  )
}

/* ================= 任务条目 ================= */
function TodoItem({ todo, onChange, notify }) {
  const toggleDone = async () => {
    try {
      await api(`/api/todos/${todo.id}`, 'PUT', { done: todo.done ? 0 : 1 })
      onChange()
    } catch (err) { notify('❌ ' + err.message) }
  }

  const remove = async () => {
    if (!confirm('删除任务？')) return
    await api(`/api/todos/${todo.id}`, 'DELETE').catch(e => notify(e.message))
    onChange()
  }

  const overdue = isOverdue(todo)

  return (
    <div className={`bg-white rounded-lg px-3 py-2.5 shadow-sm border cursor-grab active:cursor-grabbing
      ${todo.done ? 'opacity-60' : ''} ${overdue ? 'border-red-300 ring-1 ring-red-200' : 'border-slate-100'}`}>
      <div className="flex items-start gap-2">
        <input type="checkbox" checked={!!todo.done} onChange={toggleDone}
          className="mt-1 accent-indigo-600" />
        <div className="flex-1 min-w-0">
          <p className={`text-sm ${todo.done ? 'line-through text-slate-400' : 'text-slate-700'}`}>{todo.title}</p>
          {todo.due_at && (
            <p className={`text-xs mt-0.5 ${overdue ? 'text-red-500 font-medium' : 'text-slate-400'}`}>
              {overdue ? '⏰ 已逾期 · ' : ''}{todo.due_at.slice(0, 10)}
            </p>
          )}
          {todo.recurrence && <span className="text-xs text-indigo-500">🔁 重复</span>}
          {todo.parent_id && <span className="text-xs text-slate-400 ml-1">(实例)</span>}
        </div>
        <button onClick={remove} className="text-slate-300 hover:text-red-500 text-xs">×</button>
      </div>
    </div>
  )
}
