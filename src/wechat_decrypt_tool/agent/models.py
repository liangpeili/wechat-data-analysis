"""
Agent数据模型定义

定义本地影子数据库的数据模型，包括：
- 同步任务管理
- 客户数据
- 数字分身资产
- AI建议回复
- 跟进任务
"""

import enum
from datetime import datetime
from typing import Optional, List
from dataclasses import dataclass, field


class SyncJobStatus(str, enum.Enum):
    """同步任务状态"""
    QUEUED = "queued"
    RUNNING = "running"
    PARTIAL_SUCCESS = "partial_success"
    SUCCESS = "success"
    FAILED = "failed"
    PAUSED = "paused"


class SyncJobType(str, enum.Enum):
    """同步任务类型"""
    BOOTSTRAP = "bootstrap"
    FULL_SYNC = "full_sync"
    INCREMENTAL = "incremental"
    REBUILD_PERSONA = "rebuild_persona"
    REBUILD_CUSTOMER = "rebuild_customer"


class CustomerStage(str, enum.Enum):
    """客户阶段"""
    NEW_LEAD = "new_lead"           # 新线索
    CONNECTED = "connected"         # 已建立联系
    NEED_IDENTIFIED = "need_identified"  # 需求明确
    HIGH_INTENT = "high_intent"     # 高意向
    NEGOTIATING = "negotiating"     # 洽谈中
    WON = "won"                     # 已成交
    REPEAT = "repeat"               # 复购中
    SILENT_RISK = "silent_risk"     # 沉默风险


class SignalType(str, enum.Enum):
    """信号类型"""
    NEED = "need"                   # 需求
    BUDGET = "budget"               # 预算
    IDENTITY = "identity"           # 身份
    OBJECTION = "objection"         # 顾虑
    EMOTION = "emotion"             # 情绪
    PURCHASE = "purchase"           # 购买
    RISK = "risk"                   # 风险
    LIFE_EVENT = "life_event"       # 生活事件
    INTEREST = "interest"           # 兴趣
    NEXT_STEP = "next_step"         # 下一步


class TaskStatus(str, enum.Enum):
    """任务状态"""
    TODO = "todo"
    DOING = "doing"
    DONE = "done"
    CANCELLED = "cancelled"
    SNOOZED = "snoozed"


class TaskType(str, enum.Enum):
    """任务类型"""
    REPLY = "reply"
    CHECK_MOMENT = "check_moment"
    CALL = "call"
    MANUAL_FOLLOWUP = "manual_followup"
    REENGAGE = "reengage"


@dataclass
class AgentDevice:
    """Agent设备信息"""
    id: str
    org_id: str
    managed_account_id: Optional[str]
    machine_fingerprint: str
    hostname: str
    os_version: str
    agent_version: str
    local_api_base: str
    status: str  # online / offline / disabled
    capabilities: dict = field(default_factory=dict)
    last_heartbeat_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class SyncJob:
    """同步任务"""
    id: str
    org_id: str
    managed_account_id: str
    agent_device_id: str
    job_type: SyncJobType
    status: SyncJobStatus
    cursor_from: Optional[str] = None
    cursor_to: Optional[str] = None
    stats: dict = field(default_factory=dict)
    error_message: Optional[str] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class SyncCursor:
    """同步游标"""
    managed_account_id: str
    cursor_type: str  # message / conversation / moment / contact
    cursor_value: str
    cursor_meta: dict = field(default_factory=dict)
    updated_at: Optional[datetime] = None


@dataclass
class SourceContact:
    """原始联系人"""
    id: str
    managed_account_id: str
    source_contact_id: str
    source_username: Optional[str]
    nickname: Optional[str]
    remark: Optional[str]
    avatar_url: Optional[str]
    gender: Optional[int]
    region: Optional[str]
    is_group: bool = False
    phone_hash: Optional[str] = None
    raw_profile: dict = field(default_factory=dict)
    first_seen_at: Optional[datetime] = None
    last_seen_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class SourceConversation:
    """原始会话"""
    id: str
    managed_account_id: str
    source_conversation_id: str
    source_contact_id: Optional[str]
    conversation_type: str  # single / group / filehelper / official
    title: Optional[str]
    last_message_at: Optional[datetime] = None
    last_message_preview: Optional[str] = None
    unread_hint: int = 0
    raw_meta: dict = field(default_factory=dict)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class SourceMessage:
    """原始消息"""
    id: str
    managed_account_id: str
    conversation_id: str
    content_hash: str
    source_server_id: Optional[str] = None
    source_local_id: Optional[str] = None
    source_sender_id: Optional[str] = None
    is_from_owner: bool = False
    message_type: str = ""
    message_subtype: Optional[str] = None
    sent_at: Optional[datetime] = None
    content_text: Optional[str] = None
    rendered_text: Optional[str] = None
    entities: dict = field(default_factory=dict)
    media_refs: dict = field(default_factory=dict)
    raw_payload: dict = field(default_factory=dict)
    source_updated_at: Optional[datetime] = None
    imported_at: Optional[datetime] = None
    created_at: Optional[datetime] = None


