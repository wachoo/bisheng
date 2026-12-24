# main / test 分支自动部署（GitLab CI/CD）

MR 合入 `main` 后自动构建前后端镜像并发布到部署机，等价于人工执行：

```bash
cd /Data1/app/g-work/src/backend && git pull origin main:main \
  && docker build -t bisheng-backend:<tag> .
cd ../frontend && docker build -t bisheng-frontend:<tag> .
cd ../../docker && docker compose --env-file .env -f docker-compose.yml up -d backend frontend backend_worker \
  && docker compose --env-file .env -f docker-compose.yml exec frontend nginx -s reload
```

脚本：[`scripts/ci/deploy-main.sh`](../scripts/ci/deploy-main.sh) · 流水线：[`.gitlab-ci.yml`](../.gitlab-ci.yml)

## 流水线

流水线包含 `test` 和 `deploy` 两个 stage：`test` 阶段先运行自动测试，测试失败时 `deploy` 阶段不会启动。

自动测试 job（均使用 `gwork-deploy-test` runner，通过 Docker 运行）是 **MR 快速门禁**，目标 5 分钟内完成：

| Job | 内容 |
|-----|------|
| `test:backend` | 后端回归：看板 Token 计量与资产归属、对话生成文件下载与归属校验、权限隔离、登录入口/会话、知识库上传/检索/解析、小宿搜索、Alembic 单一 head |
| `test:frontend` | 前端回归：生成文件下载与附件解析、权限接口与知识空间访问、登录入口与微信手机端跳转、知识库创建/上传/导航、平台看板/APP 下载；平台与客户端 typecheck、`check-i18n` |

自动测试规则：目前仅在 **目标分支为 `dev` 的 MR 流水线** 自动执行（`main` / `test` 的 push 仅执行部署，不创建测试 job）。测试脚本在 `scripts/ci/test-backend.sh`、`scripts/ci/test-frontend.sh`，依赖缓存默认位于 `/tmp/gwork-ci-cache-${CI_PROJECT_ID}`，可通过 `CI_TEST_CACHE_DIR` 覆盖。

部署 job（stage: deploy），rule 决定何时创建：

| 来源 | 行为 |
|------|------|
| push 到 `main`（即 MR 合入后） | 自动执行 `deploy:main` |
| 页面 **Run pipeline**（分支 `main`） | 手动执行 `deploy:main`，用于补发 / 回滚 |
| push 到 `test`（即 MR 合入后） | 自动执行 `deploy:test` |
| 页面 **Run pipeline**（分支 `test`） | 手动执行 `deploy:test`，用于补发 / 回滚 |
| 其他分支、MR 流水线 | 不创建部署 job（仅自动测试） |

`resource_group`（main: `gwork-deploy`，test: `gwork-deploy-test`）+ 脚本内 `flock` 保证各环境同一时间只有一个发布；`deploy:*` 通过 `needs` 依赖两个测试 job。

### test 分支

与 main 使用同一脚本，通过 job 变量区分：部署机 `10.61.11.62`，部署目录 `/app/gwork`，镜像 tag 沿用 `v3.1.0`，runner tag `gwork-deploy-test`，锁文件 `/tmp/bisheng-deploy-test.lock`。部署机准备流程同下文，差异仅 runner 注册命令：

```bash
sudo gitlab-runner register \
  --non-interactive \
  --url http://10.20.2.33/gitlab \
  --token glrt-xxxxxxxxxxxxxxxxxxxx \
  --executor shell \
  --tag-list gwork-deploy-test \
  --description "gwork-deploy-test-centos"
```

部署目录 `/app/gwork` 需为仓库 clone（当前分支可任意，脚本会自动 checkout 到 `test`），`docker/.env` 中 `VERSION=v3.1.0`（或镜像名用 `${VERSION}`）。测试机外层反代为自签 HTTPS，发布时通过 `PRESERVE_PATHS` 保留本地 `docker/nginx/tls/conf.d/bisheng.conf`，健康检查走 `https://127.0.0.1:443`。

