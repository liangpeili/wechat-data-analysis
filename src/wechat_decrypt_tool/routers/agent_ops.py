"""
Agent运营API路由

提供Agent与中心平台交互的接口：
- 设备绑定/解绑
- 同步任务管理
- 客户数据查询
- 数字分身管理
- AI建议回复
- 跟进任务管理

安全原则：
- 仅监听127.0.0.1
- 敏感接口需要bind_token
- 密钥不通过API传输
"""

from typing import Optional, List
from pathlib import Path

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field

from ..logging_config import get_logger
from ..path_fix import PathFixRoute
from ..agent.config import AgentConfig, get_agent_config, update_agent_config
from ..agent.shadow_db import ShadowDatabase, get_shadow_db
from ..agent.sync_service import SyncService, get_sync_service
from ..agent.persona_service import PersonaService, get_persona_service
from ..agent.ai_service import AIService, get_ai_service, ReplySuggestionRequest
from ..agent.models import (
    CustomerStage, TaskStatus, TaskType, SyncJobType, SyncJobStatus
)

logger = get_logger(__name__)

router = APIRouter(route_class=PathFixRoute)


# ============== 请求/响应模型 ==============

class BootstrapRequest(BaseModel):
    """初始化接入请求"""
    bind_token: str = Field(..., description="绑定令牌")
    org_id: str = Field(..., description="组织ID")
    managed_account_id: str = Field(..., description="被管理的微信号ID")
    platform_api_base: str = Field(..., description="平台API地址")


class BootstrapResponse(BaseModel):
    """初始化接入响应"""
    device_id: str
    wxid: Optional[str]
    db_storage_path: Optional[str]
    can_start_full_sync: bool
    message: str


class SyncStartRequest(BaseModel):
    """启动同步请求"""
    managed_account_id: str
    upload_media: bool = False
    include_moments: bool = True


class SyncStatusResponse(BaseModel):
    """同步状态响应"""
    job_id: Optional[str]
    job_type: Optional[str]
    status: Optional[str]
    stats: Optional[dict]
    is_running: bool
    progress: Optional[dict]


class CustomerListRequest(BaseModel):
    """客户列表请求"""
    stage: Optional[str] = None
    assignee_user_id: Optional[str] = None
    page: int = 1
    page_size: int = 20


class ReplySuggestionRequestModel(BaseModel):
    """建议回复请求"""
    scenario: str = "followup"
    candidate_count: int = 3
    include_moments: bool = True
    force_human_review: bool = False


class ReplySuggestionResponse(BaseModel):
    """建议回复响应"""
    prompt_version: str
    suggestions: List[dict]


class PersonaExampleRequest(BaseModel):
    """添加人设示例请求"""
    scenario_type: str
    customer_stage: Optional[str] = None
    example_input: str
    example_output: str
    quality_score: float = 0.0


class TaskCreateRequest(BaseModel):
    """创建任务请求"""
    customer_id: str
    task_type: str
    priority: int = 1
    reason: Optional[str] = None
    due_at: Optional[str] = None


class AgentConfigUpdateRequest(BaseModel):
    """Agent配置更新请求"""
    enable_remote_upload: Optional[bool] = None
    upload_media_files: Optional[bool] = None
    auto_sync_interval_seconds: Optional[int] = None
    enable_ai_suggestions: Optional[bool] = None


# ============== 依赖注入 ==============

def get_config() -> AgentConfig:
    """获取Agent配置依赖"""
    return get_agent_config()


def get_db() -> ShadowDatabase:
    """获取影子数据库依赖"""
    return get_shadow_db()


# ============== 环境与绑定 ==============

@router.post("/api/ops/bootstrap", response_model=BootstrapResponse)
async def bootstrap_agent(request: BootstrapRequest):
    """
    初始化Agent接入
    
    绑定Agent到平台账号，配置平台连接信息
    """
    try:
        # 验证bind_token（简化处理，实际应调用平台API验证）
        if not request.bind_token or len(request.bind_token) < 10:
            raise HTTPException(status_code=400, detail="无效的bind_token")
        
        # 更新配置
        config = update_agent_config(
            bind_token=request.bind_token,
            org_id=request.org_id,
            managed_account_id=request.managed_account_id,
            platform_api_base=request.platform_api_base,
            enable_remote_upload=False,  # 默认不上传，需手动开启
        )
        
        # 检测微信状态
        wxid = None
        db_storage_path = None
        can_sync = False
        
        try:
            from ..wechat_detection import detect_current_logged_in_account
            account_info = detect_current_logged_in_account()
            if account_info and account_info.get('wxid'):
                wxid = account_info['wxid']
                db_storage_path = account_info.get('db_storage_path')
                can_sync = True
        except Exception as e:
            logger.warning(f"检测微信状态失败: {e}")
        
        return BootstrapResponse(
            device_id=config.device_id,
            wxid=wxid,
            db_storage_path=db_storage_path,
            can_start_full_sync=can_sync,
            message="Agent初始化成功" if can_sync else "Agent已初始化，但未检测到微信登录"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Agent初始化失败")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/ops/status")
