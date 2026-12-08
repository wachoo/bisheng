# G-Work 集团 BIAM 登录联调

在 G-Work 登录页点击「BIAM 统一身份登录」，或从同一站点打开 `/api/v1/user/biam/authorize`。浏览器前往集团 BIAM 完成认证，再返回已登记的 `/oauth2`。G-Work 后端通过 BIAM 的 `getToken`、`getUserInfo` 获取身份，以手机号匹配唯一的现有平台账号，按平台的账号与租户访问规则签发会话。测试人员需提前准备可登录且手机号一致的账号。

## 应用登记与回调地址

| 后端环境变量 | 来源与要求 |
| --- | --- |
| `BIAM_CLIENT_ID` | 集团为当前环境登记的应用标识 |
| `BIAM_CLIENT_SECRET` | 同一应用的密钥，由管理员通过后端运行环境注入 |
| `BIAM_REDIRECT_URI` | 完整回调地址。生产示例为 `https://gylai.cggc.cn/oauth2` |

浏览器需能访问 `https://biam.cggc.cn:1443/idp/oauth2/authorize`，后端需能通过 HTTPS 访问同一目录的 `getToken`、`getUserInfo`。登录入口和登记的回调必须同源，包括协议、主机和端口，以便浏览器带回发起登录时的 Cookie。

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

用无痕窗口或单独的浏览器配置文件打开 [本地登录页](http://127.0.0.1:13301/)。浏览器 Cookie 按主机共享，单独的窗口配置可避免与日常 3001 环境的登录会话互相覆盖。三个 BIAM 变量有效后页面显示登录按钮。`GET /api/v1/user/biam/availability` 可检查启用状态。修改分支源码后重新执行 `build`，再以原来的网络选项执行 `up`。暂时停用环境可执行 `& $local stop`，下次启动沿用该项目的数据。

![本地 G-Work 登录页的 BIAM 统一身份登录按钮](login.png)

### 准备本地测试账号

隔离库首次启动时用户数为零。在本地登录页注册第一个账号作为本地管理员，再为测试人员创建普通账号并配置所需租户和角色。先用密码登录普通测试账号，确认可进入目标租户。已配置受信任组织同步的环境，可通过现有同步流程导入该测试人员已核实的手机号。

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

先为测试应用登记 `http://127.0.0.1:13301/oauth2`。如果集团只接受 HTTPS 域名，使用已批准、带可信证书且确实转发到本机 13301 的测试域名，将其 `/oauth2` 登记为回调，并从该域名进入登录页。生产回调地址将浏览器带回生产环境。

脚本读取 standalone 目录的 `.env`。本地调试回调默认使用 `http://127.0.0.1:13301/oauth2`，用其他已登记地址时须同时设置 `BIAM_REDIRECT_URI`。若两项测试凭据已写入该文件，直接在当前窗口运行以下命令。`-BiamNetwork` 允许隔离后端通过 Docker 出站网络访问 BIAM，主机需具备相应的集团网络路由和 DNS 条件。

```powershell
& $local up -BiamNetwork
```

刷新登录页，点击「BIAM 统一身份登录」。成功后以对应的平台账号进入 G-Work。出现状态失效时，从同一浏览器和入口重新发起。提示账号未匹配时，核对测试账号在 BIAM 和本地 G-Work 的手机号及唯一性。提示认证未完成时，核对应用登记、密钥和后端出站路由。

联调结束后，在同一窗口运行以下命令即可收回后端的出站网络。

```powershell
& $local up
```

## 反向代理

Compose 的站点 Nginx 将精确路径 `/oauth2` 原样保留查询参数，内部转给 `/api/v1/user/biam/callback`。另有 TLS 入口时须同时对两条回调路径关闭含查询串的访问和错误日志，保留原始 HTTPS 协议与主机头。仓库中的内外层配置可分别参考 [站点 Nginx](../../../docker/nginx/conf.d/default.conf) 和 [TLS Nginx](../../../docker/nginx/tls/conf.d/bisheng.conf)。生产域名、证书与路由以所属环境的实际配置为准。
