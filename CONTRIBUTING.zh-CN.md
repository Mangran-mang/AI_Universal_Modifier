# 贡献说明

[English](CONTRIBUTING.md) · **简体中文**

感谢你愿意参与。这个项目的第一原则是**不把未经验证的能力说成可用**，其次是安全边界不可协商。

## 欢迎的贡献

- 新增游戏或引擎适配器（带明确版本声明）；
- 新增存档、配置或 Mod 接口的修改后端；
- 提升定位成功率、扫描性能、错误提示质量；
- 补充测试、修文档、修界面细节；
- 报告失败案例，尤其是「某个游戏某个字段定位不到」的具体场景。

## 不接受的贡献

- 反作弊绕过、注入、代码 Hook、任何形式的主动对抗；
- 面向联机游戏或竞技游戏的功能；
- 把 `stable` 状态在没有真实重启验证的情况下直接写入；
- 内置任何第三方修改器的源码，或来源和许可证不明的代码；
- 跳过「当前值交叉验证」或「写后读回」的捷径。

## 环境准备

```powershell
uv sync
# 或
python -m venv .venv
.\.venv\Scripts\pip install -e .
```

## 改动前请先跑测试

```powershell
.\.venv\Scripts\python.exe .\run_tests.py
```

提交前要求：全部单元测试和集成测试通过。集成测试会自己启动受控子进程，不需要真实游戏。

## 分层约束

| 层 | 允许依赖 |
| --- | --- |
| `domain` | 只用标准库；不 import 上层，不 import PySide6 / langchain |
| `application` | 只依赖 `domain` |
| `infrastructure` | 可以实现 `domain` 的端口，可以使用第三方库 |
| `ui` | 只依赖 `application`；不要直接 import `infrastructure` |
| `bootstrap` | 唯一可以组装所有具体实现的地方 |

如果你的改动需要界面直接调用基础设施，请先在 `application` 里加一个用例，而不是打破分层。

## 新增游戏适配器的步骤

1. 在 `src/universal_modifier/infrastructure/game/locator/` 下新建模块；
2. 实现 `domain/ports/game_adapter.py` 里的 `GameAdapter` 协议：
   - `descriptor`：声明适配器标识、目标程序名、支持字段和已验证的 EXE 指纹；
   - `support()`：版本不符时返回 `UNSUPPORTED`，不要静默继续；
   - `locate()`：按字段路径重新定位，失败时抛异常而不是猜地址；
3. 在 `bootstrap/tool_container.py` 的 `build_adapter_registry()` 里登记；
4. 在 `COMPATIBILITY.md` 记录游戏版本、字段、验证方式和结果；
5. 补单元测试：至少覆盖「版本匹配」「版本不符」「字段不支持」三种情况。

没有在本机验证过的版本，`verified_fingerprints` 请留空。留空会显示为「未验证」，可以尝试，但不会被说成稳定。

## 提交信息

使用「类型: 说明」的中文格式，例如：

```text
feat: 新增小丑牌弃牌次数语义定位
fix: 修复同 PID 不同创建时间仍复用旧地址
docs: 补充存档后端的设计说明
test: 覆盖适配器版本不符的拒绝路径
```

## 发版

推一个 `v` 开头的 tag，`release.yml` 会自动跑测试、构建 exe 并挂到 Release：

```powershell
git tag v0.2.0
git push origin v0.2.0
```

三条硬限制，改动流程前先看清楚：

| 限制 | 数值 | 影响 |
| --- | --- | --- |
| 单个 Release 资产 | 2 GiB | 打包产物约 66 MB，够用 |
| 仓库单个文件 | 100 MiB | **绝不提交 `dist/`、`build/`** |
| Git LFS 免费额度 | 1 GiB | 用不到，Release 资产不占 LFS |

所以规矩是：**源码进仓库，exe 只挂在 Release 上**。`.gitignore` 已排除 `dist/`、`build/`、`*.spec`。

测试不过不会发版；构建产物同时保留为 Actions artifact 7 天，方便排查。

## 敏感信息

提交前请确认没有带入：

- `data/` 目录下的聊天记录、存档、日志；
- 你自己的 API Key；
- 真实游戏的完整路径、存档文件或原始扫描数据。

`.gitignore` 已经排除 `data/`，但截图、日志片段和测试固件仍可能泄露，请自行检查。
