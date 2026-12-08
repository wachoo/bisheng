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

已使用企微组织同步的环境可使用同步账号。企微通讯录返回完整的 `mobile` 且该号码未被占用时，同步可以为缺少有效号码的账号补录 `phone_number`。已有完整号码的账号保留现值，后续换号可在个人设置核验。管理端的「立即同步」需要 Celery worker 处理任务，本地 BIAM 启动脚本默认只启动登录所需服务。

### 从企微登录补录本人手机号

平台自建应用的管理员在企微应用详情中将「手机」选为申请的敏感字段，确认测试成员在应用可见范围内，并按企微要求配置网页授权可信域名。普通网页扫码还需要配置企业微信授权登录的 Web 回调域。测试域名应能从员工手机和电脑访问，手机访问 `127.0.0.1` 会连接手机自身。[获取部门成员详情](https://developer.work.weixin.qq.com/document/path/90201) · [网页授权](https://developer.work.weixin.qq.com/document/path/91022) · [获取访问用户敏感信息](https://developer.work.weixin.qq.com/document/path/95833) · [Web 登录组件](https://developer.work.weixin.qq.com/document/path/98152)

员工先用企微登录平台。缺少完整手机号时（含历史掩码），在企微内登录可以选择「授权手机号」，从电脑扫码登录则用同一企微账号扫描页面上的授权二维码。企微返回本人完整号码后，平台将其存入对应账号。员工也可以选择「继续使用 G-Work」，以后再授权。已保存完整手机号的账号再次登录时会直接进入业务页面。前端与 API 使用独立域名且前端没有代理 `/api` 时，构建平台前端时将 `VITE_WECOM_API_ORIGIN` 设为员工手机可访问的 API 源站（协议、主机及端口）。

验证时先记下企微登录后的平台账号，退出平台，再从集团 BIAM 入口登录。BIAM 返回相同号码且平台只有一个匹配账号时，应进入原账号及其租户。若提示号码冲突，管理员应核对号码归属以及其他账号（含停用账号）的占用情况。

### 从个人设置添加或修改手机号

在工作台打开「设置 → 账号信息 → 安全设置」，在密码下方的「手机号」一栏输入本人在公司登记的号码，按提示前往集团认证。集团返回的号码与输入一致且未被其他账号占用时，新号码才会生效。若中途取消、切换平台账号或号码核对失败，原有绑定继续有效。可在原账号的设置页查看结果，再退出并通过集团入口验证登录。

![工作台安全设置中的手机号编辑示例](account-phone-example.png)

### 隔离库手动准备测试数据

本机管理员也可在核实测试人身份、其 BIAM 手机号和本地账号编号后，仅在隔离库给该普通账号补录手机号。以下命令打开该库的交互会话。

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
