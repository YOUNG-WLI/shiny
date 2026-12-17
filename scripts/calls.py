"""Resolve each audience response against all three versions of its lyric."""
import re

from catalog import numbers, read_mapping


KINDS = {'콜', '합창', '박수', '스냅', '와이퍼', 'PPPH'}
SECTIONS = ('전주', '간주', '후주')
LAYERS = ('original', 'pronunciation', 'translation')


def matches(text, marker):
    """A context prefix before | selects repeated words. A trailing | marks a rest."""
    if marker == '전체':
        return [(0, len(text))]
    if marker == '첫머리':
        return [(0, 0)]
    if marker == '괄호':
        return [m.span(1) for m in re.finditer(r'\(([^()]+)\)', text)]
    prefix, _, word = marker.rpartition('|')
    if not marker.strip() or '|' in prefix or not (prefix + word).strip():
        raise ValueError(f'Invalid marker {marker!r}')
    return [(m.start() + len(prefix), m.end()) for m in re.finditer(re.escape(prefix + word), text)]


def resolve_cues(line, position, kind, label):
    if position in (*SECTIONS, '직전', '직후'):
        if label == '@':
            raise ValueError('A cue outside the lyric needs its own text')
        yield {'at': position, 'kind': kind, 'text': label}
        return
    if position in ('전체', '첫머리', '괄호'):
        markers = [position] * len(LAYERS)
    elif (isinstance(position, list) and len(position) == len(LAYERS)
          and all(isinstance(marker, str) for marker in position)):
        markers = position
    else:
        raise ValueError(f'Expected three lyric markers, got {position!r}')
    spans = [matches(line[key], marker) for key, marker in zip(LAYERS, markers)]
    counts = [len(items) for items in spans]
    if not counts[0] or len(set(counts)) != 1:
        raise ValueError(f'Check markers {position!r} (matches {counts})')
    for anchor in zip(*spans):
        start, end = anchor[1]
        text = line['pronunciation'][start:end] if label == '@' else label
        if not text.strip():
            raise ValueError('Empty response')
        cue = {'at': anchor, 'kind': kind, 'text': text}
        if kind in ('콜', '합창'):
            # Keep the original onset for the other layouts, including zero-width markers.
            reading = line['pronunciation'][start:end]
            prefix = text.rstrip('!！')
            if reading and re.sub(r'[\W_]', '', reading) == re.sub(r'[\W_]', '', text):
                cue['vocalLength'] = len(reading)
            elif start == end == 0 and prefix and line['pronunciation'].startswith(prefix):
                cue['vocalLength'] = len(prefix)
        yield cue


def compile_calls(songs):
    result = {}
    for song_id, guide in read_mapping('calls.json').items():
        if song_id not in songs:
            raise ValueError(f'Unknown song in calls.json: {song_id}')
        lyrics = [line for stanza in songs[song_id]['stanzas'] for line in stanza['lines']]
        count = len(lyrics)
        if guide['lineCount'] != count:
            raise ValueError(f'{song_id}: check call positions after changing the lyric length')
        article = guide['article']
        if type(article) is not int or article <= 0:
            raise ValueError(f'{song_id}: invalid call guide article number')
        if not guide['note'].strip() or not isinstance(guide['cues'], list):
            raise ValueError(f'{song_id}: missing call guide note or cues')
        lines = {}
        for spec, position, kind, text, *options in guide['cues']:
            if kind not in KINDS or not text.strip() or set(options) - {'동시', '발음', '선택'}:
                raise ValueError(f'{song_id} {spec}: invalid call cue')
            for number in numbers(spec, count):
                if (position == '전주' and number != 1) or (position == '후주' and number != count):
                    raise ValueError(f'{song_id} {number}: misplaced {position}')
                row = lines.setdefault(number, [])
                try:
                    for cue in resolve_cues(lyrics[number - 1], position, kind, text):
                        if '발음' in options:
                            if (kind not in ('콜', '합창') or isinstance(cue['at'], str)
                                    or cue['at'][1][0] == cue['at'][1][1]):
                                raise ValueError('Expected a sung phrase to highlight')
                            start, end = cue['at'][1]
                            cue['vocalLength'] = end - start
                        if '선택' in options:
                            if kind not in ('콜', '합창'):
                                raise ValueError('Expected a vocal response for an optional call')
                            cue['optional'] = True
                        if '동시' in options:
                            if not row or row[-1]['at'] != cue['at']:
                                raise ValueError('Simultaneous cue needs a matching previous cue')
                            cue['stack'] = True
                        if cue in row and position not in SECTIONS:
                            raise ValueError('Duplicate call cue')
                        row.append(cue)
                except ValueError as error:
                    raise ValueError(f'{song_id} line {number}: {error}') from error
        # Multiple cues may share a word, but two different anchors cannot
        # consume overlapping text in the same layer.
        for number, row in lines.items():
            vocals = [cue['at'][1][0] for cue in row if 'vocalLength' in cue]
            if len(set(vocals)) < len(vocals):
                raise ValueError(f'{song_id} line {number}: two calls highlight the same syllable')
            for index, layer in enumerate(LAYERS):
                spans = sorted({cue['at'][index] for cue in row if isinstance(cue['at'], tuple)})
                for (start, end), (following, _) in zip(spans, spans[1:]):
                    if following < end or following == start:
                        raise ValueError(f'{song_id} line {number}: overlapping {layer} call positions')
        result[song_id] = {
            'url': f'https://shiny-callguide.doorblog.jp/archives/{article}.html',
            'note': guide['note'], 'lines': lines
        }
        if 'koreanGuide' in guide:
            post = guide['koreanGuide']
            if type(post) is not int or post <= 0:
                raise ValueError(f'{song_id}: invalid Korean guide post number')
            result[song_id]['koreanUrl'] = f'https://idolmaster.tistory.com/{post}'
    return result