脚本内部顺序：同步 `origin/main` → 把当前镜像备份为 `<image>-prev`（只保留最近一次）→ 用 `bisheng-backend:<VERSION>` / `bisheng-frontend:<VERSION>` 构建（仓库名取自 `.env`，不生成 `<VERSION>-<sha>` 新 tag、不改 `.env`）→ `docker compose config -q` 校验 → `up -d`（镜像 ID 未变化的服务不重建）→ `nginx -s reload`（3 次重试）。

## 一次性准备（部署机，与 GitLab 不同 IP 时同样适用）

> **拓扑**：GitLab 与应用服务器 IP 不同时，runner 仍装在**应用服务器**上，由它主动向 GitLab 拉取 job、拉取代码。GitLab 不需要反向访问应用服务器，防火墙只需放行「应用服务器 → GitLab」的出站 HTTP(S)。

1. **Docker + Compose v2**：`docker compose version` 可用（脚本依赖 compose v2 的 `--env-file` / `exec -T`）。
2. **部署目录**：`/Data1/app/g-work` 是仓库 clone，`docker/.env` 已按 `docker/.env.example` 填好；`.env` 不随 git 同步（已 ignore），发布脚本也不修改它 —— 前后端镜像的仓库名取自其中的 `BISHENG_BACKEND_IMAGE` / `BISHENG_FRONTEND_IMAGE`，tag 后缀取 `VERSION`（两者需一致）。
3. **连通性自检**（在应用服务器上）：

```bash
curl -I http://10.20.2.33/gitlab/users/sign_in   # 能拿到 200/302 即可（GitLab 挂在 /gitlab 子路径）
```

4. **shell runner**（必须装在部署机上，容器执行器没有宿主机 docker）：

```bash
# 安装（CentOS）
curl -L https://packages.gitlab.com/install/repositories/runner/gitlab-runner/script.rpm.sh | sudo bash
sudo yum install -y gitlab-runner

# 注册：token 有两种来源，按 GitLab 版本选一种
#   A. GitLab 16+：在页面创建 runner 时复制一次性 authentication token（glrt- 开头），用 --token
sudo gitlab-runner register \
  --non-interactive \
  --url http://10.20.2.33/gitlab \
  --token glrt-xxxxxxxxxxxxxxxxxxxx \
  --executor shell \
  --tag-list gwork-deploy \
  --description "gwork-deploy-centos"

#   B. GitLab 15 及更早（或仍用项目 / 群组 registration token）：把上面 --token 换成 --registration-token
# sudo gitlab-runner register --non-interactive --url http://10.20.2.33/gitlab \
#   --registration-token <registration token> --executor shell \
#   --tag-list gwork-deploy --description "gwork-deploy-centos"

# runner 用户需要 docker 权限和对部署目录的读写权限
sudo usermod -aG docker gitlab-runner
sudo systemctl restart gitlab-runner
sudo gitlab-runner verify
```

runner 的 tag 必须与 `.gitlab-ci.yml` 中的 `gwork-deploy` 一致；在 GitLab 的 **Settings → CI/CD → Runners** 里看到该 runner 为绿色（online）才算就绪。

5. **两个账号权限问题**（不同 IP 部署时最容易卡住的两处）：

- **部署目录归 runner 用户**：`gitlab-runner` 要能写 `.git` 和工作区（脚本执行 `git checkout -f`）。新装直接以 `gitlab-runner` 克隆；已有 root 的目录用 `sudo chown -R gitlab-runner:gitlab-runner /Data1/app/g-work`，但 `docker/` 下若有业务数据 bind mount（mysql、minio 等），chown 前记录并恢复原属主，否则容器起不来：
  ```bash
  stat -c '%u:%g %n' docker/data/*        # chown 前记录
  ```
