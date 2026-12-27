"""Date and conflict rules for the fictional reading club."""
import unittest

if __package__:
    from .test_support import APP
else:
    from test_support import APP
import decisions


def entry(key, value, day=1, **changes):
    stamp = f'2030-01-{day:02d}'
    return dict(id=key, subject='纸舟读书会', attribute='场地', scope='晚场',
                value=value, status='decided', recorded=stamp, effective=stamp,
                refs=['ref-' + key], supersedes=[]) | changes


def snapshot(rows, day):
    return decisions.as_of(rows, '纸舟读书会', '场地', '晚场', f'2030-01-{day:02d}')


class DecisionTests(unittest.TestCase):
    def test_recorded_and_effective_are_separate_inclusive_boundaries(self):
        rows = [entry('first', '河畔风廊', 2, effective='2030-01-01'),
                entry('next', '灯塔小屋', 3, effective='2030-01-05', supersedes=['first'])]
        self.assertEqual(snapshot(rows, 1)['history'], [])
        self.assertEqual(snapshot(rows, 2)['current'], '河畔风廊')
        before = snapshot(rows, 4)
        self.assertEqual(before['current'], '河畔风廊')
        self.assertEqual(before['history'][1]['state'], 'pending')
        self.assertEqual(snapshot(rows, 5)['current'], '灯塔小屋')
        self.assertEqual(snapshot(rows, 5)['history'][0]['state'], 'superseded')

    def test_cancelled_future_change_never_retires_the_original(self):
        rows = [entry('first', '灯塔小屋'),
                entry('plan', '河畔风廊', 2, effective='2030-01-05', supersedes=['first']),
                entry('cancel', '河畔风廊', 3, status='withdrawn', supersedes=['plan'])]
        self.assertEqual(snapshot(rows, 6)['current'], '灯塔小屋')

    def test_conflict_requires_explicit_resolution(self):
        rows = [entry('a', '河畔风廊'), entry('b', '灯塔小屋', 2)]
        for order in (rows, rows[::-1]):
            answer = snapshot(order, 2)
            self.assertTrue(answer['conflict'])
            self.assertIsNone(answer['current'])
            self.assertEqual([r['id'] for r in answer['history']], ['a', 'b'])
            self.assertIn('冲突', decisions.render(answer))
        rows.append(entry('c', '灯塔小屋', 3, supersedes=['a', 'b']))
        self.assertEqual(snapshot(rows, 3)['current'], '灯塔小屋')
        rows.append(entry('d', '灯塔小屋', 4, status='withdrawn', supersedes=['c']))
        self.assertIsNone(snapshot(rows, 4)['current'])

    def test_scope_and_proposals_do_not_modify_an_existing_decision(self):
        rows = [entry('a', '灯塔小屋'), entry('b', '河畔风廊', 2, status='proposed'),
                entry('c', '河畔风廊', 2, scope='日场'), entry('d', '灯塔小屋', 2)]
        answer = snapshot(rows, 2)
        self.assertEqual(answer['current'], '灯塔小屋')
        self.assertFalse(answer['conflict'])
        self.assertEqual([r['id'] for r in answer['history']], ['a', 'b', 'd'])

    def test_invalid_records_do_not_silently_change_history(self):
        for changes in (dict(id='a'), dict(effective='20300102'), dict(recorded='2030-02-31'),
                        dict(status='guess'), dict(refs=[]), dict(supersedes=['missing']),
                        dict(supersedes=['a'], status='proposed'), dict(supersedes=['a'], scope='日场'),
                        dict(supersedes=['a'], attribute='名额'), dict(supersedes=['a'], subject='回声书篮'),
                        dict(status='withdrawn')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                snapshot([entry('a', '灯塔小屋'), entry('b', '河畔风廊', 2, **changes)], 2)
