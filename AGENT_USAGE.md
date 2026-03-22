# 私域运营数字分身平台 - Agent使用指南

## 快速开始

### 1. 安装与启动

```bash
# 安装依赖
uv sync

# 启动服务（默认只监听127.0.0.1:10392）
uv run main.py
```

### 2. 初始化Agent

首次使用需要绑定到中心平台：

```bash
# 调用bootstrap接口
curl -X POST http://127.0.0.1:10392/api/ops/bootstrap \
  -H "Content-Type: application/json" \
  -d '{
    "bind_token": "your-bind-token-from-platform",
    "org_id": "your-org-id",
    "managed_account_id": "your-wxid",
    "platform_api_base": "https://your-platform.com"
  }'
```

### 3. 检查Agent状态

```bash
curl http://127.0.0.1:10392/api/ops/status
```

响应示例：
```json
{
  "device_id": "uuid",
  "machine_fingerprint": "abc123...",
  "is_bound": true,
  "can_upload": false,
  "features": {
    "ai_suggestions": true,
    "customer_signals": true,
    "persona_rebuild": true,
    "followup_tasks": true
  }
}
```

## 核心功能使用

### 数据同步

#### 首次全量同步

```bash
# 启动全量同步
curl -X POST http://127.0.0.1:10392/api/ops/sync/full \
  -H "Content-Type: application/json" \
  -d '{
    "managed_account_id": "wxid_xxx",
    "upload_media": false,
    "include_moments": true
  }'

# 响应
{
  "status": "started",
  "job_id": "uuid",
  "message": "全量同步已启动"
}
```

#### 检查同步状态

```bash
# 获取当前同步状态
curl http://127.0.0.1:10392/api/ops/sync/status

# 响应
{
  "is_running": true,
  "current_job": {
    "job_id": "uuid",
    "job_type": "full_sync",
    "status": "running",
    "stats": {
      "contacts_processed": 150,
      "messages_processed": 5000
    }
  }
}
```

#### 增量同步

```bash
# 启动增量同步（日常更新）
curl -X POST http://127.0.0.1:10392/api/ops/sync/incremental \
  -H "Content-Type: application/json" \
  -d '{
    "managed_account_id": "wxid_xxx"
  }'
```

### 客户管理

#### 列出客户

```bash
# 获取客户列表
curl "http://127.0.0.1:10392/api/ops/customers/wxid_xxx?page=1&page_size=20"

# 按阶段筛选
curl "http://127.0.0.1:10392/api/ops/customers/wxid_xxx?stage=high_intent"
```

#### 查看客户详情

```bash
curl http://127.0.0.1:10392/api/ops/customers/wxid_xxx/customer-uuid
```

#### 更新客户阶段

```bash
curl -X PATCH "http://127.0.0.1:10392/api/ops/customers/wxid_xxx/customer-uuid/stage?stage=negotiating&reason=客户表达了购买意向"
```

### 数字分身

#### 查看人设画像

```bash
curl http://127.0.0.1:10392/api/ops/persona/wxid_xxx
```

响应示例：
```json
{
  "managed_account_id": "wxid_xxx",
  "style_summary": "语气热情积极，简洁直接，喜欢用emoji",
  "tone_tags": ["emoji_爱好者", "简洁直接", "热情积极"],
  "common_openings": {
    "top_openings": [
      {"text": "你好呀", "count": 42},
      {"text": "亲，在的", "count": 35}
    ]
  },
  "emoji_patterns": {
    "frequency": 0.6,
    "top_emojis": [{"emoji": "😊", "count": 25}]
  },
  "scenario_prompts": {
    "first_contact": "你是...",
    "followup": "你是..."
  }
}
```

#### 重建人设画像

基于历史消息分析号主的聊天风格：

```bash
curl -X POST http://127.0.0.1:10392/api/ops/persona/wxid_xxx/rebuild
```

#### 管理Few-shot示例

```bash
# 列出示例
curl "http://127.0.0.1:10392/api/ops/persona/wxid_xxx/examples?scenario_type=followup"

# 添加示例
curl -X POST http://127.0.0.1:10392/api/ops/persona/wxid_xxx/examples \
  -H "Content-Type: application/json" \
  -d '{
    "scenario_type": "followup",
    "customer_stage": "high_intent",
    "example_input": "客户：这个多少钱？",
    "example_output": "这款的价格是XXX，目前有新客优惠活动...",
    "quality_score": 0.95
  }'
```

### AI建议回复

#### 生成建议回复

```bash
curl -X POST http://127.0.0.1:10392/api/ops/conversations/conv-uuid/reply-suggestions \
  -H "Content-Type: application/json" \
  -d '{
    "managed_account_id": "wxid_xxx",
    "scenario": "followup",
    "candidate_count": 3,
    "include_moments": true,
    "force_human_review": false
  }'
```

响应示例：
```json
{
  "prompt_version": "persona_v1",
  "suggestions": [
    {
      "id": "uuid",
      "strategy_label": "追问需求",
      "text": "好的，了解您的需求了。为了给您推荐更合适的方案...",
      "cited_refs": [
        {
          "type": "message",
          "id": "msg_1",
          "preview": "我想了解一下这个产品..."
        }
      ],
      "warnings": [],
      "confidence": 0.85
    },
    {
      "id": "uuid",
      "strategy_label": "价值展示",
      "text": "明白您的顾虑。这款产品确实在性价比方面很有优势...",
      "cited_refs": [...],
      "warnings": [],
      "confidence": 0.80
    }
  ]
}
```

**重要**：返回的建议中如果包含`warnings`列表，表示命中了禁忌规则，需要人工接管。

#### 反馈建议采纳情况

