# AI 万能修改器 / Universal Modifier

> 用对话为 Windows 单机游戏制作修改器，并在游戏重启后尽量自动恢复。
> 免费开源，用户填写自己的模型 API Key，调用费用由模型服务商直接向用户收取。

**English**: A local-first AI trainer builder for offline Windows single-player games.
It scans a running process, builds a declarative modifier, previews the change, writes
it back, and verifies that it can relocate the same value after a game restart.
No injection, no code hooks, no anti-cheat bypass.

---

## 先读这个：能力边界

这个项目**只**做下面这件事：在自己电脑上运行的、离线的单机游戏里修改玩家自己可见的数值。

明确不做：

- DLL 注入、远程线程、代码 Hook；
- 联机游戏、竞技游戏、任何反作弊绕过；
- 下载或执行第三方脚本；
- 把社区分享的定位规则当成本机可信规则直接执行；
- 在没有当前值交叉验证的情况下写入新进程地址。

如果游戏属于联网或受保护类型，程序会直接拒绝，而不是尝试绕过。

---

## 它会做什么

1. 你告诉它想改什么，以及游戏画面上当前显示的数值；
2. 程序在游戏进程内存里搜索这个数值，你回到游戏把它改一次，程序用新值筛选到唯一候选；
3. 生成一个「修改器」，包含字段、数值类型和跨进程定位规则；
4. 你在右侧输入想要的新数值，程序重新核对游戏身份后写入，并读回确认；
5. 游戏重启后，程序用定位规则重新找到同一个数值，你确认画面当前值后即可继续使用。

可观察的字段（金币、物品数量、回合次数）通常都能这样处理。同一款游戏可能只有其中几项可用。

### 三条修改路线

程序会按下面的顺序尝试，任何一条走通都会回到相同的预览和确认界面。

| 路线 | 适用情况 | 做法 |
| --- | --- | --- |
| 存档 / 配置 | 游戏把数值存在本地 JSON 或 INI 里 | 定位字段 → 预览差异 → 备份原文件 → 原子写入 → 读回核对 |
| 语义适配器 | 已知引擎或接口，例如小丑牌的 Lua 表 | 沿真实对象链重新定位，每次启动重新走一遍 |
| 通用内存 | 其余可观察的运行时数值 | 扫描 → 筛选 → 模块偏移 / AOB / 指针链 → 写入后读回 |

跨重启能否使用，取决于能不能生成稳定的定位规则：模块偏移和指针链可以，绝对地址不行。

---

## 快速开始

前置条件：Windows 10/11 x64、Python 3.12+、一个模型 API Key（默认支持 DeepSeek，也可填兼容 OpenAI 接口的服务）。

### 第一次：装依赖

