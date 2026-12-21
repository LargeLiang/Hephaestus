# Hephaestus

[![CI](https://github.com/LargeLiang/Hephaestus/actions/workflows/ci.yml/badge.svg)](https://github.com/LargeLiang/Hephaestus/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/LargeLiang/Hephaestus)](https://github.com/LargeLiang/Hephaestus/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Hephaestus 是用于维护已有代码库的 Codex 技能。你可以让它只读检查一段代码、验证重构是否改变行为，或在任务结束时核对哪些临时文件可以安全清理。内置指南覆盖 Python 和 JavaScript/TypeScript 多包项目。

```text
$hephaestus 只读审查这个仓库。列出最值得先处理的三个问题，给出证据、影响和验证方法，不要改文件。
```

## 安装

在 Codex 中使用内置的技能安装器，可直接指定发布标签。

```text
$skill-installer 从 https://github.com/LargeLiang/Hephaestus/tree/v1.0.0/skills/hephaestus 安装技能 hephaestus
```

也可以从 [Releases](https://github.com/LargeLiang/Hephaestus/releases) 下载 `hephaestus-v1.0.0.zip` 和同名的 `.sha256` 文件。选择技能 ZIP，GitHub 自动生成的 Source code 包包含整个开发仓库。

在下载目录中运行以下 PowerShell 命令可校验并安装到当前用户的技能目录。遇到已安装版本时会停止，便于先保留本地修改。

```powershell
$zip = 'hephaestus-v1.0.0.zip'
$expected = ((Get-Content -LiteralPath "$zip.sha256" -Raw) -split '\s+')[0]
if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $expected) {
    throw 'SHA-256 校验失败'
}
$skills = Join-Path $HOME '.agents/skills'
if (Test-Path -LiteralPath (Join-Path $skills 'hephaestus')) {
    throw '发现已有安装，请先核对本地修改'
}
Expand-Archive -LiteralPath $zip -DestinationPath $skills
```

Linux 和 macOS 可在下载目录运行以下命令。

```sh
shasum -a 256 -c hephaestus-v1.0.0.zip.sha256 &&
  mkdir -p "$HOME/.agents/skills" &&
  test ! -e "$HOME/.agents/skills/hephaestus" &&
  unzip -n hephaestus-v1.0.0.zip -d "$HOME/.agents/skills"
```

只给单个项目使用时，将 ZIP 中的 `hephaestus/` 解压到该项目的 `.agents/skills/`。确认路径为 `.agents/skills/hephaestus/SKILL.md`。若技能列表未更新，重启 Codex 后输入 `$hephaestus`。详见 [Codex Skills](https://developers.openai.com/codex/skills/)。

## 使用示例

| 目标 | 在 Codex 中输入 |
| --- | --- |
| 找出误报 | `$hephaestus 核实这批未使用的导出，检查包入口、动态导入和外部消费者，先别删除。` |
| 验证重构 | `$hephaestus 简化解析器的重复分支，保持输出顺序和错误类型不变，补边界测试。` |
| 定位性能问题 | `$hephaestus 用同一批输入比较导入速度和峰值内存，报告波动与退化场景。` |
| 任务收尾 | `$hephaestus 只预览本次登记的临时文件，列出保留理由，不执行清理。` |

## 工具与边界

阅读指南无需安装分析器。随包的 Python 脚本仅依赖标准库，建议使用 Python 3.12 或以上版本。热点分析及 Git 项目中的产物保护需安装 Git。工具缺失时，仍可按指南人工复核。

- [热点分析](skills/hephaestus/references/optimization.md) 按最近的非合并提交统计反复修改和共同修改的路径。未跟踪文件不会进入排名，历史较短时可能得到空榜。
- [任务产物管理](skills/hephaestus/references/task-artifacts.md) 在可信本地项目下分开保存临时、待审阅和归档材料。仅在选用该工具时创建任务目录。执行前应停止其他写入。默认的 `finish` 只预览，执行需要明确授权和匹配的计划摘要。
- [既有文件判断](skills/hephaestus/references/artifacts.md) 与 [静态分析](skills/hephaestus/references/analysis.md) 解释如何核实历史文件、构建产物和依赖的真实用途。历史文件不能被重新登记成新任务的临时文件。

## 开发与验证

从仓库根目录运行以下命令。PyYAML 仅供开发时验证元数据和构建发行包使用。

```sh
python -m pip install -r requirements-dev.txt
python -B -m unittest discover -s tests -v
python -B tools/package.py
```

测试仅在临时目录构造样例，其中包括 Git 提交、硬链接，以及 Windows 目录联接或 POSIX 符号链接。运行环境需要允许创建这些夹具。输出在 `dist/`，包含独立技能 ZIP 和 SHA-256 校验文件。文件清单由 [打包脚本](tools/package.py) 控制。

提交变更前请核对 [行为评测](tests/scenarios.md)。维护者发布新版本时先更新 [技能元数据](skills/hephaestus/SKILL.md)、版本示例及 [更新记录](CHANGELOG.md)，等目标提交的 CI 通过，再对同一提交打标签并上传验证过的包。

[MIT 许可](LICENSE) · [安全报告](SECURITY.md)
