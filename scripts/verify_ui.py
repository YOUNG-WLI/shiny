"""Check the built reader in headless Chrome using the DevTools protocol.

Requires websocket-client in .tools/python. Produces desktop/mobile screenshots.
"""
import base64
import functools
import http.server
import json
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from catalog import albums, track_id

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tools/python'))
import websocket


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def run():
    expected = {}
    guides = json.loads((ROOT / 'data/calls.json').read_text(encoding='utf-8'))
    for series, album in albums():
        group = expected.setdefault(series, {'ids': [], 'pending': 0, 'lines': 0, 'wiki': {}})
        group['pending'] += len(album.get('unreleased', []))
        for track in album['tracks']:
            group['ids'].append(track_id(album, track))
            if 'wikiUrl' in track:
                group['wiki'][track_id(album, track)] = track['wikiUrl']
            lyric = json.loads((ROOT / 'data' / track['lyricsFile']).read_text(encoding='utf-8'))
            group['lines'] += sum(len(s['lines']) for s in lyric['stanzas'])
    assert len(expected['HOPEFUL FE@THERS']['ids']) == 31 and expected['HOPEFUL FE@THERS']['lines'] == 1319
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(QuietHandler, directory=str(ROOT / 'dist')))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    process = socket = None
    artifacts = ROOT / '.artifacts'
    artifacts.mkdir(exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix='songbook-browser-') as profile:
            try:
                process = subprocess.Popen([
                    r'C:\Program Files\Google\Chrome\Application\chrome.exe',
                    '--headless', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
                    '--remote-debugging-port=0', '--remote-allow-origins=http://localhost',
                    '--user-data-dir=' + profile, 'about:blank'
                ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                port_file = Path(profile) / 'DevToolsActivePort'
                for _ in range(100):
                    try:
                        port = port_file.read_text().splitlines()[0]
                        if port.isdigit():
                            break
                    except (FileNotFoundError, PermissionError, IndexError):
                        pass
                    if process.poll() is not None:
                        raise RuntimeError('Chrome exited before starting DevTools')
                    time.sleep(.1)
                else:
                    raise RuntimeError('Timed out waiting for Chrome')
                tabs = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/json'))
                tab = next(tab for tab in tabs if tab['type'] == 'page' and tab['url'] == 'about:blank')
                socket = websocket.create_connection(tab['webSocketDebuggerUrl'], origin='http://localhost', timeout=20)
                sequence = 0
                runtime_errors = []

                def cdp(method, params=None):
                    nonlocal sequence
                    sequence += 1
                    socket.send(json.dumps({'id': sequence, 'method': method, 'params': params or {}}))
                    while True:
                        message = json.loads(socket.recv())
                        if message.get('method') == 'Runtime.exceptionThrown':
                            runtime_errors.append(message['params'])
                        if message.get('id') == sequence:
                            if 'error' in message:
                                raise RuntimeError(message['error'])
                            return message.get('result', {})

                def evaluate(expression):
                    result = cdp('Runtime.evaluate', {'expression': expression, 'awaitPromise': True, 'returnByValue': True})
                    if result.get('exceptionDetails'):
                        raise RuntimeError(result['exceptionDetails'])
                    return result['result'].get('value')

                def load(url):
                    navigation = cdp('Page.navigate', {'url': url})
                    for _ in range(100):
                        if evaluate('document.readyState === "complete" && location.href === ' + json.dumps(url) +
                                    ' && document.querySelector("#song-select")?.value === location.hash.slice(1)'):
                            return
                        time.sleep(.05)
                    raise RuntimeError({'navigation': navigation, 'errors': runtime_errors, 'page': evaluate('({url:location.href,body:document.body?.innerText.slice(0,500),data:typeof window.SONGBOOK_DATA})')})

                cdp('Runtime.enable')
                url = f'http://127.0.0.1:{server.server_port}/'
                for width, height in [(1280, 1000), (390, 1000), (320, 850)]:
                    cdp('Emulation.setDeviceMetricsOverride', {'width': width, 'height': height, 'deviceScaleFactor': 1, 'mobile': width < 600})
                    load(url + '#laca-25301-01')
                    evaluate('window.expected = ' + json.dumps(expected))
                    evaluate('window.guides = ' + json.dumps({k: v['article'] for k, v in guides.items()}))
                    evaluate('window.koreanGuides = ' + json.dumps({k: v['koreanGuide'] for k, v in guides.items() if 'koreanGuide' in v}))
                    result = evaluate('''(async () => {
                      const check = (ok, name) => { if (!ok) throw Error(name); };
                      const $ = s => document.querySelector(s);
                      const tick = () => new Promise(resolve => setTimeout(resolve, 25));
                      const plain = node => {
                        if (!node.querySelector('.call-run')) return node.textContent;
                        const copy = node.cloneNode(true);
                        copy.querySelectorAll('.call-run').forEach(n => n.remove());
                        return copy.textContent;
                      };
                      const verifyCues = (row, items, layer, id, reading = false) => {
                        const rank = c => Array.isArray(c.at) ? c.at[layer][0] :
                          ({'전주':-2, '직전':-1, '직후':10000, '간주':10001, '후주':10002})[c.at];
                        const vocalRank = c => reading && c.vocalLength ? 0 : 1;
                        const sorted = [...items].sort((a,b) => rank(a)-rank(b) || vocalRank(a)-vocalRank(b));
                        const actual = [...row.querySelectorAll('.call-cue')];
                        check(actual.length === sorted.length, 'cue count '+id);
                        const target = row.querySelector('.'+['original','pronunciation','translation'][layer]);
                        for (const [j, cue] of actual.entries()) {
                          const {at, kind, text, optional, vocalLength} = sorted[j];
                          const vocal = reading && !!vocalLength;
                          const where = id+' '+layer+' '+text;
                          check(cue.offsetHeight && cue.dataset.kind === (optional ? '선택 콜' : kind) &&
                                cue.classList.contains('call-vocal') === vocal, 'cue '+where);
                          check(cue.textContent === (vocal ? Array.from(plain(target)).slice(at[1][0], at[1][0]+vocalLength).join('') : text),
                                'cue text '+where);
                          if (optional || vocal) check(getComputedStyle(cue).color === rgb(optional ? '#43710b' : '#c21632'),
                                                       'highlight color '+where);
                          const rect = cue.getBoundingClientRect();
                          check(rect.left >= 0 && rect.right <= innerWidth, 'cue in viewport '+where);
                          const section = cue.closest('.call-section');
                          if (section) {
                            check(section.querySelector('.section-name').textContent === at, 'section label '+where);
                            check(at === '전주' ? rect.bottom <= target.getBoundingClientRect().top :
                              rect.top >= target.getBoundingClientRect().bottom, 'section position '+where);
                            continue;
                          }
                          const spot = cue.closest('.call-spot');
                          const word = spot.querySelector('.call-word');
                          const base = word.getBoundingClientRect();
                          const range = document.createRange();
                          range.selectNodeContents(target);
                          if (vocal) {
                            range.setEndBefore(cue);
                            check(word.contains(cue) && Array.from(plain(range.cloneContents())).length === at[1][0],
                                  'inline position '+where);
                            continue;
                          }
                          const run = spot.querySelector('.call-run').getBoundingClientRect();
                          check(base.height <= parseFloat(getComputedStyle(word).lineHeight) + 1, 'wrapped onset '+where);
                          check(target.contains(spot) && rect.top >= base.bottom - 1, 'calls below lyric '+where);
                          range.setEndBefore(word);
                          const offset = Array.from(plain(range.cloneContents())).length;
                          const end = offset + Array.from(word.textContent).length;
                          if (at === '직전') {
                            check(!offset && run.right <= base.left, 'before first word '+where);
                          } else if (at === '직후' || (at[layer][0] === at[layer][1] && at[layer][0] > 0)) {
                            const stop = at === '직후' ? Array.from(plain(target)).length : at[layer][0];
                            check(end === stop && run.left >= base.right, 'after marked word '+where);
                          } else {
                            check(offset === at[layer][0] && Math.abs(rect.left - base.left) < 1, 'aligned onset '+where);
                          }
                        }
                        return actual.length;
                      };
                      const rgb = hex => 'rgb(' + hex.slice(1).match(/../g).map(v => parseInt(v, 16)).join(', ') + ')';
                      const contrast = hex => {
                        const linear = hex.slice(1).match(/../g).map(v => parseInt(v, 16)/255)
                          .map(c => c <= .04045 ? c/12.92 : ((c+.055)/1.055)**2.4);
                        return 1.05 / (.05 + .2126*linear[0] + .7152*linear[1] + .0722*linear[2]);
                      };
                      const series = [...document.querySelectorAll('#series-picker a')];
                      check(series.map(a => a.textContent).join() === Object.keys(expected).join(), 'series links');
                      const ids = Object.values(expected).flatMap(group => group.ids);
                      check(SONGBOOK_DATA.map(song => song.id).join() === ids.join(), 'catalog order');
                      check(!$('#call-toggle').checked && $('#call-details').hidden &&
                            !$('.call-cue'), 'calls off by default');
                      $('#call-toggle').click();
                      check($('#call-toggle').checked && $('.call-cue').offsetHeight, 'enable calls');
                      const reading = $('[name=call-layout][value=reading]');
                      const below = $('[name=call-layout][value=below]');
                      check(reading.checked && $('#lyrics.reading-guide'), 'default reading layout');
                      below.click();
                      series[1].click(); await tick();
                      check($('#song-select').value === series[1].hash.slice(1) && $('#series-picker [aria-current]') === series[1], 'open second collection');
                      $('#song-select').selectedIndex = $('#song-select').selectedIndex === 2 ? 1 : 2;
                      $('#song-select').dispatchEvent(new Event('change')); await tick();
                      const selected = location.hash;
                      series[0].click(); await tick(); series[1].click(); await tick();
                      check(location.hash === selected && $('#song-select').value === selected.slice(1), 'return to song');
                      let total = 0, assigned = 0, split = 0, annotated = 0, cues = 0;
                      for (const song of SONGBOOK_DATA) {
                        location.hash = song.id; await tick();
                        check($('#song-title').textContent === song.title, 'song navigation');
                        const group = expected[song.series];
                        const index = group.ids.indexOf(song.id);
                        const options = [...$('#song-select').options];
                        check(options.filter(o => !o.disabled).map(o => o.value).join() === group.ids.join(), 'song choices');
                        check(options.filter(o => o.disabled && !o.value).length === group.pending, 'pending songs');
                        check($('#series-picker [aria-current]').textContent === song.series, 'active series');
                        check($('#song-position').textContent === (index+1)+' / '+group.ids.length, 'position');
                        for (const [name, id] of [['previous', group.ids[index-1]], ['next', group.ids[index+1]]]) {
                          const link = $('#'+name+'-song');
                          check(id ? !link.hidden && link.hash === '#'+id : link.hidden, 'series boundary');
                        }
                        check($('#song-source').hidden === !song.source, 'source visibility');
                        if (song.source) {
                          check($('#primary-source').href === song.source.url && $('#song-source span').textContent === song.source.description, 'source');
                        }
                        const wiki = $('#wiki-source');
                        const url = group.wiki[song.id];
                        check(url ? wiki.href === url && wiki.offsetWidth > 0 :
                              wiki.hidden && !wiki.hasAttribute('href'), 'wiki reference '+song.id);
                        const source = song.stanzas.flatMap(s => s.lines);
                        const rows = [...document.querySelectorAll('.lyric-line')];
                        check(rows.length === source.length, 'line counts');
                        check(document.querySelectorAll('.stanza').length === song.stanzas.length, 'stanzas');
                        const guide = song.calls;
                        const article = guides[song.id];
                        const post = koreanGuides[song.id];
                        const korean = $('#call-korean');
                        check(post ? !korean.hidden && korean.href === 'https://idolmaster.tistory.com/'+post :
                              korean.hidden && !korean.hasAttribute('href'), 'Korean guide '+song.id);
                        const timed = !!guide && !!Object.keys(guide.lines).length;
                        check($('#call-layout').hidden === !timed && below.checked, 'layout controls '+song.id);
                        check(!!guide === !!article && $('#call-view').hidden === !article &&
                              $('#call-details').hidden === !article, 'per-song call controls '+song.id);
                        check($('#call-toggle').checked, 'keep calls on across navigation');
                        if (guide) {
                          check($('#call-source').href === 'https://shiny-callguide.doorblog.jp/archives/'+article+'.html',
                                'call source');
                          check($('#call-note').innerText === guide.note, 'call note');
                          check($('#call-jump').hidden === !Object.keys(guide.lines).length, 'first call link');
                        } else check(!$('#call-source').hasAttribute('href') && !$('.call-cue'), 'clear previous guide');
                        const parts = song.parts;
                        const count = Object.keys(parts?.lines || {}).length;
                        check($('#part-view').hidden === !count && $('#part-details').hidden, 'part controls');
                        check($('#part-unavailable').hidden === (!parts || count > 0), 'unassigned track');
                        if (count) {
                          check($('#part-toggle').checked && $('#part-count').textContent === count+'/'+rows.length+'줄', 'part coverage');
                          $('#part-info').click();
                          check(!$('#part-details').hidden && $('#part-info').getAttribute('aria-expanded') === 'true', 'show part info');
                          const members = [...document.querySelectorAll('#part-members .singer')];
                          check(members.length === Object.keys(parts.members).length, 'unit size');
                          Object.values(parts.members).forEach((idol, i) => {
                            check(members[i].textContent === idol.name && contrast(idol.ink) >= 4.5, 'member contrast');
                            check(getComputedStyle(members[i], '::before').backgroundColor === rgb(idol.color), 'member color');
                          });
                          const urls = [...document.querySelectorAll('#part-links a')].map(a => a.href);
                          const references = Object.values(parts.sources);
                          if (!parts.unitParts) references.push(parts.colorSource);
                          check(urls.join() === references.join(), 'part sources');
                          check(document.documentElement.scrollWidth <= innerWidth, 'part guide no overflow');
                          $('#part-info').click();
                        } else check(!$('.part-label'), 'no unverified labels');
                        for (let i = 0; i < source.length; i++) {
                          const expectedCues = guide?.lines[i+1] || [];
                          cues += verifyCues(rows[i], expectedCues, 0, song.id+' '+(i+1));
                          if (expectedCues.length) annotated++;
                          const part = parts?.lines[i+1];
                          if (part) assigned++;
                          if (part?.cuts) split++;
                          for (const [k, layer] of ['original', 'pronunciation', 'translation'].entries()) {
                            const node = rows[i].querySelector('.'+layer);
                            check(plain(node) === source[i][layer], 'exact text');
                            const phrases = part?.cuts ? [...node.querySelectorAll('.phrase')] : [node];
                            check(phrases.length === (part?.voices.length || 1), 'phrase count');
                            let start = 0;
                            for (const [j, phrase] of phrases.entries()) {
                              const idol = parts?.members[part?.voices[j]];
                              check(getComputedStyle(phrase).color === rgb(idol?.ink || '#000000'), 'lyric color');
                              const end = part?.cuts?.[j]?.[k];
                              check(plain(phrase) === Array.from(source[i][layer]).slice(start,end).join(''), 'phrase boundary');
                              start = end;
                            }
                          }
                        }
                        if (song.id === 'refrac7ions-02-01') {
                          const first = rows[2].querySelector('.call-cue');
                          check(first.dataset.kind === '스냅', 'Karma first snap');
                          $('#call-jump').click();
                          check(document.activeElement === rows[2] && first.getBoundingClientRect().bottom < innerHeight,
                                'first call jump');
                          $('#part-toggle').click();
                          check(first.offsetHeight && !$('.part-label').offsetHeight, 'calls without parts');
                          $('[data-layer=translation]').click();
                          check($('.call-cue').offsetHeight && !$('.translation').offsetHeight, 'calls without translation');
                          $('[data-layer=translation]').click();
                          $('#part-toggle').click();
                          $('#call-toggle').click();
                          check(!$('.call-cue') && $('#call-details').hidden && $('.part-label').offsetHeight,
                                'parts without calls');
                          $('#call-toggle').click();
                        }
                        if (song.id === 'refrac7ions-02-02') {
                          check(rows[8].querySelector('.ensemble') && rows[8].querySelector('.singer').textContent === '키리코', 'chorus into solo');
                          check(rows[9].querySelector('.part-label').innerText.includes('→'), 'singer change');
                          $('#part-toggle').click();
                          check(!$('.part-label').offsetHeight && [...document.querySelectorAll('.lyric-text,.phrase')].every(
                            node => getComputedStyle(node).color === rgb('#000000')), 'plain lyrics mode');
                          check(JSON.parse(localStorage.getItem('han-sojeol-reader-v2')).showParts === false, 'save color mode');
                          $('#part-toggle').click();
                        }
                        if (song.id === 'refrac7ions-04-02') {
                          check(rows[57].querySelector('.unassigned') && !parts.lines[58], 'unassigned cue');
                          check(rows[21].querySelectorAll('.singer').length === 3 &&
                                rows[58].querySelector('.ensemble'), 'different chorus assignments');
                        }
                        if (song.id === 'refrac7ions-03-01') {
                          check(rows[36].querySelectorAll('.original .phrase').length === 4, 'four voices in sequence');
                          check(rows[15].querySelector('.part-status')?.textContent === '자료 간 차이', 'disagreement flag');
                        }
                        if (song.id === 'special-01-01') {
                          check(rows.length === 22 && rows[15].querySelectorAll('.original .phrase').length === 4,
                                'OVERLAY unit handoffs');
                        }
                        if (song.id === 'special-01-02') {
                          check(rows.length === 34 && !parts, 'Utakata lyrics');
                        }
                        if (song.id === 'refrac7ions-07-02') {
                          check($('.part-status')?.textContent === '청취 추정', 'estimate flag');
                        }
                        const styles = ['original', 'pronunciation', 'translation'].map(layer => getComputedStyle($('.'+layer)));
                        for (const key of ['fontSize', 'fontWeight', 'lineHeight', 'color', 'textAlign']) {
                          check(styles.every(style => style[key] === styles[0][key]), 'equal '+key);
                        }
                        check(!$('#lyrics').querySelector('button,[role=button],.selected'), 'plain lyrics');
                        check(document.documentElement.scrollWidth <= innerWidth, 'no overflow');
                        if (innerWidth === 320 && guide) {
                          for (let i=0; i<12; i++) $('#larger').click();
                          for (const [k, layer] of ['original','pronunciation','translation'].entries()) {
                            const currentRows = document.querySelectorAll('.lyric-line');
                            for (const [number, items] of Object.entries(guide.lines)) {
                              verifyCues(currentRows[number-1], items, k, song.id+' '+number);
                              check(plain(currentRows[number-1].querySelector('.'+layer)) === source[number-1][layer],
                                    'fallback lyric text');
                            }
                            check(document.documentElement.scrollWidth <= innerWidth, '28px overflow '+song.id+' '+layer);
                            if (k < 2) $('[data-layer='+layer+']').click();
                          }
                          $('[data-layer=original]').click();
                          $('[data-layer=pronunciation]').click();
                          for (let i=0; i<12; i++) $('#smaller').click();
                        }
                        if (timed) {
                          reading.click();
                          check($('#lyrics.reading-guide') && getComputedStyle($('.pronunciation')).textAlign === 'left' &&
                                getComputedStyle($('.pronunciation')).fontWeight === '700' &&
                                getComputedStyle($('.original')).fontWeight === '400', 'reading layout '+song.id);
                          const current = document.querySelectorAll('.lyric-line');
                          const order = ['original', 'translation', 'pronunciation'];
                          for (const [i, row] of current.entries()) {
                            const texts = row.querySelectorAll('.lyric-text');
                            check(order.every((layer, k) => texts[k].classList.contains(layer) &&
                                  plain(texts[k]) === source[i][layer]), 'reading text '+song.id+' '+(i+1));
                            check(row.querySelectorAll('.call-start').length === row.querySelectorAll('.call-end').length,
                                  'paired parentheses '+song.id+' '+(i+1));
                          }
                          const verifyReading = () => {
                            for (const [number, items] of Object.entries(guide.lines)) {
                              verifyCues(current[number-1], items, 1, song.id+' '+number, true);
                            }
                            check(document.documentElement.scrollWidth <= innerWidth, 'reading overflow '+song.id);
                          };
                          verifyReading();
                          if (innerWidth === 320) {
                            for (let i=0; i<12; i++) $('#larger').click();
                            verifyReading();
                            for (let i=0; i<12; i++) $('#smaller').click();
                          }
                          if (song.id === 'refrac7ions-01-02') {
                            $('[data-layer=pronunciation]').click();
                            check($('#call-layout').hidden && !$('.reading-guide') && $('.original .call-cue'),
                                  'hide pronunciation');
                            $('[data-layer=pronunciation]').click();
                            check($('.pronunciation .call-vocal') && !$('#call-layout').hidden, 'restore pronunciation');
                            $('#call-toggle').click();
                            check(!$('.call-cue') && !$('.reading-guide') && $('.original + .pronunciation + .translation'),
                                  'restore plain order');
                            $('#call-toggle').click();
                          }
                          below.click();
                        }
                        total += rows.length;
                      }
                      check(total === Object.values(expected).reduce((n, group) => n+group.lines, 0), 'all lyric lines');
                      check($('#next-song').hidden, 'last-song navigation');
                      location.hash = SONGBOOK_DATA[0].id; await tick();
                      check($('#previous-song').hidden, 'first-song navigation');
                      $('.settings').open = true;
                      const before = parseFloat(getComputedStyle($('.original')).fontSize);
                      $('#larger').click();
                      for (const layer of ['original', 'pronunciation', 'translation']) {
                        check(parseFloat(getComputedStyle($('.'+layer)).fontSize) === before+1, 'equal resizing');
                      }
                      $('#smaller').click();
                      $('[data-layer=original]').click();
                      check(getComputedStyle($('.original')).display === 'none', 'hide layer');
                      $('[data-layer=pronunciation]').click();
                      $('[data-layer=translation]').click();
                      check($('[data-layer=translation]').checked, 'prevent empty view');
                      $('[data-layer=original]').click();
                      $('[data-layer=pronunciation]').click();
                      $('.settings').open = false;
                      const saved = JSON.parse(localStorage.getItem('han-sojeol-reader-v2'));
                      check(saved.size === before && saved.currentId === SONGBOOK_DATA[0].id && saved.showCalls, 'save preferences');
                      check(document.documentElement.scrollWidth <= innerWidth, 'settings no overflow');
                      check(saved.callLayout === 'below', 'save layout');
                      reading.click();
                      return {songs:ids.length, lines:total, assigned, split, guides:Object.keys(guides).length,
                              annotated, cues, fontSize:getComputedStyle($('.original')).fontSize, width:innerWidth};
                    })()''')
                    print('PASS browser:', json.dumps(result))
                    load(url + '#refrac7ions-04-01')
                    evaluate("document.querySelector('#part-toggle').click()")
                    cdp('Page.navigate', {'url': 'about:blank'})
                    load(url + '#refrac7ions-02-01')
                    assert evaluate("!document.querySelector('#part-toggle').checked && !document.querySelector('.part-label').offsetHeight")
                    assert evaluate("document.querySelector('#call-toggle').checked && !!document.querySelector('.call-cue').offsetHeight")
                    assert evaluate("!!document.querySelector('#lyrics.reading-guide')")
                    evaluate("document.querySelector('#part-toggle').click()")
                    if width == 320:
                        load(url + '#refrac7ions-01-02')
                        assert evaluate('''(() => {
                          const $ = s => document.querySelector(s);
                          $('.settings').open = true;
                          for (let n=0; n<12; n++) $('#larger').click();
                          const fits = document.documentElement.scrollWidth <= innerWidth &&
                            getComputedStyle($('.pronunciation .phrase')).fontSize === '28px';
                          for (let n=0; n<12; n++) $('#smaller').click();
                          return fits;
                        })()''')
                    if width in [1280, 390]:
                        for name, song in [('calls', 'refrac7ions-01-02'), ('snap', 'refrac7ions-02-01'),
                                           ('timing', 'refrac7ions-01-01'), ('reading', 'refrac7ions-01-02'),
                                           ('ui', 'laca-25301-01'), ('pj', 'refrac7ions-02-01'),
                                           ('duet', 'refrac7ions-02-02'), ('parts', 'refrac7ions-01-02'),
                                           ('preview', 'refrac7ions-02-03')]:
                            load(url + '#' + song)
                            if name == 'ui':
                                evaluate("document.querySelector('#call-toggle').click()")
                            if name == 'duet':
                                evaluate("document.querySelectorAll('.lyric-line')[6].scrollIntoView()")
                            if name == 'timing':
                                evaluate("document.querySelectorAll('.lyric-line')[24].scrollIntoView()")
                            if name == 'reading':
                                evaluate("document.querySelectorAll('.lyric-line')[22].scrollIntoView()")
                            image = cdp('Page.captureScreenshot', {'format': 'png', 'captureBeyondViewport': False})
                            (artifacts / f'{name}-{width}.png').write_bytes(base64.b64decode(image['data']))
                    else:
                        evaluate("document.querySelector('#call-toggle').click()")
                load((ROOT / 'index.html').as_uri() + '#laca-25303-11')
                assert evaluate('document.querySelector("#song-select").value') == 'laca-25303-11'
                load((ROOT / 'index.html').as_uri() + '#refrac7ions-07-02')
                assert evaluate('document.querySelector("#next-song").hidden')
                assert not runtime_errors, runtime_errors
                print('PASS direct file access and song deep link')
            finally:
                if socket:
                    socket.close()
                if process:
                    process.terminate()
                    process.wait(timeout=10)
                time.sleep(.3)
    finally:
        server.shutdown()


if __name__ == '__main__':
    run()
