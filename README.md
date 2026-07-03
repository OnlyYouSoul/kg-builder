# Yuxi KG Builder

这是从 Yuxi 后端中抽出的知识图谱构建独立项目。它保留了现版 Yuxi 的核心图谱链路：

1. 从已分块文本中用 LLM 抽取实体和关系。
2. 规范化实体、关系和属性，按 `kb_id + 实体名 + 类型` 去重。
3. 写入 Neo4j：`Chunk -> Entity` 的 `MENTIONS` 边，以及 `Entity -> Entity` 的 `RELATION` 边。
4. 写入本地 SQLite：实体、三元组、chunk 引用和抽取缓存。
5. 可选写入 Milvus：唯一实体和唯一三元组的语义向量索引。

详细文档：

- [架构说明](docs/architecture.md)
- [输入格式说明](docs/input-formats.md)
- [运行说明](docs/operations.md)

原 Yuxi 项目中相关代码主要来自：

- `backend/package/yuxi/knowledge/graphs/*`
- `backend/package/yuxi/repositories/knowledge_chunk_repository.py`
- `backend/package/yuxi/repositories/knowledge_graph_repository.py`
- `backend/package/yuxi/storage/neo4j/*`
- `backend/server/routers/knowledge_router.py` 中 `/graph-build/*` 构建接口
- `backend/server/routers/graph_router.py` 中图谱查询接口

## 快速开始

```bash
cd kg-builder
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,milvus,rank]"
cp .env.example .env
docker compose up -d neo4j
```

使用 SiliconFlow 等第三方兼容 API 时，`.env` 可配置：

```env
OPENAI_API_KEY=你的第三方 API Key
OPENAI_BASE_URL=https://api.siliconflow.cn/v1
KG_LLM_MODEL=Qwen/Qwen2.5-72B-Instruct
KG_LLM_TIMEOUT=300
```

构建文件或目录，支持 PDF、文本、Word、Excel、Markdown、HTML 等常见格式：

```bash
yuxi-kg build-file ./documents --kb-id demo --db-path data/kg.sqlite
```

如果模型请求超时，优先减小 chunk 并加大超时：

```bash
yuxi-kg build-file ./documents --kb-id demo --db-path data/kg.sqlite --max-chars 800 --model-timeout 300
```

构建 JSONL chunks：

```bash
yuxi-kg build-jsonl chunks.jsonl --kb-id demo --db-path data/kg.sqlite
```

JSONL 每行格式：

```json
{"chunk_id":"c1","file_id":"f1","content":"张三任职于甲公司。","chunk_index":0}
```

查询 Neo4j 子图：

```bash
yuxi-kg query --kb-id demo --keyword 张三
yuxi-kg stats --kb-id demo
```

启用 Milvus 语义索引：

```bash
docker compose up -d milvus
yuxi-kg build-jsonl chunks.jsonl --kb-id demo --enable-milvus
```

## 与 Yuxi 原实现的边界差异

- 保留：LLM 抽取器、固定 Prompt + Schema 约束、抽取结果规范化、Neo4j 图写入/查询、实体/三元组元数据持久化、可选 Milvus 图谱向量索引。
- 替换：PostgreSQL 仓储改为 SQLite，便于独立运行。
- 去除：Yuxi 用户权限、FastAPI 路由、后台任务队列、完整知识库/文件管理、Agent/RAG 融合检索。
- 简化：输入文件会先转为纯文本，再按空行和长度做轻量分段；生产级 OCR、复杂版面恢复和高级语义切分仍应使用 Yuxi 原项目的 parser/chunking 链路。
