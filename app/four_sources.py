"""Coverage of local sources and the last explicitly requested minutes sync."""
import json


def coverage(state, private):
    path = private / 'health.json'
    receipt = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    counts = state['counts']
    return {
        'version': state['version'],
        'minutes': {
            'records': counts['total'],
            'with_text': counts['asr'] + counts['summary_only'],
            'through': state['last'],
            'online': receipt.get('online'),
            'online_checked': receipt.get('checked'),
            'last_online_success': receipt.get('last_online_success'),
        },
        'supplementary_notes': counts['notes'],
    }