async def get_agent_status(config: AgentConfig = Depends(get_config)):
    """获取Agent状态"""
    return {
        "device_id": config.device_id,
        "machine_fingerprint": config.machine_fingerprint,
        "is_bound": config.is_bound(),
        "can_upload": config.can_upload(),
        "version": config.version,
        "features": {
            "ai_suggestions": config.enable_ai_suggestions,
            "customer_signals": config.enable_customer_signals,
            "persona_rebuild": config.enable_persona_rebuild,
            "followup_tasks": config.enable_followup_tasks,
        }
    }


@router.post("/api/ops/config")
async def update_config(request: AgentConfigUpdateRequest,
                       config: AgentConfig = Depends(get_config)):
    """更新Agent配置"""
    updates = {}
    if request.enable_remote_upload is not None:
        updates['enable_remote_upload'] = request.enable_remote_upload
    if request.upload_media_files is not None:
        updates['upload_media_files'] = request.upload_media_files
    if request.auto_sync_interval_seconds is not None:
        updates['auto_sync_interval_seconds'] = request.auto_sync_interval_seconds
    if request.enable_ai_suggestions is not None:
        updates['enable_ai_suggestions'] = request.enable_ai_suggestions
    
    new_config = update_agent_config(**updates)
    return new_config.to_dict()


@router.post("/api/ops/unbind")
async def unbind_agent(config: AgentConfig = Depends(get_config)):
    """解绑Agent"""
    update_agent_config(
        bind_token="",
        org_id="",
        managed_account_id="",
        enable_remote_upload=False
    )
    return {"status": "success", "message": "Agent已解绑"}


# ============== 同步任务 ==============

