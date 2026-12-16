"""Compile optional audience cues without inserting text into the lyrics."""
from catalog import numbers, read_mapping


KINDS = {'콜', '합창', '박수', '스냅', '와이퍼', 'PPPH'}
TIMINGS = {'전주', '직전', '첫머리', '함께', '양끝', '도중', '끝', '직후', '간주', '후주'}


def compile_calls(songs):
    result = {}
    for song_id, guide in read_mapping('calls.json').items():
        if song_id not in songs:
            raise ValueError(f'Unknown song in calls.json: {song_id}')
        count = sum(len(stanza['lines']) for stanza in songs[song_id]['stanzas'])
        if guide['lineCount'] != count:
            raise ValueError(f'{song_id}: check call positions after changing the lyric length')
        article = guide['article']
        if type(article) is not int or article <= 0:
            raise ValueError(f'{song_id}: invalid call guide article number')
        if not guide['note'].strip() or not isinstance(guide['cues'], list):
            raise ValueError(f'{song_id}: missing call guide note or cues')
        lines = {}
        for spec, when, kind, text in guide['cues']:
            if when not in TIMINGS or kind not in KINDS or not text.strip():
                raise ValueError(f'{song_id} {spec}: invalid call cue')
            cue = {'when': when, 'kind': kind, 'text': text}
            for number in numbers(spec, count):
                if (when == '전주' and number != 1) or (when == '후주' and number != count):
                    raise ValueError(f'{song_id} {number}: misplaced {when}')
                row = lines.setdefault(number, [])
                if cue in row:
                    raise ValueError(f'{song_id} {number}: duplicate call cue')
                row.append(cue)
        result[song_id] = {
            'url': f'https://shiny-callguide.doorblog.jp/archives/{article}.html',
            'note': guide['note'], 'lines': lines
        }
    return result
