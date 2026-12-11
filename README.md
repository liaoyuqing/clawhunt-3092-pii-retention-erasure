# 官网侧个人信息保存期限与删除申请（工单 3092）

会员空间平台官网侧的入会申请、到访预约数据按最小化原则到期匿名化，并提供个人删除申请入口与后台处理接口。仓库包含匿名化函数、每日定时任务、删除申请接口与 /privacy 前端入口、两张新表迁移、pytest 用例与证据日志。

## 目录

    app/
      api/privacy.py         公开接口：短信验证码、删除申请提交
      api/admin.py           后台接口：列表、处理（approve / reject）
      pii/anonymizer.py      唯一匿名化函数，定时任务与删除申请共用
      pii/retention.py       三条保留规则、候选查询、每日任务主体
      pii/erasure.py         删除申请生命周期（校验短信、匹配、处理）
      pii/sms.py             短信校验边界（可注入；内置内存实现用于测试）
      pii/storage.py         对象存储边界（内置 mock，生产替换同协议适配器）
      pii/member_directory.py 会员数据中台桩（只按手机号哈希判断）
      pii/hashing.py         手机号 HMAC 哈希与掩码
      tasks.py               每日任务入口与 APScheduler 装配
      cli.py                 手工执行一次任务
      templates/privacy.html /privacy 页面入口
    alembic/versions/        0001 官网侧基线表、0002 两张隐私表
    tests/                   34 个 pytest 用例
    scripts/                 迁移后结构打印、演示数据、处理前后核对、接口冒烟
    evidence/                真实命令输出（含 EXIT_CODE）

## 环境与安装

Python 3.11+，PostgreSQL 16。依赖见 requirements.txt，不引入任何向境外发送数据的第三方 SDK。

    python -m venv .venv
    .venv/Scripts/python -m pip install -r requirements.txt

环境变量（密钥只从环境变量读取，不写入仓库）：

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| DATABASE_URL | 是 | SQLAlchemy URL，例：postgresql+psycopg://app_user:***@db-host:5432/site |
| APP_DB_SEARCH_PATH | 否 | 迁移与运行时 schema，缺省用连接默认值（public） |
| PII_HASH_PEPPER | 是 | 手机号 HMAC 的密钥，轮换需同步站内既有 mobile_hash |
| SITE_ADMIN_TOKEN | 后台接口用 | 内容管理员令牌；未配置时后台接口返回 503 |
| PII_PURGE_SCHEDULER_ENABLED | 否 | true 时随应用启动每日任务（默认 false） |
| PII_PURGE_HOUR / PII_PURGE_MINUTE | 否 | 默认 3:30（Asia/Shanghai） |
| PII_RETENTION_SYNCED_DAYS / PII_RETENTION_MONTHS | 否 | 默认 30 天 / 12 个月 |
| OBJECT_STORAGE_BACKEND | 否 | 默认 mock；生产在 pii/storage.py 接入对象存储客户端 |
| MEMBER_SIGNED_MOBILE_HASHES | 否 | 已签约会员手机号 HMAC 集合（逗号分隔），S2-MDM 对接前的桩数据 |

## 数据库迁移与两张新表

    alembic upgrade head

0001 建立官网侧基线表 `site_application`、`site_appointment`、`site_attachment`；0002 新增本单的两张表：

- `site_pii_purge_log`：每次匿名化一条，字段 `subject_type`、`subject_id`、`subject_no`、`fields`（真正被改写的列名数组）、`reason`、`erasure_request_id`、`purged_at`。
- `site_privacy_erasure_request`：删除申请，字段 `request_no`、`status`（pending / done / rejected）、`mobile_masked`、`mobile_hash`、`subject_refs`、`member_scope`、`sms_verified_at`、`resolved_at`、`resolved_by`。表中没有明文手机号列。

`scripts/describe_schema.py` 打印迁移后的表与列，`evidence/02-alembic-migrate.log` 是真实输出。

## 保留规则（每日任务）

| 数据 | 到期条件 | reason |
| --- | --- | --- |
| 入会申请 | 已同步到招商线索池且同步时间满 30 天 | retention_30d_synced |
| 入会申请 | 同步失败或从未同步，提交满 12 个月 | retention_12m_unsynced |
| 入会申请 | 判为重复，提交满 12 个月 | retention_12m_duplicate |
| 到访预约 | 到访日期已过 12 个月 | retention_12m_appointment |

12 个月按日历月计算（`pii/retention.py: minus_months`），不是 365 天近似；30 天为自然日。同一事务用 `pg_try_advisory_xact_lock` 防并发重跑，任务结束随事务释放，不会把锁带回连接池。

## 匿名化行为（唯一实现）

`pii/anonymizer.py: anonymize_subject` 同时服务定时任务与删除申请：

- 联系人/访客姓名改写为「已匿名」；
- mobile、wechat_id 置空；
- mobile_hash 改写为随机值（不可回推原号码）；
- 附件从对象存储删除，`site_attachment` 行打 `deleted_at`；
- 保留 application_no / appointment_no、industry_direction、source、提交与到访时间等统计字段；
- 每条写一条 `site_pii_purge_log`，`fields` 由变更前后值逐列比较得到，因此审计记录不会多报或漏报；
- 已匿名（`anonymized_at` 非空）的主体再次进入候选会被跳过，不重复写日志。