- **私有仓库的拉取凭据**：CI 环境下脚本直接用 `CI_REPOSITORY_URL`（内含 `gitlab-ci-token` 的 job token）`git fetch`，不需要额外配置。只有在服务器上**手工**执行脚本时才需要凭据：用 Project → Settings → Repository → **Deploy tokens**（`read_repository`）设置 remote，或给脚本传 `DEPLOY_FETCH_URL`。
  ```bash
  cd /Data1/app/g-work && git remote set-url origin \
    http://<deploy-token-username>:<deploy-token>@10.20.2.33/gitlab/szzb/g-work.git
  ```
  （GitLab 用 HTTPS 自签证书时，runner 注册再加 `--tls-ca-file /etc/gitlab-runner/ca.crt`。）

6. **访问不了 `packages.gitlab.com` 时**（内网服务器常见）。先确认是不是代理问题：

```bash
curl -Iv --max-time 10 https://packages.gitlab.com
getent hosts packages.gitlab.com
env | grep -i proxy
```

有 HTTP 代理就配好再跑官方脚本（curl 和 yum 都要走代理）：

```bash
export https_proxy=http://<proxy>:<port> http_proxy=http://<proxy>:<port>
curl -fsSL https://packages.gitlab.com/install/repositories/runner/gitlab-runner/script.rpm.sh -o /tmp/runner.rpm.sh
sudo -E bash /tmp/runner.rpm.sh       # yum 也要能走代理：/etc/yum.conf 加 proxy=http://<proxy>:<port>
```

完全没有外网时，用**离线二进制**安装（runner 是 Go 静态二进制，CentOS 7+ 直接可跑）：

```bash
# 1) 在一台能上网的机器上下载（版本号取与 GitLab 同大版本或更低；服务器版本见 http://10.20.2.33/gitlab/help）
curl -fL -o gitlab-runner-linux-amd64 \
  https://gitlab-runner-downloads.s3.amazonaws.com/v16.11.1/binaries/gitlab-runner-linux-amd64
scp gitlab-runner-linux-amd64 root@<应用服务器>:/tmp/

# 2) 应用服务器上装成 systemd 服务
sudo useradd --comment 'GitLab Runner' --create-home gitlab-runner --shell /bin/bash
sudo install -m 755 /tmp/gitlab-runner-linux-amd64 /usr/bin/gitlab-runner
sudo restorecon -v /usr/bin/gitlab-runner 2>/dev/null || true   # SELinux enforcing 时需要
sudo gitlab-runner install --user=gitlab-runner --working-directory=/home/gitlab-runner
sudo systemctl enable --now gitlab-runner
sudo usermod -aG docker gitlab-runner && sudo systemctl restart gitlab-runner

# 3) 注册：命令与第 4 步相同（方式 A 用 --token glrt-... ，方式 B 用 --registration-token；--executor shell --tag-list gwork-deploy）
```

另外两种等价来源：在能上网的机器下载 el7 的 rpm（`packages.gitlab.com` 上的 `gitlab-runner-<版本>-1.x86_64.rpm`）拷过去 `sudo yum localinstall -y ./gitlab-runner-*.rpm`；或者 Docker Hub 可达时从镜像里取二进制：`docker create --name r gitlab/gitlab-runner:v16.11.1 && docker cp r:/usr/bin/gitlab-runner /tmp/ && docker rm r`。


## 可覆盖变量

| 变量 | 默认 | 说明 |
|------|------|------|
| `APP_DIR` | `/Data1/app/g-work` | 部署目录 |
| `DEPLOY_BRANCH` | `main` | 发布分支 |
| `DEPLOY_FETCH_URL` | CI 下取 `$CI_REPOSITORY_URL` | 拉取代码用的仓库地址；HTTP 仓库没有凭据时靠它带上 job token |
| `VERSION` | 环境变量（CI Variables）；未设置时取 `docker/.env` 里的 `VERSION` | 前后端镜像 tag 后缀（`bisheng-backend:<VERSION>` / `bisheng-frontend:<VERSION>`） |
| `SKIP_GIT_SYNC` | `0` | `1` 时跳过 git 同步，直接用部署目录现有代码（调试用） |
| `LOCK_FILE` | `/tmp/bisheng-deploy.lock` | 并发锁 |

