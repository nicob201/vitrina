'use strict';
// The PC does the thinking (/api/state arrives ready to paint); this file only paints,
// rotates panels and keeps the clock running even when the PC is gone.

const POLL_MS = 30000;
const POLL_TIMEOUT_MS = 10000;
const FALLBACK_OFFLINE = { es: 'sin conexión', en: 'offline' };
const FADE_MS = 1000; // a bit longer than the .9s fade in styles.css

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const $ = (id) => document.getElementById(id);
const pinned = new URLSearchParams(location.search).get('panel');

let state = null;
let panels = ['clock'];
let current = 'clock';
let timer = null;

const lang = () => (state ? state.lang : navigator.language.slice(0, 2) === 'es' ? 'es' : 'en');
const pad = (n) => String(n).padStart(2, '0');

function t(key, vars = {}) {
  let s = (state && state.strings[key]) || '';
  for (const [k, v] of Object.entries(vars)) s = s.replace(`{${k}}`, v);
  return s;
}

// ---------- data ----------
async function poll() {
  const ctl = new AbortController();
  const timeout = setTimeout(() => ctl.abort(), POLL_TIMEOUT_MS);
  try {
    const res = await fetch('/api/state', { cache: 'no-store', signal: ctl.signal });
    if (!res.ok) throw new Error(res.status);
    state = await res.json();
    setOffline(false);
    render();
  } catch (e) {
    setOffline(true); // keep the last data on screen; the clock keeps going
  } finally {
    clearTimeout(timeout);
  }
}

function setOffline(offline) {
  document.body.classList.toggle('offline', offline);
  const text = offline
    ? (state ? t('offline') : FALLBACK_OFFLINE[lang()])
    : t(state.link === 'usb' ? 'link_usb' : 'link_wifi');
  $('link').textContent = text;
  $('offline-note').textContent = offline ? text : '';
  $('offline-note').className = offline ? 'offline-note link' : 'offline-note';
}

const renderers = {
  clock(s) {
    const w = s.clock.weather;
    $('weather').hidden = !w;
    if (!w) return;
    const icon = ['clear', 'partly_cloudy'].includes(w.condition) ? `${w.condition}-${w.is_day ? 'day' : 'night'}` : w.condition;
    $('weather-icon').setAttribute('href', `#${icon}`);
    $('weather-temp').textContent = `${w.temp}°`;
    $('weather-sky').textContent = `${w.label} · ${w.max}° / ${w.min}°`;
  },
};

renderers.github = (s) => {
  const g = s.github;
  const num = new Intl.NumberFormat(s.lang);
  const month = new Intl.DateTimeFormat(s.lang, { month: 'short' });
  $('gh-title').textContent = t('github_title');
  $('gh-total').textContent = num.format(g.total);
  $('gh-total-label').textContent = t('github_total');
  $('gh-streak').textContent = num.format(g.streak);
  $('gh-streak-label').textContent = t('github_streak');
  $('gh-today').textContent = num.format(g.today);
  $('gh-today-label').textContent = t('github_today');
  $('gh-less').textContent = t('github_less');
  $('gh-more').textContent = t('github_more');
  $('github').style.setProperty('--weeks', g.weeks.length);
  $('gh-months').innerHTML = g.months
    .map((m) => `<span style="grid-column:${m.week + 1}">${month.format(new Date(2000, m.month - 1, 1)).replace('.', '')}</span>`)
    .join('');
  $('gh-grid').innerHTML = g.weeks
    .map((week) => week.map((l) => (l === null ? '<i class="pad"></i>' : `<i class="l${l}"></i>`)).join(''))
    .join('');
};

renderers.claude = (s) => {
  const c = s.claude;
  $('claude-title').textContent = t('claude_title');
  $('claude-session-label').textContent = t('claude_session');
  $('claude-week-label').textContent = t('claude_week');
  for (const [name, w] of [['session', c.session], ['week', c.week]]) {
    $(`claude-${name}`).hidden = !w;
    if (!w) continue;
    $(`claude-${name}-pct`).textContent = w.pct;
    $(`claude-${name}-fill`).style.setProperty('--v', `${Math.min(w.pct, 100)}%`);
  }
  const pace = c.week && c.week.elapsed_pct !== null;
  $('claude-week-pace').hidden = !pace;
  $('claude-week-pace-note').hidden = !pace;
  if (pace) {
    $('claude-week-pace').style.setProperty('--v', `${c.week.elapsed_pct}%`);
    $('claude-week-elapsed').textContent = t('claude_week_elapsed', { pct: c.week.elapsed_pct });
  }
  claudeNotes(new Date());
};

