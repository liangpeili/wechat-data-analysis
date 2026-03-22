"""
Agent配置管理模块

管理本地Agent的配置，包括：
- 平台连接配置
- 设备身份标识
- 安全策略
- 同步策略
"""

import os
import json
import uuid
import hashlib
import platform
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, asdict
from datetime import datetime

from ..logging_config import get_logger
from ..app_paths import get_output_dir

logger = get_logger(__name__)

DEFAULT_AGENT_CONFIG = {
    "version": "1.0.0",
    # 平台连接配置
    "platform_api_base": "",
    "platform_ws_base": "",
    "org_id": "",
    "managed_account_id": "",
    "bind_token": "",
    
    # 设备身份
    "device_id": "",
    "machine_fingerprint": "",
    
    # 安全策略
    "enable_remote_upload": False,
    "upload_media_files": False,
    "key_storage_mode": "local_only",  # local_only / kms_ref / manual_only
    "require_manual_approval": True,
    
    # 同步策略
    "auto_sync_interval_seconds": 60,
    "full_sync_batch_size": 1000,
    "incremental_sync_interval_seconds": 30,
    "max_retry_attempts": 3,
    
    # 功能开关
    "enable_ai_suggestions": True,
    "enable_customer_signals": True,
    "enable_persona_rebuild": True,
    "enable_followup_tasks": True,
    
    # 网络配置
    "request_timeout_seconds": 30,
    "heartbeat_interval_seconds": 30,
    "max_concurrent_uploads": 3,
}


@dataclass
class AgentConfig:
    """Agent配置类"""
    
    version: str = "1.0.0"
    
    # 平台连接配置
    platform_api_base: str = ""
    platform_ws_base: str = ""
    org_id: str = ""
    managed_account_id: str = ""
    bind_token: str = ""
    
    # 设备身份
    device_id: str = ""
    machine_fingerprint: str = ""
    
    # 安全策略
    enable_remote_upload: bool = False
    upload_media_files: bool = False
    key_storage_mode: str = "local_only"
    require_manual_approval: bool = True
    
    # 同步策略
    auto_sync_interval_seconds: int = 60
    full_sync_batch_size: int = 1000
    incremental_sync_interval_seconds: int = 30
    max_retry_attempts: int = 3
    
    # 功能开关
    enable_ai_suggestions: bool = True
    enable_customer_signals: bool = True
    enable_persona_rebuild: bool = True
    enable_followup_tasks: bool = True
    
    # 网络配置
    request_timeout_seconds: int = 30
    heartbeat_interval_seconds: int = 30
    max_concurrent_uploads: int = 3
    
    def __post_init__(self):
        """初始化后处理，生成设备指纹等"""
        if not self.machine_fingerprint:
            self.machine_fingerprint = self._generate_machine_fingerprint()
        if not self.device_id:
            self.device_id = str(uuid.uuid4())
    
    def _generate_machine_fingerprint(self) -> str:
        """生成机器指纹"""
        try:
            # 组合多个硬件/系统信息生成指纹
            info_parts = [
                platform.node(),
                platform.machine(),
                platform.processor(),
                str(platform.architecture()),
            ]
            
            # 尝试获取更多硬件信息（Windows）
            if platform.system() == "Windows":
                try:
                    import winreg
                    key = winreg.OpenKey(
                        winreg.HKEY_LOCAL_MACHINE,
                        r"SOFTWARE\Microsoft\Windows\CurrentVersion"
                    )
                    install_date, _ = winreg.QueryValueEx(key, "InstallDate")
                    info_parts.append(str(install_date))
                    winreg.CloseKey(key)
                except Exception:
                    pass
            
            fingerprint_str = "|".join(info_parts)
            return hashlib.sha256(fingerprint_str.encode()).hexdigest()[:32]
        except Exception as e:
            logger.warning(f"生成机器指纹失败: {e}")
            return hashlib.sha256(str(uuid.uuid4()).encode()).hexdigest()[:32]
    
    def is_bound(self) -> bool:
        """检查是否已绑定到平台"""
        return bool(
            self.platform_api_base and 
            self.org_id and 
            self.managed_account_id and
            self.bind_token
        )
    
    def can_upload(self) -> bool:
        """检查是否可以上传数据到平台"""
        return self.is_bound() and self.enable_remote_upload
    
    def to_dict(self) -> dict:
        """转换为字典"""
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: dict) -> "AgentConfig":
        """从字典创建配置"""
        # 过滤掉不存在的字段
        valid_fields = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid_fields)


class AgentConfigManager:
    """Agent配置管理器"""
    
    CONFIG_FILE_NAME = "agent_config.json"
    
    def __init__(self):
        self._config: Optional[AgentConfig] = None
        self._config_path = get_output_dir() / self.CONFIG_FILE_NAME
    
    def load(self) -> AgentConfig:
        """加载配置"""
        if self._config is not None:
            return self._config
        
        if self._config_path.exists():
            try:
                with open(self._config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self._config = AgentConfig.from_dict(data)
                logger.info(f"已加载Agent配置: {self._config_path}")
            except Exception as e:
                logger.warning(f"加载配置失败，使用默认配置: {e}")
                self._config = AgentConfig()
                self.save()
        else:
            logger.info("配置文件不存在，创建默认配置")
            self._config = AgentConfig()
            self.save()
        
        return self._config
    
    def save(self) -> bool:
        """保存配置"""
        if self._config is None:
            return False
        
        try:
            self._config_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._config_path, "w", encoding="utf-8") as f:
                json.dump(self._config.to_dict(), f, ensure_ascii=False, indent=2)
            logger.info(f"已保存Agent配置: {self._config_path}")
            return True
        except Exception as e:
            logger.error(f"保存配置失败: {e}")
            return False
    
    def update(self, **kwargs) -> AgentConfig:
        """更新配置"""
        config = self.load()
        for key, value in kwargs.items():
            if hasattr(config, key):
                setattr(config, key, value)
        self.save()
        return config
    
    def reset(self) -> AgentConfig:
        """重置为默认配置"""
        self._config = AgentConfig()
        self.save()
        return self._config


# 全局配置管理器实例
_config_manager: Optional[AgentConfigManager] = None


def get_agent_config() -> AgentConfig:
    """获取Agent配置（全局入口）"""
    global _config_manager
    if _config_manager is None:
        _config_manager = AgentConfigManager()
    return _config_manager.load()


def save_agent_config() -> bool:
    """保存Agent配置（全局入口）"""
    global _config_manager
    if _config_manager is None:
        return False
    return _config_manager.save()


def update_agent_config(**kwargs) -> AgentConfig:
    """更新Agent配置（全局入口）"""
    global _config_manager
    if _config_manager is None:
        _config_manager = AgentConfigManager()
    return _config_manager.update(**kwargs)