## 删除申请流程

1. `GET /privacy`：页面含「申请删除我的信息」表单（手机号 + 短信验证码）。
2. `POST /api/site/privacy/sms-codes`：下发验证码，202 返回 challenge_id；同一手机号 60 秒内重复请求返回 429。
3. `POST /api/site/privacy/erasure-requests`：验证码未通过返回 422 且不落任何记录；通过后生成 pending 记录，只存掩码与 HMAC，返回 request_no、matched_subjects。
   已签约会员：记录直接为 rejected、member_scope=true，回复说明由会员数据中台处理，官网侧不改数据。
4. `GET /api/site-admin/privacy/erasure-requests?status=pending&page=1&page_size=20`：内容管理员查看列表（Bearer 令牌）。
5. `POST /api/site-admin/privacy/erasure-requests/{id}/resolve`：{"action":"approve"} 调用同一匿名化函数并写 purge_log；{"action":"reject","note":"..."} 只改状态；非 pending 返回 409；会员范围申请返回 409 并说明由会员数据中台处理。

## 定时任务

- 启动调度：`PII_PURGE_SCHEDULER_ENABLED=true` 后 `uvicorn app.main:app`，每日 3:30 执行一次（`app/tasks.py`，job id `site-pii-daily-purge`）。
- 手工执行一次（运维补跑）：`python -m app.cli purge-daily`，输出 JSON 报告。

    真实输出见 evidence/03-daily-task.log：applications=2、appointments=1、attachments=2。

## 本地复现（Docker Compose）

    cp .env.example .env        # 填入本地开发口令（.env 已被 .gitignore 忽略）
    docker compose up -d db
    export TEST_DATABASE_URL="postgresql+psycopg://site:<本地口令>@localhost:5433/site_app"
    export PII_HASH_PEPPER=test-pepper
    export SITE_ADMIN_TOKEN=test-admin-token
    .venv/Scripts/python -m pytest -v

compose 只启动 postgres:16，端口只绑本机回环（见 docker-compose.yml）；测试在库内自建独立 schema 并在结束时 DROP CASCADE，不依赖宿主机已有 PostgreSQL，也不需要预先建表（conftest 会跑 alembic upgrade head）。Windows 下把 export 换成 set。

## 测试

    set TEST_DATABASE_URL=postgresql+psycopg://app_user:***@db-host:5432/site_test
    set PII_HASH_PEPPER=test-pepper
    set SITE_ADMIN_TOKEN=test-admin-token
    .venv/Scripts/python -m pytest -v

预期：34 passed，EXIT_CODE=0。用例在独立 schema 内建表，结束时 DROP SCHEMA CASCADE，不触碰库中其他数据；`tests/conftest.py` 读取 TEST_DATABASE_URL，未设置会直接失败而不是静默跳过。

逐条验收标准对应：

| AC | 用例 | 断言要点 |
| --- | --- | --- |
| AC1 已同步满 30 天的申请匿名化、application_no 保留 | tests/test_ac1_retention.py | 姓名=「已匿名」、mobile/wechat 为空、hash 已换、编号/产业方向/来源/时间不变；29 天不动；失败与重复满 12 个月才处理；预约 12 个月；重复执行不重复写日志；并发被锁跳过 |
| AC2 附件在对象存储 mock 中被删除 | tests/test_ac2_attachment_purge.py | mock 中不再存在该 key、delete 调用记录匹配、附件行 deleted_at 置位、fields 含 attachments（只记字段名，不记对象键）；未到期主体的附件保留 |
| AC3 未通过短信验证的删除申请被拒绝 | tests/test_ac3_erasure_request.py | 错误码 422 且 erasure 表 0 行；空验证码、过期、已使用均 422；通过后 201 pending；表中无明文手机号列；已签约会员 rejected 且提示会员数据中台；验证码限流 429；/privacy 入口存在 |
| AC4 每条匿名化都有 purge_log 且字段一致 | tests/test_ac4_purge_log.py | 日志条数=匿名化主体数；fields 等于变更前后逐列比较的结果；附件字段只在真有附件时出现；后台 approve 写 reason=erasure_request 且带 erasure_request_id；reject 不写日志 |

`evidence/01-pytest.log` 是全量 pytest -v 原始输出（含 EXIT_CODE），`evidence/04-api-smoke.log` 是接口端到端状态码走查。

## 与其它工单的对接点

- S2-IAM：`app/api/admin.py: require_site_admin` 目前是 Bearer 令牌桩，接入时替换为角色与数据范围校验。
- S2-MDM：`app/pii/member_directory.py` 只接受手机号哈希，接入后改为查询会员数据中台；已签约会员的删除由中台执行，官网侧只回复。
- 对象存储：`app/pii/storage.py` 的 ObjectStorage 协议（delete/exists/list_keys）即接入点；mock 用于测试，删除是幂等的。
- 短信：`app/pii/sms.py` 的 SmsCodeService 协议（issue/verify），生产替换为短信服务商客户端，验证码一次性且 5 分钟过期。

## 数据与保密

仓库内全部为虚构数据；不含客户名称、真实个人信息、口令或本机路径。日志中的连接串只出现在运行时环境变量里，证据文件记录的是命令输出而非口令。
