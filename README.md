# 知料

把收藏过的好内容，接上下一次创作。

> **许可：允许修改，禁止商用。** 本项目采用 [PolyForm Noncommercial License 1.0.0](LICENSE)，属于非商用源码开放项目。请在使用和分发前阅读下方许可说明。

知料是一个在自己电脑上运行的内容创作工作台。你可以把自己的点子、参考作品和旧稿放进素材库，围绕选题找材料、分析和写稿，保存下来，下次打开继续写。它适合已经积累了一些资料，希望减少来回找文件、复制原文和重讲背景的个人创作者。

后端使用 Python 标准库和 SQLite，前端使用原生 HTML、CSS、JavaScript。基础使用无需安装数据库服务或前端构建工具。

![知料素材库，使用原创虚构演示数据](docs/demo.png)

## 可以做什么

- **素材库**：按对标账号、我的点子、自己发布过的作品管理材料；检索标题、原文和已有评论，保留来源。
- **问资料**：让 AI 根据本账号资料回答问题，查看回答引用的原文；也可只检索原文。
- **先找方向**：结合自己的材料构思选题，选中后存为选题继续。
- **按题推进**：围绕一道题自动找库内相关材料，再分析、写稿；材料、分析、稿件和修改稿保存在同一道题里。
- **处理记录**：回查生成进度、失败原因、输入和历史结果，取消或重试任务。
- **导入与接入**：导入已有 JSON、Markdown，或配置自己的本地资料目录。

两个内容账号分别检索、选材和保存稿件。默认名称是“我的主账号”和“我的第二账号”，可以修改。

## 先体验，不用准备私人资料

仓库自带四条**原创虚构演示材料**，用来体验参考原文、个人点子和旧作品如何归入选题。演示作者、作品和发布状态均不对应真实平台记录。

下载启动后，可以先搜索“收藏”“初稿”，点开材料查看原文。没有配置 AI 时，仍可浏览、检索、导入、收藏材料和保存草稿；自动找材料、问答、分析和写稿需要下面的 AI 配置。

## 下载与启动

需要 **Python 3.10 或更新版本**。本项目以 macOS 作为主要开发环境；Linux 和 Windows 的体验仍需更多实际使用反馈。

### 方式一：下载 ZIP

