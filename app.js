'use strict';

(() => {
  const $ = selector => document.querySelector(selector);
  const songs = Array.isArray(window.SONGBOOK_DATA) ? window.SONGBOOK_DATA : [];
  const collections = new Map();
  const layers = ['original', 'pronunciation', 'translation'];
  const storageKey = 'han-sojeol-reader-v2';
  let preferences = {};
  try { preferences = JSON.parse(localStorage.getItem(storageKey) || '{}') || {}; } catch { /* Reading also works without storage. */ }
  let size = Number.isFinite(preferences.size) ? Math.max(12, Math.min(28, preferences.size)) : 16;
  let showParts = preferences.showParts !== false;
  let showCalls = preferences.showCalls === true;
  let callLayout = preferences.callLayout === 'below' ? 'below' : 'reading';
  const visible = Object.fromEntries(layers.map(layer => [layer, preferences.visible?.[layer] !== false]));
  if (!Object.values(visible).some(Boolean)) layers.forEach(layer => { visible[layer] = true; });
  let currentId;

  function savePreferences() {
    try { localStorage.setItem(storageKey, JSON.stringify({size, visible, showParts, showCalls, callLayout, currentId})); } catch { /* Optional device preferences. */ }
  }

  function updateView() {
    document.documentElement.style.setProperty('--lyric-size', `${size}px`);
    $('#font-size').textContent = `${size}px`;
    $('#smaller').disabled = size <= 12;
    $('#larger').disabled = size >= 28;
    $('#part-toggle').checked = showParts;
    $('#lyrics').classList.toggle('show-parts', showParts);
    $('#call-toggle').checked = showCalls;
    $('#call-layout').hidden = !visible.pronunciation || $('#call-jump').hidden;
    $(`[name="call-layout"][value="${callLayout}"]`).checked = true;
    $('#call-details').hidden = !showCalls || $('#call-view').hidden;
    for (const layer of layers) {
      $(`[data-layer="${layer}"]`).checked = visible[layer];
      $('#lyrics').classList.toggle(`hide-${layer}`, !visible[layer]);
    }
  }

  function hashSong() {
    try {
      const id = decodeURIComponent(location.hash.slice(1));
      return songs.find(song => song.id === id);
    } catch { return undefined; }
  }

  function populatePicker(tracks) {
    const picker = $('#song-select');
    picker.replaceChildren();
    const groups = new Map();
    for (const song of tracks) {
      if (!groups.has(song.albumId)) {
        const group = document.createElement('optgroup');
        group.label = song.albumName;
        groups.set(song.albumId, group);
        picker.append(group);
      }
      const group = groups.get(song.albumId);
      const number = String(song.trackNumber).padStart(2, '0');
      group.append(new Option(`${number}. ${song.title} — ${song.vocal}`, song.id));
      for (const pending of song.unreleased || []) {
        const option = new Option(`${String(pending).padStart(2, '0')}. 미공개`, '');
        option.disabled = true;
        group.append(option);
      }
    }
  }

  function span(className, text) {
    const node = document.createElement('span');
    node.className = className;
    node.textContent = text;
    return node;
  }

  function singerName(idol) {
    const name = span('singer', idol.name);
    name.title = idol.ja;
    name.style.setProperty('--swatch', idol.color);
    name.style.setProperty('--part-ink', idol.ink);
    return name;
  }

  function partLabel(part, members) {
    const label = document.createElement('div');
    label.className = 'part-label';
    part.voices.forEach((voice, index) => {
      if (index) label.append(span('handoff', '→'));
      if (voice === 'unknown') {
        label.append(span('unassigned', '미확인'));
      } else if (voice === 'all') {
        const group = span('ensemble', '');
        for (const idol of Object.values(members)) {
          const dot = span('dot', '');
          dot.style.setProperty('--swatch', idol.color);
          group.append(dot);
        }
        group.append('전원');
        label.append(group);
      } else {
        for (const id of voice.split('+')) label.append(singerName(members[id]));
      }
    });
    if (part.status) label.append(span('part-status', part.status === 'estimate' ? '청취 추정' : '자료 간 차이'));
    return label;
  }

  function partDetails(open) {
    $('#part-info').setAttribute('aria-expanded', String(open));
    $('#part-details').hidden = !open;
  }

  function renderPartInfo(song) {
    const parts = song.parts;
    const rows = Object.values(parts?.lines || {});
    partDetails(false);
    $('#part-view').hidden = !rows.length;
    $('#part-unavailable').hidden = !parts || rows.length > 0;
    $('#part-links').replaceChildren();
    $('#part-members').replaceChildren();
    if (!rows.length) return;
    const total = song.stanzas.reduce((count, stanza) => count + stanza.lines.length, 0);
    $('#part-count').textContent = `${rows.length}/${total}줄`;
    $('#part-members').append(...Object.values(parts.members).map(singerName));
    const note = ['수록된 가사에서 한 구절 이상 배정한 줄을 셌습니다.'];
    if (parts.unitParts) note.push('유닛별 색상입니다. 참고 글에서 구분하지 않은 구절은 미확인으로 표시합니다.');
    if (rows.some(row => row.status !== 'estimate')) note.push('팬 자료를 참고한 비공식 구분입니다.');
    if (rows.some(row => row.status === 'estimate')) note.push('‘청취 추정’은 음원과 뮤직비디오를 참고해 추정한 파트입니다.');
    if (rows.some(row => row.status === 'disputed')) note.push('‘자료 간 차이’는 참고 자료의 배정이 서로 다른 부분입니다.');
    $('#part-note').textContent = note.join(' ');
    const links = parts.unitParts ? parts.sources : {...parts.sources, '아이돌 색상표': parts.colorSource};
    for (const [title, href] of Object.entries(links)) {
      const link = document.createElement('a');
      link.href = href;
      link.textContent = title;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      $('#part-links').append(link);
    }
  }

  function renderCallInfo(calls) {
    $('#call-view').hidden = !calls;
    $('#call-note').textContent = calls?.note || '';
    $('#call-jump').hidden = !calls || !Object.keys(calls.lines).length;
    const kinds = new Set(Object.values(calls?.lines || {}).flat().map(cue => cue.optional ? '선택 콜' : cue.kind));
    $('#call-key').replaceChildren(...Array.from(kinds, kind => {
      const label = span('call-key-item', {박수: '짝 박수', 스냅: '딱 스냅'}[kind] || kind);
      label.dataset.kind = kind;
      return label;
    }));
    $('#call-korean').hidden = !calls?.koreanUrl;
    if (calls?.koreanUrl) $('#call-korean').href = calls.koreanUrl;
    else $('#call-korean').removeAttribute('href');
    if (calls) $('#call-source').href = calls.url;
    else $('#call-source').removeAttribute('href');
  }

  function callLabel(cue, reading) {
    const label = span('call-cue', reading ?? cue.text);
    label.dataset.kind = cue.optional ? '선택 콜' : cue.kind;
    label.title = `${label.dataset.kind} · ${cue.text}`;
    label.setAttribute('aria-label', label.title);
    if (reading !== undefined) label.classList.add('call-vocal');
    return label;
  }

  function callRun(cues, sequence = false) {
    const run = span('call-run', '');
    run.lang = 'ko';
    for (const cue of cues) {
      if (!run.lastChild || (sequence && !cue.stack)) run.append(span('call-stack', ''));
      run.lastChild.append(callLabel(cue));
    }
    return run;
  }

  function callSection(name, cues) {
    const section = document.createElement('div');
    section.className = 'call-section';
    section.append(span('section-name', name), callRun(cues, true));
    return section;
  }

  // Keep the response in the same inline grid as the word, even across a line wrap.
  function fillPhrase(parent, chars, from, to, points) {
    let cursor = from;
    for (const [index, {start, end, side, cues, vocal}] of points.entries()) {
      if (start < from || start >= to) continue;
      let left = start;
      let right = Math.min(end, to);
      if (side === 'after') {
        // A trailing response stays with the preceding word, including punctuation.
        const prior = chars.slice(cursor, right).join('');
        const suffix = prior.match(/(?:[A-Za-z0-9']+|[가-힣]+|[^\s]{1,3})[^\p{L}\p{N}]*$/u);
        if (suffix) left = right - Array.from(suffix[0]).length;
      } else if (!vocal) {
        // Include neighbouring syllables so a wide call does not separate a word.
        let limit = Math.min(to, points[index+1]?.start ?? to);
        if (chars[limit-1] === '(') limit--;
        const width = Math.max(...cues.map(cue => Array.from(cue.text.trim()).length));
        const extent = side ? 3 : Math.min(width, /[가-힣]/.test(chars[start]) ? 10 : 8);
        right = Math.min(limit, Math.max(right, start + extent));
        while (right < limit && /[a-z]/i.test(chars[right-1]) && /[a-z]/i.test(chars[right])) right++;
        while (right < limit && right - start < 10 && /[가-힣]/.test(chars[right-1]) && /[가-힣]/.test(chars[right])) right++;
        if (right < limit && chars[right] === ')') right++;
      }
      const open = !side && left > cursor && chars[left-1] === '(';
      parent.append(chars.slice(cursor, open ? left-1 : left).join(''));
      const spot = span('call-spot', '');
      if (open) spot.append(span('call-open', '('));
      if (side) spot.dataset.side = side;
      const word = span('call-word', '');
      const reading = chars.slice(left, right).join('');
      if (vocal) {
        const label = callLabel(vocal, reading);
        const previous = points[index-1], next = points[index+1];
        const connected = (a, b) => a?.vocal && b?.vocal && a.vocal.optional === b.vocal.optional &&
          !chars.slice(a.end, b.start).join('').trim();
        if (!open && !connected(previous, points[index])) label.classList.add('call-start');
        if (right < to && chars[right] === ')') {
          word.append(label, ')');
          right++;
        } else {
          if (!connected(points[index], next)) label.classList.add('call-end');
          word.append(label);
        }
        spot.classList.add('with-vocal');
        spot.dataset.kind = label.dataset.kind;
      } else word.textContent = reading;
      spot.append(word);
      if (cues.length) spot.append(callRun(cues, !!side));
      parent.append(spot);
      cursor = right;
    }
    parent.append(chars.slice(cursor, to).join(''));
  }

  function callPoints(cues, layerIndex, length, highlight) {
    const points = new Map();
    for (const cue of cues) {
      let [start, end] = Array.isArray(cue.at) ? cue.at[layerIndex] : [0, 0];
      let side = '';
      if (cue.at === '직전') side = 'before';
      if (cue.at === '직후' || (start === end && start > 0)) {
        side = 'after';
        end = cue.at === '직후' ? length : start;
        start = end - 1;
      }
      const key = side + start;
      if (!points.has(key)) points.set(key, {start, end, side, cues: []});
      const point = points.get(key);
      if (highlight && cue.vocalLength) {
        point.vocal = cue;
        point.end = start + cue.vocalLength;
      } else point.cues.push(cue);
    }
    return [...points.values()].sort((a, b) => a.start - b.start);
  }

  function renderText(text, layer, part, members, cues) {
    const node = document.createElement('p');
    node.className = `lyric-text ${layer}`;
    node.lang = layer === 'original' ? 'ja' : 'ko';
    if (!part?.cuts && !cues.length) {
      node.textContent = text;
      return node;
    }
    const chars = Array.from(text);
    const layerIndex = layers.indexOf(layer);
    const points = callPoints(cues, layerIndex, chars.length, layer === 'pronunciation' && callLayout === 'reading');
    if (!part?.cuts) {
      fillPhrase(node, chars, 0, chars.length, points);
      return node;
    }
    let start = 0;
    part.voices.forEach((voice, index) => {
      const end = part.cuts[index]?.[layerIndex] ?? chars.length;
      const phrase = span('phrase', '');
      fillPhrase(phrase, chars, start, end, points);
      if (members[voice]) phrase.style.setProperty('--part-ink', members[voice].ink);
      node.append(phrase);
      start = end;
    });
    return node;
  }

  function renderSong(id, moveToTop = false) {
    const song = songs.find(item => item.id === id);
    if (!song) return;
    const {tracks, link} = collections.get(song.series);
    const index = tracks.indexOf(song);
    if (!link.hasAttribute('aria-current')) {
      for (const item of collections.values()) item.link.removeAttribute('aria-current');
      link.setAttribute('aria-current', 'true');
      populatePicker(tracks);
    }
    link.href = `#${id}`;
    currentId = id;
    $('#song-select').value = id;
    $('#song-title').textContent = song.title;
    const vocal = $('#song-vocal');
    vocal.replaceChildren();
    song.vocal.split('・').forEach((name, index) => {
      if (index) vocal.append('・', document.createElement('wbr'));
      vocal.append(name);
    });
    $('#series-name').textContent = song.series;
    const group = [song.vocal, song.series].includes(song.albumName) ? '' : ` · ${song.albumName}`;
    $('#song-album').textContent = `${song.series}${group} · ${String(song.trackNumber).padStart(2, '0')}`;
    $('#song-position').textContent = `${index + 1} / ${tracks.length}`;
    $('#song-source').hidden = !song.source;
    if (song.source) {
      $('#song-source span').textContent = song.source.description;
      $('#primary-source').textContent = song.source.label;
      $('#primary-source').href = song.source.url;
    }
    const wiki = $('#wiki-source');
    wiki.hidden = !song.source?.wikiUrl;
    if (wiki.hidden) wiki.removeAttribute('href');
    else wiki.href = song.source.wikiUrl;
    document.title = `${song.title} · 한 소절`;
    renderPartInfo(song);
    renderCallInfo(song.calls);
    updateView();
    renderLyrics(song);
    for (const [selector, target] of [['#previous-song', tracks[index - 1]], ['#next-song', tracks[index + 1]]]) {
      const link = $(selector);
      link.hidden = !target;
      if (target) { link.href = `#${target.id}`; link.title = target.title; }
      else { link.removeAttribute('href'); link.removeAttribute('title'); }
    }
    $('#status').textContent = `${song.title}, ${song.vocal}`;
    savePreferences();
    if (moveToTop) window.scrollTo({top: 0, behavior: 'instant'});
  }

  function renderLyrics(song) {
    const reading = showCalls && !$('#call-layout').hidden && callLayout === 'reading';
    const callLayer = reading ? 'pronunciation' : layers.find(layer => visible[layer]);
    const order = reading ? ['original', 'translation', 'pronunciation'] : layers;
    $('#lyrics').classList.toggle('reading-guide', reading);
    const parts = song.parts;
    const hasParts = parts && Object.keys(parts.lines).length > 0;
    const fragment = document.createDocumentFragment();
    for (const stanza of song.stanzas) {
      const block = document.createElement('div');
      block.className = 'stanza';
      let lastPart;
      for (const line of stanza.lines) {
        const group = document.createElement('div');
        group.className = 'lyric-line';
        const part = parts?.lines[line.number];
        if (hasParts) {
          const current = part || {voices: ['unknown']};
          const identity = current.voices.join('>') + (current.status || '');
          if (identity !== lastPart || current.cuts) group.append(partLabel(current, parts.members));
          lastPart = identity;
          const solo = !current.cuts && parts.members[current.voices[0]];
          if (solo) group.style.setProperty('--part-ink', solo.ink);
        }
        const cues = showCalls ? song.calls?.lines[line.number] ?? [] : [];
        const inline = cues.filter(c => Array.isArray(c.at) || c.at === '직전' || c.at === '직후');
        for (const layer of order) {
          group.append(renderText(line[layer], layer, part, parts?.members, layer === callLayer ? inline : []));
        }
        for (const name of ['전주', '간주', '후주']) {
          const section = cues.filter(cue => cue.at === name);
          if (section.length) group.insertBefore(callSection(name, section), name === '전주' ? group.firstChild : null);
        }
        block.append(group);
      }
      fragment.append(block);
    }
    $('#lyrics').replaceChildren(fragment);
  }

  if (!songs.length) { $('#load-error').hidden = false; return; }
  for (const song of songs) {
    if (!collections.has(song.series)) {
      const link = document.createElement('a');
      link.textContent = song.series;
      link.href = `#${song.id}`;
      $('#series-picker').append(link);
      collections.set(song.series, {link, tracks: []});
    }
    collections.get(song.series).tracks.push(song);
  }
  $('#song-select').disabled = false;
  $('#part-toggle').addEventListener('change', event => {
    showParts = event.target.checked;
    updateView();
    savePreferences();
  });
  $('#part-info').addEventListener('click', () => partDetails($('#part-details').hidden));
  $('#call-layout').addEventListener('change', event => {
    callLayout = event.target.value;
    renderLyrics(songs.find(song => song.id === currentId));
    savePreferences();
  });
  $('#call-toggle').addEventListener('change', event => {
    showCalls = event.target.checked;
    updateView();
    renderLyrics(songs.find(song => song.id === currentId));
    savePreferences();
  });
  $('#call-jump').addEventListener('click', () => {
    const line = $('#lyrics .call-cue')?.closest('.lyric-line');
    if (!line) return;
    line.tabIndex = -1;
    line.focus({preventScroll: true});
    line.scrollIntoView({block: 'center'});
  });
  $('#song-select').addEventListener('change', event => { location.hash = event.target.value; });
  window.addEventListener('hashchange', () => {
    const song = hashSong();
    if (song) renderSong(song.id, true);
  });
  for (const layer of layers) {
    $(`[data-layer="${layer}"]`).addEventListener('change', event => {
      if (!event.target.checked && Object.values(visible).filter(Boolean).length === 1) {
        event.target.checked = true;
        $('#status').textContent = '최소 한 가지 가사는 표시해 주세요.';
        return;
      }
      visible[layer] = event.target.checked;
      updateView();
      if (showCalls) renderLyrics(songs.find(song => song.id === currentId));
      savePreferences();
    });
  }
  $('#smaller').addEventListener('click', () => { size = Math.max(12, size - 1); updateView(); savePreferences(); });
  $('#larger').addEventListener('click', () => { size = Math.min(28, size + 1); updateView(); savePreferences(); });
  $('#back-to-top').addEventListener('click', event => { event.preventDefault(); window.scrollTo({top: 0, behavior: 'instant'}); });
  const initial = hashSong() || songs.find(song => song.id === preferences.currentId) || songs[0];
  renderSong(initial.id);
  try { history.replaceState(null, '', `#${initial.id}`); } catch { /* File viewers may restrict history changes. */ }
})();
