"""Compile PJ vocal assignments separately from the preserved lyric text."""
import colorsys
import json
import re

from catalog import ROOT


LAYERS = ('original', 'pronunciation', 'translation')


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate key in parts.json: {key}')
        result[key] = value
    return result


def ink_for(color):
    """Keep the hue and darken light swatches to at least 4.5:1 on white."""
    rgb = bytes.fromhex(color[1:])
    hue, lightness, saturation = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
    while True:
        linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
                  for v in (c / 255 for c in rgb)]
        luminance = sum(x * weight for x, weight in zip(linear, (.2126, .7152, .0722)))
        if 1.05 / (luminance + .05) >= 4.5:
            return '#' + bytes(rgb).hex()
        lightness = max(0, lightness - .01)
        rgb = [round(255 * v) for v in colorsys.hls_to_rgb(hue, lightness, saturation)]


def numbers(spec, count):
    for item in spec.split(','):
        start, _, end = item.partition('-')
        first, last = int(start), int(end or start)
        if not re.fullmatch(r'[1-9]\d*(?:-[1-9]\d*)?', item) or not 1 <= first <= last <= count:
            raise ValueError(f'Invalid line range {item} for {count} lines')
        yield from range(first, last + 1)


def compile_line(rule, line, members):
    if isinstance(rule, str):
        rule = {'voices': [rule], 'cuts': []}
    voices, cuts = rule['voices'], rule['cuts']
    if not isinstance(voices, list) or len(voices) != len(cuts) + 1 or voices == ['unknown']:
        raise ValueError('Expected one voice per phrase')
    for voice in voices:
        if voice in ('all', 'unknown'):
            continue
        group = voice.split('+')
        if len(set(group)) != len(group) or not set(group) <= members.keys():
            raise ValueError(f'Invalid singer or group {voice}')
    part = {'voices': voices}
    if cuts:
        # Store positions in Unicode code points. The browser uses Array.from.
        positions = []
        previous = [0] * len(LAYERS)
        for markers in cuts:
            if len(markers) != len(LAYERS):
                raise ValueError('Phrase boundary needs a marker for each layer')
            boundary = []
            for key, marker, start in zip(LAYERS, markers, previous):
                text = line[key]
                # A | can disambiguate repeated words by including left context.
                left, separator, right = marker.partition('|')
                if not separator:
                    left, right = '', marker
                match = text.find(left + right, start if left else start + 1)
                offset = match + len(left)
                if match < 0 or not right.strip() or not text[start:offset].strip():
                    raise ValueError(f'Missing or empty {key} phrase at {marker!r}')
                boundary.append(offset)
            positions.append(boundary)
            previous = boundary
        part['cuts'] = positions
    return part


def compile_parts(songs):
    book = json.loads((ROOT / 'data/parts.json').read_text(encoding='utf-8'),
                      object_pairs_hook=unique_keys)
    idols, units, tracks = book['idols'], book['units'], book['tracks']
    if tracks.keys() - songs.keys() or units.keys() - {s['albumId'] for s in songs.values()}:
        raise ValueError('Unknown track or unit in parts.json')
    roster = [key for unit in units.values() for key in unit]
    if sorted(roster) != sorted(idols):
        raise ValueError('Each PJ idol must belong to exactly one unit')
    for key, idol in idols.items():
        if not idol['name'] or not idol['ja'] or not re.fullmatch(r'#[0-9a-fA-F]{6}', idol['color']):
            raise ValueError(f'Invalid idol entry {key}')
        idol['ink'] = ink_for(idol['color'])
    result = {}
    for song_id, song in songs.items():
        if song['albumId'] not in units:
            if song_id in tracks:
                raise ValueError(f'{song_id}: no matching unit')
            continue
        members = {key: idols[key] for key in units[song['albumId']]}
        track = tracks.get(song_id, {})
        lines = [line for stanza in song['stanzas'] for line in stanza['lines']]
        parts = {}
        sources = track.get('sources', {})
        if track.get('parts') and not sources:
            raise ValueError(f'{song_id}: missing part source')
        if not all(url.startswith('https://') for url in [book['colorSource'], *sources.values()]):
            raise ValueError(f'{song_id}: invalid part source')
        for field in ('parts', 'estimates'):
            for spec, rule in track.get(field, {}).items():
                for n in numbers(spec, len(lines)):
                    if n in parts:
                        raise ValueError(f'{song_id}: duplicate part on line {n}')
                    try:
                        part = compile_line(rule, lines[n - 1], members)
                    except ValueError as error:
                        raise ValueError(f'{song_id} line {n}: {error}') from error
                    if field == 'estimates':
                        part['status'] = 'estimate'
                    parts[n] = part
        if 'disputed' in track:
            for n in numbers(track['disputed'], len(lines)):
                if n not in parts or 'status' in parts[n]:
                    raise ValueError(f'{song_id}: invalid disputed line {n}')
                parts[n]['status'] = 'disputed'
        result[song_id] = {'members': members, 'lines': parts, 'sources': sources,
                           'colorSource': book['colorSource']}
    print(f"PASS parts: {sum(bool(v['lines']) for v in result.values())}/{len(result)} tracks, "
          f"{sum(len(v['lines']) for v in result.values())} lines with assignments")
    return result
