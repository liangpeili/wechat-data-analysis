"""
数字分身资产管理服务

提供：
- 号主人设画像生成
- Few-shot示例管理
- 场景Prompt管理
- 风格画像分析
"""

import os
import uuid
import json
from typing import Optional, List, Dict, Any
from datetime import datetime
from collections import Counter
import re

from ..logging_config import get_logger
from .shadow_db import ShadowDatabase, get_shadow_db
from .models import PersonaProfile, PersonaExample

logger = get_logger(__name__)


class PersonaService:
    """数字分身资产管理服务"""
    
    # 场景类型定义
    SCENARIO_TYPES = [
        "first_contact",      # 初次破冰
        "need_discovery",     # 需求追问
        "silence_reengage",   # 沉默唤醒
        "closing",            # 促单
        "after_sales",        # 售后安抚
        "repurchase",         # 老客复购
        "holiday_followup",   # 节日跟进
    ]
    
    def __init__(self, shadow_db: Optional[ShadowDatabase] = None):
        self.shadow_db = shadow_db or get_shadow_db()
    
    def _generate_id(self) -> str:
        """生成唯一ID"""
        return str(uuid.uuid4())
    
    def _analyze_tone_tags(self, messages: List[Dict]) -> List[str]:
        """分析语气标签"""
        if not messages:
            return []
        
        tags = []
        
        # 分析emoji使用
        emoji_count = sum(1 for m in messages if '😊' in m.get('content', '') or 
                         '😄' in m.get('content', ''))
        if emoji_count > len(messages) * 0.3:
            tags.append("emoji_爱好者")
        
        # 分析句子长度
        avg_len = sum(len(m.get('content', '')) for m in messages) / len(messages)
        if avg_len < 20:
            tags.append("简洁直接")
        elif avg_len > 50:
            tags.append("详细周到")
        
        # 分析标点使用
        exclaim_count = sum(m.get('content', '').count('!') + m.get('content', '').count('！') 
                          for m in messages)
        if exclaim_count > len(messages) * 0.2:
            tags.append("热情积极")
        
        question_count = sum(m.get('content', '').count('?') + m.get('content', '').count('？') 
                           for m in messages)
        if question_count > len(messages) * 0.3:
            tags.append("善于提问")
        
        # 分析称呼使用
        polite_patterns = ['您好', '你好', '请', '谢谢', '麻烦']
        polite_count = sum(1 for m in messages 
                         for p in polite_patterns if p in m.get('content', ''))
        if polite_count > len(messages) * 0.2:
            tags.append("礼貌客气")
        
        return tags[:5]  # 最多5个标签
    
    def _extract_openings(self, messages: List[Dict]) -> Dict[str, Any]:
        """提取常用开场白"""
        openings = []
        
        # 简单的开场检测
        opening_patterns = [
            r'^(你好|您好|在吗|在嘛|hi|hello|哈喽|嗨)',
            r'^【.*】',
            r'^亲[，,]',
            r'^宝[宝，,]',
        ]
        
        for msg in messages:
            content = msg.get('content', '')
            for pattern in opening_patterns:
                if re.search(pattern, content, re.IGNORECASE):
                    opening = re.split(r'[，。！？,!?]', content)[0][:20]
                    if opening:
                        openings.append(opening)
        
        # 统计最常见的开场白
        if openings:
            counter = Counter(openings)
            return {
                'top_openings': [{'text': k, 'count': v} for k, v in counter.most_common(5)],
                'total_variations': len(counter)
            }
        
        return {'top_openings': [], 'total_variations': 0}
    
    def _extract_closings(self, messages: List[Dict]) -> Dict[str, Any]:
        """提取常用结尾"""
        closings = []
        
        closing_patterns = [
            r'(再见|拜拜|bye|晚安|好梦|随时联系|有问题随时找我)$',
            r'(感谢|谢谢)',
            r'(祝.*愉快|祝.*顺利)',
        ]
        
        for msg in messages:
            content = msg.get('content', '')
            for pattern in closing_patterns:
                if re.search(pattern, content):
                    closing = content[-30:]  # 取最后30个字符
                    closings.append(closing)
        
        if closings:
            counter = Counter(closings)
            return {
                'top_closings': [{'text': k, 'count': v} for k, v in counter.most_common(3)],
                'total_variations': len(counter)
            }
        
        return {'top_closings': [], 'total_variations': 0}
    
    def _analyze_emoji_patterns(self, messages: List[Dict]) -> Dict[str, Any]:
        """分析emoji使用模式"""
        emoji_list = []
        
        for msg in messages:
            content = msg.get('content', '')
            # 简单提取常见emoji
            emojis = re.findall(r'[\U0001F600-\U0001F64F\U0001F300-\U0001F5FF\U0001F680-\U0001F6FF\U0001F1E0-\U0001F1FF]', content)
            emoji_list.extend(emojis)
        
        if emoji_list:
            counter = Counter(emoji_list)
            total = len(emoji_list)
            return {
                'frequency': round(total / len(messages), 2),
                'top_emojis': [{'emoji': k, 'count': v, 'percentage': round(v/total*100, 1)} 
                              for k, v in counter.most_common(5)],
                'variety': len(counter)
            }
        
        return {'frequency': 0, 'top_emojis': [], 'variety': 0}
    
    def _analyze_sentence_length(self, messages: List[Dict]) -> Dict[str, Any]:
        """分析句长分布"""
        lengths = [len(m.get('content', '')) for m in messages if m.get('content')]
        
        if lengths:
            return {
                'avg_length': round(sum(lengths) / len(lengths), 1),
                'min_length': min(lengths),
                'max_length': max(lengths),
                'distribution': {
                    'short': len([l for l in lengths if l < 20]),  # 短句 < 20字
                    'medium': len([l for l in lengths if 20 <= l < 50]),  # 中句 20-50字
                    'long': len([l for l in lengths if l >= 50])  # 长句 >= 50字
                }
            }
        
        return {'avg_length': 0, 'min_length': 0, 'max_length': 0, 'distribution': {}}
    
    def _extract_taboo_rules(self) -> List[Dict[str, str]]:
        """提取禁忌规则"""
        # 默认的禁忌规则
        return [
            {'type': 'promise', 'rule': '不做无法兑现的承诺', 'example': '保证100%有效'},
            {'type': 'medical', 'rule': '不给出医疗建议', 'example': '这个可以治病'},
            {'type': 'financial', 'rule': '不做投资保证', 'example': '稳赚不赔'},
            {'type': 'privacy', 'rule': '不索取敏感信息', 'example': '请提供身份证号'},
        ]
    
    def _generate_scenario_prompts(self, style_summary: str, tone_tags: List[str]) -> Dict[str, str]:
        """生成场景Prompt模板"""
        prompts = {}
        
        prompts['first_contact'] = f"""你是{style_summary}
初次与客户接触，请：
1. 礼貌问候
2. 简短自我介绍
3. 询问客户如何称呼
4. 表达愿意帮助的态度

语气特点：{', '.join(tone_tags[:3])}"""
        
        prompts['need_discovery'] = f"""你是{style_summary}
正在了解客户需求，请：
1. 用开放式问题引导客户表达
2. 倾听并确认理解
3. 适时总结客户提到的要点
4. 不要急于推销

语气特点：{', '.join(tone_tags[:3])}"""
        
        prompts['silence_reengage'] = f"""你是{style_summary}
客户一段时间未回复，需要重新激活对话，请：
1. 自然地 reopen 话题
2. 可以分享有价值的信息
3. 避免显得过于急切
4. 给客户留回应空间

语气特点：{', '.join(tone_tags[:3])}"""
        
        prompts['closing'] = f"""你是{style_summary}
客户表现出购买意向，需要促成交易，请：
1. 确认客户的核心需求
2. 清晰说明产品优势
3. 解答可能的顾虑
4. 给出明确的下一步行动

语气特点：{', '.join(tone_tags[:3])}"""
        
        prompts['after_sales'] = f"""你是{style_summary}
处理售后问题，请：
1. 首先表达理解和歉意
2. 耐心倾听客户问题
3. 给出具体解决方案
4. 跟进确认问题已解决

语气特点：{', '.join(tone_tags[:3])}"""
        
        return prompts
    
    async def rebuild_persona(self, managed_account_id: str) -> Optional[PersonaProfile]:
        """
        重建号主人设画像
        
        基于历史消息分析号主的聊天风格
        """
        try:
            # 获取该账号的历史消息（只取自己发送的）
            from .shadow_db import get_shadow_db
            shadow_db = get_shadow_db()
            
            # 从影子数据库获取消息
            # 注意：这里简化处理，实际应该从微信原始数据中获取
            messages = []  # 实际应该查询数据库
            
            # 分析风格
            tone_tags = self._analyze_tone_tags(messages)
            openings = self._extract_openings(messages)
            closings = self._extract_closings(messages)
            emoji_patterns = self._analyze_emoji_patterns(messages)
            sentence_length = self._analyze_sentence_length(messages)
            taboo_rules = self._extract_taboo_rules()
            
            # 生成风格总结
            style_parts = []
            if tone_tags:
                style_parts.append(f"语气{'、'.join(tone_tags[:3])}")
            if emoji_patterns.get('frequency', 0) > 0.5:
                style_parts.append("喜欢用emoji")
            style_summary = "，".join(style_parts) if style_parts else "专业、友好的私域运营者"
            
            # 生成场景Prompt
            scenario_prompts = self._generate_scenario_prompts(style_summary, tone_tags)
            
            # 构建人设画像
            profile = PersonaProfile(
                managed_account_id=managed_account_id,
                style_summary=style_summary,
                tone_tags=tone_tags,
                common_openings=openings,
                common_closings=closings,
                emoji_patterns=emoji_patterns,
                taboo_rules={'rules': taboo_rules},
                escalation_rules={'manual_review_triggers': ['医疗建议', '法律问题', '投诉威胁']},
                scenario_prompts=scenario_prompts,
                built_from_range={
                    'message_count': len(messages),
                    'analyzed_at': datetime.now().isoformat()
                },
                version=1,
                refreshed_at=datetime.now()
            )
            
            # 保存到数据库
            self._save_persona_profile(profile)
            
            logger.info(f"人设画像重建完成: {managed_account_id}")
            return profile
            
        except Exception as e:
            logger.exception(f"重建人设画像失败: {e}")
            return None
    
    def _save_persona_profile(self, profile: PersonaProfile) -> bool:
        """保存人设画像"""
        try:
            import sqlite3
            from .shadow_db import get_shadow_db
            
            db_path = get_shadow_db().db_path
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("""
                    INSERT OR REPLACE INTO persona_profiles (
                        managed_account_id, style_summary, tone_tags,
                        common_openings, common_closings, emoji_patterns,
                        taboo_rules, escalation_rules, scenario_prompts,
                        built_from_range, version, refreshed_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, (
                    profile.managed_account_id,
                    profile.style_summary,
                    json.dumps(profile.tone_tags),
                    json.dumps(profile.common_openings),
                    json.dumps(profile.common_closings),
                    json.dumps(profile.emoji_patterns),
                    json.dumps(profile.taboo_rules),
                    json.dumps(profile.escalation_rules),
                    json.dumps(profile.scenario_prompts),
                    json.dumps(profile.built_from_range),
                    profile.version,
                    profile.refreshed_at
                ))
                conn.commit()
                return True
            finally:
                conn.close()
        except Exception as e:
            logger.error(f"保存人设画像失败: {e}")
            return False
    
    def get_persona_profile(self, managed_account_id: str) -> Optional[PersonaProfile]:
        """获取人设画像"""
        try:
            import sqlite3
            from .shadow_db import get_shadow_db
            
            db_path = get_shadow_db().db_path
            conn = sqlite3.connect(str(db_path))
            try:
                row = conn.execute(
                    "SELECT * FROM persona_profiles WHERE managed_account_id = ?",
                    (managed_account_id,)
                ).fetchone()
                
                if row:
                    return PersonaProfile(
                        managed_account_id=row[0],
                        style_summary=row[1],
                        tone_tags=json.loads(row[2] or '[]'),
                        common_openings=json.loads(row[3] or '{}'),
                        common_closings=json.loads(row[4] or '{}'),
                        emoji_patterns=json.loads(row[5] or '{}'),
                        taboo_rules=json.loads(row[6] or '{}'),
                        escalation_rules=json.loads(row[7] or '{}'),
                        scenario_prompts=json.loads(row[8] or '{}'),
                        built_from_range=json.loads(row[9] or '{}'),
                        version=row[10],
                        refreshed_at=row[11]
                    )
                return None
            finally:
                conn.close()
        except Exception as e:
            logger.error(f"获取人设画像失败: {e}")
            return None
    
    def add_persona_example(self, managed_account_id: str, scenario_type: str,
                           example_input: str, example_output: str,
                           customer_stage: Optional[str] = None,
                           quality_score: float = 0.0) -> bool:
        """添加Few-shot示例"""
        try:
            example = PersonaExample(
                id=self._generate_id(),
                managed_account_id=managed_account_id,
                scenario_type=scenario_type,
                customer_stage=customer_stage,
                example_input=example_input,
                example_output=example_output,
                quality_score=quality_score
            )
            
            import sqlite3
            from .shadow_db import get_shadow_db
            
            db_path = get_shadow_db().db_path
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("""
                    INSERT INTO persona_examples (
                        id, managed_account_id, scenario_type, customer_stage,
                        example_input, example_output, quality_score, is_active
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                """, (
                    example.id, example.managed_account_id, example.scenario_type,
                    example.customer_stage, example.example_input,
                    example.example_output, example.quality_score
                ))
                conn.commit()
                return True
            finally:
                conn.close()
        except Exception as e:
            logger.error(f"添加示例失败: {e}")
            return False
    
    def get_examples_for_scenario(self, managed_account_id: str, 
                                  scenario_type: str,
                                  limit: int = 5) -> List[Dict[str, Any]]:
        """获取指定场景的高质量示例"""
        try:
            import sqlite3
            from .shadow_db import get_shadow_db
            
            db_path = get_shadow_db().db_path
            conn = sqlite3.connect(str(db_path))
            try:
                rows = conn.execute("""
                    SELECT scenario_type, customer_stage, example_input, example_output
                    FROM persona_examples
                    WHERE managed_account_id = ? AND scenario_type = ? AND is_active = 1
                    ORDER BY quality_score DESC
                    LIMIT ?
                """, (managed_account_id, scenario_type, limit)).fetchall()
                
                return [
                    {
                        'scenario': row[0],
                        'stage': row[1],
                        'input': row[2],
                        'output': row[3]
                    }
                    for row in rows
                ]
            finally:
                conn.close()
        except Exception as e:
            logger.error(f"获取示例失败: {e}")
            return []


# 全局服务实例
_persona_service: Optional[PersonaService] = None


def get_persona_service() -> PersonaService:
    """获取数字分身服务实例"""
    global _persona_service
    if _persona_service is None:
        _persona_service = PersonaService()
    return _persona_service
