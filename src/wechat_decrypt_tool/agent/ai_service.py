"""
AI服务模块

提供：
- AI建议回复生成
- 客户信号提取
- 客户快照生成

V1规则：
- 只生成建议，不自动发送
- 输出必须附带引用依据
- 如果命中禁忌规则，必须提示人工接管
"""

import os
import uuid
import json
import time
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from dataclasses import dataclass

from ..logging_config import get_logger
from .shadow_db import ShadowDatabase, get_shadow_db
from .persona_service import PersonaService, get_persona_service
from .models import AIReplySuggestion, CustomerSnapshot, CustomerStage, SignalType

logger = get_logger(__name__)


@dataclass
class ReplySuggestionRequest:
    """建议回复请求"""
    conversation_id: str
    customer_id: Optional[str]
    scenario: str = "followup"  # followup / first_contact / closing / etc.
    candidate_count: int = 3
    include_moments: bool = True
    force_human_review: bool = False


@dataclass
class ReplySuggestion:
    """单条建议回复"""
    id: str
    strategy_label: str
    text: str
    cited_refs: List[Dict[str, Any]]
    warnings: List[str]
    confidence: float


class AIService:
    """
    AI服务
    
    提供AI建议回复生成和客户洞察功能
    
    注意：本服务仅生成建议，不自动发送消息
    """
    
    # 场景定义
    SCENARIOS = {
        'followup': '跟进回复',
        'first_contact': '初次接触',
        'need_discovery': '需求探索',
        'silence_reengage': '沉默激活',
        'closing': '促成交易',
        'after_sales': '售后处理',
        'repurchase': '复购引导',
        'holiday_followup': '节日关怀',
    }
    
    # 策略标签
    STRATEGIES = [
        '追问需求',
        '情绪安抚',
        '促成下单',
        '解释说明',
        '建立信任',
        '价值展示',
        '限时提醒',
        '自然过渡',
    ]
    
    def __init__(self, shadow_db: Optional[ShadowDatabase] = None,
                 persona_service: Optional[PersonaService] = None):
        self.shadow_db = shadow_db or get_shadow_db()
        self.persona_service = persona_service or get_persona_service()
        self._llm_enabled = os.environ.get('WECHAT_AGENT_LLM_ENABLED', 'false').lower() == 'true'
        self._llm_api_key = os.environ.get('WECHAT_AGENT_LLM_API_KEY', '')
        self._llm_model = os.environ.get('WECHAT_AGENT_LLM_MODEL', 'gpt-4o-mini')
    
    def _generate_id(self) -> str:
        """生成唯一ID"""
        return str(uuid.uuid4())
    
    def _check_taboo_rules(self, text: str, persona: Dict[str, Any]) -> List[str]:
        """
        检查是否命中禁忌规则
        
        返回警告列表，如果非空则需要人工接管
        """
        warnings = []
        
        # 医疗相关
        medical_patterns = ['治病', '治疗', '药效', '疗程', '治愈', '根治', '特效药', '神医']
        if any(p in text for p in medical_patterns):
            warnings.append("可能涉及医疗建议，需要人工审核")
        
        # 金融投资
        financial_patterns = ['稳赚', '保本', '高收益', '零风险', '翻倍', '内幕消息']
        if any(p in text for p in financial_patterns):
            warnings.append("可能涉及虚假金融承诺，需要人工审核")
        
        # 个人隐私
        privacy_patterns = ['身份证号', '银行卡号', '密码', '验证码', '人脸识别']
        if any(p in text for p in privacy_patterns):
            warnings.append("涉及敏感信息索取，需要人工审核")
        
        # 法律风险
        legal_patterns = ['避税', '逃税', '洗钱', '回扣', '贿赂']
        if any(p in text for p in legal_patterns):
            warnings.append("可能涉及法律风险，需要人工审核")
        
        return warnings
    
    def _extract_cited_refs(self, context: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        提取引用依据
        
        所有AI输出必须附带来源引用
        """
        refs = []
        
        # 引用最近的消息
        recent_messages = context.get('recent_messages', [])
        for msg in recent_messages[:3]:
            refs.append({
                'type': 'message',
                'id': msg.get('id', ''),
                'sender': msg.get('sender', ''),
                'preview': msg.get('content', '')[:50] + '...' if len(msg.get('content', '')) > 50 else msg.get('content', '')
            })
        
        # 引用相关的朋友圈
        if context.get('relevant_moments'):
            for moment in context.get('relevant_moments', [])[:2]:
                refs.append({
                    'type': 'moment',
                    'id': moment.get('id', ''),
                    'preview': moment.get('content', '')[:50] + '...' if len(moment.get('content', '')) > 50 else moment.get('content', '')
                })
        
        return refs
    
    def _build_system_prompt(self, persona: Dict[str, Any], scenario: str) -> str:
        """
        构建系统Prompt
        
        运行时拼装:
        system_rule + persona_profile + scenario_prompt + customer_snapshot + 
        latest_messages + few_shot_examples + product_knowledge
        """
        parts = []
        
        # 系统规则
        parts.append("""你是私域运营助手，帮助运营者生成回复建议。
重要规则：
1. 只生成建议，不实际发送消息
2. 必须基于提供的上下文生成回复
3. 不得涉及医疗、金融投资建议
4. 不得索取敏感个人信息
5. 保持专业、友好的语气""")
        
        # 人设画像
        style_summary = persona.get('style_summary', '专业、友好的私域运营者')
        parts.append(f"\n你的人设风格：{style_summary}")
        
        tone_tags = persona.get('tone_tags', [])
        if tone_tags:
            parts.append(f"语气特点：{', '.join(tone_tags[:3])}")
        
        # 场景Prompt
        scenario_prompts = persona.get('scenario_prompts', {})
        if scenario in scenario_prompts:
            parts.append(f"\n当前场景指导：\n{scenario_prompts[scenario]}")
        
        return "\n".join(parts)
    
    def _generate_mock_suggestions(self, request: ReplySuggestionRequest,
                                   context: Dict[str, Any]) -> List[ReplySuggestion]:
        """
        生成模拟建议回复（用于演示/测试）
        
        实际生产环境应调用LLM API
        """
        suggestions = []
        
        # 根据场景生成不同的建议
        scenario = request.scenario
        last_message = context.get('last_message', '')
        
        if scenario == 'followup':
            suggestions.append(ReplySuggestion(
                id=self._generate_id(),
                strategy_label='追问需求',
                text='好的，了解您的需求了。为了给您推荐更合适的方案，方便问一下您主要关注哪几个方面呢？比如价格、效果还是使用便利性？',
                cited_refs=self._extract_cited_refs(context),
                warnings=[],
                confidence=0.85
            ))
            suggestions.append(ReplySuggestion(
                id=self._generate_id(),
                strategy_label='价值展示',
                text='明白您的顾虑。这款产品确实在性价比方面很有优势，很多客户反馈使用后的效果都超出了预期。您看要不要我给您详细介绍一下具体的功能亮点？',
                cited_refs=self._extract_cited_refs(context),
                warnings=[],
                confidence=0.80
            ))
            
        elif scenario == 'first_contact':
            suggestions.append(ReplySuggestion(
                id=self._generate_id(),
                strategy_label='建立信任',
                text='您好！很高兴认识您😊 我是XX品牌的私域运营顾问，主要负责为客户提供专业的产品咨询和售后服务。有什么可以帮助您的吗？',
                cited_refs=self._extract_cited_refs(context),
                warnings=[],
                confidence=0.90
            ))
            
        elif scenario == 'closing':
            suggestions.append(ReplySuggestion(
                id=self._generate_id(),
                strategy_label='促成下单',
                text='如果您决定好了的话，现在下单还可以享受新客专属优惠。另外我们支持7天无理由退换，您完全可以放心尝试。需要我帮您操作下单吗？',
                cited_refs=self._extract_cited_refs(context),
                warnings=[],
                confidence=0.75
            ))
            suggestions.append(ReplySuggestion(
                id=self._generate_id(),
                strategy_label='消除顾虑',
                text='理解您想再考虑一下。要不我先给您保留这个优惠价格，您有决定随时告诉我？有任何问题也欢迎随时咨询我～',
                cited_refs=self._extract_cited_refs(context),
                warnings=[],
                confidence=0.78
            ))
        
        # 如果用户要求强制人工审核，添加警告
        if request.force_human_review:
            for s in suggestions:
                s.warnings.append("用户要求强制人工审核")
        
        return suggestions[:request.candidate_count]
    
    async def generate_reply_suggestions(self, 
                                         managed_account_id: str,
                                         request: ReplySuggestionRequest) -> List[ReplySuggestion]:
        """
        生成AI建议回复
        
        Args:
            managed_account_id: 被管理的微信号ID
            request: 建议回复请求
        
        Returns:
            建议回复列表
        """
        start_time = time.time()
        
        try:
            # 1. 获取人设画像
            persona = self.persona_service.get_persona_profile(managed_account_id)
            persona_dict = {
                'style_summary': persona.style_summary if persona else '专业、友好的私域运营者',
                'tone_tags': persona.tone_tags if persona else [],
                'scenario_prompts': persona.scenario_prompts if persona else {},
                'taboo_rules': persona.taboo_rules if persona else {}
            }
            
            # 2. 获取对话上下文
            context = await self._get_conversation_context(
                request.conversation_id, 
                include_moments=request.include_moments
            )
            
            # 3. 生成建议（使用模拟数据，实际应调用LLM）
            suggestions = self._generate_mock_suggestions(request, context)
            
            # 4. 检查禁忌规则
            for suggestion in suggestions:
                warnings = self._check_taboo_rules(suggestion.text, persona_dict)
                suggestion.warnings.extend(warnings)
            
            # 5. 保存到数据库
            latency_ms = int((time.time() - start_time) * 1000)
            for suggestion in suggestions:
                self._save_suggestion(managed_account_id, request, suggestion, latency_ms)
            
            return suggestions
            
        except Exception as e:
            logger.exception(f"生成建议回复失败: {e}")
            return []
    
    async def _get_conversation_context(self, conversation_id: str,
                                        include_moments: bool = True) -> Dict[str, Any]:
        """获取对话上下文"""
        # 从影子数据库获取最近消息
        context = {
            'recent_messages': [],
            'relevant_moments': [],
            'last_message': ''
        }
        
        try:
            import sqlite3
            from .shadow_db import get_shadow_db
            
            db_path = get_shadow_db().db_path
            conn = sqlite3.connect(str(db_path))
            try:
                # 获取最近消息
                rows = conn.execute("""
                    SELECT id, source_sender_id, content_text, sent_at
                    FROM source_messages
                    WHERE conversation_id = ?
                    ORDER BY sent_at DESC
                    LIMIT 10
                """, (conversation_id,)).fetchall()
                
                messages = []
                for row in rows:
                    messages.append({
                        'id': row[0],
                        'sender': row[1],
                        'content': row[2] or '',
                        'time': row[3]
                    })
                
                context['recent_messages'] = list(reversed(messages))
                if messages:
                    context['last_message'] = messages[-1].get('content', '')
                
                conn.close()
            except Exception as e:
                logger.warning(f"获取对话上下文失败: {e}")
        except Exception:
            pass
        
        return context
    
    def _save_suggestion(self, managed_account_id: str,
                        request: ReplySuggestionRequest,
                        suggestion: ReplySuggestion,
                        latency_ms: int) -> bool:
        """保存建议到数据库"""
        try:
            import sqlite3
            from .shadow_db import get_shadow_db
            
            db_path = get_shadow_db().db_path
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("""
                    INSERT INTO ai_reply_suggestions (
                        id, customer_id, managed_account_id, conversation_id,
                        prompt_version, model_name, request_context,
                        suggestion_text, strategy_label, cited_refs,
                        status, latency_ms
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    suggestion.id,
                    request.customer_id,
                    managed_account_id,
                    request.conversation_id,
                    'persona_v1',
                    self._llm_model,
                    json.dumps({'scenario': request.scenario}),
                    suggestion.text,
                    suggestion.strategy_label,
                    json.dumps(suggestion.cited_refs),
                    'generated',
                    latency_ms
                ))
                conn.commit()
                return True
            finally:
                conn.close()
        except Exception as e:
            logger.error(f"保存建议失败: {e}")
            return False
    
    def update_suggestion_feedback(self, suggestion_id: str, 
                                   status: str,
                                   feedback_note: Optional[str] = None) -> bool:
        """更新建议反馈"""
        try:
            import sqlite3
            from .shadow_db import get_shadow_db
            
            db_path = get_shadow_db().db_path
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("""
                    UPDATE ai_reply_suggestions
                    SET status = ?, feedback_note = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, (status, feedback_note, suggestion_id))
                conn.commit()
                return True
            finally:
                conn.close()
        except Exception as e:
            logger.error(f"更新建议反馈失败: {e}")
            return False
    
    async def generate_customer_snapshot(self, customer_id: str) -> Optional[CustomerSnapshot]:
        """
        生成客户快照
        
        整合客户信息、历史消息、信号等生成摘要
        """
        try:
            # 获取客户信息
            customer = self.shadow_db.get_customer(customer_id)
            if not customer:
                return None
            
            # 获取客户信号
            # signals = self.shadow_db.list_customer_signals(customer_id)
            
            # 生成摘要（简化版）
            summary = f"客户 {customer.display_name}，当前阶段：{customer.stage.value}"
            
            # 构建快照
            snapshot = CustomerSnapshot(
                customer_id=customer_id,
                latest_summary=summary,
                need_summary="待分析",
                objection_summary="待分析",
                products_of_interest=[],
                next_best_action="继续跟进",
                latest_stage=customer.stage.value,
                refreshed_at=datetime.now()
            )
            
            # 保存快照
            self._save_customer_snapshot(snapshot)
            
            return snapshot
            
        except Exception as e:
            logger.exception(f"生成客户快照失败: {e}")
            return None
    
    def _save_customer_snapshot(self, snapshot: CustomerSnapshot) -> bool:
        """保存客户快照"""
        try:
            import sqlite3
            from .shadow_db import get_shadow_db
            
            db_path = get_shadow_db().db_path
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("""
                    INSERT OR REPLACE INTO customer_snapshots (
                        customer_id, latest_summary, need_summary, objection_summary,
                        products_of_interest, next_best_action, latest_stage,
                        refreshed_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, (
                    snapshot.customer_id,
                    snapshot.latest_summary,
                    snapshot.need_summary,
                    snapshot.objection_summary,
                    json.dumps(snapshot.products_of_interest),
                    snapshot.next_best_action,
                    snapshot.latest_stage,
                    snapshot.refreshed_at
                ))
                conn.commit()
                return True
            finally:
                conn.close()
        except Exception as e:
            logger.error(f"保存客户快照失败: {e}")
            return False


# 全局服务实例
_ai_service: Optional[AIService] = None


def get_ai_service() -> AIService:
    """获取AI服务实例"""
    global _ai_service
    if _ai_service is None:
        _ai_service = AIService()
    return _ai_service
