"""Validate user lyric alignment and optionally generate readable review files.

    python scripts/validate_lyrics.py
    python scripts/validate_lyrics.py --write-review
"""
import argparse
import hashlib
import json
from pathlib import Path

from calls import compile_calls
from catalog import ROOT, SOURCE_LABELS, albums, reference, source_for, track_id as song_id
from parts import compile_parts


def require(condition, message):
    if not condition:
        raise ValueError(message)


def stanzas_from_text(text):
    stanzas, current = [], []
    for line in text.splitlines():
        if line.strip():
            current.append(line)
        elif current:
            stanzas.append(current)
            current = []
    if current:
        stanzas.append(current)
    return stanzas


def cell(text):
    return (text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            .replace('|', '&#124;').replace('\\', '&#92;').replace('`', '&#96;'))


def part_review(songs, parts):
    report = [
        '# 가창 파트 검토', '',
        '수록한 가사의 줄 번호를 기준으로 집계했습니다. 곡 제목을 누르면 원문과 발음, 번역을 대조할 수 있습니다. '
        '같은 줄에 여러 파트가 있으면 한 번만 셉니다. 표에서 대시는 해당 줄이 없다는 뜻입니다.', '',
        '팬 자료를 참고한 비공식 배정입니다. ‘자료 차이’에는 자료끼리 배정이 엇갈리는 줄을, '
        '‘추정’에는 음원과 MV를 바탕으로 추정한 줄을 적었습니다. ‘미확인’은 배정하지 않은 줄입니다.', '',
        '| 곡 | 표시 / 수록 | 자료 차이 | 추정 | 미확인 | 참고 자료 |',
        '|---|---:|---|---|---|---|'
    ]
    for song_id, mapping in parts.items():
        song = songs[song_id]
        rows = mapping['lines']
        count = sum(len(s['lines']) for s in song['stanzas'])
        flags = {'disputed': [], 'estimate': [], 'missing': []}
        for n in range(1, count + 1):
            status = rows[n].get('status') if n in rows else 'missing'
            if status:
                flags[status].append(str(n))
        cells = ' | '.join(', '.join(values) or '—' for values in flags.values())
        links = ' · '.join(f'[{label}]({url})' for label, url in mapping['sources'].items()) or '—'
        report.append(f"| [{cell(song['title'])}]({song['albumId']}.md) | {len(rows)} / {count} | {cells} | {links} |")
    report += ['', '[아이돌 색상과 구절별 배정](../parts.json) · [편집 방법](../README.md#가창-파트)', '']
    return '\n'.join(report)


