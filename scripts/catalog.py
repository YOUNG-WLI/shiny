"""Reader order and stable IDs for both song collections."""
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CATALOGS = ('hopeful-feathers', 'refrac7ions', 'special')
SOURCE_LABELS = {
    'local-tag': '음원에 수록된 가사',
    'local-transcription': '음원 청취본 · 랩과 추임새 일부 추정',
    'lyrics-excerpt': '가사 한 소절',
    'preview-excerpt': '미리듣기 한 소절',
}


def read_mapping(filename):
    """Avoid silently replacing a song or line rule when editing annotations."""
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'Duplicate key in {filename}: {key}')
            result[key] = value
        return result

    return json.loads((ROOT / 'data' / filename).read_text(encoding='utf-8'),
                      object_pairs_hook=unique_keys)


def numbers(spec, count):
    """Expand one-based lyric line numbers, including ranges like 1-3,7."""
    for item in spec.split(','):
        start, _, end = item.partition('-')
        first, last = int(start), int(end or start)
        if not re.fullmatch(r'[1-9]\d*(?:-[1-9]\d*)?', item) or not 1 <= first <= last <= count:
            raise ValueError(f'Invalid line range {item} for {count} lines')
        yield from range(first, last + 1)


def reference(track):
    if 'previewUrl' in track:
        seconds = track['startSeconds']
        return (f"공식 미리듣기 {seconds // 60}:{seconds % 60:02}",
                f"{track['previewUrl']}&t={seconds}s")
    return '전체 가사 보기 · 歌ネット', track['lyricsUrl']


def albums():
    for name in CATALOGS:
        path = ROOT / 'data' / (name + '.json')
        catalog = json.loads(path.read_text(encoding='utf-8'))
        for album in catalog['albums']:
            yield catalog['series'].removeprefix('THE IDOLM@STER SHINY COLORS '), album


def track_id(album, track):
    return f"{album['id']}-{track['number']:02}"


def source_for(track):
    if 'inputFile' in track:
        path = ROOT / 'manual_input' / track['inputFile']
        if path.resolve().parent != (ROOT / 'manual_input/refrac7ions').resolve():
            raise ValueError(f'Unexpected lyric source: {path}')
        return path
    title = track['title'].replace(' -9 colors-', '').replace(' -10 colors-', '')
    source = ROOT / 'manual_input' / (title + '.txt')
    if not source.exists() and track['lyricsFile'].startswith('lyrics/laca-'):
        return source.parent / 'solo2' / source.name
    return source
