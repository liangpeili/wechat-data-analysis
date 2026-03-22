# 私域运营数字分身平台 - Agent架构文档

## 1. 概述

本文档描述基于WeChatDataAnalysis仓库改造的**本地采集Agent**架构设计。

### 1.1 设计原则

1. **本地化优先**：所有敏感操作（密钥管理、数据解密）都在本地完成
2. **可控上传**：数据上传到中心平台需要显式授权
3. **AI只给建议**：不自动发送消息，所有回复需人工确认
4. **密钥隔离**：解密密钥永不进入业务数据库

### 1.2 架构定位

```
┌─────────────────────────────────────────────────────────────┐
│                     中心平台 (私有化部署)                      │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐    │
│  │ Web控制台 │  │ CRM核心  │  │ AI编排器 │  │ 任务调度 │    │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘  └────┬─────┘    │
│       └─────────────┴─────────────┴─────────────┘           │
│                         │                                   │
│                    API Gateway                             │
│                         │                                   │
└─────────────────────────┼───────────────────────────────────┘
                          │ HTTPS/TLS
                          │
┌─────────────────────────┼───────────────────────────────────┐
│                    Windows PC (本地)                         │
│  ┌──────────────────────┼──────────────────────────────┐   │
│  │                      ▼                               │   │
│  │              ┌──────────────┐                        │   │
│  │              │  本地Agent    │  ← 本文档描述范围       │   │
│  │              │ (Electron+FastAPI)                     │   │
│  │              └──────┬───────┘                        │   │
│  │                     │                                │   │
│  │         ┌──────────┼──────────┐                     │   │
│  │         ▼          ▼          ▼                     │   │
│  │  ┌──────────┐ ┌──────────┐ ┌──────────┐            │   │
│  │  │ 微信检测 │ │ 数据解密 │ │ 影子数据库│            │   │
│  │  └──────────┘ └──────────┘ └──────────┘            │   │
│  │                                                     │   │
│  │  ┌──────────────────────────────────────────────┐  │   │
│  │  │           PC 微信 (官方客户端)                 │  │   │
│  │  │  - 消息同步    - 朋友圈浏览                    │  │   │
│  │  │  - 本地数据库  - 本地缓存                      │  │   │
│  │  └──────────────────────────────────────────────┘  │   │
│  └──────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
```

## 2. 模块架构

### 2.1 Agent模块结构

```
src/wechat_decrypt_tool/agent/
├── __init__.py           # 模块导出
├── config.py             # Agent配置管理
├── models.py             # 数据模型定义
├── shadow_db.py          # 本地影子数据库
├── sync_service.py       # 同步服务
├── persona_service.py    # 数字分身服务
└── ai_service.py         # AI服务
```

### 2.2 模块职责

| 模块 | 职责 | 关键功能 |
|------|------|----------|
| `config.py` | Agent配置管理 | 设备指纹、平台连接、功能开关 |
| `models.py` | 数据模型 | SyncJob、Customer、PersonaProfile等 |
| `shadow_db.py` | 本地数据存储 | SQLite存储CRM数据、同步状态 |
| `sync_service.py` | 数据同步 | 全量/增量同步、游标管理 |
| `persona_service.py` | 数字分身 | 人设画像、Few-shot管理 |
| `ai_service.py` | AI能力 | 建议回复、客户快照生成 |

## 3. 数据模型

### 3.1 源数据域（Source Tables）

存储从微信数据库提取的原始数据：

- `source_contacts` - 联系人
- `source_conversations` - 会话
- `source_messages` - 消息（核心大表）
- `source_moments` - 朋友圈

**设计原则**：
- 保留原始ID（source_xxx_id）用于幂等去重
- 存储必要的结构化字段
- 大字段（raw_payload）使用JSON压缩存储
- 不上传原始微信数据库文件

### 3.2 业务域（Business Tables）

CRM核心业务数据：