1. 打开 [GitHub 仓库](https://github.com/camfeng/zhiliao)，点击 **Code → Download ZIP**。
2. 解压压缩包。后续更新时保留自己的 `data/` 和 `sources.local.json`，不要用新版空目录覆盖它们。
3. 在解压后的文件夹打开终端，运行：

```bash
python3 -X utf8 server.py
```

Windows 可用：

```powershell
python -X utf8 server.py
```

4. 用浏览器打开 **http://127.0.0.1:8771/**。

macOS 也可双击 `start.command`；Windows 可使用 `start.bat`。若系统提示缺少 Python，请先安装 Python，再重新启动。Windows 如果出现 `ZoneInfoNotFoundError`，可以安装时区数据后重试：

```powershell
python -m pip install tzdata
```

### 方式二：使用 Git

```bash
git clone https://github.com/camfeng/zhiliao.git
cd zhiliao
python3 -X utf8 server.py
```

端口被占用时可改用：

```bash
python3 -X utf8 server.py --port 8772
```

此时在浏览器打开 `http://127.0.0.1:8772/`。从终端启动服务时，按 `Ctrl+C` 停止。

## 配置 AI

AI 功能通过你本机的 **Codex CLI** 执行，需要单独安装 Codex 并完成登录。请按 [Codex 官方文档](https://developers.openai.com/codex/cli/)安装，然后在终端检查：

```bash
codex login status
```

安装或登录完成后重启工作台，再查看页面上的 AI 状态。

AI 请求使用你自己的 Codex 登录和可用额度；项目不提供免费额度，也不保证生成速度。执行时，相关材料片段、账号说明及本次补充会交给本机 Codex 调用模型处理。导入私人或客户资料前，请自行确认它们可以用于这一处理过程。

模型输出会检查逐字引文是否存在于输入原文中。通过检查表示引文匹配，不代表原文中的说法或模型判断已被证实。分析和稿件均应由创作者确认后采用。

## 换成自己的账号和资料

复制 `sources.local.example.json` 为 **`sources.local.json`**，修改本地配置；后者已加入忽略规则。

配置会先读取 `sources.json`，再用 `sources.local.json` 的同名字段覆盖。相对路径以项目文件夹为基准，绝对路径和 `~` 也可以使用。修改配置后重启服务。

例如，下面的配置重命名两个账号，同时继续使用演示资料：

```json
{
  "ai_archive": "examples/materials.jsonl",
  "ai_vault": "examples/vault",
  "monitor_root": "local-sources/monitor",
  "snapshot_root": "local-sources/exports",
  "monitor_skill": "",
  "monitor_projects": {},
  "capture_enabled": false,
  "accounts": {
    "ai": {
      "name": "我的内容账号",
      "description": "我面向哪些观众、关注什么问题，以及自己的真实经历边界。"
    },
    "parenting": {
      "name": "另一个内容账号",
      "description": "独立管理另一组资料和稿件，避免混用经历。"
    }
  }
}
```

`ai`、`parenting` 是固定的内部空间标识，可以修改显示名称和说明。`accounts` 是整体覆盖字段，建议像示例一样保留两个空间。账号说明用于 AI 判断适用范围，不应填写密码或凭据。

### 最容易的接入方法：页面导入

在左上角选择目标账号，进入 **采集与接入 → 导入已有文件**：

- Markdown：作为笔记原文导入；普通 Markdown 不会因为导入就变成平台逐字稿。
- JSON：使用 `creator`、`captured_at`、`works` 结构。文件中的作品 ID 使用字符串，避免大整数精度丢失。

下面是可导入的最小示例，内容依然是虚构演示：

```json
{
  "creator": {"name": "演示作者"},
  "captured_at": "2026-01-01",
  "works": [
    {
      "id": "demo-import-1",
      "title": "一份虚构的素材整理笔记",
      "transcript": "这是演示原文：围绕一个具体问题整理材料，保留作者和出处。",
      "url": "",
      "category": "peer",
      "text_kind": "note"
    }
  ]
}
```

### 接入本地文件夹

| 配置字段 | 用途 |
| --- | --- |
| `ai_archive` | 主账号的逐行 JSON 文件；每行一条作品，需要匹配的 `author` 与 `_account`。可参照 `examples/materials.jsonl`。 |
| `ai_vault` | 主账号的 Markdown / Obsidian 资料目录。程序只读取源文件。 |
| `monitor_root` | 可选的已有采集结果目录，其中 `config/watchlist.json` 保存关注名单，`data/` 保存正式结果。 |
| `monitor_projects` | 将已有采集作者名显式映射到 `ai` 或 `parenting`；未分配的作者不会自动混入另一个空间。 |
| `snapshot_root` | Markdown 引用的可选本地导出目录。 |

默认资料是演示数据。改用自己的资料后，可将 `ai_archive` 指向自己的 JSONL 文件，并调整 `ai_vault`。也可先逐份导入，无需整理成整套目录。

## 可选：平台链接采集

公开版本默认 **`capture_enabled: false`**。材料导入、检索和创作流程可以独立使用。

链接采集是适配接口，依赖你自行安装并配置的 `monitor-douyin-creator` Skill、其 `scripts/validate_capture.py` 校验器、可用的 Codex 浏览器工具，以及平台允许访问的登录会话。此仓库不附带第三方 Skill、平台凭据或登录状态。

准备好上述条件后，在本地配置中填写 `monitor_skill` 的 `SKILL.md` 路径，并将 `capture_enabled` 设为 `true`。仅改开关不会自动获得采集能力。浏览器断连、登录失效、验证码或无法取得完整原文时，任务会保留真实阻塞原因；需要恢复相应条件后再重试。

平台作品可能失效或受权限限制。保留了一个链接不等于已核验它现在可打开；库中有转写文本也不等于已经对照原视频核实。

## 自动处理与数据保存

默认本地资料自动刷新开启，自动采集和新材料自动分析关闭。可在 **采集与接入 → 持续更新** 调整；分析会调用你配置的 AI。项目不会替你创建系统定时任务或云端自动化。

| 路径 | 保存内容 |
| --- | --- |
| `data/library.sqlite3` | 导入记录、索引、收藏、笔记、选题、草稿和任务结果。 |
| `data/jobs/` | 每次 AI 或采集任务的输入快照、日志和可回查产物。可能含私人原文。 |
| `data/inbox/` | 接入的正式本地采集结果，按账号分开。 |
| `sources.local.json` | 你的路径、账号说明和可选采集配置。 |
| `.runtime/` | 本机运行日志等临时产物。 |

这些本地数据和配置不应提交到 GitHub。备份时，先停止服务，再复制整个 `data/` 和 `sources.local.json`。程序读取外部资料后会建立本地索引，但不会自动把它们提交到仓库。

服务仅绑定 `127.0.0.1`，面向单机个人使用。当前没有多用户登录、团队权限或公网部署配置。

## 当前边界

- 选题来自当前账号可检索的已有材料，不代表实时平台热榜。
- 自动找材料可能漏选或误选，应核对选入理由和原文，再决定分析或写稿。
- AI 登录、额度、网络和模型响应会影响耗时；页面显示处理阶段和连接问题。
- 没有完整原文时会提示材料不足，不用标题或摘要冒充逐字稿。
- 演示数据用于说明流程，不能用作真实创作效果、发布或商业结果的证明。

## 参与改进

欢迎通过 Issues 描述问题或提交小范围修改。操作步骤见 [CONTRIBUTING.md](CONTRIBUTING.md)，安全问题见 [SECURITY.md](SECURITY.md)。

## 使用许可

本项目采用 **PolyForm Noncommercial License 1.0.0**。允许在许可证规定的用途下使用、修改和分发，须保留许可证和 [NOTICE](NOTICE) 中的版权声明。

商业用途不在默认授权范围内，包括以商业目的转售程序或修改版、提供收费托管服务，或将本软件用于承接收费业务。需要商业使用时，须先取得作者另行书面授权。

许可证也列明了特定个人用途、非营利机构用途和法定权利；这些范围及其他条件以 [英文正式条款](LICENSE) 为准。本段是阅读提示，不修改正式条款。

这是带非商用限制的源码开放许可，不是 MIT 等允许商业使用的开源许可证。你导入的第三方资料仍受原有权利约束，本项目的许可不代替那些资料的授权。
