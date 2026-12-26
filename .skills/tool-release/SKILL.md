---
name: tool-release
description: 整理本仓工具的版本建议、中文发布日志和审核用发版 PR，核查 GitHub Release 的标签与制品。
---

# 工具发版

从仓库根执行。先读 [发版指南](../../RELEASING.md) 和 [发布配置](../../.github/release/project.json)。同仓工具按配置共用一个 GitHub Release。

1. 核对分支、工作树、默认分支和远端标签。历史不完整时先补齐。使用未占用的仓库外文件保存计划。下文的尖括号表示实际路径或版本值。
2. 运行 `python -B .github/release/agent.py plan --output <计划文件>`。首版核对工具清单与配置初始版本。后续逐项阅读计划中的提交及相关测试，对照实际功能选取 major、minor 或 patch。有意调整升级级别时重新运行 plan，传入 `--bump`。
3. 只编辑 changes 中的 group 和 text。说明用户能观察到的结果和必要迁移步骤。用维护类别记录内部改进。相同结果可使用相同文字自动合并。每条提交保持原顺序和原 SHA。保留破坏性变更分组。省略访问凭据、内网地址、日志原文、个人路径和未经验证的效果。
4. 在干净的默认分支基线创建 `release/vX.Y.Z` 分支。运行 `python -B .github/release/agent.py prepare <计划文件>`。核查实际差异和原生版本，运行 `python -B .github/release/test_release.py`。
5. 按当前授权执行提交。用 `python -B .github/release/agent.py pr` 预览 PR。获得推送和创建 PR 授权后，推送发版分支，使用同一命令加 `--open` 创建或回读 PR。审核人对最终提交签认，提交改动后重新审核。默认分支变动时重新生成计划。
6. 核对 Release 的目标提交、制品数量、SHA256SUMS.txt 和 release.json。出现冲突时保留证据。详情见发版指南的重试流程。
