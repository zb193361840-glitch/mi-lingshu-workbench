# MI灵枢

MI灵枢是运行在本地浏览器中的 AI 工作台，集成对话、知识库、提示词、Jira、ADB、代码阅读和媒体分析等能力。

## 使用

直接用 Chrome、Edge 或其他 Chromium 浏览器打开：

```text
file:///home/mi/develop/code/ai-chat-tool/lingshu/index.html
```

直接打开唯一入口 `/home/mi/develop/code/ai-chat-tool/lingshu/index.html` 只能使用不需要本地令牌的功能。完整调用 Codex、ADB 或本机工具时，请通过 `http://127.0.0.1:8765/` 使用配套桥接服务。桥接服务只应监听本机地址，并为接口设置访问令牌。

## 项目结构

| 文件 | 用途 |
| --- | --- |
| `index.html` | MI灵枢主页面 |
| `knowledge-page.html` | 知识库页面（含图谱库与词卡数据，单文件） |
| `generate-skills-data.mjs` | 从 `/home/mi/.codex/skills` 生成技能与脚本清单 |
| `skills-data.js` | 已保存的 Codex 技能清单，由 `index.html` 直接加载并在浏览器本地缓存 |

## 安全说明

- 不要提交 API Key、访问令牌、私钥或设备凭据。
- 不要公开包含个人文件路径、设备序列号、调试日志或会话数据的配置。
- 生产部署时限制桥接服务的监听地址和访问权限。
