# 输入格式说明

`build-file` 支持单文件和目录。传入目录时会递归扫描支持的文件类型，并按文件名排序处理。

## 支持格式

| 类型 | 扩展名 | 解析方式 |
| --- | --- | --- |
| PDF | `.pdf` | 使用 `pypdf` 提取页面文本 |
| 文本 | `.txt` | UTF-8 读取 |
| Markdown | `.md`, `.markdown` | 按文本读取 |
| Word | `.docx` | 使用 `python-docx` 提取段落和表格 |
| Excel | `.xlsx`, `.xlsm`, `.xls` | `.xlsx/.xlsm` 使用 `openpyxl`，`.xls` 使用 `xlrd` |
| CSV/TSV | `.csv`, `.tsv` | 使用 Python 标准库 `csv` |
| HTML | `.html`, `.htm` | 优先使用 `beautifulsoup4`，缺失时使用内置 HTMLParser 回退 |

## 命令示例

处理单个 PDF：

```bash
yuxi-kg build-file manual.pdf --kb-id demo --db-path data/kg.sqlite
```

处理一个目录：

```bash
yuxi-kg build-file ./documents --kb-id demo --db-path data/kg.sqlite
```

指定 chunk 最大长度：

```bash
yuxi-kg build-file ./documents --kb-id demo --max-chars 2000
```

## Chunk 规则

轻量切分策略如下：

- 先统一换行符。
- 按空行切分段落。
- 按 `--max-chars` 将段落合并为 chunks。
- chunk ID 基于文件名、chunk index 和内容 hash 生成。

这个策略适合独立项目快速构建图谱。对复杂 PDF 版面、OCR、表格结构还原等生产级解析，应优先使用 Yuxi 主项目的文档解析链路。

## JSONL chunks

如果外部系统已经完成解析和分块，可以直接使用 `build-jsonl`：

```json
{"chunk_id":"c1","file_id":"f1","content":"张三任职于甲公司。","chunk_index":0}
```

支持字段：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `content` | 是 | chunk 文本 |
| `chunk_id` | 否 | 缺失时自动按内容生成 |
| `file_id` | 否 | 缺失时使用 JSONL 文件名 |
| `chunk_index` | 否 | 缺失时使用行号 |
| `start_char_pos` | 否 | 原文件起始字符位置 |
| `end_char_pos` | 否 | 原文件结束字符位置 |
| `extraction_result` | 否 | 已有抽取结果；存在时会跳过 LLM 抽取并直接规范化 |
