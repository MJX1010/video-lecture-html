# 视频讲稿与静态学习站生成器发版指南

默认分支为 `main`。首版计划使用 `v0.3.0`，预计交付 `video_lecture_html-0.3.0-py3-none-any.whl`、`video_lecture_html-0.3.0.tar.gz`。此仓库为公开仓库，提交前请核对发布范围和公开说明。

## Python 安装包

版本写入 [pyproject.toml](pyproject.toml) 与 [vlh 包](src/vlh/__init__.py)。使用 Python 3.12 独立虚拟环境，先执行 `python -m pip install build wheel setuptools ".[dev]"`。打包会运行测试，生成 wheel 和源代码归档，并在该隔离环境安装 wheel 核对 CLI 版本。发布范围是 GitHub Release，PyPI 分发需另行配置。

## Agent 准备发版

在包含完整历史及标签的干净工作副本中执行。以下命令从本仓根目录运行，使用 Python 3.12。先合入发布框架，再从最新的 `main` 分支准备发版 PR。可让 Agent 按 [tool-release 技能](.skills/tool-release/SKILL.md) 执行。

~~~text
请针对本仓准备发版。读取上个版本之后的变更与验证结果，生成中文用户日志和升级级别。
保留每个来源 SHA，归纳重复描述，列出不兼容变化和迁移步骤。
先给出拟发布版本、文件范围和 PR 预览，按授权处理提交和推送。
~~~

1. 用 `git fetch origin --tags` 获取标签并确认本地默认分支与远端同步。运行 `python -B .github/release/agent.py plan --output ../video-lecture-html-release.json`。首版采用配置初值，之后从当前历史上的稳定标签提取提交。常规修复递增补丁版本，新增能力递增次版本，破坏性变化递增主版本。
2. Agent 核对提交和测试，改写 JSON 中 changes 的 group、text。调整版本级别时，用新的输出文件重新运行 plan 并传入 `--bump patch`、`--bump minor` 或 `--bump major`。变更清单和基线需要与当前 Git 历史一致。
3. 将命令中的 X.Y.Z 换成计划版本，运行 `git switch -c release/vX.Y.Z`。执行 `python -B .github/release/agent.py prepare ../video-lecture-html-release.json`。按输出文件列表检查版本和 CHANGELOG.md，运行 `python -B .github/release/test_release.py`。
4. 将发版文件作为一笔提交。实际功能修改应在此前完成。用 `python -B .github/release/agent.py pr` 查看标题、说明和最终提交。经授权推送该分支后，用 `python -B .github/release/agent.py pr --open` 创建或回读发版 PR。此操作使用本机 gh 登录身份。
5. 审核人批准最终 PR 提交后合并。个人仓库的所有者也可在合并前单独评论 `/release-approved <PR 头部完整 SHA>`，由工作流核对本人身份、评论更新时间和提交。修改 PR 后要重新审核。默认分支前进时重新生成发版计划。

## 构建与发布

[工具发版工作流](.github/workflows/tool-release.yml) 从已合并的发版 PR 触发。它会比对最终审核树、默认分支基线、仓库可见性、变更清单和版本文件。只读任务执行测试和打包。发布任务重新计算文件摘要，上传草稿，核对 GitHub 返回的每份制品 SHA-256，创建 `vX.Y.Z` 标签并公开该仓的 Release 给有权访问者。

本机验收使用独立工作副本和工作副本外的空闲路径。先按本仓要求安装依赖。预览包用于核对文件和安装入口。

~~~shell
python -B .github/release/check.py
python -B .github/release/test_release.py
python -B .github/release/assets.py build --preview --out ../video-lecture-html-preview
python -B .github/release/assets.py verify --preview --out ../video-lecture-html-preview
~~~

也可从默认分支手动运行工具发版的 preview 模式，只生成 Actions 预览制品。Release 附带 release.json 和 SHA256SUMS.txt。检查版本、源提交和文件大小后，用 `Get-FileHash -Algorithm SHA256` 或 `sha256sum -c SHA256SUMS.txt` 复核下载的文件。

## 失败与重试

- 审核或构建失败时，先修复原因并重新验证。审核记录、标签目标或制品摘要冲突时，保留现场并逐项核对。
- 上传中断时，优先在原工作流重跑失败的任务，复用原制品。校验一致的草稿只补缺失项，完整发布重复执行会回读已有结果。手动 resume 仅适用于默认分支仍指向该已审核发版提交的情况。重新构建的文件摘要可能变化，遇到冲突需取回原批次文件。
- 已发布版本存在问题时，使用新的修复版本，保留旧标签和校验记录。
