# MI灵枢

MI灵枢是运行在本地浏览器中的 AI 工作台，集成对话、提示词、Jira、ADB、代码阅读和媒体分析等能力。知识库页面当前停用。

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
| `generate-skills-data.mjs` | 从 `/home/mi/.codex/skills` 生成技能与脚本清单 |
| `skills-data.js` | 已保存的 Codex 技能清单，由 `index.html` 直接加载并在浏览器本地缓存 |

知识库页面已停用。`knowledge-page.html`、`knowledge-d3.js`、`knowledge-words.js` 和 `.agents/apply-knowledge-security.py` 仅保留本地，已由 Git 忽略，不再纳入版本跟踪。

## 对话界面渲染约束

- 输入框由内嵌的 Preact 受控组件渲染，输入值以 Zustand 草稿状态为准，localStorage 只负责延迟持久化。
- 中文输入法组合期间不改写输入框；组合结束后再同步最终文本，避免候选词或确认文字被覆盖。
- 会话列表使用 Preact 带键组件更新。流式输出只更新内容时间，不改变列表活动顺序；新消息、重试和完成事件才更新列表活动时间。
- 后台会话状态变化不得触碰当前会话输入框。未变化的会话节点、焦点、光标和滚动位置应尽量保留。

## 安全说明

- 不要提交 API Key、访问令牌、私钥或设备凭据。
- 不要公开包含个人文件路径、设备序列号、调试日志或会话数据的配置。
- 生产部署时限制桥接服务的监听地址和访问权限。
- 知识库源码和历史数据仍保留本地，但灵枢不再加载知识库页面，旧地址自动回到对话页。
- 更新 Bridge 代码后，需要在本机无活跃 Codex 任务时执行 `sudo systemctl restart html-tool-bridge.service`。