- `customers` - 客户主表
- `customer_signals` - 客户信号（需求、顾虑等）
- `customer_stage_history` - 阶段流转历史
- `customer_snapshots` - 客户快照（AI生成摘要）
- `followup_tasks` - 跟进任务

### 3.3 资产域（Asset Tables）

数字分身相关：

- `persona_profiles` - 人设画像
- `persona_examples` - Few-shot示例库
- `ai_reply_suggestions` - AI建议回复记录

## 4. 安全设计

### 4.1 本地访问限制

```python
# Agent运营API只允许本地访问
@app.middleware("http")
async def _enforce_localhost_for_agent_ops(request: Request, call_next):
    if request.url.path.startswith("/api/ops/"):
        client_host = request.client.host
        if client_host not in {"127.0.0.1", "localhost", "::1"}:
            return JSONResponse(status_code=403, ...)
```

### 4.2 密钥管理策略

| 模式 | 说明 | 适用场景 |
|------|------|----------|
| `local_only` | 密钥仅存本地内存 | 默认，最安全 |
| `kms_ref` | 密钥存KMS，本地存引用 | 企业环境 |
| `manual_only` | 每次手动输入 | 临时使用 |

### 4.3 数据传输

- Agent与平台通信使用TLS
- 敏感配置（bind_token）本地存储
- 支持上传关闭（enable_remote_upload）

## 5. API清单

### 5.1 Agent运营API（本地only）

基础路径：`/api/ops/`

| 路径 | 方法 | 说明 |
|------|------|------|
| `/bootstrap` | POST | 初始化Agent绑定 |
| `/status` | GET | 获取Agent状态 |
| `/config` | POST | 更新Agent配置 |
| `/unbind` | POST | 解绑Agent |
| `/sync/full` | POST | 启动全量同步 |
| `/sync/incremental` | POST | 启动增量同步 |
| `/sync/status` | GET | 获取同步状态 |
| `/sync/jobs/{id}` | GET | 列出同步任务 |
| `/customers/{id}` | GET | 列出客户 |
| `/customers/{id}/{cid}` | GET | 客户详情 |
| `/persona/{id}` | GET | 获取人设画像 |
| `/persona/{id}/rebuild` | POST | 重建人设画像 |
| `/conversations/{id}/reply-suggestions` | POST | 生成建议回复 |
| `/tasks/{id}` | GET/POST | 跟进任务管理 |
| `/stats/{id}` | GET | 统计数据 |
| `/heartbeat` | POST | Agent心跳 |

### 5.2 数据格式

#### 客户数据结构

```json
{
  "id": "uuid",
  "display_name": "张三",
  "stage": "high_intent",
  "intent_score": 82.5,
  "health_score": 75.0,
  "last_interaction_at": "2026-03-21T10:00:00Z",
  "last_moment_at": "2026-03-20T08:00:00Z",
  "assignee_user_id": "uuid"
}
```

#### 建议回复结构

```json
{
  "prompt_version": "persona_v1",
  "suggestions": [
    {
      "id": "uuid",
      "strategy_label": "追问需求",
      "text": "上次你提到更在意使用效果...",
      "cited_refs": [
        {"type": "message", "id": "msg_1", "preview": "..."}
      ],
      "warnings": [],
      "confidence": 0.85
    }
  ]
}
```

## 6. 同步机制

### 6.1 全量同步流程

```
1. 扫描微信数据库目录
2. 提取联系人 -> source_contacts
3. 提取会话 -> source_conversations
4. 提取消息（分批）-> source_messages
5. 提取朋友圈 -> source_moments
6. 初始化同步游标
7. 上报同步完成状态
```

### 6.2 增量同步流程

```
1. 读取上次游标（cursor_value）
2. 扫描新增/变更数据
3. 批量写入影子数据库
4. 更新游标位置
5. 上报增量数据（如开启上传）
```

### 6.3 游标管理