def validate(write_review=False):
    review_dir = ROOT / 'data/review'
    if write_review:
        review_dir.mkdir(exist_ok=True)
    summary = [
        '# 가사 데이터 검토', '',
        'HOPEFUL FE@THERS는 기존 입력 원문을 유지했습니다. PJ: REFRAC7IONS는 음원 태그, '
        '청취본과 미리듣기를 구분했습니다. 기타 악곡은 직접 입력한 파일에서 제작 정보를 제외했습니다.', '',
        '줄 수는 사이트에 표시하는 분량입니다. 한글 발음은 근사 표기이며 한국어 번역은 비공식입니다.', '',
        '| 시리즈 | 앨범·유닛 | 곡 수 | 가사 줄 수 | 검토 문서 |',
        '|---|---|---:|---:|---|'
    ]
    notes = ['# 곡별 검토 메모', '',
             '아래에는 읽기 가정, 말장난 해석, 버전 확인 사항이 포함되어 있습니다. '
             '괄호의 읽기가 주어진 곳은 그 읽기를 우선했습니다. '
             '곡 전체의 가창 발음을 검증하지 않았습니다. '
             'PJ의 파트별 근거와 미확인 줄은 [가창 파트 검토](parts.md)에서 볼 수 있습니다.', '']
    seen_sources, seen_ids, seen_outputs, seen_wiki = set(), set(), set(), set()
    song_count = line_count = stanza_count = 0
    songs = {}
    for series, album in albums():
        album_lines = 0
        review = [f"# {album['title']}", '']
        if 'sourceType' in album['tracks'][0]:
            review += [f"[싱글 수록 정보 · {album['catalogNumber']}]({album['url']}) · "
                       "01과 02는 싱글 수록곡입니다. 03은 유닛의 세 번째 곡을 뜻합니다.", '',
                       '한자 표기와 한글 발음에는 추정이 포함되어 있습니다.', '']
        else:
            review += ['원문 · 한글 발음 · 한국어 번역. 원문 파일의 연 구분과 반복을 유지했습니다.', '']
        for track in album['tracks']:
            track_id = song_id(album, track)
            require(track['number'] not in album.get('unreleased', []), f'{track_id}: marked unreleased')
            if 'inputFile' in track:
                kind = track['sourceType']
                require(kind in SOURCE_LABELS, f'{track_id}: unknown source')
                require(track['inputFile'] == f'refrac7ions/{track_id}.txt', f'{track_id}: wrong text file')
                if kind == 'preview-excerpt':
                    require(track['previewUrl'].startswith('https://www.youtube.com/watch?v=') and
                            0 <= track['startSeconds'] < track['durationSeconds'], f'{track_id}: invalid preview')
                else:
                    require(track['lyricsUrl'].startswith('https://www.uta-net.com/song/') and
                            'previewUrl' not in track, f'{track_id}: invalid lyrics URL')
                if 'wikiUrl' in track or 'wikiRevision' in track:
                    url = track.get('wikiUrl', '')
                    revision = track.get('wikiRevision')
                    require(url.startswith('https://project-imas.wiki/') and url.endswith('#Lyrics') and
                            url not in seen_wiki and isinstance(revision, int) and revision > 0,
                            f'{track_id}: invalid or duplicate wiki reference')
                    seen_wiki.add(url)
            source = source_for(track)
            raw = source.read_bytes()
            text = raw.decode('utf-8-sig')
            if track.get('headerLines'):
                header = text.splitlines()[:track['headerLines']]
                require(len(header) == 8 and header[0] == track['title'] and not header[-1]
                        and header[6].startswith('この曲の表示回数'), f'{track_id}: check credits')
                text = '\n'.join(text.splitlines()[len(header):])
            original_stanzas = stanzas_from_text(text)
            relative_path = track.get('lyricsFile')
            require(relative_path == f'lyrics/{track_id}.json', f'{track_id}: incorrect lyricsFile')
            path = ROOT / 'data' / relative_path
            require(path.resolve().parent == (ROOT / 'data/lyrics').resolve(), f'{track_id}: unexpected path')
            data = json.loads(path.read_text(encoding='utf-8'))
            require(track_id not in seen_ids, f'{track_id}: duplicate ID')
            require(source not in seen_sources, f'{track_id}: duplicate input mapping')
            require(path not in seen_outputs, f'{track_id}: duplicate output mapping')
            seen_ids.add(track_id)
            songs[track_id] = data
            seen_sources.add(source)
            seen_outputs.add(path)
            require(data['id'] == track_id and data['albumId'] == album['id'] and
                    data['trackNumber'] == track['number'], f'{track_id}: wrong identity')
            require(data['title'] == track['title'] and data['vocal'] == track['vocal'], f'{track_id}: metadata mismatch')
            require(data['source']['type'] == track.get('sourceType', 'user-provided'), f'{track_id}: source mismatch')
            require(data['source']['originalFile'] == track_id + '.original.txt', f'{track_id}: snapshot path')
            logical = source.parent.parent / source.name if source.parent.name == 'solo2' else source
            require(data['source']['inputFile'] == logical.relative_to(ROOT).as_posix(), f'{track_id}: wrong input path')
            require(data['source']['sha256'] == hashlib.sha256(raw).hexdigest(), f'{track_id}: changed input')
            require((path.parent / data['source']['originalFile']).read_bytes() == raw, f'{track_id}: changed original snapshot')
            require([[l['original'] for l in s['lines']] for s in data['stanzas']] == original_stanzas,
                    f'{track_id}: original line or stanza mismatch')
            require([s['number'] for s in data['stanzas']] == list(range(1, len(original_stanzas) + 1)),
                    f'{track_id}: stanza numbering mismatch')
            lines = [l for s in data['stanzas'] for l in s['lines']]
            require(lines, f'{track_id}: no lyrics')
            require([l['number'] for l in lines] == list(range(1, len(lines) + 1)), f'{track_id}: line numbering mismatch')
            repeated = {}
            for line in lines:
                for key in ['original', 'pronunciation', 'translation']:
                    require(isinstance(line[key], str) and line[key].strip(), f'{track_id}: empty {key}')
                pair = (line['pronunciation'], line['translation'])
                require(line['original'] not in repeated or repeated[line['original']] == pair,
                        f'{track_id}: inconsistent repeated line {line["number"]}')
                repeated[line['original']] = pair
            song_count += 1
            line_count += len(lines)
            album_lines += len(lines)
            stanza_count += len(data['stanzas'])
            review += [f"## {track['number']:02}. {track['title']}", '',
                       f"가창: {track['vocal']} · {len(lines)}줄 · {len(data['stanzas'])}연", '',
                       f"[JSON](../{relative_path}) · [입력 원문](../../{logical.relative_to(ROOT).as_posix()})", '']
            if 'sourceType' in track:
                label, url = reference(track)
                links = [SOURCE_LABELS[track['sourceType']], f'[{label}]({url})']
                if 'wikiUrl' in track:
                    links.append(f"[일본어·로마자·영어 · Project iM@S](<{track['wikiUrl']}>)")
                    revision = track['wikiRevision']
                    links.append(f"[대조한 판 {revision}](https://project-imas.wiki/index.php?oldid={revision}#Lyrics)")
                review += [' · '.join(links), '']
            for stanza in data['stanzas']:
                review += [f"### {stanza['number']}연", '', '| 줄 | 일본어 원문 | 한글 발음 | 한국어 번역 |', '|---:|---|---|---|']
                for line in stanza['lines']:
                    review.append(f"| {line['number']} | {cell(line['original'])} | {cell(line['pronunciation'])} | {cell(line['translation'])} |")
                review.append('')
            if data['notes']:
                review += ['검토 메모:', ''] + ['- ' + n for n in data['notes']] + ['']
                notes += [f"## {track_id} · {track['title']}", ''] + ['- ' + n for n in data['notes']] + ['']
        for number in album.get('unreleased', []):
            review += [f'## {number:02}. 미공개', '']
        summary.append(f"| {series} | {album['artist']} | {len(album['tracks'])} | {album_lines} | [가사 검토]({album['id']}.md) |")
        if write_review:
            (review_dir / (album['id'] + '.md')).write_text('\n'.join(review).rstrip('\n') + '\n', encoding='utf-8')
        print(f"PASS {album['id']}: {len(album['tracks'])} songs, {album_lines} lines")
    require(seen_sources == set((ROOT / 'manual_input').rglob('*.txt')), 'Unmapped or missing input text file')
    require(seen_outputs == set((ROOT / 'data/lyrics').glob('*.json')), 'Unexpected or missing lyric JSON file')
    require({p.with_suffix('.original.txt') for p in seen_outputs} == set((ROOT / 'data/lyrics').glob('*.original.txt')),
            'Unexpected or missing original snapshot')
    parts = compile_parts(songs)
    calls = compile_calls(songs)
    print(f"PASS call guides: {len(calls)} songs, {sum(len(g['lines']) for g in calls.values())} annotated lines")
    summary += ['', f'총 **{song_count}곡 · {line_count}줄 · {stanza_count}연**.', '',
                '[가창 파트 검토](parts.md)', '',
                '[곡별 검토 메모](notes.md)', '',
                '검증: 곡 매핑, 원문 SHA-256, 원본 사본의 바이트 일치, 연·줄 순서, '
                '일본어·발음·번역 필드, 반복 구절 일관성을 확인했습니다. 이 검증은 번역 품질이나 실제 가창 일치의 보증은 아닙니다.', '',
                '재검증: `python scripts/validate_lyrics.py`', '',
                '검토 문서 재생성: `python scripts/validate_lyrics.py --write-review`', '']
    if write_review:
        (review_dir / 'README.md').write_text('\n'.join(summary), encoding='utf-8')
        (review_dir / 'notes.md').write_text('\n'.join(notes), encoding='utf-8')
        (review_dir / 'parts.md').write_text(part_review(songs, parts), encoding='utf-8')
    print(f'PASS total: {song_count} songs, {line_count} lines, {stanza_count} stanzas')
    return parts, calls


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-review', action='store_true')
    validate(parser.parse_args().write_review)
