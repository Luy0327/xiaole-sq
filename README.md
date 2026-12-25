# xiaole-ai 社区中心仓库

此仓库维护 xiaole-ai 社区中心的固定版本目录与公开内容。内容按 `system_prompt`、`skill`、`mcp`、`character`、`plugin`、`module` 六类管理；APP 只读取 Actions 生成的 `catalog/index.json`，并在下载时再次校验产物大小和 SHA-256。

## 目录

- `catalog/categories.json`：各类内容分类。
- `catalog/schema/`：通用条目与插件 manifest schema。
- `prompts/`、`skills/`、`mcp/`、`characters/`、`plugins/`、`modules/`：按条目 ID 存放内容。
- `licenses/`：允许使用的许可证正文。
- `scripts/`：目录、包检查以及索引生成。

## 条目约束

每个条目目录必须有 `manifest.json`。manifest 使用 `xiaole.community.item.v1`，条目 ID 在同一 kind 内唯一，版本使用 SemVer 且已发布版本不可覆盖。每个 artifact 绑定固定提交的 HTTPS 直链、正数大小、媒体类型及 SHA-256；仓库自托管产物用 `{SELF_COMMIT}` 占位符，由 `build_index.py` 在生成索引时固定到本次提交。`source.commit` 必须是完整 Git commit；发布索引由 Actions 将来源固定到本次已校验的提交。

许可证必须登记在 `catalog/licenses.json`，并且对应的文本文件存在。MCP 的远程 endpoint 必须使用 HTTPS；MCP 必须列出具体工具范围，不能声明通配符。社区 MCP 导入到 APP 后保持禁用，需用户在 MCP 页面启用。

插件是应用内 ZIP 扩展包（`SKILL.md` + 附属目录），复用 Skill 安装器并以 plugin 来源登记。Root 模块 ZIP 必须在包根带 `module.prop`，`content.module_id` 与之一致，由 Root 管理器安装。

## 本地校验

```sh
python3 -m unittest discover -s scripts/tests -v
python3 scripts/validate_catalog.py
python3 scripts/build_index.py --commit "$(git rev-parse HEAD)" --output catalog/index.json
```

Pull Request 只运行校验；合并到 `main` 后，Actions 固定来源提交、生成目录并把 `catalog/index.json` 写回 `main`。索引文件的 bot 提交不会触发重复构建。

## 投稿流程

Fork 仓库，在对应分类目录新增条目并提交 Pull Request。校验失败时按 Actions 检查报告修复；校验通过后由维护者审核。合并后的目录条目仍须通过 APP 本地完整性检查，审核状态不替代安装前校验。
