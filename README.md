# astrbot_plugin_face_convert

把普通纯文字回复合并为单行，并按设定概率保留最多一个真实 QQ 小表情的 [AstrBot](https://github.com/AstrBotDevs/AstrBot) 插件。

## 后台配置（v1.3.0）

进入 **插件 → 已安装 → 本插件 → 齿轮（插件配置）**，按需调整配置并保存。更新后首次使用请重载插件，让 AstrBot 识别新增配置项。

- **表情保留概率（%）（`face_probability_percent`）**：范围 **0～100**，默认 **25**。
  - 当回复同时包含正文和候选表情时，按该概率保留最多一个表情；0 表示去掉全部候选表情，100 表示始终保留一个。
  - 当回复**仅包含表情**而无其他正文时，保底保留第 1 个表情，避免整条回复被吞成空消息。
- **合并普通纯文字回复为单行（`merge_single_line`）**：默认开启（`true`）。
  - 开启时将普通短句中的换行合并为空格，输出单个 `Plain` 组件并把可选表情追加到末尾。
  - 若回复包含围栏代码块（```` ``` ```` / `~~~`）或显式 Markdown 结构（标题、列表、引用 `> `、表格），即使开启该选项也会自动保留原有换行与缩进。
- 纯文字回复仍保持纯文字；图片、引用和其他媒体消息沿用原结构。

配置入口使用 AstrBot 原生的 [`_conf_schema.json` 配置机制](https://github.com/AstrBotDevs/AstrBot/blob/master/docs/zh/dev/star/guides/plugin-config.md)。

## 核心规则

- **单次抽签**：在所有候选表情中取第一个，每轮只抽签一次；QQ `Face` 组件和 `/表情` 速记使用同一规则。
- **纯文字不加表情**：纯文字回复保持纯文字，不额外添加表情。
- **代码块与链接保护**：围栏代码块、行内代码（`` `...` ``）、URL（`http://` / `https://` / `www.` 等）及文件路径中的 `/点赞`、`/微笑`、`/赞` 等不会被误识别或删除。
- **平台兼容保护**：仅对 OneBot v11 系列平台（`aiocqhttp` / `onebot` / `onebot_v11` / `napcat` / `lagrange`）生效；在 `webchat`、`telegram`、`discord`、`lark`、`qq_official` 等非 OneBot 平台直接放行原消息，避免插入不支持的 `Face` 组件或误删文本。
- **推荐配合**：在 AstrBot WebUI 关闭「分段回复」，让文字和可选表情一起发送；概率只作用于 QQ 小表情，人格应避免叠加 Unicode emoji 或字符颜文字。
- **零额外请求**：处理只扫描当前回复，时间复杂度 O(n)，不增加模型或网络请求。

## 为什么需要它

聊天导出工具（如 QQ Chat Exporter）会把真人发的 QQ 小表情渲染成 `/得意`、`/呲牙` 这样的文本速记。直接让 LLM 模仿这种文风时，bot 输出的 `/得意` 只会以纯文本发出——QQ 客户端不会把它变成表情。本插件在消息发送前（`on_decorating_result` 钩子）把白名单内的速记替换为真正的 `Face` 消息段。

## 安装

把本仓库克隆到 AstrBot 的插件目录：

```bash
cd astrbot/data/plugins
git clone https://github.com/KirishimaRin/astrbot_plugin_face_convert
```

然后在 WebUI → 插件管理 中重载（或重启 AstrBot）。无需任何配置即可使用默认参数。

## 使用

LLM 回复里出现速记即自动转换，例如模型输出：

```
牛的时雨
/得意
```

实际发出的是单条「牛的时雨」文字，并以 25% 概率在同一消息中附加得意小表情。

## 支持的表情

face id 取自 [QFace](https://github.com/koishijs/QFace) 的 QQNT 官方表情索引（537 个表情），与聊天导出语料中的速记一一对应：

| 速记 | id | 速记 | id |
| --- | --- | --- | --- |
| /得意 | 4 | /可怜 | 111 |
| /流泪 | 5 | /魔鬼笑 | 286 |
| /呲牙 | 13 | /大怨种 | 344 |
| /偷笑 | 20 | /偷感 | 427 |
| /抓狂 | 18 | /点赞（/赞） | 76 |
| /骷髅 | 37 | /捂脸 | 264 |
| /微笑 | 14 | /冷汗 | 96 |
| /笑哭 | 182 |  |  |

增删表情改 `main.py` 里的 `FACE_MAP` 即可（新表情的 id 在 QFace 索引 `_index.v2.json` 里查 `describe` 字段）。

## 注意

- 仅 `aiocqhttp` 等 OneBot v11 平台（NapCat / Lagrange 等实现）生效，`Face` 组件是 QQ 专有消息段。
- go-cqhttp 旧文档与 QQ 官方 bot 文档的 face id 是**不同的编号体系**，请勿混用本表（`qq_official` 平台默认跳过）。
- 仅在非代码、非 URL/路径边界处精确匹配白名单 `/词语`，避免误伤链接和路径。
- 个别较新的动态表情（偷感、大怨种等）在老版本 PC 客户端可能不渲染，按需从 `FACE_MAP` 删除即可回退为文本。

## 本地测试

仓库提供离线单元测试（内置轻量 AstrBot stub，无需安装完整 AstrBot）：

```bash
python -m unittest discover -s tests -v
```

## 配套人格

本插件为「从 QQ 聊天记录蒸馏人格」工作流的基础设施之一：人格提示词压缩回复并选择可选 `/X` 候选，本插件负责合并文字、概率控制和表情转换。当前使用单条回复模式，请关闭 AstrBot「分段回复」。

## License

MIT
