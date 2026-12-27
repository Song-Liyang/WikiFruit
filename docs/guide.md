# 跟着一条引文走

[返回首页](../README.md) · [English](en.md)

在仓库根目录运行 `python -X utf8 example/demo.py`。下面的命令都在它创建的演示目录执行。示例日期按生成当天向前推算，所以不同时间生成的样本会显示不同日期。

## 从问题到原句

```sh
python -X utf8 fruit.py ask "纸舟夜读定在哪儿？"
python -X utf8 fruit.py topic venue
```

“纸舟夜读”是“纸舟读书会”的别名。第一个命令会找到包含场地结论的专题，第二个命令会展开它的全部小节。也可以从 `wiki/venue.md` 点开引文，浏览器会定位到同目录上一级的阅读页。

| 应该找到的材料 | 能确认的内容 |
| --- | --- |
| 最初的筹备会，00:00:38 | 有人提议使用河畔风廊，关门时间还没查清。 |
| 开放时间手记 | 风廊十八点关闭，无法办晚场。 |
| 座位安排会议，00:00:41 | 主持人宣布改到灯塔小屋，十九点开场。 |
| 小屋回执 | 场地与时段已确认，场地图还缺入口信息。 |

在命令行中，把答案方括号内的引文编号复制出来，替换下一条命令中的“引文编号”。

```sh
python -X utf8 fruit.py show 引文编号 --around 1
```

这样能读到前后各一段。换用 `search` 可以直接查词。默认检索展开别名，加上 `--literal` 可只查原字面。

```sh
python -X utf8 fruit.py search 漂流篮
python -X utf8 fruit.py search 漂流篮 --literal
python -X utf8 fruit.py search 绿签书 --kind asr
```

## 回看当天的决定

在演示目录运行下面的命令。再复制生成演示时打印的带 `--as-of` 的命令，回到最早那次筹备会。

```sh
python -X utf8 fruit.py decisions 纸舟读书会 场地 晚场
```

筹备会当天只有“河畔风廊”的提议。四天后主持人选定“灯塔小屋”，再过五天收到预约回执。回执证明场地已确认，活动本身尚未举行。用 `show` 查看每条记录的引文。

这个只读命令按对象、属性和范围精确匹配，默认查今天。`--as-of YYYY-MM-DD` 包含指定当天。加 `--json` 可查看 `history`、当前值 `current` 和冲突标记 `conflict`。

整理者在 `memory/decisions/history.json` 的数组中逐条追加记录。查询直接读取该文件，并用当前索引核对命中记录的引文和来源日期。新增手记不会自动生成决定。

| 字段 | 填写方式 |
| --- | --- |
| `id`、`subject`、`attribute`、`scope`、`value` | 唯一编号、对象、属性、范围和取值，均为非空文本。 |
| `recorded`、`effective` | 记录日和生效日，均用 `YYYY-MM-DD`。补录的内容从记录日起可见，指定将来生效的变更到期才会替代原值。 |
| `status` | `proposed` 提议、`decided` 已决定、`confirmed` 已确认、`completed` 已执行、`withdrawn` 已撤回。提议不会成为当前值。 |
| `refs`、`supersedes` | 至少一个引文编号组成的数组，以及明确替代的旧记录编号数组。没有替代关系时填 `[]`。 |

替代只限同一对象、属性和范围下的已有记录。提议只能替代提议，撤回须指定原记录。多个生效值并存时，查询保留全部证据，返回 `conflict=true` 和 `current=null`。有新证据后，可追加一条明确列出被替代编号的记录来解决冲突。

## 哪些事情还没定

```sh
python -X utf8 fruit.py ask "候补最晚什么时候确认？"
python -X utf8 fruit.py tasks
python -X utf8 fruit.py agenda
```

记录里有“提前一天截止”的建议，仍缺少确认。候补回复时间和无台阶入口都列在 `review` 中。它们没有到期时间，也不会因为运行演示而安排通知。

## 在新副本里补一条证据

在新的演示目录运行下列命令，观察新增手记怎样出现在搜索结果中。想回到原始样例时，在仓库根目录再次生成一个新演示即可。

```sh
python -X utf8 fruit.py note "虚构补记 · 入口" "场地联络人确认东门可无台阶通行。"
python -X utf8 fruit.py search 东门
python -X utf8 fruit.py verify
```

新手记会进入检索。它不会自动改写场地专题或关闭已存在的核对事项。可以在管理台查看新证据，再决定怎样更新。

## 创建自己的工作目录

将一份未使用过的 `app/` 程序目录复制为单独的工作目录。里面应当只有程序和模板。不要混入演示目录的手记、事项、生成页或设置。在这个新目录里写下第一则手记。

```sh
python -X utf8 fruit.py note "阅读摘记" "本周准备重读河流题材的短篇。"
python -X utf8 fruit.py search 短篇
python -X utf8 fruit.py verify
```

| 相对位置 | 用途 |
| --- | --- |
| `inbox/` | UTF-8 手记，文件名开头使用 `YYYY-MM-DD-`。 |
| `memory/context.json` | 词条、别名、近期关注。 |
| `memory/` | 专题、更新记录和事项事件。 |
| `private/` | 本地索引、检查点，以及可能作为输入的归档。 |
| `wiki/`、`NOW.md`、`TOPICS.md`、`WikiFruit.html` | 由当前资料生成的阅读版本。 |

手动编辑输入文件后，运行 `python -X utf8 fruit.py sync`，再运行 `verify`。请保留原始输入和事项历史。只备份阅读页无法完整恢复工作目录。操作前核对准备分享的文件内容，特别留意 HTML 中嵌入的资料。

已有本机听记导出时，请参考[只读导入与可选在线接入](minutes.md)。如果将只读接口接到本机使用的模型客户端，检索返回的内容可能进入该客户端的模型上下文，请先核对接收范围。

## 检查示例生成器

在仓库根目录执行以下命令。测试会在独立临时目录中生成样例，检查引文、别名、待核对状态和重复运行时的隔离行为。

```sh
python -X utf8 -m unittest discover -s tests -p test_demo.py
```
