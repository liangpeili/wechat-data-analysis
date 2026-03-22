"""
本地影子数据库管理模块

提供本地SQLite数据库用于：
- 存储CRM数据（客户、任务、人设等）
- 缓存同步状态
- 支持离线操作

原则：
- 不上传原始微信数据库文件
- 默认只上传结构化字段
- 密钥不进业务库
"""

import os
import json
import sqlite3
import hashlib
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime
from contextlib import contextmanager

from ..logging_config import get_logger
from ..app_paths import get_output_dir
from .models import (
    SyncJob, SyncCursor, SyncJobStatus, SyncJobType,
    Customer, CustomerStage, CustomerSignal, SignalType,
    CustomerStageHistory, CustomerSnapshot, FollowupTask,
    PersonaProfile, PersonaExample, AIReplySuggestion,
    SourceContact, SourceConversation, SourceMessage, SourceMoment,
)

logger = get_logger(__name__)


class ShadowDatabase:
    """
    本地影子数据库
    
    用于存储：
    - 同步任务和游标
    - 客户CRM数据
    - 数字分身资产
    - AI建议回复记录
    - 跟进任务
    """
    
    DB_FILE_NAME = "agent_shadow.db"
    SCHEMA_VERSION = "1.0.0"
    
    def __init__(self, db_path: Optional[Path] = None):
        if db_path is None:
            db_path = get_output_dir() / self.DB_FILE_NAME
        self.db_path = db_path
        self._ensure_initialized()
    
    def _ensure_initialized(self):
        """确保数据库已初始化"""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._get_connection() as conn:
            self._create_tables(conn)
            self._migrate_if_needed(conn)
    
    @contextmanager
    def _get_connection(self):
        """获取数据库连接（上下文管理器）"""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()
    
    def _create_tables(self, conn: sqlite3.Connection):
        """创建数据库表结构"""
        
        # 元数据表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS _meta (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # 同步任务表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sync_jobs (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL,
                managed_account_id TEXT NOT NULL,
                agent_device_id TEXT NOT NULL,
                job_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                cursor_from TEXT,
                cursor_to TEXT,
                stats TEXT DEFAULT '{}',
                error_message TEXT,
                started_at TIMESTAMP,
                finished_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # 同步游标表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sync_cursors (
                managed_account_id TEXT NOT NULL,
                cursor_type TEXT NOT NULL,
                cursor_value TEXT NOT NULL,
                cursor_meta TEXT DEFAULT '{}',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (managed_account_id, cursor_type)
            )
        """)
        
        # 源数据表（联系人）
        conn.execute("""
            CREATE TABLE IF NOT EXISTS source_contacts (
                id TEXT PRIMARY KEY,
                managed_account_id TEXT NOT NULL,
                source_contact_id TEXT NOT NULL,
                source_username TEXT,
                nickname TEXT,
                remark TEXT,
                avatar_url TEXT,
                gender INTEGER,
                region TEXT,
                is_group INTEGER DEFAULT 0,
                phone_hash TEXT,
                raw_profile TEXT DEFAULT '{}',
                first_seen_at TIMESTAMP,
                last_seen_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(managed_account_id, source_contact_id)
            )
        """)
        
        # 源数据表（会话）
        conn.execute("""
            CREATE TABLE IF NOT EXISTS source_conversations (
                id TEXT PRIMARY KEY,
                managed_account_id TEXT NOT NULL,
                source_conversation_id TEXT NOT NULL,
                source_contact_id TEXT,
                conversation_type TEXT NOT NULL,
                title TEXT,
                last_message_at TIMESTAMP,
                last_message_preview TEXT,
                unread_hint INTEGER DEFAULT 0,
                raw_meta TEXT DEFAULT '{}',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(managed_account_id, source_conversation_id)
            )
        """)
        
        # 源数据表（消息）- 核心大表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS source_messages (
                id TEXT PRIMARY KEY,
                managed_account_id TEXT NOT NULL,
                conversation_id TEXT NOT NULL,
                source_server_id TEXT,
                source_local_id TEXT,
                source_sender_id TEXT,
                is_from_owner INTEGER DEFAULT 0,
                message_type TEXT NOT NULL,
                message_subtype TEXT,
                sent_at TIMESTAMP NOT NULL,
                content_text TEXT,
                rendered_text TEXT,
                entities TEXT DEFAULT '{}',
                media_refs TEXT DEFAULT '{}',
                raw_payload TEXT DEFAULT '{}',
                content_hash TEXT NOT NULL,
                source_updated_at TIMESTAMP,
                imported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # 消息表索引
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_source_messages_conv_sent 
            ON source_messages(conversation_id, sent_at DESC)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_source_messages_managed_server 
            ON source_messages(managed_account_id, source_server_id)
        """)
        
        # 源数据表（朋友圈）
        conn.execute("""
            CREATE TABLE IF NOT EXISTS source_moments (
                id TEXT PRIMARY KEY,
                managed_account_id TEXT NOT NULL,
                source_contact_id TEXT NOT NULL,
                source_moment_id TEXT NOT NULL,
                published_at TIMESTAMP NOT NULL,
                text_content TEXT,
                media_count INTEGER DEFAULT 0,
                location_text TEXT,
                visibility_source TEXT DEFAULT 'visible_live',
                asset_refs TEXT DEFAULT '{}',
                raw_payload TEXT DEFAULT '{}',
                source_updated_at TIMESTAMP,
                imported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(managed_account_id, source_moment_id)
            )
        """)
        
        # 客户主表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS customers (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL,
                managed_account_id TEXT NOT NULL,
                primary_contact_id TEXT NOT NULL,
                display_name TEXT NOT NULL,
                customer_code TEXT,
                status TEXT DEFAULT 'active',
                stage TEXT DEFAULT 'new_lead',
                source_channel TEXT,
                assignee_user_id TEXT,
                intent_score REAL DEFAULT 0,
                health_score REAL DEFAULT 0,
                last_interaction_at TIMESTAMP,
                last_moment_at TIMESTAMP,
                last_stage_changed_at TIMESTAMP,
                profile_version INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_customers_stage ON customers(stage)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_customers_assignee ON customers(assignee_user_id)
        """)
        
        # 客户联系人映射表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS customer_contact_map (
                customer_id TEXT NOT NULL,
                contact_id TEXT NOT NULL,
                is_primary INTEGER DEFAULT 0,
                confidence REAL DEFAULT 1.0,
                merge_reason TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (customer_id, contact_id)
            )
        """)
        
        # 客户信号表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS customer_signals (
                id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL,
                signal_type TEXT NOT NULL,
                signal_value TEXT NOT NULL,
                normalized_value TEXT,
                confidence REAL DEFAULT 0,
                source_kind TEXT DEFAULT 'message',
                evidence_refs TEXT DEFAULT '{}',
                valid_from TIMESTAMP,
                valid_to TIMESTAMP,
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # 客户阶段历史表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS customer_stage_history (
                id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL,
                from_stage TEXT,
                to_stage TEXT NOT NULL,
                reason TEXT,
                trigger_type TEXT DEFAULT 'manual',
                evidence_refs TEXT DEFAULT '{}',
                operator_user_id TEXT,
                changed_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # 客户快照表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS customer_snapshots (
                customer_id TEXT PRIMARY KEY,
                latest_summary TEXT,
                need_summary TEXT,
                objection_summary TEXT,
                products_of_interest TEXT DEFAULT '[]',
                next_best_action TEXT,
                latest_stage TEXT,
                summary_embedding BLOB,
                evidence_refs TEXT DEFAULT '{}',
                refreshed_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # 跟进任务表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS followup_tasks (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL,
                customer_id TEXT NOT NULL,
                managed_account_id TEXT NOT NULL,
                assignee_user_id TEXT,
                task_type TEXT NOT NULL,
                priority INTEGER DEFAULT 1,
                status TEXT DEFAULT 'todo',
                generated_by TEXT DEFAULT 'manual',
                reason TEXT,
                context_refs TEXT DEFAULT '{}',
                due_at TIMESTAMP,
                reminder_at TIMESTAMP,
                completed_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_tasks_assignee_status_due 
            ON followup_tasks(assignee_user_id, status, due_at)
        """)
        
        # 人设画像表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS persona_profiles (
                managed_account_id TEXT PRIMARY KEY,
                style_summary TEXT,
                tone_tags TEXT DEFAULT '[]',
                common_openings TEXT DEFAULT '{}',
                common_closings TEXT DEFAULT '{}',
                emoji_patterns TEXT DEFAULT '{}',
                taboo_rules TEXT DEFAULT '{}',
                escalation_rules TEXT DEFAULT '{}',
                scenario_prompts TEXT DEFAULT '{}',
                built_from_range TEXT DEFAULT '{}',
                evidence_refs TEXT DEFAULT '{}',
                version INTEGER DEFAULT 1,
                refreshed_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # Few-shot示例表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS persona_examples (
                id TEXT PRIMARY KEY,
                managed_account_id TEXT NOT NULL,
                scenario_type TEXT NOT NULL,
                customer_stage TEXT,
                example_input TEXT NOT NULL,
                example_output TEXT NOT NULL,
                quality_score REAL DEFAULT 0,
                source_message_refs TEXT DEFAULT '{}',
                embedding BLOB,
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # AI建议回复表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ai_reply_suggestions (
                id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL,
                managed_account_id TEXT NOT NULL,
                conversation_id TEXT NOT NULL,
                prompt_version TEXT,
                model_name TEXT,
                request_context TEXT DEFAULT '{}',
                suggestion_text TEXT NOT NULL,
                strategy_label TEXT,
                cited_refs TEXT DEFAULT '{}',
                status TEXT DEFAULT 'generated',
                feedback_note TEXT,
                latency_ms INTEGER DEFAULT 0,
                created_by_user_id TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.commit()
        logger.info("影子数据库表结构初始化完成")
    
    def _migrate_if_needed(self, conn: sqlite3.Connection):
        """执行数据库迁移"""
        # 检查当前版本
        cursor = conn.execute("SELECT value FROM _meta WHERE key = 'schema_version'")
        row = cursor.fetchone()
        current_version = row[0] if row else None
        
        if current_version != self.SCHEMA_VERSION:
            conn.execute(
                "INSERT OR REPLACE INTO _meta (key, value) VALUES ('schema_version', ?)",
                (self.SCHEMA_VERSION,)
            )
            conn.commit()
            logger.info(f"数据库版本更新: {current_version} -> {self.SCHEMA_VERSION}")
    
    # ============== 同步任务操作 ==============
    
    def create_sync_job(self, job: SyncJob) -> bool:
        """创建同步任务"""
        try:
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT INTO sync_jobs (
                        id, org_id, managed_account_id, agent_device_id, job_type,
                        status, cursor_from, cursor_to, stats, error_message,
                        started_at, finished_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    job.id, job.org_id, job.managed_account_id, job.agent_device_id,
                    job.job_type.value, job.status.value, job.cursor_from, job.cursor_to,
                    json.dumps(job.stats), job.error_message,
                    job.started_at, job.finished_at
                ))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"创建同步任务失败: {e}")
            return False
    
    def update_sync_job(self, job_id: str, **kwargs) -> bool:
        """更新同步任务"""
        try:
            allowed_fields = ['status', 'cursor_to', 'stats', 'error_message', 'finished_at']
            updates = {k: v for k, v in kwargs.items() if k in allowed_fields}
            if not updates:
                return False
            
            # 处理stats字典
            if 'stats' in updates:
                updates['stats'] = json.dumps(updates['stats'])
            if 'status' in updates and isinstance(updates['status'], SyncJobStatus):
                updates['status'] = updates['status'].value
            
            set_clause = ', '.join([f"{k} = ?" for k in updates.keys()])
            values = list(updates.values()) + [job_id]
            
            with self._get_connection() as conn:
                conn.execute(f"""
                    UPDATE sync_jobs 
                    SET {set_clause}, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, values)
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"更新同步任务失败: {e}")
            return False
    
    def get_sync_job(self, job_id: str) -> Optional[SyncJob]:
        """获取同步任务"""
        try:
            with self._get_connection() as conn:
                row = conn.execute(
                    "SELECT * FROM sync_jobs WHERE id = ?", (job_id,)
                ).fetchone()
                if row:
                    return self._row_to_sync_job(row)
                return None
        except Exception as e:
            logger.error(f"获取同步任务失败: {e}")
            return None
    
    def list_sync_jobs(self, managed_account_id: str, limit: int = 50) -> List[SyncJob]:
        """列出同步任务"""
        try:
            with self._get_connection() as conn:
                rows = conn.execute("""
                    SELECT * FROM sync_jobs 
                    WHERE managed_account_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                """, (managed_account_id, limit)).fetchall()
                return [self._row_to_sync_job(row) for row in rows]
        except Exception as e:
            logger.error(f"列出同步任务失败: {e}")
            return []
    
    def _row_to_sync_job(self, row: sqlite3.Row) -> SyncJob:
        """将数据库行转换为SyncJob对象"""
        return SyncJob(
            id=row['id'],
            org_id=row['org_id'],
            managed_account_id=row['managed_account_id'],
            agent_device_id=row['agent_device_id'],
            job_type=SyncJobType(row['job_type']),
            status=SyncJobStatus(row['status']),
            cursor_from=row['cursor_from'],
            cursor_to=row['cursor_to'],
            stats=json.loads(row['stats'] or '{}'),
            error_message=row['error_message'],
            started_at=row['started_at'],
            finished_at=row['finished_at'],
            created_at=row['created_at'],
            updated_at=row['updated_at']
        )
    
    # ============== 同步游标操作 ==============
    
    def get_sync_cursor(self, managed_account_id: str, cursor_type: str) -> Optional[SyncCursor]:
        """获取同步游标"""
        try:
            with self._get_connection() as conn:
                row = conn.execute("""
                    SELECT * FROM sync_cursors 
                    WHERE managed_account_id = ? AND cursor_type = ?
                """, (managed_account_id, cursor_type)).fetchone()
                if row:
                    return SyncCursor(
                        managed_account_id=row['managed_account_id'],
                        cursor_type=row['cursor_type'],
                        cursor_value=row['cursor_value'],
                        cursor_meta=json.loads(row['cursor_meta'] or '{}'),
                        updated_at=row['updated_at']
                    )
                return None
        except Exception as e:
            logger.error(f"获取同步游标失败: {e}")
            return None
    
    def set_sync_cursor(self, cursor: SyncCursor) -> bool:
        """设置同步游标"""
        try:
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO sync_cursors 
                    (managed_account_id, cursor_type, cursor_value, cursor_meta, updated_at)
                    VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, (
                    cursor.managed_account_id, cursor.cursor_type,
                    cursor.cursor_value, json.dumps(cursor.cursor_meta)
                ))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"设置同步游标失败: {e}")
            return False
    
    # ============== 客户操作 ==============
    
    def upsert_customer(self, customer: Customer) -> bool:
        """插入或更新客户"""
        try:
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO customers (
                        id, org_id, managed_account_id, primary_contact_id, display_name,
                        customer_code, status, stage, source_channel, assignee_user_id,
                        intent_score, health_score, last_interaction_at, last_moment_at,
                        last_stage_changed_at, profile_version, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, (
                    customer.id, customer.org_id, customer.managed_account_id,
                    customer.primary_contact_id, customer.display_name,
                    customer.customer_code, customer.status, customer.stage.value,
                    customer.source_channel, customer.assignee_user_id,
                    customer.intent_score, customer.health_score,
                    customer.last_interaction_at, customer.last_moment_at,
                    customer.last_stage_changed_at, customer.profile_version
                ))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"保存客户失败: {e}")
            return False
    
    def get_customer(self, customer_id: str) -> Optional[Customer]:
        """获取客户"""
        try:
            with self._get_connection() as conn:
                row = conn.execute(
                    "SELECT * FROM customers WHERE id = ?", (customer_id,)
                ).fetchone()
                if row:
                    return self._row_to_customer(row)
                return None
        except Exception as e:
            logger.error(f"获取客户失败: {e}")
            return None
    
    def list_customers(self, managed_account_id: str, 
                       stage: Optional[CustomerStage] = None,
                       limit: int = 100, offset: int = 0) -> List[Customer]:
        """列出客户"""
        try:
            with self._get_connection() as conn:
                query = "SELECT * FROM customers WHERE managed_account_id = ?"
                params = [managed_account_id]
                if stage:
                    query += " AND stage = ?"
                    params.append(stage.value)
                query += " ORDER BY last_interaction_at DESC LIMIT ? OFFSET ?"
                params.extend([limit, offset])
                
                rows = conn.execute(query, params).fetchall()
                return [self._row_to_customer(row) for row in rows]
        except Exception as e:
            logger.error(f"列出客户失败: {e}")
            return []
    
    def _row_to_customer(self, row: sqlite3.Row) -> Customer:
        """将数据库行转换为Customer对象"""
        return Customer(
            id=row['id'],
            org_id=row['org_id'],
            managed_account_id=row['managed_account_id'],
            primary_contact_id=row['primary_contact_id'],
            display_name=row['display_name'],
            customer_code=row['customer_code'],
            status=row['status'],
            stage=CustomerStage(row['stage']),
            source_channel=row['source_channel'],
            assignee_user_id=row['assignee_user_id'],
            intent_score=row['intent_score'] or 0,
            health_score=row['health_score'] or 0,
            last_interaction_at=row['last_interaction_at'],
            last_moment_at=row['last_moment_at'],
            last_stage_changed_at=row['last_stage_changed_at'],
            profile_version=row['profile_version'] or 1
        )
    
    # ============== 源数据操作 ==============
    
    def upsert_source_message(self, message: SourceMessage) -> bool:
        """插入或更新源消息"""
        try:
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO source_messages (
                        id, managed_account_id, conversation_id, source_server_id,
                        source_local_id, source_sender_id, is_from_owner, message_type,
                        message_subtype, sent_at, content_text, rendered_text,
                        entities, media_refs, raw_payload, content_hash, source_updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    message.id, message.managed_account_id, message.conversation_id,
                    message.source_server_id, message.source_local_id, message.source_sender_id,
                    1 if message.is_from_owner else 0, message.message_type,
                    message.message_subtype, message.sent_at, message.content_text,
                    message.rendered_text, json.dumps(message.entities),
                    json.dumps(message.media_refs), json.dumps(message.raw_payload),
                    message.content_hash, message.source_updated_at
                ))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"保存源消息失败: {e}")
            return False
    
    def upsert_source_contact(self, contact: SourceContact) -> bool:
        """插入或更新源联系人"""
        try:
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO source_contacts (
                        id, managed_account_id, source_contact_id, source_username,
                        nickname, remark, avatar_url, gender, region, is_group,
                        phone_hash, raw_profile, first_seen_at, last_seen_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, (
                    contact.id, contact.managed_account_id, contact.source_contact_id,
                    contact.source_username, contact.nickname, contact.remark,
                    contact.avatar_url, contact.gender, contact.region,
                    1 if contact.is_group else 0, contact.phone_hash,
                    json.dumps(contact.raw_profile), contact.first_seen_at, contact.last_seen_at
                ))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"保存源联系人失败: {e}")
            return False
    
    def upsert_source_moment(self, moment: SourceMoment) -> bool:
        """插入或更新源朋友圈"""
        try:
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO source_moments (
                        id, managed_account_id, source_contact_id, source_moment_id,
                        published_at, text_content, media_count, location_text,
                        visibility_source, asset_refs, raw_payload, source_updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    moment.id, moment.managed_account_id, moment.source_contact_id,
                    moment.source_moment_id, moment.published_at, moment.text_content,
                    moment.media_count, moment.location_text, moment.visibility_source,
                    json.dumps(moment.asset_refs), json.dumps(moment.raw_payload),
                    moment.source_updated_at
                ))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"保存源朋友圈失败: {e}")
            return False
    
    # ============== 任务操作 ==============
    
    def create_followup_task(self, task: FollowupTask) -> bool:
        """创建跟进任务"""
        try:
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT INTO followup_tasks (
                        id, org_id, customer_id, managed_account_id, assignee_user_id,
                        task_type, priority, status, generated_by, reason, context_refs,
                        due_at, reminder_at, completed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    task.id, task.org_id, task.customer_id, task.managed_account_id,
                    task.assignee_user_id, task.task_type.value, task.priority,
                    task.status.value, task.generated_by, task.reason,
                    json.dumps(task.context_refs), task.due_at, task.reminder_at,
                    task.completed_at
                ))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"创建跟进任务失败: {e}")
            return False
    
    def list_pending_tasks(self, managed_account_id: str, 
                          assignee_user_id: Optional[str] = None) -> List[FollowupTask]:
        """列出待处理任务"""
        try:
            with self._get_connection() as conn:
                query = """
                    SELECT * FROM followup_tasks 
                    WHERE managed_account_id = ? AND status IN ('todo', 'doing')
                """
                params = [managed_account_id]
                if assignee_user_id:
                    query += " AND assignee_user_id = ?"
                    params.append(assignee_user_id)
                query += " ORDER BY due_at ASC, priority DESC"
                
                rows = conn.execute(query, params).fetchall()
                return [self._row_to_followup_task(row) for row in rows]
        except Exception as e:
            logger.error(f"列出跟进任务失败: {e}")
            return []
    
    def _row_to_followup_task(self, row: sqlite3.Row) -> FollowupTask:
        """将数据库行转换为FollowupTask对象"""
        return FollowupTask(
            id=row['id'],
            org_id=row['org_id'],
            customer_id=row['customer_id'],
            managed_account_id=row['managed_account_id'],
            assignee_user_id=row['assignee_user_id'],
            task_type=TaskType(row['task_type']),
            priority=row['priority'],
            status=TaskStatus(row['status']),
            generated_by=row['generated_by'],
            reason=row['reason'],
            context_refs=json.loads(row['context_refs'] or '{}'),
            due_at=row['due_at'],
            reminder_at=row['reminder_at'],
            completed_at=row['completed_at']
        )
    
    # ============== 统计操作 ==============
    
    def get_sync_stats(self, managed_account_id: str) -> Dict[str, Any]:
        """获取同步统计"""
        try:
            with self._get_connection() as conn:
                stats = {}
                
                # 各表记录数
                for table in ['source_contacts', 'source_conversations', 
                             'source_messages', 'source_moments', 'customers']:
                    row = conn.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE managed_account_id = ?",
                        (managed_account_id,)
                    ).fetchone()
                    stats[table] = row[0] if row else 0
                
                # 最新同步任务
                row = conn.execute("""
                    SELECT job_type, status, finished_at FROM sync_jobs
                    WHERE managed_account_id = ?
                    ORDER BY created_at DESC LIMIT 1
                """, (managed_account_id,)).fetchone()
                if row:
                    stats['last_sync'] = {
                        'type': row['job_type'],
                        'status': row['status'],
                        'finished_at': row['finished_at']
                    }
                
                return stats
        except Exception as e:
            logger.error(f"获取同步统计失败: {e}")
            return {}


# 全局影子数据库实例
_shadow_db: Optional[ShadowDatabase] = None


def get_shadow_db() -> ShadowDatabase:
    """获取影子数据库实例（全局入口）"""
    global _shadow_db
    if _shadow_db is None:
        _shadow_db = ShadowDatabase()
    return _shadow_db