@dataclass
class SourceMoment:
    """原始朋友圈"""
    id: str
    managed_account_id: str
    source_contact_id: str
    source_moment_id: str
    published_at: datetime
    text_content: Optional[str]
    media_count: int = 0
    location_text: Optional[str] = None
    visibility_source: str = "visible_live"  # visible_live / local_cache / manual_note
    asset_refs: dict = field(default_factory=dict)
    raw_payload: dict = field(default_factory=dict)
    source_updated_at: Optional[datetime] = None
    imported_at: Optional[datetime] = None
    created_at: Optional[datetime] = None


@dataclass
class Customer:
    """CRM客户主表"""
    id: str
    org_id: str
    managed_account_id: str
    primary_contact_id: str
    display_name: str
    customer_code: Optional[str]
    status: str = "active"  # active / archived
    stage: CustomerStage = CustomerStage.NEW_LEAD
    source_channel: Optional[str] = None
    assignee_user_id: Optional[str] = None
    intent_score: float = 0.0
    health_score: float = 0.0
    last_interaction_at: Optional[datetime] = None
    last_moment_at: Optional[datetime] = None
    last_stage_changed_at: Optional[datetime] = None
    profile_version: int = 1
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class CustomerContactMap:
    """客户与联系人映射"""
    customer_id: str
    contact_id: str
    is_primary: bool = False
    confidence: float = 1.0
    merge_reason: Optional[str] = None
    created_at: Optional[datetime] = None


@dataclass
class CustomerSignal:
    """客户信号（从聊天/朋友圈提取）"""
    id: str
    customer_id: str
    signal_type: SignalType
    signal_value: str
    normalized_value: Optional[str] = None
    confidence: float = 0.0
    source_kind: str = "message"  # message / moment / manual / rule / llm
    evidence_refs: dict = field(default_factory=dict)
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None
    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class CustomerStageHistory:
    """客户阶段流转历史"""
    id: str
    customer_id: str
    from_stage: Optional[CustomerStage]
    to_stage: CustomerStage
    reason: Optional[str] = None
    trigger_type: str = "manual"  # manual / rule / llm / workflow
    evidence_refs: dict = field(default_factory=dict)
    operator_user_id: Optional[str] = None
    changed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None


@dataclass
class CustomerSnapshot:
    """客户最新摘要快照"""
    customer_id: str
    latest_summary: Optional[str] = None
    need_summary: Optional[str] = None
    objection_summary: Optional[str] = None
    products_of_interest: List[str] = field(default_factory=list)
    next_best_action: Optional[str] = None
    latest_stage: Optional[str] = None
    summary_embedding: Optional[bytes] = None
    evidence_refs: dict = field(default_factory=dict)
    refreshed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class FollowupTask:
    """跟进任务"""
    id: str
    org_id: str
    customer_id: str
    managed_account_id: str
    assignee_user_id: Optional[str]
    task_type: TaskType
    priority: int = 1
    status: TaskStatus = TaskStatus.TODO
    generated_by: str = "manual"  # manual / rule / llm
    reason: Optional[str] = None
    context_refs: dict = field(default_factory=dict)
    due_at: Optional[datetime] = None
    reminder_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class PersonaProfile:
    """号主人设画像"""
    managed_account_id: str
    style_summary: Optional[str] = None
    tone_tags: List[str] = field(default_factory=list)
    common_openings: dict = field(default_factory=dict)
    common_closings: dict = field(default_factory=dict)
    emoji_patterns: dict = field(default_factory=dict)
    taboo_rules: dict = field(default_factory=dict)
    escalation_rules: dict = field(default_factory=dict)
    scenario_prompts: dict = field(default_factory=dict)
    built_from_range: dict = field(default_factory=dict)
    evidence_refs: dict = field(default_factory=dict)
    version: int = 1
    refreshed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class PersonaExample:
    """Few-shot示例"""
    id: str
    managed_account_id: str
    scenario_type: str
    customer_stage: Optional[str]
    example_input: str
    example_output: str
    quality_score: float = 0.0
    source_message_refs: dict = field(default_factory=dict)
    embedding: Optional[bytes] = None
    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class AIReplySuggestion:
    """AI建议回复"""
    id: str
    customer_id: str
    managed_account_id: str
    conversation_id: str
    prompt_version: str
    model_name: str
    suggestion_text: str
    strategy_label: str
    request_context: dict = field(default_factory=dict)
    cited_refs: dict = field(default_factory=dict)
    status: str = "generated"  # generated / accepted / edited / discarded
    feedback_note: Optional[str] = None
    latency_ms: int = 0
    created_by_user_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
