# G-Work 集团 BIAM 登录联调

员工打开集团门户中的 G-Work 授权链接。集团认证完成后，浏览器跳回已登记的 G-Work `/oauth2` 地址。G-Work 后端通过 BIAM 的 `getToken`、`getUserInfo` 获取身份，以手机号匹配唯一的现有平台账号，按平台的账号与租户访问规则签发会话，并将员工带回业务页面。

## 应用登记与回调地址

| 后端环境变量 | 来源与要求 |
| --- | --- |
| `BIAM_CLIENT_ID` | 集团为当前环境登记的应用标识 |
| `BIAM_CLIENT_SECRET` | 同一应用的密钥，由管理员通过后端运行环境注入 |
| `BIAM_REDIRECT_URI` | 完整回调地址。生产示例为 `https://gylai.cggc.cn/oauth2` |

浏览器需能访问 `https://biam.cggc.cn:1443/idp/oauth2/authorize`，后端需能通过 HTTPS 访问同一目录的 `getToken`、`getUserInfo`。G-Work 发起授权的地址和登记的 G-Work 回调地址须使用相同的协议、主机和端口，以便浏览器带回发起授权时的 Cookie。

集团旧入口若带固定 `state=STATE`，首次回到 G-Work 时会丢弃该授权码，再发起一次带随机状态的授权。集团已有登录态时通常可直接返回。新授权的状态绑定当前浏览器，五分钟内一次有效。

## Windows 本地启动

从当前分支的仓库根目录在 PowerShell 中运行。脚本使用本机 `digitalemployeeplatform-local/standalone/compose.yaml` 和该目录的本地 `.env`，用缓存镜像内的锁定依赖构建当前源码。独立项目 `biam-local` 启动前端、后端、MySQL、Redis、对象存储及 OpenFGA，并为其创建独立数据卷。网页监听本机回环端口 13301。

```powershell
$local = './features/v3.0.2/123-biam-sso/local.ps1'
& $local check
& $local build
& $local up
& $local status
```

用无痕窗口或单独的浏览器配置文件访问本地环境，避免与日常 3001 环境共用登录 Cookie。可通过 `GET /api/v1/user/biam/availability` 检查配置是否生效。修改分支源码后重新执行 `build`，再以原来的网络选项执行 `up`。暂时停用环境可执行 `& $local stop`，下次启动沿用该项目的数据。

### 准备本地测试账号

隔离库首次启动时用户数为零。在本地登录页注册第一个账号作为本地管理员，再为测试人员创建普通账号并配置所需租户和角色。先用密码登录普通测试账号，确认可进入目标租户。

已使用企微组织同步的环境可直接使用同步账号。企微通讯录返回成员的 `mobile` 时，同步会把号码写入对应账号的 `phone_number`。企微未返回号码时，账号保留原值。管理端的「立即同步」需要 Celery worker 处理任务，本地 BIAM 启动脚本默认只启动登录所需服务。

也可由本机管理员在核实测试人身份、其 BIAM 手机号和本地账号编号后，仅在隔离库给该普通账号补录手机号。以下命令打开该库的交互会话。

```powershell
docker exec -it biam-local-mysql-1 sh -c 'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD" MYSQL_HISTFILE=/dev/null; exec mysql -uroot bisheng'
```

在 MySQL 提示符中替换两项占位内容。先确认目标账号行数为 1、手机号占用数为 0，再执行更新，预期恰好 1 行变更。

```sql
SET @target_id = <普通测试账号的数字编号>;
SET @mobile = '<已核实的 BIAM 手机号>';
SELECT COUNT(*) AS target_accounts FROM user
WHERE user_id = @target_id AND user_id > 1 AND `delete` = 0 AND COALESCE(TRIM(phone_number), '') = '';
SELECT COUNT(*) AS existing_mobile FROM user WHERE TRIM(phone_number) = @mobile;
UPDATE user SET phone_number = @mobile
WHERE user_id = @target_id AND user_id > 1 AND `delete` = 0 AND COALESCE(TRIM(phone_number), '') = '';
```

## 真实 BIAM 联调

先为测试应用登记 `http://127.0.0.1:13301/oauth2`。如果集团只接受 HTTPS 域名，使用已批准、带可信证书且确实转发到本机 13301 的测试域名，将其 `/oauth2` 登记为回调，并从该域名的 `/api/v1/user/biam/authorize` 发起授权。生产回调地址将浏览器带回生产环境。

脚本读取 standalone 目录的 `.env`。本地调试回调默认使用 `http://127.0.0.1:13301/oauth2`，用其他已登记地址时须同时设置 `BIAM_REDIRECT_URI`。若两项测试凭据已写入该文件，直接在当前窗口运行以下命令。`-BiamNetwork` 允许隔离后端通过 Docker 出站网络访问 BIAM，主机需具备相应的集团网络路由和 DNS 条件。

```powershell
& $local up -BiamNetwork
```

使用上述回环地址作回调时，打开[本地授权入口](http://127.0.0.1:13301/api/v1/user/biam/authorize)，浏览器会自动跳转到集团。也可以从使用同一本地回调地址的集团门户链接进入。成功后以对应的平台账号进入 G-Work。出现状态失效时，从同一浏览器和入口重新发起。提示账号未匹配时，核对测试账号在 BIAM 和本地 G-Work 的手机号及唯一性。提示认证未完成时，核对应用登记、密钥和后端出站路由。

联调结束后，在同一窗口运行以下命令即可收回后端的出站网络。

```powershell
& $local up
```

## 反向代理

Compose 的站点 Nginx 将精确路径 `/oauth2` 原样保留查询参数，内部转给 `/api/v1/user/biam/callback`。另有 TLS 入口时须同时对两条回调路径关闭含查询串的访问和错误日志，保留原始 HTTPS 协议与主机头。仓库中的内外层配置可分别参考 [站点 Nginx](../../../docker/nginx/conf.d/default.conf) 和 [TLS Nginx](../../../docker/nginx/tls/conf.d/bisheng.conf)。生产域名、证书与路由以所属环境的实际配置为准。
