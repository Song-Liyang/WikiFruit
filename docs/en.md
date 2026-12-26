# WikiFruit in English

[中文首页](../README.md) · [Chinese walkthrough](guide.md)

![The local console with fictional reading club records](reading-club.png)

WikiFruit is a local-first reference implementation of a personal wiki. A question can lead to a topic, the source passages behind it and any decisions still awaiting confirmation. It uses Python 3.12 or later and the standard library. The example runs offline without an account or a model service.

## Try a fictional reading club

Run from the repository root.

```sh
python -X utf8 example/demo.py
cd demo
python -X utf8 fruit.py ask "纸舟夜读定在哪儿？"
python -X utf8 fruit.py topic venue
python -X utf8 fruit.py verify
```

The first command creates a standalone copy of the application. If `demo/` already exists, the script chooses `demo-2/`, then `demo-3/` and so on. Enter the directory named in its output. It leaves your existing files and `app/` untouched.

The interface and example content are in Chinese. The question means “Where will the Paper Boat reading club meet?” The answer points to the Lantern Room, booked from 7 to 8 p.m. The early proposal concerned an outdoor gallery that closes at 6 p.m. Compare the host's statement at 00:00:41 with the later venue receipt. The accessible entrance still needs checking.

Open `WikiFruit.html` in a local browser to follow citations without starting a server. To use the management console instead, run the following inside the demo directory.

```sh
python -X utf8 console_app.py
```

The console opens a browser and listens on the local loopback interface. Keep its temporary address to yourself. Press Ctrl+C in the terminal to stop it.

## What to inspect

| Command after `python -X utf8 fruit.py` | Expected result |
| --- | --- |
| `ask "席位还有吗？"` | All 16 reader places are taken. Three people are waiting. |
| `search 漂流篮` | A glossary alias leads to the book basket. |
| `tasks` | Two items await review. Neither has a deadline. |
| `verify` | The index, citations and generated reader agree. |

The fixture contains three fictional meetings, four notes, seven glossary entries and three topics with fourteen citations. Dates are relative to the day the example is generated. A proposed cutoff for waitlist replies remains an open question.

## Data boundaries

Online access is off by default. Search and question answering use local text, aliases and existing topic summaries. A human still needs to decide whether a later source changes an earlier conclusion.

For your own notes, start with a separate copy of the clean application files. Keep original inputs, event history and local settings together when backing up a workspace. Generated HTML may embed full source text. Keep readers, inputs, indexes and settings out of public commits. Use invented records when reporting issues.

## Optional minutes reader

The offline example requires no additional software. An optional adapter can read DingTalk minutes through an independently installed, authorized dws client. In a separate workspace, set `"minutes_online": true` in `settings.json` and explicitly request `python -X utf8 fruit.py refresh`. It reads the accessible catalog and selects meetings from the last 21 days, using Shanghai dates. It requests summaries and transcripts for missing material. Run `sync` for local indexing only. Removing the option disables further online reads and leaves previously downloaded material on disk. See the [Chinese adapter guide](minutes.md).

The optional read-only stdio interface returns excerpts to the requesting client. Verify where that client sends model context before connecting it to real material.

## Tests

Run the isolated offline suite from the repository root.

```sh
python -X utf8 -m unittest discover -s tests
```
