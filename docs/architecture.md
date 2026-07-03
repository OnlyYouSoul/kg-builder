# 架构说明

`kg-builder` 是从 Yuxi 中抽出的知识图谱构建项目，目标是独立运行图谱构建链路，而不是复制完整 Yuxi 平台。

## 模块边界

| 模块 | 职责 |
| --- | --- |
| `input_loader.py` | 将 PDF、Word、Excel、Markdown、HTML、文本等输入转换为纯文本 chunks |
| `extractors.py` | LLM 实体/关系抽取、抽取结果规范化 |
| `builder.py` | 编排 chunk 抽取、Neo4j 写入、SQLite 元数据写入、可选 Milvus 写入 |
| `graph_utils.py` | 实体/三元组 ID、图 payload、Cypher 模板等纯函数 |
| `neo4j_store.py` | Neo4j 连接、子图查询、统计查询 |
| `repository.py` | SQLite 持久化，替代 Yuxi 原 PostgreSQL 仓储 |
| `vector_store.py` | 可选 Milvus 实体/三元组语义索引 |
| `cli.py` | 命令行入口 |

## 构建链路

1. `build-file` 或 `build-jsonl` 接收输入。
2. `input_loader` 将非 JSONL 文件转换为 chunks。
3. `KnowledgeGraphBuilder.ingest_chunks()` 写入 SQLite `chunks` 表。
4. `build_pending_chunks()` 读取未构建 chunks。
5. `LLMGraphExtractor` 使用固定 Prompt 和可选 Schema 抽取实体关系。
6. `normalize_extraction_result()` 合并重复实体并校验关系端点。
7. `write_chunk_graph()` 写 Neo4j：
   - `Chunk` 节点
   - `Entity` 节点
   - `Chunk -[:MENTIONS]-> Entity`
   - `Entity -[:RELATION]-> Entity`
8. `SQLiteGraphRepository.upsert_chunk_graph()` 写实体、三元组和 chunk 引用。
9. 如启用 `--enable-milvus`，`MilvusGraphVectorStore` 为唯一实体和三元组建立向量索引。

## 保留与替换

保留自 Yuxi：

- LLM 抽取器的固定 Prompt + Schema 约束模式
- 抽取结果规范化与实体去重规则
- Neo4j 的 chunk/entity/relation 图结构
- 唯一实体/三元组语义索引思路

独立项目替换：

- PostgreSQL 改为 SQLite
- FastAPI/后台任务/权限系统改为 CLI
- Yuxi 文档解析服务改为本地轻量解析依赖

## 运行依赖

必需：

- Python 3.12+
- Neo4j
- OpenAI-compatible Chat API

可选：

- Milvus：启用实体/三元组向量索引时需要
- OpenAI-compatible Embedding API：启用 Milvus 时需要
