# DataQuery-Agent · 电商多轮问数助手

用中文查询电商订单，查看生成的 SQL、指标口径和统计图，再围绕同一份数据继续追问。

**「那华南呢？」** 会触发上下文改写，系统沿用上轮的时间和指标，换地区重新查数。**`对上一轮结果中的「销售额」求和`** 则直接使用刚才的表格，即使数仓随后更新，计算依据也与用户看到的数据一致。

[对话示例](#对话示例) · [系统架构](#系统架构) · [技术栈](#技术栈) · [本地运行](#本地运行) · [接口与验证](#接口与验证)

## 对话示例

### 换一个地区查数

| 轮次 | 用户输入 | 系统处理 |
| --- | --- | --- |
| 1 | 统计 2025 年第一季度华东地区的成交总额 | 检索相关表、字段、指标和地区取值，生成并执行 SQL |
| 2 | 那华南呢？ | 根据同一会话的历史补全时间和指标，把地区换成华南，再次查询 |

第二轮的预期改写为「统计 2025 年第一季度华南地区的成交总额」。可以对照返回的 `trace.rewritten_query` 和 `trace.executed_sql`，检查时间范围、地区和聚合方式。

### 对刚才的表格求和

在**新会话**里发送 `按月统计2025年成交总额`。仓库的 [示例数仓](docker/mysql/dw.sql) 包含 115 笔订单，按月份汇总得到以下结果。

| 月份 | 销售额 |
| --- | ---: |
| 2025-01 | 109,030.50 |
| 2025-02 | 80,009.00 |
| 2025-03 | 90,120.00 |

这组结果支持在表格、折线图和柱状图之间切换。接着在**同一会话**发送下面这句话，保留列名两侧的 `「」`。

```text
对上一轮结果中的「销售额」求和
```

返回 **销售额合计 279,159.50**。这一步直接读取 MySQL 中的上一轮快照，用 `Decimal` 求和，跳过大模型和数仓查询。结果事件中的 `calculation.source_turn_id` 指向上一次回答。

## 本仓库的扩展

基于 [didilili/shopkeeper-agent](https://github.com/didilili/shopkeeper-agent) 的元数据检索、SQL 生成与流式展示流程，本仓库增加了以下能力。

| 功能 | 实现与边界 | 代码入口 |
| --- | --- | --- |
| 登录与会话隔离 | 使用 Argon2id 保存密码哈希，随机 Bearer 令牌有效期 1 小时。服务端保存令牌摘要，按用户校验会话归属 | [鉴权](app/api/routers/auth_router.py) · [会话](app/api/routers/session_router.py) |
| 多轮追问 | 取最近 10 条消息，筛出成功且有内容的记录交给改写节点，同时保留用户原话 | [问题改写](app/agent/nodes/rewrite_query.py) |
| 结果复用 | 每个会话保留最近一次成功结果，支持按指定数值列求和。新的成功结果会替换快照 | [快照与计算](app/services/result_calculation.py) |
| 两类 Redis 缓存 | 复用公共关键词的向量，以及预设热点问题的聚合结果。缓存读取失败时回到原始数据源 | [向量缓存](app/services/embedding_cache.py) · [热点缓存](app/services/hot_result_cache.py) |
| 结果解释与可视化 | 展示 SQL、参考指标口径、筛选和分组含义。解释超时或失败时保留数据和行数提示 | [结果处理](app/services/result_presentation.py) · [图表组件](frontend/src/components/ResultView.tsx) |
| 历史回看 | 将解释、图表配置、执行信息和计算来源随助手消息保存，重新打开会话时读取 | [消息仓储](app/repositories/mysql/meta/chat_repository.py) · [前端](frontend/src/App.tsx) |

## 系统架构

```mermaid
flowchart TD
    UI["React 对话页"] -->|"POST /api/query"| API["FastAPI 鉴权与会话归属检查"]
    API --> QS["QueryService 读取历史并记录本轮问题"]
    QS -->|"指定上一轮求和"| SNAP["读取会话快照并求和"]
    QS -->|"无有效历史且匹配预设问法"| HOT["Redis 热点结果"]
    HOT -->|"未命中"| FIX["执行固定 SQL 并准备回填"]
    QS -->|"其他问法"| RE["LangGraph 问题改写与关键词抽取"]
    RE --> COL["字段召回 · Qdrant"]
    RE --> MET["指标召回 · Qdrant"]
    RE --> VAL["字段取值召回 · Elasticsearch"]
    COL --> MERGE["从 meta 补全表字段和关联关系"]
    MET --> MERGE
    VAL --> MERGE
    MERGE --> GEN["筛选表和指标 · 补充上下文 · 生成 SQL"]
    GEN --> CHECK{"MySQL EXPLAIN 通过？"}
    CHECK -->|"是"| RUN["只读连接查询 dw"]
    CHECK -->|"否"| FIXSQL["模型纠错一次"]
    FIXSQL --> RUN
    RUN --> VIEW["生成解释和图表配置"]
    VIEW --> SAVE["事务保存回答、状态和最新快照"]
    SNAP --> SAVE
    HOT -->|"命中"| SAVE
    FIX --> SAVE
    SAVE -->|"SSE result"| UI
```

### 元数据如何参与 SQL 生成

1. **离线构建**。[构建服务](app/services/meta_knowledge_service.py) 读取 [元数据配置](conf/meta_config.yaml) 和 `dw` 库中的字段类型、示例值。表结构和指标定义写入 `meta`，字段与指标描述向量写入 Qdrant，配置的字段取值写入 Elasticsearch。
2. **在线检索**。[LangGraph 工作流](app/agent/graph.py) 并行查找相关字段、指标和实际取值。例如「华南地区成交总额」需要同时找到地区字段、华南这个取值以及成交额的计算口径。
3. **生成与执行**。合并节点按召回的 ID 补齐表和字段信息。模型根据筛选结果、数据库方言等生成 SQL。[数仓仓储](app/repositories/mysql/dw/dw_mysql_repository.py) 用 `EXPLAIN` 检查 SQL 能否解析。校验失败时，模型修正一次后直接执行。业务口径仍需结合实际 SQL 核对。

### 三种复用机制

| 存放位置 | 复用什么 | 生效范围和失效条件 |
| --- | --- | --- |
| MySQL · `chat_result_snapshot` | 上一轮结果及可求和列 | 按会话保存一份。超过 1,000 行或序列化后超过 1 MiB 时，本轮快照不可计算 |
| Redis · Embedding | 「销售额」「华南」等白名单词的向量 | 跨用户共享 24 小时。命中后省去该词的 TEI 调用，仍需向量检索 |
| Redis · 热点结果 | 2025 年按月汇总的成交额 | 无有效历史且匹配预设问法时使用，跨用户共享 120 秒。未命中时执行固定 SQL，成功后回填 |

当前热点规则只忽略空白和末尾的 `。`、`？`、`?`。改变语序或年份会进入常规流程。数仓更新后，旧结果可能保留至缓存过期。会话归属校验保护聊天记录，所有演示用户仍共享同一份数仓数据。

上一轮计算目前只识别示例中的求和句式。若快照缺失、结果为空或列无法求和，接口会返回 `error` 事件，避免用新查询的数据代替用户刚看到的结果。

## 技术栈

| 层次 | 技术 | 作用 |
| --- | --- | --- |
| Web 客户端 | React 19、TypeScript、Vite 6、Tailwind CSS、ECharts 6 | 登录、会话管理、节点进度、表格和图表 |
| API 与事件流 | Python 3.14、FastAPI、Pydantic、SSE | 请求校验、身份认证、流式返回进度和结果 |
| Agent 与模型 | LangGraph、LangChain、jieba、OpenAI 兼容接口 | 上下文改写、关键词抽取、并行检索、SQL 生成和纠错 |
| 检索 | TEI、BAAI/bge-large-zh-v1.5、Qdrant、Elasticsearch 8 + IK | 生成 1,024 维向量，检索字段、指标和字段取值 |
| 存储与缓存 | MySQL 8、SQLAlchemy 2、asyncmy、Redis 7.4 | 异步访问元数据库和数仓，保存会话与快照，复用向量和结果 |
| 开发环境 | Docker Compose、uv、pnpm、Kibana | 启动基础服务、管理依赖、调试检索 |

## 本地运行

以下步骤适用于首次部署。建议使用 Linux x86-64、Docker Compose v2、uv、Node.js 22 和 pnpm 10.33.0。Compose 中的 TEI 使用 `linux/amd64` CPU 镜像。前后端在宿主机运行。

### 1. 安装依赖并准备配置

```bash
git clone https://github.com/zhansiqi47/DataQuery-Agent.git
cd DataQuery-Agent
uv sync --locked
pnpm --dir frontend install --frozen-lockfile

cp -n .env.example .env
cp -n docker/mysql.env.example docker/mysql.env
cp -n docker/redis/users.acl.example docker/redis/users.acl
```

后续命令均在仓库根目录执行。用本地编辑器替换模板中的占位值，数据库和 Redis 分别使用独立密码，可多次运行 `openssl rand -hex 24` 生成。

| 文件 | 需要填写的内容 |
| --- | --- |
| `.env` | `LLM_API_KEY`、`SHOPKEEPER_MYSQL_PASSWORD`、`SHOPKEEPER_DW_PASSWORD`、`SHOPKEEPER_REDIS_PASSWORD` |
| `docker/mysql.env` | `MYSQL_PASSWORD` 与 `SHOPKEEPER_MYSQL_PASSWORD` 相同。另设独立的 `MYSQL_ROOT_PASSWORD` |
| `docker/redis/users.acl` | 将 `REPLACE_WITH_YOUR_PASSWORD` 换成 `SHOPKEEPER_REDIS_PASSWORD` 的值，保留前面的 `>`、键前缀和权限 |
| [conf/app_config.yaml](conf/app_config.yaml) | 核对 `llm.base_url` 和 `llm.model_name`。仓库指向 DeepSeek，模型名需与 API Key 可用的模型一致 |

真实密钥仅写入本地配置。默认 `db_meta.user` 与 Compose 和初始化 SQL 中的授权账号一致，`db_dw.user` 使用第 3 步单独创建的只读账号。

### 2. 下载模型并启动基础服务

```bash
uv run python scripts/download-embedding.py
docker compose -p shopkeeper-agent -f docker/docker-compose.yaml up -d --build
docker compose -p shopkeeper-agent -f docker/docker-compose.yaml ps
```

下载脚本从 ModelScope 获取模型并校验 SHA256，目标目录为 `docker/embedding/bge-large-zh-v1.5`。首次启动需等待 MySQL 初始化、Elasticsearch 启动和 TEI 加载模型。

```bash
curl --noproxy '*' -fsS http://127.0.0.1:8081/health
curl --noproxy '*' -fsS http://127.0.0.1:6333/collections
curl --noproxy '*' -fsS http://127.0.0.1:9200/_cluster/health
docker compose -p shopkeeper-agent -f docker/docker-compose.yaml exec redis redis-cli --user shopkeeper --askpass PING
```

Redis 输入 ACL 中的密码后应返回 `PONG`。服务启动异常时，可用 `docker compose -p shopkeeper-agent -f docker/docker-compose.yaml logs --tail=80 embedding` 查看日志，将 `embedding` 替换为对应服务名即可。

> [Compose 配置](docker/docker-compose.yaml) 面向本地开发。部分端口对外绑定，Elasticsearch 关闭了认证，请在受控网络中运行。

### 3. 首次创建数仓只读账号

空 MySQL 数据卷首次启动时会加载 [dw.sql](docker/mysql/dw.sql) 和 [meta.sql](docker/mysql/meta.sql)。已有数据卷不会自动应用脚本变更。**两个初始化脚本中含有删表语句，请勿在已有数据的库中整份重跑。**

```bash
docker compose -p shopkeeper-agent -f docker/docker-compose.yaml exec mysql mysql -uroot -p
```

输入 `MYSQL_ROOT_PASSWORD`。首次部署时，把下方占位符替换为本地 `SHOPKEEPER_DW_PASSWORD` 的实际值，再在 MySQL 提示符下执行。

```sql
CREATE USER 'shopkeeper_dw_reader'@'%' IDENTIFIED BY '<替换为数仓只读密码>';
GRANT SELECT ON dw.* TO 'shopkeeper_dw_reader'@'%';
SHOW GRANTS FOR 'shopkeeper_dw_reader'@'%';
SELECT COUNT(*) FROM dw.fact_order;
exit
```

示例订单数应为 `115`。应用使用 `db_dw` 校验和执行生成的 SQL。当前初始化脚本也给 `db_meta` 的账号授予了两个库的权限，部署到共享环境前应进一步收紧权限。

### 4. 构建元数据索引并创建登录用户

```bash
uv run python -m app.scripts.build_meta_knowledge -c conf/meta_config.yaml
uv run python -m scripts.create_user alice
```

按提示为 `alice` 设置 12–128 个字符的网页登录密码。日常启动无需重新构建索引或重复创建用户。可通过 [Qdrant 控制台](http://127.0.0.1:6333/dashboard#/collections) 查看字段和指标集合，通过 [Kibana](http://127.0.0.1:5601) 检查 `value_index`。

### 5. 启动前后端

打开两个终端，在项目根目录分别运行。

**终端一 · FastAPI 后端**

```bash
uv run fastapi dev main.py
```

**终端二 · React 前端**

```bash
pnpm --dir frontend dev --host 127.0.0.1
```

打开 [问数页面](http://127.0.0.1:5173)，用 `alice` 登录并新建会话。[Vite](frontend/vite.config.ts) 默认将 `/api` 请求转发到 `127.0.0.1:8000`。远程开发时，将服务器的 `5173` 端口转发到本机即可使用页面。若要打开 [FastAPI 调试页](http://127.0.0.1:8000/docs)，再转发 `8000`。

## 接口与验证

| 请求 | 用途 |
| --- | --- |
| `POST /api/auth/login` | 提交 `username` 和 `password`，返回 `access_token` 和有效期 |
| `GET /api/auth/me` | 获取当前用户 |
| `POST /api/sessions` | 创建会话，获取 `session_id` |
| `GET /api/sessions` | 获取当前用户的会话列表 |
| `GET /api/sessions/{session_id}/messages` | 读取指定会话的历史消息和结果展示信息 |
| `POST /api/query` | 提交 `session_id` 和 `query`，返回 `text/event-stream` |

除登录外，上述请求均携带 `Authorization: Bearer <access_token>`。[前端请求模块](frontend/src/lib/agentApi.ts) 使用 `fetch` 发出 POST 并解析 SSE。[查询路由](app/api/routers/query_router.py) 先校验会话归属，[QueryService](app/services/query_service.py) 再处理本轮请求。

打开浏览器开发者工具的 **网络 → query → 响应**，查看每条 `data:` 后的 JSON。普通问数会收到 `progress` 事件。服务端保存成功结果后再发送 `result`，流内失败会发送 `error`。判断问数是否成功时，需要同时检查 HTTP 状态和事件内容。

| 验证目标 | 操作 | 预期信号 |
| --- | --- | --- |
| 上下文改写 | 同一会话连续提问华东、华南两个问题 | `trace.rewritten_query` 保留时间与指标，`trace.executed_sql` 体现新地区 |
| 热点命中 | 120 秒内在两个新会话分别发送示例月度问题 | 缓存正常时第二次 `cache.hit` 为 `true`。首次未命中也会跳过 LangGraph |
| 快照复用 | 紧接月度结果发送示例求和指令 | `calculation.source_turn_id` 等于上轮 `turn_id`，合计为 279,159.50 |
| 会话隔离 | 使用另一个账号读取原账号的会话消息 | HTTP `404`。没有有效登录凭证时返回 `401` |
| 历史恢复 | 刷新页面并重新打开月度查询所在会话 | 可查看保存的解释、表格和图表选项 |

### 图表与历史记录的限制

图表需要 2–60 行、恰好两列，其中一列为唯一且非空的文本或日期标签，另一列为有限数值。统一的 `YYYY-MM` 或 `YYYY-MM-DD` 标签支持折线图和柱状图，其他合格标签支持柱状图。历史消息中的结果文本超过 4,000 个字符会被截断，大结果可能无法完整恢复为表格。

## 来源与许可

本项目在 [didilili/shopkeeper-agent](https://github.com/didilili/shopkeeper-agent) 基础上进行二次开发。原项目配套教程见 [ai-agents-from-zero](https://github.com/didilili/ai-agents-from-zero)。沿用 [MIT 许可证](LICENSE)，保留原作者版权声明。
