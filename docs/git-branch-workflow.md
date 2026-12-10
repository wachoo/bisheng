# 代码提交与分支规范

## 一、分支定义

| 分支 | 用途 | git-flow 对应 | 稳定性 |
| --- | --- | --- | --- |
| `main` | 生产主干，正式发布时打 `tag` | `master/main` | 正式 |
| `uat` | 预发布分支，合并 `test`，构建预发布镜像并验收 | `release/*` | 比较稳定 |
| `test` | 测试分支，合并 `dev`，构建测试镜像 | —（环境分支） | 相对稳定 |
| `dev` | 开发主干，集成各 `feat/*` 特性分支 | `develop` | 开发中 |
| `feat/*` | 单个特性分支，从 `dev` 创建并合并回 `dev` | `feature/*` | 开发中 |
| `hotfix/*` | 线上紧急修复，从 `main` 创建并合并回 `main` 和 `dev` | `hotfix/*` | 临时 |

这套分支模型是 git-flow 的「环境分支」变体。`dev → test → uat → main` 是长期分支，依次对应开发、测试、预发布和生产四级环境。`test` 和 `uat` 承担 git-flow 中短期 `release/*` 分支的职责。正式发布的 `tag` 打在 `main` 上。

## 二、常规开发流程

```text
feat/xxx ──MR──▶ dev ──merge──▶ test ──merge──▶ uat ──merge──▶ main ──tag──▶ 发布
```

1. **开发**。从 `dev` 创建 `feat/xxx`，完成开发和自测。
2. **提交**。开发者发起 `feat/xxx → dev` 的 MR，代码审查通过后合并到 `dev`。
3. **测试**。将 `dev` 合并到 `test`，构建测试镜像并在测试环境验证。
4. **预发布**。测试通过后，将 `test` 合并到 `uat`，构建预发布镜像并验收。
5. **发布**。验收通过后，将 `uat` 合并到 `main`，打 `tag` 正式发布。

## 三、合并操作步骤

### 开发者将特性分支合并到 `dev`

```bash
git checkout dev
git pull origin dev
git checkout -b feat/xxx
# 开发并提交改动
git push origin feat/xxx
# 在 GitLab 发起 feat/xxx → dev 的 MR，代码审查通过后合并
```
