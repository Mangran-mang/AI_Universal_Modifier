"""修改器领域模型的单元测试。"""

import unittest

from universal_modifier.domain.models.modifier import ModifierDefinition, ModifierField, ModifierValueType


class ModifierDefinitionTest(unittest.TestCase):
    """验证修改器字段和值校验规则。"""

    def setUp(self) -> None:
        """创建测试修改器，初始化完成后返回空。"""
        self.modifier = ModifierDefinition(
            workspace_id="工作区-1",
            name="货币修改器",
            fields=(
                ModifierField(
                    key="gold",
                    label="金币",
                    value_type=ModifierValueType.INTEGER,
                    minimum=0,
                ),
            ),
        )

    def test_accepts_valid_values(self) -> None:
        """检查合法值通过校验，并返回空。"""
        self.modifier.validate_values({"gold": 100})

    def test_rejects_invalid_type_and_unknown_fields(self) -> None:
        """检查错误类型和未知字段被拒绝，并返回空。"""
        with self.assertRaises(ValueError):
            self.modifier.validate_values({"gold": True})
        with self.assertRaises(ValueError):
            self.modifier.validate_values({"gold": 100, "unknown": 1})

    def test_accepts_partial_values_for_single_field_apply(self) -> None:
        """检查单项修改允许只提交一个字段，并返回空。"""
        modifier = ModifierDefinition(
            workspace_id="workspace-1",
            name="双字段修改器",
            fields=(
                ModifierField(
                    key="gold",
                    label="金币",
                    value_type=ModifierValueType.INTEGER,
                    minimum=0,
                ),
                ModifierField(
                    key="diamond",
                    label="钻石",
                    value_type=ModifierValueType.INTEGER,
                    minimum=0,
                ),
            ),
        )
        modifier.validate_partial_values({"gold": 100})
        with self.assertRaises(ValueError):
            modifier.validate_partial_values({})


if __name__ == "__main__":
    unittest.main()
