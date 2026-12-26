# 可选的听记接入

[首页](../README.md) · [中文演示](guide.md) · [English](en.md#optional-minutes-reader)

演示和日常手记只需要 Python。在线接入适合希望在自己电脑上读取已获授权听记的使用者。请在单独的工作目录中操作，避免把真实内容混入演示或代码仓库。

## 只读本机文件

`python -X utf8 fruit.py sync` 会重建本机索引和阅读页。下面每种输入都可单独使用，缺少某一种时无需为它建立空目录。

| 输入 | 说明 |
| --- | --- |
| `inbox/YYYY-MM-DD-标题.md` | 首行可用一级标题。每个非空正文行都可以单独引用。 |
| `inputs/` | 支持 `dingtalk_minutes_downloads/index.json` 及 `sync_YYYYMMDD/accessible_list.json` 两种目录结构。示例见 [导入测试](../tests/test_ingest.py)。 |
| `private/packs/` | 支持带清单和分段文件的 `dingtalk-sync-…-sanitized.zip`，在压缩包内读取。[示例结构](../tests/test_packs.py) |
| `private/recovered-*.json.gz` | 演示使用的结构化会议包。[生成示例](../example/demo.py) |

只导入有权保存、且来源可信的资料。文件名里的 `sanitized` 不能保证内容适合公开。生成的阅读页可以包含整段转写。

## 主动读取已授权的听记

先单独安装并授权支持听记命令的 `dws`，确认命令位于本机 `PATH`。在工作目录的 `settings.json` 中加入以下字段。保留文件里已有的其他设置。

```json
{
  "minutes_online": true
}
```

只有 JSON 布尔值 `true` 会启用读取。不要在这个文件填写口令、令牌或账号。在工作目录运行以下命令。

```sh
python -X utf8 fruit.py refresh
python -X utf8 fruit.py sources
python -X utf8 fruit.py verify
```

- `refresh` 通过外部客户端的 `minutes +list-all` 读取当前账号有权访问的清单，再按上海日期选取含当天在内的最近 21 天。它只对需要补充的场次调用 `minutes +detail`，读取摘要和转写，每批至多 12 场，每次至多 6 批。客户端自行负责授权。应用没有登录、发送、下载音视频或更改访问权限的操作。
- `sources` 显示本机收录情况和上一次主动读取的结果。清单总数可能大于本机可读正文数量，请检查未完成的记录。若只想尝试一批，可用 `fruit.py pull`，随后运行 `fruit.py sync` 更新本机索引。
- `verify` 检查当前索引和引文。检查通过只说明本机版本内部一致，无法证明云端材料齐全或发言内容准确。
- 运行管理台时也可在“运行管理”中手动选择“增量同步”，确认后才会读取。开启选项本身不会定时同步。

将 `minutes_online` 改为 `false` 或移除该字段，可关闭后续在线读取。已导入的 `private/live/`、同步记录 `private/health.json`、索引和阅读页会继续保存在本机。若清单不完整或授权失败，检查客户端权限和本机同步记录后再重试，不要将故障输出或原文上传至公开讨论区。
