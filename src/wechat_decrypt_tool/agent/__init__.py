"""
私域运营数字分身平台 - 本地采集Agent模块

WeChat Private Ops Copilot - Local Collection Agent

本模块提供：
1. Agent配置与管理
2. 本地影子数据库
3. 与中心平台的同步机制
4. 客户360画像数据管理
5. 数字分身资产管理
6. AI建议回复接口
7. 跟进任务管理
"""

from .config import AgentConfig, get_agent_config
from .shadow_db import ShadowDatabase, get_shadow_db
from .sync_service import SyncService, get_sync_service
from .models import (
    AgentDevice,
    SyncJob,
    SyncCursor,
    Customer,
    CustomerSignal,
    CustomerStageHistory,
    CustomerSnapshot,
    FollowupTask,
    PersonaProfile,
    PersonaExample,
    AIReplySuggestion,
)

__all__ = [
    "AgentConfig",
    "get_agent_config",
    "ShadowDatabase",
    "get_shadow_db",
    "SyncService",
    "get_sync_service",
    "AgentDevice",
    "SyncJob",
    "SyncCursor",
    "Customer",
    "CustomerSignal",
    "CustomerStageHistory",
    "CustomerSnapshot",
    "FollowupTask",
    "PersonaProfile",
    "PersonaExample",
    "AIReplySuggestion",
]