// Reset notes count down on the phone, so they stay right even if the PC goes away.
function claudeNotes(now) {
  const c = state && state.claude;
  if (!c) return;
  if (c.session) {
    const at = c.session.resets_at && new Date(c.session.resets_at);
    $('claude-session-note').textContent = at && at > now ? t('claude_resets_in', { duration: duration(at - now) }) : '';
  }
  if (c.week) {
    const at = c.week.resets_at && new Date(c.week.resets_at);
    $('claude-week-note').textContent = at && at > now
      ? t('claude_resets_on', {
          weekday: new Intl.DateTimeFormat(state.lang, { weekday: 'long' }).format(at),
          time: new Intl.DateTimeFormat(state.lang, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(at),
        })
      : '';
  }
}

function duration(ms) {
  const minutes = Math.ceil(ms / 60000);
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? t('duration_hm', { h, m }) : t('duration_m', { m });
}

// ---------- mac ----------
// The Mac reads and keeps 5 minutes of numbers; the phone asks for them only while this panel is on screen,
// and does all the drawing.
const METRICS_MS = 5000;
const WINDOW_S = 300;
const NET_FLOOR = 1e6; // the network scale never goes below 1 MB/s, so a quiet network doesn't look busy
const GIB = 2 ** 30;   // memory in binary GB (24 GB), disk and network in decimal ones, like macOS
const SVG_NS = 'http://www.w3.org/2000/svg';
const DASH = '–';
let metricsTimer = null;
let lastMetrics = null;

renderers.mac = (s) => {
  $('mac-name').textContent = s.mac.name;
  $('mac-window').textContent = t('mac_window');
  for (const k of ['cpu', 'gpu', 'ram', 'net', 'disk', 'battery']) $(`mac-${k}-label`).textContent = t(`mac_${k}`);
};

// The charts are drawn in pixels: draw again when one changes size (fonts arriving, a card hiding).
const sparkSizes = new ResizeObserver(() => lastMetrics && drawMac(lastMetrics));
for (const k of ['cpu', 'gpu', 'ram', 'net']) sparkSizes.observe($(`mac-${k}-spark`));

function startMetrics() {
  if (metricsTimer) return; // show('mac') runs again on every /api/state: never a second timer
  fetchMetrics();
  metricsTimer = setInterval(fetchMetrics, METRICS_MS);
}

function stopMetrics() {
  clearInterval(metricsTimer);
  metricsTimer = null;
}

async function fetchMetrics() {
  const ctl = new AbortController();
  const timeout = setTimeout(() => ctl.abort(), POLL_TIMEOUT_MS);
  try {
    const res = await fetch('/api/metrics', { cache: 'no-store', signal: ctl.signal });
    if (!res.ok) throw new Error(res.status);
    lastMetrics = await res.json();
    drawMac(lastMetrics);
  } catch (e) {
    // keep the last drawing, like the rest of the page
  } finally {
    clearTimeout(timeout);
  }
}

const fmt = (digits) => new Intl.NumberFormat(lang(), { minimumFractionDigits: digits, maximumFractionDigits: digits });

function rateParts(bytesPerSecond) {
  if (bytesPerSecond === null) return [DASH, ''];
  const kb = Math.round(bytesPerSecond / 1000); // switch units after rounding: never "1000 KB/s"
  return kb < 1000 ? [fmt(0).format(kb), 'KB/s'] : [fmt(1).format(bytesPerSecond / 1e6), 'MB/s'];
}

function drawMac(m) {
  const samples = m.samples || [];
  const latest = (key) => {
    for (let i = samples.length - 1; i >= 0; i--) if (samples[i][key] != null) return samples[i][key];
    return null;
  };
  const whole = (v) => (v === null ? DASH : fmt(0).format(v));
  const cpu = latest('cpu');
  const gpu = latest('gpu');
  const ram = latest('ram');
  const down = latest('down');
  const up = latest('up');

  $('mac-cpu-value').textContent = whole(cpu);
  $('mac-gpu').hidden = gpu === null; // a Mac that doesn't report it
  $('mac-gpu-value').textContent = whole(gpu);
  $('mac-ram-value').textContent = whole(ram === null ? null : (ram / m.ram_total) * 100);
  $('mac-ram-of').textContent = ram === null ? '' : `${fmt(1).format(ram / GIB)} / ${fmt(0).format(m.ram_total / GIB)} GB`;
  const [downValue, downUnit] = rateParts(down);
  $('mac-down-value').textContent = downValue;
  $('mac-down-unit').textContent = downUnit;
  $('mac-up').textContent = rateParts(up).join(' ').trim();

  const end = samples.length ? samples[samples.length - 1].t : 0;
  spark($('mac-cpu-spark'), samples, [{ key: 'cpu', area: true }], 100, end);
  spark($('mac-gpu-spark'), samples, [{ key: 'gpu', area: true }], 100, end);
  spark($('mac-ram-spark'), samples, [{ key: 'ram', area: true }], m.ram_total, end);
  const peak = Math.max(NET_FLOOR, ...samples.map((s) => Math.max(s.down || 0, s.up || 0)));
  spark($('mac-net-spark'), samples, [{ key: 'up', color: '--up' }, { key: 'down', area: true }], peak * 1.1, end);

  $('mac-disk').hidden = !m.disk;
  if (m.disk) {
    const gb = (bytes) => `${fmt(0).format(bytes / 1e9)} GB`;
    $('mac-disk-free').textContent = t('mac_disk_free', { free: gb(m.disk.free) });
    $('mac-disk-of').textContent = t('mac_disk_of', { total: gb(m.disk.total) });
    $('mac-disk-fill').style.setProperty('--v', `${((m.disk.total - m.disk.free) / m.disk.total) * 100}%`);
  }
  $('mac-battery').hidden = !m.battery;
  if (m.battery) {
    const states = { ac: 'mac_ac', charging: 'mac_charging', battery: 'mac_on_battery' };
    $('mac-battery-value').textContent = new Intl.NumberFormat(lang(), { style: 'percent' }).format(m.battery.pct / 100);
    $('mac-battery-state').textContent = t(states[m.battery.state] || 'mac_ac');
    $('mac-battery-fill').style.setProperty('--v', `${Math.min(m.battery.pct, 100)}%`);
  }
}

// One reading's line over the last WINDOW_S seconds, ending at the newest sample (the Mac's clock, so the
// phone's own clock doesn't matter). A null breaks the line instead of bridging the gap.
function spark(svg, samples, lines, max, end) {
  svg.textContent = '';
  const w = svg.clientWidth;
  const h = svg.clientHeight;
  if (!w || !h || !samples.length || !(max > 0)) return;
  svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
  const style = getComputedStyle(svg.parentNode);
  const ring = style.getPropertyValue('--card').trim();
  const x = (time) => ((time - (end - WINDOW_S)) / WINDOW_S) * (w - 14); // room on the right for the end dot
  const y = (v) => h - 2 - Math.min(v / max, 1) * (h - 10);
  const add = (tag, attrs) => {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    svg.appendChild(el);
  };
  for (const { key, color = '--c', area = false } of lines) {
    const ink = style.getPropertyValue(color).trim();
    const runs = [[]];
    for (const s of samples) {
      if (s[key] == null) {
        if (runs[runs.length - 1].length) runs.push([]);
      } else {
        runs[runs.length - 1].push([x(s.t), y(s[key])]);
      }
    }
    for (const run of runs) {
      if (!run.length) continue;
      const d = 'M' + run.map(([a, b]) => `${a.toFixed(1)},${b.toFixed(1)}`).join('L');
      if (area) add('path', { d: `${d}L${run[run.length - 1][0].toFixed(1)},${h}L${run[0][0].toFixed(1)},${h}Z`, fill: ink, 'fill-opacity': 0.16 });
      add('path', { d, fill: 'none', stroke: ink, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' });
    }
    const last = runs.filter((r) => r.length).pop();
    if (last) {
      const [cx, cy] = last[last.length - 1];
      add('circle', { cx: cx.toFixed(1), cy: cy.toFixed(1), r: 4, fill: ink, stroke: ring, 'stroke-width': 2 });
    }
  }
}

// ---------- spotify ----------
// The Mac asks Spotify only when the phone asks: every 2 s, and only while this panel is on screen.
const SONG_MS = 2000;
const SONG_LIMIT_MS = 2000; // for the song and for its cover: a slow answer must not hold the rotation up
const TITLE_MAX_VH = 28.3;
const TITLE_ROOM_VH = 37.9; // what the artist, the bar and the times leave free
const TITLE_MIN_PX = 34;
let songTimer = null;
let songBusy = false;
let song = null; // the one on screen
let songAt = 0;  // when its position arrived

async function fetchSong() {
  const ctl = new AbortController();
  const timeout = setTimeout(() => ctl.abort(), SONG_LIMIT_MS);
  try {
    const res = await fetch('/api/spotify', { cache: 'no-store', signal: ctl.signal });
    if (!res.ok) throw new Error(res.status);
    return await res.json();
  } finally {
    clearTimeout(timeout);
  }
}

// Everything changes together, once the new cover is decoded.
async function showSong(next) {
  const arrived = performance.now();
  // A cover that failed is tried again with the next song: a whole album shares its address.
  const same = song && next.cover === song.cover && (song.covered || next.id === song.id);
  next.covered = same ? song.covered : await loadCover(next.cover);
  const renamed = !song || next.name !== song.name || next.covered !== song.covered;
  song = next;
  songAt = arrived;
  $('spotify').classList.toggle('nocover', !song.covered);
  $('sp-artist').textContent = song.artist;
  $('sp-artist').hidden = !song.artist;
  $('sp-bar').hidden = $('sp-times').hidden = song.duration === null;
  if (renamed) {
    $('sp-title').textContent = song.name;
    fitTitle();
  }
  songTick();
}

async function loadCover(url) {
  if (!url) return false;
  const images = [$('sp-glow'), $('sp-art')];
  for (const img of images) img.src = url;
  const late = wait(SONG_LIMIT_MS).then(() => { throw new Error('cover too slow'); });
  try {
    await Promise.race([Promise.all(images.map((img) => img.decode())), late]);
    return true;
  } catch (e) {
    return false; // the panel has a design without it
  }
}

// The biggest size that fits in two lines; at the smallest one, the rest is cut with an ellipsis.
function fitTitle() {
  const title = $('sp-title');
  const vh = window.innerHeight / 100;
  title.classList.remove('clip'); // it hides the lines we need to count
  for (let size = Math.round(TITLE_MAX_VH * vh); ; size -= 2) {
    title.style.fontSize = `${Math.max(size, TITLE_MIN_PX)}px`;
    if (size <= TITLE_MIN_PX) break;
    const height = title.offsetHeight - size * 0.12; // without the padding for descenders
    if (height <= Math.min(TITLE_ROOM_VH * vh, size * 0.95 * 2 + 1) && title.scrollWidth <= title.clientWidth) break;
  }
  title.classList.add('clip');
}
window.addEventListener('resize', fitTitle);
document.fonts.addEventListener('loadingdone', fitTitle); // measured with another font, it wouldn't fit

function songTime(seconds) {
  const s = Math.floor(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor(s / 60) % 60;
  return h ? `${h}:${pad(m)}:${pad(s % 60)}` : `${m}:${pad(s % 60)}`;
}

// The phone moves the bar between answers.
function songTick() {
  if (!song || song.duration === null) return;
  const at = Math.min(song.position + (performance.now() - songAt) / 1000, song.duration);
  $('sp-at').textContent = songTime(at);
  $('sp-total').textContent = songTime(song.duration);
  $('sp-fill').style.setProperty('--v', `${(at / song.duration) * 100}%`);
}

async function prepareSpotify() {
  try {
    const next = await fetchSong();
    if (!next.playing) return false;
    await showSong(next);
    return true;
  } catch (e) {
    return false; // it skips its turn
  }
}

function startSpotify() {
  if (songTimer) return; // show('spotify') runs again on every /api/state: never a second timer
  songTimer = setInterval(pollSong, SONG_MS);
}

function stopSpotify() {
  clearInterval(songTimer);
  songTimer = null;
}

async function pollSong() {
  if (songBusy) return;
  songBusy = true;
  try {
    const next = await fetchSong();
    if (current !== 'spotify') return;
    if (next.playing) {
      await showSong(next);
    } else {
      state.panels = state.panels.filter((p) => p !== 'spotify'); // the next /api/state brings it back
      setPanels(state.panels);
    }
  } catch (e) {
    // keep the last song on screen, like the rest of the page
  } finally {
    songBusy = false;
  }
}

// ---------- photos ----------
let photoIndex = -1;
let photoReady = null;

// Decode the next photo before its panel shows, so it fades in whole.
async function preparePhoto() {
  const list = (state && state.photos) || [];
  if (!list.length) return false;
  photoIndex = (photoIndex + 1) % list.length;
  // Decode the very <img> elements that get shown; a separate Image() would be decoded twice.
  const main = $('photo-main');
  const back = $('photo-back');
  main.src = back.src = list[photoIndex];
  try {
    await main.decode();
    const portrait = main.naturalHeight > main.naturalWidth;
    $('photos').classList.toggle('portrait', portrait);
    if (portrait) await back.decode();
  } catch (e) {
    return false;
  }
  return true;
}

function render() {
  document.documentElement.lang = state.lang;
  for (const id of state.panels) if (renderers[id]) renderers[id](state);
  setPanels(state.panels);
  tick();
}

// ---------- rotation ----------
// Panels that need something ready before they show; false: nothing to show.
const prepare = { photos: () => photoReady || preparePhoto(), spotify: prepareSpotify };
let turn = 0; // every change of panel; one still being prepared gives way to a newer one

function setPanels(list) {
  const next = pinned && list.includes(pinned) ? [pinned] : list;
  if (next.join() === panels.join()) return;
  const after = panels.slice(panels.indexOf(current) + 1).find((p) => next.includes(p));
  panels = next;
  $('progress').innerHTML = panels.length > 1 ? panels.map(() => '<span><i></i></span>').join('') : '';
  // Staying on the same panel must not reload it (a photo on screen would jump).
  if (panels.includes(current)) show(current);
  else go(after || panels[0]);
}

async function go(id) {
  const mine = ++turn;
  // A panel with nothing to show skips its turn; the clock always has something. A pinned one is prepared too.
  for (let tries = panels.length; tries > 0 && prepare[id]; tries--) {
    const ok = await prepare[id]();
    if (mine !== turn) return;
    if (id === 'photos') photoReady = null;
    if (ok) break;
    id = panels[(panels.indexOf(id) + 1) % panels.length];
  }
  show(id);
}

function show(id) {
  turn++;
  current = id;
  if (id === 'mac') startMetrics();
  else stopMetrics();
  if (id === 'spotify') startSpotify();
  else stopSpotify();
  for (const p of document.querySelectorAll('.panel')) p.classList.toggle('on', p.id === id);
  document.body.dataset.panel = id;
  const k = panels.indexOf(id);
  [...$('progress').children].forEach((s, i) => {
    s.className = i < k ? 'done' : '';
    if (i === k) { void s.offsetWidth; s.className = 'run'; }
  });
  clearTimeout(timer);
  document.documentElement.style.setProperty('--dwell', dwell() + 'ms');
  if (panels.length > 1) {
    const following = panels[(k + 1) % panels.length];
    // Swap the photo only after the photos panel has finished fading out.
    if (following === 'photos' && id !== 'photos') photoReady = wait(FADE_MS).then(preparePhoto);
    timer = setTimeout(next, dwell());
  }
}

function dwell() {
  return (state ? state.seconds_per_panel : 15) * 1000;
}

function next() {
  go(panels[(panels.indexOf(current) + 1) % panels.length]);
}

// ---------- clock ----------
const tickers = [claudeNotes, songTick];

function tick() {
  const d = new Date();
  $('hh').textContent = pad(d.getHours());
  $('mm').textContent = pad(d.getMinutes());
  $('corner-time').textContent = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  $('wd').textContent = new Intl.DateTimeFormat(lang(), { weekday: 'long' }).format(d);
  $('dm').textContent = new Intl.DateTimeFormat(lang(), { day: 'numeric', month: 'long' }).format(d);
  for (const f of tickers) f(d);
}

// ---------- start ----------
// The icon sprite goes inline: <use> pointing at another file didn't render reliably.
fetch('weather-icons.svg')
  .then((r) => r.text())
  .then((svg) => document.body.insertAdjacentHTML('afterbegin', svg))
  .catch(() => {});
tick();
setInterval(tick, 1000);
poll();
setInterval(poll, POLL_MS);

// Tap: next panel. The app keeps the page full screen and turns the screen on and off.
document.addEventListener('click', () => {
  if (panels.length > 1) next();
});
