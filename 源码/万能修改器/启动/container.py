"""保存桌面应用所需服务的类型化容器。"""

from dataclasses import dataclass

from 万能修改器.应用.服务.conversation_service import ConversationService
from 万能修改器.应用.服务.modifier_service import ModifierService
from 万能修改器.应用.服务.workspace_service import WorkspaceService


@dataclass(frozen=True, slots=True)
class ApplicationContainer:
    """集中保存对话、工作区和修改器三个应用服务。"""

    conversations: ConversationService
    workspaces: WorkspaceService
    modifiers: ModifierService