| 游标类型 | 字段 | 说明 |
|----------|------|------|
| message | sort_seq | 消息排序序列号 |
| conversation | last_message_time | 最后消息时间 |
| moment | publish_time | 朋友圈发布时间 |
| contact | last_modified | 联系人修改时间 |

## 7. 数字分身资产

### 7.1 风格画像（PersonaProfile）

```python
{
  "style_summary": "语气热情积极，简洁直接，喜欢用emoji",
  "tone_tags": ["emoji_爱好者", "简洁直接", "热情积极"],
  "common_openings": {
    "top_openings": [{"text": "你好呀", "count": 42}]
  },
  "emoji_patterns": {
    "frequency": 0.6,
    "top_emojis": [{"emoji": "😊", "count": 25}]
  },
  "taboo_rules": {
    "rules": [
      {"type": "promise", "rule": "不做无法兑现的承诺"}
    ]
  }
}
```

### 7.2 场景Prompt

运行时拼装：

```
system_rule + persona_profile + scenario_prompt + 
customer_snapshot + latest_messages + product_knowledge + few_shot_examples
```

### 7.3 Few-shot示例

```python
{
  "scenario_type": "followup",
  "customer_stage": "high_intent",
  "example_input": "客户：这个多少钱？\n运营者：",
  "example_output": "这款的价格是XXX，目前有新客优惠活动...",
  "quality_score": 0.95
}
```

## 8. AI建议回复规则

### 8.1 V1约束

1. **只生成建议**：不自动发送任何消息
2. **引用依据**：每条建议必须附带来源引用
3. **禁忌检查**：命中禁忌规则时必须提示人工接管
4. **反馈闭环**：记录采纳/编辑/丢弃反馈

### 8.2 生成流程

```
1. 获取人设画像
2. 获取对话上下文（最近消息）
3. 获取客户快照
4. 构建系统Prompt
5. 调用LLM生成候选回复
6. 禁忌规则检查
7. 提取引用依据
8. 保存并返回建议
```

## 9. 部署配置

### 9.1 环境变量

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `WECHAT_TOOL_HOST` | 监听地址 | `127.0.0.1` |
| `WECHAT_TOOL_PORT` | 监听端口 | `10392` |
| `WECHAT_AGENT_ALLOW_REMOTE` | 允许远程访问Agent API | `0` |
| `WECHAT_AGENT_LLM_ENABLED` | 启用LLM | `false` |
| `WECHAT_AGENT_LLM_API_KEY` | LLM API密钥 | `` |
| `WECHAT_AGENT_LLM_MODEL` | LLM模型 | `gpt-4o-mini` |

### 9.2 配置文件

位置：`output/agent_config.json`

```json
{
  "version": "1.0.0",
  "platform_api_base": "https://your-platform.com",
  "org_id": "your-org-id",
  "managed_account_id": "your-account-id",
  "bind_token": "your-bind-token",
  "enable_remote_upload": false,
  "upload_media_files": false,
  "key_storage_mode": "local_only"
}
```

## 10. 开发路线图

### P0：底座改造（已完成）
- [x] Agent配置管理
- [x] 本地影子数据库
- [x] 全量/增量同步框架
- [x] 本地API安全限制

### P1：CRM核心
- [x] 客户数据模型
- [x] 阶段管理
- [x] 任务系统
- [ ] 前端CRM界面

### P2：数字分身
- [x] 风格画像分析
- [x] Few-shot管理
- [x] AI建议回复
- [ ] Prompt A/B测试

### P3：团队化
- [ ] 客户分配机制
- [ ] 权限体系
- [ ] 运营看板
- [ ] 中心平台对接

## 11. 注意事项

1. **仅限个人使用**：本工具仅供学习研究，使用者需自行承担风险
2. **数据隐私**：解密后的数据包含个人隐私，请谨慎处理
3. **合规使用**：请遵守相关法律法规，不得用于非法目的
4. **密钥安全**：请妥善保管解密密钥，不要泄露给他人