> 镜像 tag 不再按 commit 生成：仓库名取自 `docker/.env` 的 `BISHENG_BACKEND_IMAGE` / `BISHENG_FRONTEND_IMAGE`，tag 后缀用 `VERSION`。`.env` 里可以直接引用 `VERSION`：
>
> ```dotenv
> VERSION=v3.1.0
> BISHENG_BACKEND_IMAGE=bisheng-backend:${VERSION}
> BISHENG_FRONTEND_IMAGE=bisheng-frontend:${VERSION}
> ```
>
> 插值规则与 `docker compose` 一致：进程环境变量 `VERSION`（CI Variables）优先，未设置时用 `.env` 里的 `VERSION`；两者不同时脚本打印 WARN 并采用环境变量。`docker compose` 解析 `.env` 内的 `${VERSION}` 要求 `VERSION` 定义在引用它的行**之前**（否则展开成空 `bisheng-backend:`），脚本会提前校验并报错。脚本不改 `.env`；`.env` 写死 tag 时则要求与 `VERSION` 一致，否则构建前报错。
>
> 仓库的 `docker/.env.example` 仍保持字面量 tag —— `docker/install.sh` 按字面量读取它做 `docker pull`，不支持 `${VERSION}` 插值；引用写法仅用于部署机的发布场景。

## 回滚

- **回到上一次发布**：脚本每次构建前会把当前镜像打成 `<image>-prev`（如 `bisheng-backend:v3.1.0-prev`），只保留最近一次。回滚就是把它改回原 tag 并重建：

  ```bash
  cd /Data1/app/g-work/docker
  docker tag bisheng-backend:v3.1.0-prev  bisheng-backend:v3.1.0
  docker tag bisheng-frontend:v3.1.0-prev bisheng-frontend:v3.1.0
  docker compose --env-file .env -f docker-compose.yml up -d --force-recreate backend frontend backend_worker
  ```

  （后端镜像同时被 `backend_worker` 使用，tag 改完一起重建即可。）
- **回到更早的版本**：用 git 切回对应 commit 重新走一次发布（`Run pipeline` 只能发当前 main，历史版本需手工 checkout / build）。
- 发布脚本同步代码是 `checkout -f -B main origin/main`，部署目录的本地改动会被丢弃（这是部署目录，不是开发目录）。

## 注意

- **镜像只留在本机**：脚本不 push 镜像仓库，runner 与 compose 必须在同一台机器。需要多机分发时再加 registry push / pull。
- **git 版本**：脚本兼容 CentOS 7 自带的 git 1.8.3（用子 shell 进入部署目录，不用 `git -C`）；低于 1.8 请先升级。
- **构建上下文**：`src/frontend` 没有 `.dockerignore`，`node_modules`、`build/` 也会进入构建上下文，前端镜像首次构建较慢。
- **首次构建依赖外网**：`dataelement/bisheng-backend:base.v10`、`node:20-alpine`、`nginx` 需要能拉到。
- **磁盘**：每次发布会覆盖镜像 tag，旧镜像只以 `<image>-prev` 保留最近一次，更早的变成悬空镜像；定期 `docker image prune` 清理悬空镜像即可。
- **排障**：`sudo journalctl -u gitlab-runner -f` 看 job 执行；脚本输出每行带时间戳，`docker compose ps` 结果在末尾打印。
- **`error: 无法打开 .git/FETCH_HEAD：权限不够`**：部署目录属主不是 runner 用户（多为曾被 root 克隆/操作过）。按第 5 步 `chown` 给 runner 用户（先记录 `docker/data/*` 的 bind mount 属主再恢复）。
- **`fatal: could not read Username for 'http://10.20.2.33'`**：部署目录的 `origin` 是 HTTP 且没有凭据。CI 下脚本自动改用 `CI_REPOSITORY_URL`（job token）；手工执行时设 `DEPLOY_FETCH_URL` 或按第 5 步配 deploy token。