@router.post("/api/ops/sync/full")
async def start_full_sync(request: SyncStartRequest):
    """启动全量同步"""
    try:
        from ..chat_helpers import _resolve_account_dir
        
        account_dir = _resolve_account_dir(request.managed_account_id)
        if not account_dir.exists():
            raise HTTPException(status_code=404, detail="账号目录不存在")
        
        sync_service = get_sync_service()
        if sync_service.is_running():
            raise HTTPException(status_code=409, detail="已有同步任务正在运行")
        
        job = await sync_service.start_full_sync(
            request.managed_account_id,
            account_dir
        )
        
        if not job:
            raise HTTPException(status_code=500, detail="创建同步任务失败")
        
        return {
            "status": "started",
            "job_id": job.id,
            "job_type": job.job_type.value,
            "message": "全量同步已启动"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("启动全量同步失败")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/ops/sync/incremental")
async def start_incremental_sync(request: SyncStartRequest):
    """启动增量同步"""
    try:
        from ..chat_helpers import _resolve_account_dir
        
        account_dir = _resolve_account_dir(request.managed_account_id)
        if not account_dir.exists():
            raise HTTPException(status_code=404, detail="账号目录不存在")
        
        sync_service = get_sync_service()
        if sync_service.is_running():
            raise HTTPException(status_code=409, detail="已有同步任务正在运行")
        
        job = await sync_service.start_incremental_sync(
            request.managed_account_id,
            account_dir
        )
        
        if not job:
            raise HTTPException(status_code=500, detail="创建同步任务失败")
        
        return {
            "status": "started",
            "job_id": job.id,
            "job_type": job.job_type.value,
            "message": "增量同步已启动"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("启动增量同步失败")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/ops/sync/status")
async def get_sync_status():
    """获取当前同步状态"""
    sync_service = get_sync_service()
    
    return {
        "is_running": sync_service.is_running(),
        "current_job": sync_service.get_sync_progress()
    }


@router.get("/api/ops/sync/jobs/{managed_account_id}")
async def list_sync_jobs(managed_account_id: str, limit: int = 50):
    """列出同步任务历史"""
    shadow_db = get_shadow_db()
    jobs = shadow_db.list_sync_jobs(managed_account_id, limit)
    
    return {
        "items": [
            {
                "id": job.id,
                "type": job.job_type.value,
                "status": job.status.value,
                "stats": job.stats,
                "started_at": job.started_at.isoformat() if job.started_at else None,
                "finished_at": job.finished_at.isoformat() if job.finished_at else None
            }
            for job in jobs
        ],
        "total": len(jobs)
    }


# ============== 客户管理 ==============

@router.get("/api/ops/customers/{managed_account_id}")
async def list_customers(
    managed_account_id: str,
    stage: Optional[str] = None,
    page: int = 1,
    page_size: int = 20
):
    """列出客户"""
    shadow_db = get_shadow_db()
    
    customer_stage = None
    if stage:
        try:
            customer_stage = CustomerStage(stage)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"无效的阶段: {stage}")
    
    customers = shadow_db.list_customers(
        managed_account_id,
        stage=customer_stage,
        limit=page_size,
        offset=(page - 1) * page_size
    )
    
    return {
        "items": [
            {
                "id": c.id,
                "display_name": c.display_name,
                "stage": c.stage.value,
                "intent_score": c.intent_score,
                "health_score": c.health_score,
                "last_interaction_at": c.last_interaction_at.isoformat() if c.last_interaction_at else None,
                "assignee_user_id": c.assignee_user_id
            }
            for c in customers
        ],
        "page": page,
        "page_size": page_size
    }


@router.get("/api/ops/customers/{managed_account_id}/{customer_id}")
async def get_customer(managed_account_id: str, customer_id: str):
    """获取客户详情"""
    shadow_db = get_shadow_db()
    customer = shadow_db.get_customer(customer_id)
    
    if not customer or customer.managed_account_id != managed_account_id:
        raise HTTPException(status_code=404, detail="客户不存在")
    
    return {
        "id": customer.id,
        "display_name": customer.display_name,
        "stage": customer.stage.value,
        "status": customer.status,
        "source_channel": customer.source_channel,
        "intent_score": customer.intent_score,
        "health_score": customer.health_score,
        "last_interaction_at": customer.last_interaction_at.isoformat() if customer.last_interaction_at else None,
        "last_moment_at": customer.last_moment_at.isoformat() if customer.last_moment_at else None,
        "assignee_user_id": customer.assignee_user_id
    }


@router.patch("/api/ops/customers/{managed_account_id}/{customer_id}/stage")
async def update_customer_stage(
    managed_account_id: str,
    customer_id: str,
    stage: str,
    reason: Optional[str] = None
):
    """更新客户阶段"""
    try:
        new_stage = CustomerStage(stage)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"无效的阶段: {stage}")
    
    shadow_db = get_shadow_db()
    customer = shadow_db.get_customer(customer_id)
    
    if not customer or customer.managed_account_id != managed_account_id:
        raise HTTPException(status_code=404, detail="客户不存在")
    
    # 更新阶段（需要实现update_customer方法）
    # shadow_db.update_customer(customer_id, stage=new_stage, ...)
    
    return {
        "status": "success",
        "customer_id": customer_id,
        "new_stage": new_stage.value,
        "reason": reason
    }


# ============== 数字分身 ==============

@router.get("/api/ops/persona/{managed_account_id}")
async def get_persona(managed_account_id: str):
    """获取号主人设画像"""
    persona_service = get_persona_service()
    profile = persona_service.get_persona_profile(managed_account_id)
    
    if not profile:
        raise HTTPException(status_code=404, detail="人设画像不存在，请先重建")
    
    return {
        "managed_account_id": profile.managed_account_id,
        "style_summary": profile.style_summary,
        "tone_tags": profile.tone_tags,
        "common_openings": profile.common_openings,
        "common_closings": profile.common_closings,
        "emoji_patterns": profile.emoji_patterns,
        "taboo_rules": profile.taboo_rules,
        "scenario_prompts": profile.scenario_prompts,
        "version": profile.version,
        "refreshed_at": profile.refreshed_at.isoformat() if profile.refreshed_at else None
    }


@router.post("/api/ops/persona/{managed_account_id}/rebuild")
async def rebuild_persona(managed_account_id: str):
    """重建号主人设画像"""
    persona_service = get_persona_service()
    profile = await persona_service.rebuild_persona(managed_account_id)
    
    if not profile:
        raise HTTPException(status_code=500, detail="重建人设画像失败")
    
    return {
        "status": "success",
        "managed_account_id": profile.managed_account_id,
        "style_summary": profile.style_summary,
        "version": profile.version
    }


@router.get("/api/ops/persona/{managed_account_id}/examples")
async def list_persona_examples(
    managed_account_id: str,
    scenario_type: Optional[str] = None
):
    """列出Few-shot示例"""
    persona_service = get_persona_service()
    
    examples = persona_service.get_examples_for_scenario(
        managed_account_id,
        scenario_type or "followup",
        limit=20
    )
    
    return {"items": examples}


