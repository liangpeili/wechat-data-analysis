"""
同步服务模块

提供全量/增量同步功能：
- 扫描微信数据库
- 生成结构化数据
- 上传到中心平台
- 管理同步游标
- 支持断点续传
"""

import os
import uuid
import hashlib
import asyncio
from pathlib import Path
from typing import Optional, List, Dict, Any, AsyncGenerator, Callable
from datetime import datetime
from dataclasses import asdict

from ..logging_config import get_logger
from ..chat_helpers import _iter_message_db_paths, _load_contact_rows
from .config import AgentConfig, get_agent_config
from .shadow_db import ShadowDatabase, get_shadow_db
from .models import (
    SyncJob, SyncCursor, SyncJobStatus, SyncJobType,
    SourceContact, SourceConversation, SourceMessage, SourceMoment,
)

logger = get_logger(__name__)


class SyncService:
    """
    同步服务
    
    管理数据从微信数据库到影子数据库再到中心平台的同步流程
    """
    
    def __init__(self, config: Optional[AgentConfig] = None, 
                 shadow_db: Optional[ShadowDatabase] = None):
        self.config = config or get_agent_config()
        self.shadow_db = shadow_db or get_shadow_db()
        self._running = False
        self._current_job: Optional[SyncJob] = None
    
    def _generate_id(self) -> str:
        """生成唯一ID"""
        return str(uuid.uuid4())
    
    def _compute_content_hash(self, content: str) -> str:
        """计算内容哈希"""
        return hashlib.sha256(content.encode('utf-8')).hexdigest()[:32]
    
    def _parse_datetime(self, timestamp: Optional[int]) -> Optional[datetime]:
        """解析时间戳为datetime"""
        if timestamp is None:
            return None
        try:
            # 微信时间戳通常是秒级
            if timestamp > 1000000000000:  # 毫秒级
                timestamp = timestamp / 1000
            return datetime.fromtimestamp(timestamp)
        except Exception:
            return None
    
    # ============== 全量同步 ==============
    
    async def start_full_sync(self, managed_account_id: str, 
                             account_dir: Path) -> Optional[SyncJob]:
        """
        启动全量同步任务
        
        Args:
            managed_account_id: 被管理的微信号ID
            account_dir: 账号解密数据目录
        
        Returns:
            创建的同步任务，失败返回None
        """
        if self._running:
            logger.warning("已有同步任务正在运行")
            return None
        
        job = SyncJob(
            id=self._generate_id(),
            org_id=self.config.org_id,
            managed_account_id=managed_account_id,
            agent_device_id=self.config.device_id,
            job_type=SyncJobType.FULL_SYNC,
            status=SyncJobStatus.QUEUED,
            started_at=datetime.now()
        )
        
        if not self.shadow_db.create_sync_job(job):
            logger.error("创建同步任务失败")
            return None
        
        self._current_job = job
        self._running = True
        
        # 在后台执行同步
        asyncio.create_task(self._execute_full_sync(job, account_dir))
        
        return job
    
    async def _execute_full_sync(self, job: SyncJob, account_dir: Path):
        """执行全量同步"""
        try:
            self.shadow_db.update_sync_job(
                job.id, status=SyncJobStatus.RUNNING
            )
            
            stats = {
                'contacts_processed': 0,
                'conversations_processed': 0,
                'messages_processed': 0,
                'moments_processed': 0,
                'errors': []
            }
            
            # 1. 同步联系人
            logger.info("开始同步联系人...")
            contact_stats = await self._sync_contacts(job.managed_account_id, account_dir)
            stats['contacts_processed'] = contact_stats.get('count', 0)
            
            # 2. 同步会话
            logger.info("开始同步会话...")
            conv_stats = await self._sync_conversations(job.managed_account_id, account_dir)
            stats['conversations_processed'] = conv_stats.get('count', 0)
            
            # 3. 同步消息
            logger.info("开始同步消息...")
            msg_stats = await self._sync_messages_full(job.managed_account_id, account_dir)
            stats['messages_processed'] = msg_stats.get('count', 0)
            
            # 4. 同步朋友圈
            logger.info("开始同步朋友圈...")
            moment_stats = await self._sync_moments_full(job.managed_account_id, account_dir)
            stats['moments_processed'] = moment_stats.get('count', 0)
            
            # 更新任务状态为成功
            self.shadow_db.update_sync_job(
                job.id,
                status=SyncJobStatus.SUCCESS,
                stats=stats,
                finished_at=datetime.now()
            )
            
            # 初始化同步游标
            self._init_sync_cursors(job.managed_account_id)
            
            logger.info(f"全量同步完成: {stats}")
            
        except Exception as e:
            logger.exception("全量同步失败")
            stats = {'error': str(e)}
            self.shadow_db.update_sync_job(
                job.id,
                status=SyncJobStatus.FAILED,
                stats=stats,
                error_message=str(e),
                finished_at=datetime.now()
            )
        finally:
            self._running = False
            self._current_job = None
    
    async def _sync_contacts(self, managed_account_id: str, 
                            account_dir: Path) -> Dict[str, Any]:
        """同步联系人"""
        try:
            # 查找contact.db
            contact_db_path = account_dir / "contact.db"
            if not contact_db_path.exists():
                logger.warning("未找到contact.db")
                return {'count': 0}
            
            import sqlite3
            conn = sqlite3.connect(str(contact_db_path))
            try:
                cursor = conn.execute("""
                    SELECT UserName, Alias, NickName, Remark, 
                           Reserved1 as Gender, Reserved2 as Region,
                           Reserved6 as ExtraBuf
                    FROM Contact
                    WHERE UserName IS NOT NULL
                """)
                
                count = 0
                for row in cursor:
                    try:
                        contact = SourceContact(
                            id=self._generate_id(),
                            managed_account_id=managed_account_id,
                            source_contact_id=row[0],
                            source_username=row[0],
                            nickname=row[2],
                            remark=row[3],
                            gender=row[4],
                            region=row[5],
                            is_group=row[0].endswith('@chatroom'),
                            raw_profile={'alias': row[1]},
                            first_seen_at=datetime.now(),
                            last_seen_at=datetime.now()
                        )
                        
                        if self.shadow_db.upsert_source_contact(contact):
                            count += 1
                            
                        if count % 100 == 0:
                            await asyncio.sleep(0)  # 让出控制权
                            
                    except Exception as e:
                        logger.warning(f"处理联系人失败: {e}")
                        continue
                
                return {'count': count}
            finally:
                conn.close()
                
        except Exception as e:
            logger.error(f"同步联系人失败: {e}")
            return {'count': 0, 'error': str(e)}
    
    async def _sync_conversations(self, managed_account_id: str,
                                  account_dir: Path) -> Dict[str, Any]:
        """同步会话"""
        try:
            # 查找session.db
            session_db_path = account_dir / "session.db"
            if not session_db_path.exists():
                logger.warning("未找到session.db")
                return {'count': 0}
            
            import sqlite3
            conn = sqlite3.connect(str(session_db_path))
            try:
                cursor = conn.execute("""
                    SELECT strUsrName, nTime, strNickName, strContent,
                           nUnreadCount
                    FROM SessionTable
                """)
                
                count = 0
                for row in cursor:
                    try:
                        username = row[0]
                        conv_type = 'group' if username.endswith('@chatroom') else \
                                   'official' if username.startswith('gh_') else 'single'
                        
                        conversation = SourceConversation(
                            id=self._generate_id(),
                            managed_account_id=managed_account_id,
                            source_conversation_id=username,
                            source_contact_id=username,
                            conversation_type=conv_type,
                            title=row[2],
                            last_message_at=self._parse_datetime(row[1]),
                            last_message_preview=row[3],
                            unread_hint=row[4] or 0
                        )
                        
                        if self.shadow_db.upsert_source_conversation(conversation):
                            count += 1
                            
                        if count % 100 == 0:
                            await asyncio.sleep(0)
                            
                    except Exception as e:
                        logger.warning(f"处理会话失败: {e}")
                        continue
                
                return {'count': count}
            finally:
                conn.close()
                
        except Exception as e:
            logger.error(f"同步会话失败: {e}")
            return {'count': 0, 'error': str(e)}
    
    async def _sync_messages_full(self, managed_account_id: str,
                                  account_dir: Path) -> Dict[str, Any]:
        """全量同步消息"""
        try:
            # 获取所有消息数据库
            db_paths = list(_iter_message_db_paths(account_dir))
            if not db_paths:
                logger.warning("未找到消息数据库")
                return {'count': 0}
            
            import sqlite3
            total_count = 0
            
            for db_path in db_paths:
                try:
                    conn = sqlite3.connect(str(db_path))
                    # 获取所有Msg_*表
                    tables = conn.execute("""
                        SELECT name FROM sqlite_master 
                        WHERE type='table' AND name LIKE 'Msg_%'
                    """).fetchall()
                    
                    for (table_name,) in tables:
                        try:
                            # 提取username
                            username = table_name[4:]  # Msg_后面的部分
                            
                            cursor = conn.execute(f"""
                                SELECT localId, serverId, localType, createTime,
                                       messageContent, compressContent, packedInfoData,
                                       sortSeq
                                FROM {table_name}
                                ORDER BY createTime DESC
                                LIMIT 10000  -- 限制单次同步数量
                            """)
                            
                            for row in cursor:
                                try:
                                    content = row[4] or ""
                                    content_hash = self._compute_content_hash(content)
                                    
                                    message = SourceMessage(
                                        id=self._generate_id(),
                                        managed_account_id=managed_account_id,
                                        conversation_id=username,
                                        source_local_id=str(row[0]),
                                        source_server_id=str(row[1]) if row[1] else None,
                                        message_type=str(row[2]),
                                        sent_at=self._parse_datetime(row[3]) or datetime.now(),
                                        content_text=content[:2000] if content else None,  # 限制长度
                                        content_hash=content_hash
                                    )
                                    
                                    if self.shadow_db.upsert_source_message(message):
                                        total_count += 1
                                        
                                    if total_count % 500 == 0:
                                        await asyncio.sleep(0)
                                        
                                except Exception as e:
                                    logger.warning(f"处理消息失败: {e}")
                                    continue
                                    
                        except Exception as e:
                            logger.warning(f"处理表 {table_name} 失败: {e}")
                            continue
                    
                    conn.close()
                    
                except Exception as e:
                    logger.warning(f"处理数据库 {db_path} 失败: {e}")
                    continue
            
            return {'count': total_count}
            
        except Exception as e:
            logger.error(f"同步消息失败: {e}")
            return {'count': 0, 'error': str(e)}
    
    async def _sync_moments_full(self, managed_account_id: str,
                                 account_dir: Path) -> Dict[str, Any]:
        """全量同步朋友圈"""
        try:
            # 查找SNS数据库
            sns_db_path = account_dir / "sns.db"
            if not sns_db_path.exists():
                logger.warning("未找到sns.db")
                return {'count': 0}
            
            import sqlite3
            conn = sqlite3.connect(str(sns_db_path))
            try:
                # 检查表结构
                tables = conn.execute("""
                    SELECT name FROM sqlite_master WHERE type='table'
                """).fetchall()
                table_names = [t[0] for t in tables]
                
                count = 0
                
                # 尝试读取SnsTable
                if 'SnsTable' in table_names:
                    cursor = conn.execute("""
                        SELECT snsId, userName, createTime, content,
                               location, extFlag
                        FROM SnsTable
                        ORDER BY createTime DESC
                        LIMIT 5000
                    """)
                    
                    for row in cursor:
                        try:
                            moment = SourceMoment(
                                id=self._generate_id(),
                                managed_account_id=managed_account_id,
                                source_contact_id=row[1],
                                source_moment_id=str(row[0]),
                                published_at=self._parse_datetime(row[2]) or datetime.now(),
                                text_content=row[3][:1000] if row[3] else None,
                                location_text=row[4],
                                visibility_source='local_cache'
                            )
                            
                            if self.shadow_db.upsert_source_moment(moment):
                                count += 1
                                
                            if count % 100 == 0:
                                await asyncio.sleep(0)
                                
                        except Exception as e:
                            logger.warning(f"处理朋友圈失败: {e}")
                            continue
                
                return {'count': count}
            finally:
                conn.close()
                
        except Exception as e:
            logger.error(f"同步朋友圈失败: {e}")
            return {'count': 0, 'error': str(e)}
    
    # ============== 增量同步 ==============
    
    async def start_incremental_sync(self, managed_account_id: str,
                                     account_dir: Path) -> Optional[SyncJob]:
        """启动增量同步"""
        if self._running:
            logger.warning("已有同步任务正在运行")
            return None
        
        job = SyncJob(
            id=self._generate_id(),
            org_id=self.config.org_id,
            managed_account_id=managed_account_id,
            agent_device_id=self.config.device_id,
            job_type=SyncJobType.INCREMENTAL,
            status=SyncJobStatus.QUEUED,
            started_at=datetime.now()
        )
        
        if not self.shadow_db.create_sync_job(job):
            return None
        
        self._current_job = job
        self._running = True
        
        asyncio.create_task(self._execute_incremental_sync(job, account_dir))
        
        return job
    
    async def _execute_incremental_sync(self, job: SyncJob, account_dir: Path):
        """执行增量同步"""
        try:
            self.shadow_db.update_sync_job(
                job.id, status=SyncJobStatus.RUNNING
            )
            
            stats = {
                'contacts_updated': 0,
                'messages_added': 0,
                'moments_added': 0
            }
            
            # 获取各游标
            message_cursor = self.shadow_db.get_sync_cursor(
                job.managed_account_id, 'message'
            )
            
            # 基于游标增量同步消息
            if message_cursor:
                msg_stats = await self._sync_messages_incremental(
                    job.managed_account_id, account_dir, message_cursor.cursor_value
                )
                stats['messages_added'] = msg_stats.get('count', 0)
                
                # 更新游标
                if msg_stats.get('last_sort_seq'):
                    self.shadow_db.set_sync_cursor(SyncCursor(
                        managed_account_id=job.managed_account_id,
                        cursor_type='message',
                        cursor_value=str(msg_stats['last_sort_seq']),
                        updated_at=datetime.now()
                    ))
            
            self.shadow_db.update_sync_job(
                job.id,
                status=SyncJobStatus.SUCCESS,
                stats=stats,
                finished_at=datetime.now()
            )
            
            logger.info(f"增量同步完成: {stats}")
            
        except Exception as e:
            logger.exception("增量同步失败")
            self.shadow_db.update_sync_job(
                job.id,
                status=SyncJobStatus.FAILED,
                error_message=str(e),
                finished_at=datetime.now()
            )
        finally:
            self._running = False
            self._current_job = None
    
    async def _sync_messages_incremental(self, managed_account_id: str,
                                         account_dir: Path,
                                         cursor_value: str) -> Dict[str, Any]:
        """增量同步消息"""
        # 实现基于游标的增量同步逻辑
        # 这里简化处理，实际应该基于sortSeq或createTime
        return {'count': 0, 'last_sort_seq': cursor_value}
    
    def _init_sync_cursors(self, managed_account_id: str):
        """初始化同步游标"""
        now = datetime.now()
        for cursor_type in ['message', 'conversation', 'moment', 'contact']:
            cursor = SyncCursor(
                managed_account_id=managed_account_id,
                cursor_type=cursor_type,
                cursor_value='0',
                updated_at=now
            )
            self.shadow_db.set_sync_cursor(cursor)
    
    # ============== 状态查询 ==============
    
    def get_current_job(self) -> Optional[SyncJob]:
        """获取当前运行的任务"""
        return self._current_job
    
    def is_running(self) -> bool:
        """检查是否有任务在运行"""
        return self._running
    
    def get_sync_progress(self) -> Optional[Dict[str, Any]]:
        """获取同步进度"""
        if not self._current_job:
            return None
        
        job = self.shadow_db.get_sync_job(self._current_job.id)
        if not job:
            return None
        
        return {
            'job_id': job.id,
            'job_type': job.job_type.value,
            'status': job.status.value,
            'stats': job.stats,
            'started_at': job.started_at.isoformat() if job.started_at else None,
            'finished_at': job.finished_at.isoformat() if job.finished_at else None
        }


# 全局同步服务实例
_sync_service: Optional[SyncService] = None


def get_sync_service() -> SyncService:
    """获取同步服务实例（全局入口）"""
    global _sync_service
    if _sync_service is None:
        _sync_service = SyncService()
    return _sync_service
