"""Reader order and stable IDs for both song collections."""
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CATALOGS = ('hopeful-feathers', 'refrac7ions')
SOURCE_LABELS = {
    'local-tag': '음원에 수록된 가사',
    'local-transcription': '듣고 적은 가사 일부',
    'lyrics-excerpt': '가사 한 소절',
    'preview-excerpt': '미리듣기 한 소절',
}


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
    return ROOT / 'manual_input' / (title + '.txt')