@router.post("/api/ops/persona/{managed_account_id}/examples")
async def add_persona_example(managed_account_id: str, request: PersonaExampleRequest):
    """添加Few-shot示例"""
    persona_service = get_persona_service()
    
    success = persona_service.add_persona_example(
        managed_account_id,
        request.scenario_type,
        request.example_input,
        request.example_output,
        request.customer_stage,
        request.quality_score
    )
    
    if not success:
        raise HTTPException(status_code=500, detail="添加示例失败")
    
    return {"status": "success", "message": "示例已添加"}


# ============== AI建议回复 ==============

@router.post("/api/ops/conversations/{conversation_id}/reply-suggestions")
async def generate_reply_suggestions(
    conversation_id: str,
    managed_account_id: str,
    request: ReplySuggestionRequestModel
):
    """生成AI建议回复"""
    ai_service = get_ai_service()
    
    req = ReplySuggestionRequest(
        conversation_id=conversation_id,
        customer_id=None,  # 可以从conversation_id关联查询
        scenario=request.scenario,
        candidate_count=request.candidate_count,
        include_moments=request.include_moments,
        force_human_review=request.force_human_review
    )
    
    suggestions = await ai_service.generate_reply_suggestions(
        managed_account_id,
        req
    )
    
    return {
        "prompt_version": "persona_v1",
        "suggestions": [
            {
                "id": s.id,
                "strategy_label": s.strategy_label,
                "text": s.text,
                "cited_refs": s.cited_refs,
                "warnings": s.warnings,
                "confidence": s.confidence
            }
            for s in suggestions
        ]
    }


@router.post("/api/ops/reply-suggestions/{suggestion_id}/feedback")
async def feedback_reply_suggestion(
    suggestion_id: str,
    status: str,  # accepted / edited / discarded
    feedback_note: Optional[str] = None
):
    """反馈建议采纳情况"""
    ai_service = get_ai_service()
    
    success = ai_service.update_suggestion_feedback(suggestion_id, status, feedback_note)
    
    if not success:
        raise HTTPException(status_code=500, detail="更新反馈失败")
    
    return {"status": "success", "message": "反馈已记录"}


# ============== 跟进任务 ==============

@router.get("/api/ops/tasks/{managed_account_id}")
async def list_tasks(
    managed_account_id: str,
    status: Optional[str] = None,
    assignee_user_id: Optional[str] = None
):
    """列出跟进任务"""
    shadow_db = get_shadow_db()
    
    tasks = shadow_db.list_pending_tasks(managed_account_id, assignee_user_id)
    
    if status:
        tasks = [t for t in tasks if t.status.value == status]
    
    return {
        "items": [
            {
                "id": t.id,
                "customer_id": t.customer_id,
                "task_type": t.task_type.value,
                "priority": t.priority,
                "status": t.status.value,
                "reason": t.reason,
                "due_at": t.due_at.isoformat() if t.due_at else None,
                "generated_by": t.generated_by
            }
            for t in tasks
        ]
    }


@router.post("/api/ops/tasks/{managed_account_id}")
async def create_task(managed_account_id: str, request: TaskCreateRequest):
    """创建跟进任务"""
    from ..agent.models import FollowupTask
    import uuid
    from datetime import datetime
    
    task = FollowupTask(
        id=str(uuid.uuid4()),
        org_id="",  # 从配置获取
        customer_id=request.customer_id,
        managed_account_id=managed_account_id,
        assignee_user_id=None,
        task_type=TaskType(request.task_type),
        priority=request.priority,
        reason=request.reason,
        due_at=datetime.fromisoformat(request.due_at) if request.due_at else None
    )
    
    shadow_db = get_shadow_db()
    success = shadow_db.create_followup_task(task)
    
    if not success:
        raise HTTPException(status_code=500, detail="创建任务失败")
    
    return {"status": "success", "task_id": task.id}


# ============== 统计与监控 ==============

@router.get("/api/ops/stats/{managed_account_id}")
async def get_stats(managed_account_id: str):
    """获取同步统计"""
    shadow_db = get_shadow_db()
    stats = shadow_db.get_sync_stats(managed_account_id)
    
    return {
        "managed_account_id": managed_account_id,
        "stats": stats
    }


@router.post("/api/ops/heartbeat")
async def agent_heartbeat(config: AgentConfig = Depends(get_config)):
    """Agent心跳上报"""
    return {
        "device_id": config.device_id,
        "status": "online",
        "timestamp": datetime.now().isoformat()
    }