```bash
# 标记为采纳
curl -X POST "http://127.0.0.1:10392/api/ops/reply-suggestions/uuid/feedback?status=accepted"

# 标记为编辑后采纳
curl -X POST "http://127.0.0.1:10392/api/ops/reply-suggestions/uuid/feedback" \
  -d "status=edited&feedback_note=修改了价格信息"

# 标记为丢弃
curl -X POST "http://127.0.0.1:10392/api/ops/reply-suggestions/uuid/feedback" \
  -d "status=discarded&feedback_note=语气不符合"
```

### 跟进任务

#### 列出任务

```bash
# 列出待处理任务
curl "http://127.0.0.1:10392/api/ops/tasks/wxid_xxx?status=todo"

# 按负责人筛选
curl "http://127.0.0.1:10392/api/ops/tasks/wxid_xxx?assignee_user_id=uuid"
```

#### 创建任务

```bash
curl -X POST http://127.0.0.1:10392/api/ops/tasks/wxid_xxx \
  -H "Content-Type: application/json" \
  -d '{
    "customer_id": "customer-uuid",
    "task_type": "reply",
    "priority": 2,
    "reason": "高意向客户24小时未回复",
    "due_at": "2026-03-22T10:00:00"
  }'
```

## 配置管理

### 查看配置

```bash
curl http://127.0.0.1:10392/api/ops/config
```

### 更新配置

```bash
# 开启远程上传（谨慎操作）
curl -X POST http://127.0.0.1:10392/api/ops/config \
  -H "Content-Type: application/json" \
  -d '{
    "enable_remote_upload": true,
    "upload_media_files": false
  }'

# 调整同步间隔
curl -X POST http://127.0.0.1:10392/api/ops/config \
  -H "Content-Type: application/json" \
  -d '{
    "auto_sync_interval_seconds": 300
  }'
```

### 解绑Agent

```bash
curl -X POST http://127.0.0.1:10392/api/ops/unbind
```

## 统计与监控

### 获取统计数据

```bash
curl http://127.0.0.1:10392/api/ops/stats/wxid_xxx
```

响应示例：
```json
{
  "managed_account_id": "wxid_xxx",
  "stats": {
    "source_contacts": 150,
    "source_conversations": 80,
    "source_messages": 50000,
    "source_moments": 200,
    "customers": 120,
    "last_sync": {
      "type": "full_sync",
      "status": "success",
      "finished_at": "2026-03-21T08:00:00"
    }
  }
}
```

### 心跳检测

```bash
curl -X POST http://127.0.0.1:10392/api/ops/heartbeat
```

## 最佳实践

### 1. 日常运营流程

```
1. 早上检查同步状态
   curl http://127.0.0.1:10392/api/ops/sync/status

2. 如有需要，启动增量同步
   curl -X POST http://127.0.0.1:10392/api/ops/sync/incremental ...

3. 查看跟进任务列表
   curl http://127.0.0.1:10392/api/ops/tasks/wxid_xxx

4. 针对高优先级客户生成AI建议回复
   curl -X POST http://127.0.0.1:10392/api/ops/conversations/.../reply-suggestions

5. 人工确认后发送消息（在微信客户端）

6. 反馈AI建议采纳情况
   curl -X POST http://127.0.0.1:10392/api/ops/reply-suggestions/.../feedback
```

### 2. 首次接入流程

```
1. 登录PC微信，完成手机聊天记录同步

2. 启动Agent服务
   uv run main.py

3. 调用bootstrap绑定到平台
   curl -X POST http://127.0.0.1:10392/api/ops/bootstrap ...

4. 使用原解密功能解密数据库
   （访问 http://127.0.0.1:10392 前端界面操作）

5. 启动首次全量同步
   curl -X POST http://127.0.0.1:10392/api/ops/sync/full ...

6. 等待同步完成后，在中心平台查看客户数据

7. 重建号主人设画像
   curl -X POST http://127.0.0.1:10392/api/ops/persona/wxid_xxx/rebuild
```

### 3. 安全建议

1. **不要**将 `WECHAT_AGENT_ALLOW_REMOTE` 设置为 `1`，除非在受控的开发环境
2. **谨慎**开启 `enable_remote_upload`，确保了解数据上传范围
3. **定期**备份 `output/agent_shadow.db` 和 `output/agent_config.json`
4. **不要**将解密密钥硬编码或提交到版本控制

## 故障排查

### 同步卡住

```bash
# 检查同步状态
curl http://127.0.0.1:10392/api/ops/sync/status

# 如果长时间无响应，可能需要重启服务
# 同步任务会保留在数据库中，可以查看历史记录
curl http://127.0.0.1:10392/api/ops/sync/jobs/wxid_xxx
```

### AI建议生成失败

1. 检查人设画像是否存在：
   ```bash
   curl http://127.0.0.1:10392/api/ops/persona/wxid_xxx
   ```

2. 如果不存在，先重建人设：
   ```bash
   curl -X POST http://127.0.0.1:10392/api/ops/persona/wxid_xxx/rebuild
   ```

### 数据库错误

影子数据库位于 `output/agent_shadow.db`，如损坏可：
1. 停止Agent服务
2. 备份并删除 `output/agent_shadow.db`
3. 重启服务（会自动重建表结构）
4. 重新执行全量同步

## 注意事项

1. **仅限个人使用**：本工具仅供学习研究使用
2. **数据隐私**：请妥善保管解密后的数据
3. **合规使用**：请遵守相关法律法规
4. **密钥安全**：解密密钥不要泄露给他人

## 相关文档

- [架构文档](AGENT_ARCHITECTURE.md) - 详细架构设计
- [README.md](README.md) - 原项目说明
