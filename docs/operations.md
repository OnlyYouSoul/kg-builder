# 运行说明

## 安装

```bash
cd kg-builder
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,milvus,rank]"
cp .env.example .env
```

## 配置

`.env` 示例：

```env
OPENAI_API_KEY=sk-your-key
OPENAI_BASE_URL=https://api.openai.com/v1
KG_LLM_MODEL=gpt-4.1-mini
KG_LLM_TIMEOUT=180
KG_EMBEDDING_MODEL=text-embedding-3-small
NEO4J_URI=bolt://localhost:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=0123456789
MILVUS_URI=http://localhost:19530
MILVUS_TOKEN=
```

## 启动依赖

只构建 Neo4j 图：

```bash
docker compose up -d neo4j
```

启用 Milvus 向量索引：

```bash
docker compose up -d neo4j milvus
```

## 常用命令

构建：

```bash
yuxi-kg build-file ./documents --kb-id demo --db-path data/kg.sqlite
```

第三方兼容 API 如果响应较慢，可以调大超时时间并减小 chunk：

```bash
yuxi-kg build-file ./documents --kb-id demo --model-timeout 300 --max-chars 800
```

查看构建状态：

```bash
yuxi-kg status --kb-id demo --db-path data/kg.sqlite
```

查询子图：

```bash
yuxi-kg query --kb-id demo --keyword 张三 --max-depth 2 --max-nodes 100
```

查看统计：

```bash
yuxi-kg stats --kb-id demo
```

重置：

```bash
yuxi-kg reset --kb-id demo --db-path data/kg.sqlite
```

## 测试

```bash
pytest -q
```

当前测试覆盖：

- 抽取结果规范化
- 实体/三元组纯函数
- Markdown/HTML/CSV 输入解析
- 基础 chunk 切分
