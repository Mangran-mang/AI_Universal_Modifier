"""使用系统凭据管理器保存模型 API Key。"""

from typing import Iterable, Protocol

import keyring
from keyring.errors import KeyringError


class ApiKeyStore(Protocol):
    """约定模型密钥的读取和保存方式。"""

    def load_all(self, preset_ids: Iterable[str]) -> dict[str, str]:
        """批量读取模型密钥，并返回模型标识到密钥的字典。"""
        ...

    def save_key(self, preset_id: str, api_key: str) -> None:
        """保存一个模型的密钥，保存完成后返回空。"""
        ...


class KeyringApiKeyStore:
    """把密钥交给 Windows 凭据管理器，避免写入明文配置。"""

    def __init__(self, service_name: str = "AIuniversal_modifier") -> None:
        """接收凭据服务名称，初始化存储对象并返回空。"""
        self._service_name = service_name

    def load_all(self, preset_ids: Iterable[str]) -> dict[str, str]:
        """批量读取可用密钥，并返回非空密钥字典。"""
        keys: dict[str, str] = {}
        for preset_id in preset_ids:
            try:
                key = keyring.get_password(self._service_name, preset_id)
            except KeyringError:
                continue
            if key:
                keys[preset_id] = key
        return keys

    def save_key(self, preset_id: str, api_key: str) -> None:
        """把非空密钥写入系统凭据管理器，保存失败时抛出运行时错误。"""
        normalized = api_key.strip()
        if not normalized:
            return
        try:
            keyring.set_password(self._service_name, preset_id, normalized)
        except KeyringError as error:
            raise RuntimeError("无法写入 Windows 凭据管理器，请检查系统权限") from error
