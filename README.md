# 待办清单 #21

多列待办看板：拖拽排序 + cron 式重复任务 + keyset 分页。

## 功能

- 多列看板 + HTML5 拖拽
- 重复任务自动生成
- 逾期高亮
- 分页加载

## 核心设计

- 拖拽排序=position 位移法事务三步（同列区间平移 + 跨列加减）
- 重复任务=cron 式规则 daily/weekly/monthly + run 接口到期扫描幂等生成
- 分页=keyset（WHERE id<cursor，防深翻页跳行）；乐观更新=前端先挪后提交失败重载
- 逾期高亮（due<今天且未完成标红）

## 技术栈

- 后端：Python FastAPI + SQLite
- 前端：React 19 + Vite + Tailwind v4
- 部署：Docker Compose（web + nginx 双容器）

## 演示

- 线上（VM）：http://192.168.169.133:8090/

## 本地运行

```bash
.venv/bin/python -m uvicorn main:app --app-dir projects/todo-v1 --port 8090
cd projects/todo-v1/frontend && npm install && npm run dev   # http://localhost:5183
```

## 验收

- 本地 18/18 ALL GREEN → 线上 10/10 ALL GREEN
