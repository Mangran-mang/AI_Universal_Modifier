"""写入审计落盘的抽象端口。"""

from typing import Protocol

from universal_modifier.domain.models.audit import WriteAuditEvent


class WriteAuditLog(Protocol):
    """约定写入审计的追加接口。"""

    def record(self, event: WriteAuditEvent) -> None:
        """追加一条写入审计事件，写入完成后返回空。"""
        ...
