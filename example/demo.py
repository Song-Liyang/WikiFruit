"""Build a new, offline WikiFruit example from an invented reading club.

Run from the repository root with Python 3.12 or later.
    python -X utf8 example/demo.py

Nothing is loaded from a pre-existing workspace. An occupied demo directory
is left alone and the next free name is reserved atomically.
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "fruit.py", "javis.py", "engine.py", "sources.py", "ingest.py", "four_sources.py",
    "retrieve.py", "decisions.py", "packs.py", "stdio_mcp.py", "desk.html", "console_app.py",
    "console.html", "console.css", "console.js",
)
OPTIONAL = ("wf.ps1", "pull.py", "refresh.py")


def reserve(root):
    for number in range(1, 10001):
        directory = root / ("demo" if number == 1 else f"demo-{number}")
        try:
            directory.mkdir(mode=0o700)
            return directory
        except FileExistsError:
            continue
    raise RuntimeError("没有可用的演示目录名。")


def copy_app(root):
    app = root / "app"
    if not app.is_dir() or app.is_symlink() or app.is_junction():
        raise ValueError("请使用包含 app 目录的完整代码。")
    files = []
    for name in FILES + OPTIONAL:
        path = app / name
        if not path.exists() and name in OPTIONAL:
            continue
        if not path.is_file() or path.is_symlink() or path.resolve().parent != app:
            raise ValueError(f"缺少独立程序文件 app/{name}。")
        files.append(path)
    demo = reserve(root)
    for path in files:
        with (demo / path.name).open("xb") as out:
            out.write(path.read_bytes())
    return demo


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as f:
        if isinstance(value, str):
            f.write(value)
        else:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write("\n")


def seed(folder, today):
    def day(ago):
        return (today - dt.timedelta(days=ago)).isoformat()

    # These records are authored fixtures. They do not describe real people,
    # meetings, recordings, venues, or events.
    meetings = []

    def talk(key, ago, title, summary, lines):
        rows = [
            dict(page=1, pos=i, pid=str(i+1), start=sec*1000, speaker=person, text=sentence)
            for i, (sec, person, sentence) in enumerate(lines)
        ]
        meetings.append(dict(id=key, title="虚构会议 · "+title, date=day(ago),
                             source="demo", lines=rows, items=[dict(summaryLine=1, text=summary)]))

    talk("pitch", 9, "一张画了二十四把椅子的草图", "先核实风廊的开放时间，座位数等场地确认再定。", [
        (12, "主持人", "这次纸舟读书会想读一篇写河流的短篇，大家轮流读一页。"),
        (38, "场地联络", "我提议在河畔风廊办，先问清楚最晚几点关门。"),
        (55, "主持人", "草图上画了二十四把椅子。先别照这个数开放报名，场地还没定。"),
    ])
    talk("booking", 5, "读书会场地与座位安排", "晚场选定灯塔小屋，读者可报名十六席。", [
        (9, "场地联络", "风廊六点就关门，赶不上晚场。灯塔小屋可以用到晚上八点。"),
        (41, "主持人", "纸舟读书会定在灯塔小屋，晚上七点开场，八点结束。"),
        (70, "报名联络", "屋里有十八个座位，给两位带读人各留一把椅子，报名名额共十六个。"),
        (93, "主持人", "报名满了就按登记顺序排候补，空出位置再逐个联系。"),
    ])
    talk("walkthrough", 1, "散场时怎样借书", "窗边借阅绿签书，每人一本，下次共读时归还。", [
        (6, "带读人", "试走了一遍，入口摆桌子会挡路，把回声书篮挪到窗边。"),
        (25, "值班人", "散场后凭书签借一本绿签书，下次纸舟读书会带回来。"),
        (42, "带读人", "两本带读样书要留在小屋里，大家可以当场翻看。"),
    ])
    private = folder / "private"
    private.mkdir()
    payload = json.dumps({"meetings": meetings}, ensure_ascii=False).encode("utf-8")
    with (private / "recovered-demo.json.gz").open("xb") as f:
        f.write(gzip.compress(payload, mtime=0))

    notes = {}

    def note(key, ago, title, *lines):
        filename = f"{day(ago)}-{key}.md"
        save(folder / "inbox" / filename, "# 虚构手记 · "+title+"\n"+"\n".join(lines)+"\n")
        notes[key] = "note/" + filename

    note("hours", 7, "两处场地的开放时间",
         "河畔风廊的告示牌写着十八点关闭，灯塔小屋的晚间时段可以预约到二十点。",
         "灯塔小屋朝河的一扇窗能推开，窗下有一张长桌。")
    note("shelf", 3, "窗边的十二本书",
         "带来十二本书，十本贴了绿色圆签，另外两本是带读样书。",
         "回声书篮旁边放了十张空白书签，背面留了一行写给下一位读者的话。")
    note("roster", 1, "报名簿合上之前",
         "纸舟读书会的十六个报名名额都已确认，另有三人登记候补。",
         "候补最晚确认时间还没定。有人建议提前一天截止，记录里还没有答复。")
    note("receipt", 0, "小屋回执",
         "灯塔小屋的预约回执已收到，活动日为 "+day(-5)+"，使用时段为十九点至二十点。",
         "场地图未标明无台阶入口。发路引前需要和场地联络人核对。")

    def term(key, name, aliases, note, *related):
        return dict(id=key, name=name, aliases=aliases, hidden=[], note=note, related=list(related))

    context = dict(
        focus=[
            "纸舟读书会（虚构示例）定在灯塔小屋。发路引前还要核对无台阶入口。",
            "十六个报名名额已满，三人候补。有人提出提前一天截止，尚未确认。",
            "回声书篮放在窗边，借书时只登记有绿签的十本。",
        ],
        warnings=["这是一个虚构的读书会。会议片段、手记和事项均为演示数据。"],
        terms=[
            term("club", "纸舟读书会", ["纸舟夜读", "纸舟"], "一次围绕河流短篇的晚间共读活动。", "house", "seats"),
            term("house", "灯塔小屋", ["小灯屋", "灯塔屋"], "回执确认的室内场地，有十八个座位。", "club"),
            term("gallery", "河畔风廊", ["风廊"], "筹备时提出的室外场地，十八点关闭。", "club"),
            term("seats", "报名名额", ["席位", "余位"], "可供读者报名的座位数，已扣除带读人座位。", "waiting"),
            term("waiting", "候补", ["候补名单", "等位"], "有读者退出时依次联系的人。", "seats"),
            term("basket", "回声书篮", ["借书篮", "漂流篮"], "放在小屋窗边，供读者散场时借书。", "green"),
            term("green", "绿签书", ["绿色圆签", "绿标书"], "贴有绿色圆签、可以借回家的书。", "basket"),
        ],
    )
    save(folder / "memory" / "context.json", context)

    def cite(key, phrase):
        return dict(uid=notes.get(key, key), kind="note" if key in notes else "asr", quote=phrase)

    def section(title, text, *refs):
        return dict(title=title, text=text, refs=list(refs))

    topics = [
        dict(id="venue", title="纸舟读书会为什么换到灯塔小屋", updated=day(0),
             terms=["club","house","gallery"],
             summary="纸舟读书会定在灯塔小屋，晚上七点至八点。场地已回信确认。河畔风廊六点关闭，无法办晚场。",
             sections=[
                 section("最初提议在河边读书", "筹备时先考虑河畔风廊。实地看过开放时间，发现读者到场时风廊已经关门。",
                         cite("pitch","提议在河畔风廊办"), cite("hours","告示牌写着十八点关闭")),
                 section("晚场已收到回执", "主持人选定灯塔小屋，预约回执和会上定的时段相符。入口路线仍待核对。",
                         cite("booking","纸舟读书会定在灯塔小屋"), cite("receipt","预约回执已收到"),
                         cite("receipt","场地图未标明无台阶入口")),
             ]),
        dict(id="places", title="报名名额和候补顺序", updated=day(1), terms=["seats","waiting"],
             summary="十六个报名名额已满，另有三人候补。空位按登记顺序递补，最晚确认时间还没定。",
             sections=[
                 section("从草图到正式名额", "草图画了二十四把椅子。实际场地有十八个座位，其中两席留给带读人。",
                         cite("pitch","草图上画了二十四把椅子"), cite("booking","报名名额共十六个")),
                 section("报名已满，候补三人", "出现空位后逐个联系。提前一天截止仍是建议，暂时不能写进通知。",
                         cite("booking","按登记顺序排候补"), cite("roster","另有三人登记候补"),
                         cite("roster","候补最晚确认时间还没定")),
             ]),
        dict(id="loans", title="回声书篮里的书怎么借", updated=day(1), terms=["basket","green"],
             summary="回声书篮放在窗边。散场后每人凭书签借一本绿签书，下次活动归还。两本带读样书只留在现场。",
             sections=[
                 section("十二本书分成两组", "十本贴了绿色圆签，旁边配好书签。另两本由带读人保管，供现场翻阅。",
                         cite("shelf","十本贴了绿色圆签"), cite("walkthrough","两本带读样书要留在小屋里")),
                 section("在窗边办理借阅", "入口留出通道。读者在窗边选一本绿签书，下一次读书会再带回来。",
                         cite("walkthrough","把回声书篮挪到窗边"), cite("walkthrough","散场后凭书签借一本绿签书")),
             ]),
    ]
    save(folder / "memory" / "topics.json", topics)


def run(folder, *args):
    # Use the copied application as a separate process. Ignore inherited
    # module search paths and site packages, and do not write bytecode.
    cmd = [sys.executable, "-E", "-s", "-S", "-B", "-X", "utf8", "fruit.py", *args]
    result = subprocess.run(cmd, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True,
                            encoding="utf-8", timeout=90)
    if result.returncode:
        raise RuntimeError(f"演示目录中的 {args[0]} 未成功，请检查程序文件。")
    return json.loads(result.stdout)


def reference(folder, kind, quote):
    result = run(folder, "search", quote, "--literal", "--kind", kind, "--json")
    refs = [p["ref"] for hit in result["hits"] for p in hit["passages"] if quote in p["text"]]
    if len(refs) != 1:
        raise ValueError("演示引文需要唯一的原句。")
    return refs[0]


def review(folder, key, title, text, quote):
    run(folder, "task", key, "review", "--title", title, "--note", text,
        "--refs", reference(folder, "note", quote))


def decisions(folder, today):
    def entry(key, ago, status, value, kind, quote, *replaces):
        day = (today - dt.timedelta(days=ago)).isoformat()
        return dict(id=key, subject="纸舟读书会", attribute="场地", scope="晚场",
                    recorded=day, effective=day, status=status, value=value,
                    refs=[reference(folder, kind, quote)], supersedes=list(replaces))

    save(folder / "memory" / "decisions" / "history.json", [
        entry("idea", 9, "proposed", "河畔风廊", "asr", "提议在河畔风廊办"),
        entry("choice", 5, "decided", "灯塔小屋", "asr", "纸舟读书会定在灯塔小屋", "idea"),
        entry("receipt", 0, "confirmed", "灯塔小屋", "note", "预约回执已收到", "choice"),
    ])


def main():
    if sys.version_info < (3, 12):
        raise RuntimeError("请使用 Python 3.12 或更高版本。")
    folder = copy_app(ROOT)
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    seed(folder, today)
    run(folder, "sync")
    decisions(folder, today)
    review(folder, "entry", "核对灯塔小屋的无台阶入口",
           "预约回执已到，场地图还缺入口信息。", "场地图未标明无台阶入口")
    review(folder, "cutoff", "确认候补最晚回复时间",
           "提前一天截止是讨论中的建议。等报名联络人给出确认再通知。", "候补最晚确认时间还没定")
    result = run(folder, "verify")
    if result["topics"] != 3 or result["counts"]["asr"] != 3 or result["counts"]["notes"] != 4:
        raise ValueError("演示资料数量与预期不符。")
    print(f"已核验 3 场虚构会议、4 则手记、3 个专题和 {result['citations']} 条引文。")
    print(f"离线阅读页  {folder.name}/WikiFruit.html")
    print(f"cd {folder.name}")
    print('python -X utf8 fruit.py ask "纸舟夜读定在哪儿？"')
    print('python -X utf8 fruit.py decisions 纸舟读书会 场地 晚场 --as-of', today - dt.timedelta(days=9))
    print("python -X utf8 console_app.py")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from None