```powershell
cd AI_Universal_Modifier

# 使用 uv（推荐）
uv sync
# 或者用 pip
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

### 之后：双击启动

安装完依赖后，直接双击项目根目录下的 `launch.bat` 即可，不会留下黑色控制台窗口。

| 脚本 | 用途 |
| --- | --- |
| `launch.bat` | 正常启动，无控制台窗口，双击即用 |
| `launch-debug.bat` | 排查问题用，保留控制台并显示退出码和错误 |

双击时可能闪过一下黑框，这是 Windows 执行 `.bat` 的正常现象，程序起来后就会消失。

如果双击后没有任何反应，改用 `launch-debug.bat` 查看报错，或者查看 `data\启动错误.log`。

也可以直接用命令行启动：

```powershell
.\.venv\Scripts\python.exe .\launcher.py
```

首次启动会让你选择模型并填写 API Key。Key 保存在系统凭据管理器里，不写入项目文件。

然后：

1. 点左侧「选择进程」或「选择文件夹」，指向正在运行的游戏；
2. 在中间对话里说出目标，例如「把金币改成 9999，现在画面是 1280」；
3. 按提示回到游戏改变一次数值并告诉它新值；
4. 修改器出现在右侧后，在对应输入框填写目标值并应用。

---

## 修改器的可用范围

每个修改器都有明确的状态，界面不会把未验证的东西说成永久可用。

| 状态 | 含义 | 何时出现 |
| --- | --- | --- |
| 仅当前进程有效 | 只记录了本次运行的内存地址 | 无法生成跨重启定位规则时 |
| 等待重启验证 0/2 | 有定位规则，尚未在新的游戏进程验证 | 生成了候选定位规则 |
| 等待重启验证 1/2 | 已通过 1 次独立重启验证 | 重新启动游戏并核对画面值后 |
| 持久可用 | 已通过 2 次独立游戏进程验证 | 再重启一次并核对后 |
| 已失效 | 游戏版本变化或定位规则不再成立 | 游戏更新、对局变化 |

状态由程序根据实际验证结果写入。模型只能读取状态和提出建议，不能把它改成「持久可用」。

---

## 安全机制

| 机制 | 作用 |
| --- | --- |
| 游戏指纹 | EXE 大小与 SHA-256，游戏更新后拒绝旧规则 |
| 进程身份 | PID + 进程创建时间 + EXE 路径，避免 PID 复用误写 |
| 当前值交叉验证 | 新进程里定位到的地址必须与玩家看到的画面值一致 |
| 可写页检查 | 拒绝写入只读页、代码页和不可写区域 |
| 写后读回 | 每次写入都读回比对，不一致就如实报告失败 |
| 写入审计 | 每次写入记录发起入口、字段、目标值、结果和耗时 |
| 调用预算 | 单任务内限制工具调用、扫描次数和重复失败，防止死循环 |
| 结构化状态码 | 工具统一返回 `need_observation` / `ambiguous` / `stale_context` / `unsupported` 等状态 |

---

## 目录结构

```text
src/universal_modifier/
├── domain/            # 领域模型与抽象端口，不依赖任何框架
│   ├── models/        #   修改器、定位器、审计、工具状态等值对象
│   └── ports/         #   Protocol 形式的接口定义
├── application/       # 用例层
│   └── services/      #   扫描、生成、应用、验证、适配器注册、调用预算
├── infrastructure/    # 具体实现
│   ├── agent/         #   LangChain 工具与 Agent 运行时
│   ├── config/        #   模型设置、API Key、路径
│   ├── game/          #   Windows 内存读写、地址定位、只读诊断
│   └── persistence/   #   JSON / JSONL 本地存储
├── ui/desktop/        #   PySide6 桌面界面
└── bootstrap/         #   组合根，只在这里组装具体依赖
```

分层规则：`domain` 不 import 上层；`ui` 不直接 import `infrastructure`；依赖装配只在 `bootstrap`。

---

## 开发

运行全部测试（自动把 `src` 加入模块路径）：

```powershell
.\.venv\Scripts\python.exe .\run_tests.py
```

也可以分开跑：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s .\tests\unit -p "test_*.py"
.\.venv\Scripts\python.exe -m unittest discover -s .\tests\integration -p "test_*.py"
```

集成测试会自己启动受控子进程，只操作自己创建的进程，不会碰真实游戏。

### 新增一个游戏适配器

1. 在 `infrastructure/game/locator/` 下实现 `GameAdapter` 协议的三个成员：`descriptor`、`support`、`locate`；
2. 在 `bootstrap/tool_container.py` 的 `build_adapter_registry()` 里登记一行；
3. 在 `COMPATIBILITY.md` 记录支持的游戏版本和验证情况。

适配器必须声明它支持的版本。没有声明已验证版本的适配器会被标记为「未验证」，仍然可以尝试，但不会对外宣称稳定。

---

## 兼容状态

见 [`COMPATIBILITY.md`](COMPATIBILITY.md)。目前**没有**任何游戏在内置适配器下完成真实跨重启验收，请不要把内置适配器当作「已验证」。

---

## 隐私

- 聊天记录、修改器存档、经验库、日志都保存在本机 `data/` 目录，该目录已在 `.gitignore` 中排除；
- API Key 存在系统凭据管理器；
- 程序默认只把任务所需信息发给模型：不发送 Key、完整存档、本机路径原文和原始扫描数据；
- 导出经验包时会脱敏本机路径、内存地址和进程号。

---

## 许可证

[Apache License 2.0](LICENSE)。使用时请保留许可证和版权声明；分发修改版本需要说明改动。

本项目不包含任何第三方修改器的源码。已实现的定位方式全部基于公开文档和 LuaJIT 公开数据结构独立编写。
