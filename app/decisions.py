"""Read a curated decision history without inferring a change from recency."""
from datetime import date

import engine as E


STATUS = {
    'proposed': '提议', 'decided': '已决定', 'confirmed': '已确认',
    'completed': '已执行', 'withdrawn': '已撤回',
}
KEY = ('subject', 'attribute', 'scope')


def check_day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError('日期请使用 YYYY-MM-DD')


def validate(rows):
    """Supersession links point backwards in the journal, including on the same day."""
    if not isinstance(rows, list):
        raise ValueError('决定记录需要 JSON 数组')
    seen = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('决定记录需要 JSON 对象')
        key = E.ident(row.get('id'))
        if key in seen:
            raise ValueError('重复的决定编号 ' + key)
        for field in (*KEY, 'value', 'status'):
            value = row.get(field)
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f'{key} 的 {field} 需要非空文本，首尾不能有空格')
        check_day(row.get('recorded'))
        check_day(row.get('effective'))
        for field in ('refs', 'supersedes'):
            ids = row.get(field)
            if not isinstance(ids, list) or not all(isinstance(i, str) and i.strip() for i in ids):
                raise ValueError(f'{key} 的 {field} 需要编号数组')
        if not row['refs'] or row['status'] not in STATUS:
            raise ValueError('缺少证据或状态无效 ' + key)
        if row['status'] == 'withdrawn' and not row['supersedes']:
            raise ValueError('撤回需要指定原记录 ' + key)
        for old_id in row['supersedes']:
            old = seen.get(old_id)
            if not old or any(old[k] != row[k] for k in KEY) or old['recorded'] > row['recorded']:
                raise ValueError(f'{key} 只能替代同一对象、属性、范围下已有的记录')
            if row['status'] == 'proposed' and old['status'] != 'proposed':
                raise ValueError('提议只能替代提议 ' + key)
        seen[key] = row


def as_of(rows, subject, attribute, scope, day):
    check_day(day)
    validate(rows)
    identity = dict(subject=subject, attribute=attribute, scope=scope)
    known = [r for r in rows if r['recorded'] <= day and
             all(r[k] == v for k, v in identity.items())]
    # Replay changes when both known and effective. A change cancelled before
    # it takes effect must never retire its predecessor.
    retired = set()
    for row in sorted(known, key=lambda r: max(r['effective'], r['recorded'])):
        if row['effective'] <= day and row['id'] not in retired:
            retired.update(row['supersedes'])
    history = []
    values = set()
    for row in sorted(known, key=lambda r: r['recorded']):
        if row['id'] in retired:
            state = 'superseded'
        elif row['effective'] > day:
            state = 'pending'
        elif row['status'] in ('proposed', 'withdrawn'):
            state = row['status']
        else:
            state = 'active'
            values.add(row['value'])
        history.append(dict(row, state=state))
    return dict(**identity, as_of=day, history=history, conflict=len(values) > 1,
                current=next(iter(values)) if len(values) == 1 else None)


def query(db, root, subject, attribute, scope, day):
    rows = E.read(root / 'memory' / 'decisions' / 'history.json', [])
    result = as_of(rows, subject, attribute, scope, day)
    for row in result['history']:
        for ref in row['refs']:
            source, _ = E.resolve(db, ref)
            if not source['day'] or source['day'] > row['recorded']:
                raise ValueError('证据缺少日期或晚于记录日 ' + ref)
    return result


def render(result):
    lines = ['{subject} · {attribute} · {scope} · 截至 {as_of}'.format(**result)]
    if result['conflict']:
        lines.append('存在冲突，请核对并存的记录。')
    else:
        lines.append('当前决定为 ' + result['current'] if result['current'] else '暂无生效的决定。')
    for row in result['history']:
        state = {'superseded': '已被替代', 'pending': '尚未生效', 'active': '生效中'}.get(row['state'])
        status = STATUS[row['status']] + (' · ' + state if state else '')
        lines.append(f"{row['recorded']} 记录 · {row['effective']} 起 · {status} · {row['value']} ({row['id']})")
        if row['supersedes']:
            lines.append('  替代 ' + ', '.join(row['supersedes']))
        lines.append('  ' + ' '.join(f'[{ref}]' for ref in row['refs']))
    return '\n'.join(lines)
