# vitrina — panel de Spotify Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sumar a la rotación un panel con el tema que suena en Spotify (tapa, título, artista y avance), que solo existe mientras hay música.

**Architecture:** `vitrina/spotify.py` mantiene abierto un `osascript` con un guion fijo y le pregunta solo cuando el celu pide datos: un único hilo lee y los pedidos esperan hasta 1 s. `GET /api/spotify` da el tema y `GET /api/spotify/cover/<código>` la tapa, que baja la Mac. El celu consulta cada 2 s solo con el panel en pantalla.

**Tech Stack:** Python 3.9 (solo biblioteca estándar), JavaScript para Automatización (`osascript`), HTML/CSS/JS sin build; Chrome sin ventana y `node --check` para verificar.

**Spec:** `docs/superpowers/specs/2026-12-21-vitrina-panel-spotify-design.md` (leerla entera antes de empezar; el diseño visual está en su §5).

## Global Constraints

- **Rama `feat/spotify-panel`.** Sale de `main` si el PR #9 ya está mergeado; si no, de `fix/clean-stop`. Sin push, PR ni merge hasta que pase el Task 7 y el usuario diga que sí.
- **Commits** en inglés, estilo `feat(spotify): …`, sin ninguna atribución.
- Python **3.9.6** (`/usr/bin/python3`), solo biblioteca estándar, `from __future__ import annotations` en archivos nuevos.
- **vitrina nunca abre Spotify ni toca la reproducción.** El guion es constante: no se le inserta ningún dato.
- **Los nombres de temas y artistas no van al log.** En la página, todo lo del server va con `textContent`.
- Valores: espera de un pedido **1 s**, dato viejo **más de 15 s**, consulta del celu **2 s**, tapa hasta **5 MB** (`5 * 1024 * 1024`) y **3 s**, solo `https` y servidor `i.scdn.co`.
- `web/index.html` sin `style=""` ni scripts o estilos en línea (los bloquea la CSP de la demo).
- No se tocan `android/` ni `website/`. Lo temporal va al scratchpad de la sesión (`$S`), nunca al repo.
- Los tests nunca le hablan al Spotify real: así no aparece el diálogo de permiso ni dependen de la música.
- **Suite completa** ("suite" en cada task), por módulos en paralelo. Está en verde si no imprime ningún `FAIL`:

```bash
printf '%s\n' tests/test_*.py | sed 's#/#.#;s#\.py$##' | xargs -P 6 -I{} sh -c '/usr/bin/python3 -m unittest {} >"$0/{}.txt" 2>&1 || echo "FAIL {}"' "$S"
```

## Review Focus

1. **El tema cambia entre las dos preguntas** (`now` dice A, `track` ya dice B): nunca se mezclan datos de los dos. → Task 2, `test_a_song_that_changes_between_the_two_questions`.
2. **Datos incompletos** (archivo propio, podcast, publicidad: sin tapa, artista o duración): el panel se ve igual, sin esa parte. → Task 2, `test_missing_details`, y Task 5, paso 6.
3. **La música se corta con el panel en pantalla, también fijado con `?panel=spotify`:** pasa al siguiente y no queda vacío ni trabado. → Task 5, paso 8.
4. **Pedidos que se multiplican** (`show()` se repite en cada `/api/state`, o hay un toque mientras se prepara el panel). → Task 5, paso 7.
5. **Permiso sin contestar o Spotify colgado:** el reloj y los otros paneles siguen al día. → Task 2, `test_a_stuck_spotify_never_blocks_requests`.

---

## Mapa de archivos

| Archivo | Responsabilidad |
|---|---|
| `vitrina/spotify.py` (nuevo) | El guion, el proceso (`Helper`), la bajada de la tapa y la clase `Spotify` (hilo lector y último dato). |
| `vitrina/net.py` | `fetch` con tamaño máximo. |
| `vitrina/config.py`, `config.example.json`, `vitrina/state.py`, `vitrina/handler.py` | Opción, panel y rutas. |
| `vitrina/app.py` | Conecta todo. |
| `web/index.html`, `web/app.js`, `web/styles.css` | El panel. |
| `README.md`, `README.es.md` | Documentación. |
| `tests/test_spotify.py` (nuevo) y `test_net`, `test_config`, `test_state`, `test_handler`, `test_app` | Pruebas. |

---

### Task 0: Rama y documentos

- [ ] **Step 1:** Crear la rama desde la base que corresponda (ver Global Constraints).
- [ ] **Step 2:** `git add docs/superpowers/specs/2026-12-21-vitrina-panel-spotify-design.md docs/superpowers/plans/2026-12-21-vitrina-panel-spotify.md && git commit -m "docs(spotify): spec and plan for the Spotify panel"`

---

### Task 1: El proceso que lee Spotify y la tapa

**Files:**
- Create: `vitrina/spotify.py`, `tests/test_spotify.py`
- Modify: `vitrina/net.py`, `tests/test_net.py`

**Interfaces (produce):**
- `net.fetch(url, headers=None, timeout=15, limit: int | None = None) -> bytes` — con `limit`, lee a lo sumo `limit + 1` bytes y lanza `ValueError("response too large")` si se pasa.
- En `vitrina/spotify.py`:
  - `class SpotifyError(Exception)`
  - `SCRIPT: str` y `OSASCRIPT = ["/usr/bin/osascript", "-l", "JavaScript", "-e", SCRIPT]`
  - `class Helper: __init__(self, cmd: list[str] = OSASCRIPT)`, `ask(self, order: str) -> dict | None`, `close(self) -> None`. Abre el proceso en el primer `ask` (UTF-8, stderr a `DEVNULL`) y lo reusa. Si murió o contestó algo que no es JSON, lo cierra y lanza `SpotifyError`; el `ask` siguiente abre otro. Un `{"error", "number"}` también lanza `SpotifyError`.
  - `download_cover(url: str, fetch=net.fetch) -> tuple[bytes, str] | None` — los bytes y su tipo MIME; `None` si la dirección o el contenido no valen. Los errores de red suben.

`SCRIPT`, ya probado en esta Mac (sonando, en pausa, app sin instalar, entrada cerrada y server matado de golpe):

```javascript
ObjC.import('Foundation');
const input = $.NSFileHandle.fileHandleWithStandardInput;
const output = $.NSFileHandle.fileHandleWithStandardOutput;
function answer(order) {
  const app = Application('Spotify');
  if (!app.running()) return null;
  const state = app.playerState();
  if (state !== 'playing') return { state };
  const track = app.currentTrack;
  if (order === 'now') return { state, id: track.id(), position: app.playerPosition() };
  return { state, id: track.id(), position: app.playerPosition(), name: track.name(), artist: track.artist(),
           duration: track.duration(), art: track.artworkUrl() };
}
for (;;) {
  const data = input.availableData;
  if (data.length == 0) break;
  const order = $.NSString.alloc.initWithDataEncoding(data, $.NSUTF8StringEncoding).js.trim();
  let reply;
  try { reply = answer(order); } catch (e) { reply = { error: String(e.message || e), number: e.errorNumber || 0 }; }
  output.writeData($(JSON.stringify(reply) + '\n').dataUsingEncoding($.NSUTF8StringEncoding));
}
```

- [ ] **Step 1: Write the failing tests**

```python
# test_net.py — un servidor local que responde 100 bytes
def test_limit(self):
    self.assertEqual(len(fetch(self.url, limit=100)), 100)
    with self.assertRaisesRegex(ValueError, "too large"):
        fetch(self.url, limit=99)

# test_spotify.py
URL = "https://i.scdn.co/image/abc"
JPEG = b"\xff\xd8\xff\xe0" + b"x" * 20
# Habla el mismo protocolo que el guion, sin Spotify.
FAKE = """
import json, os, sys
for order in sys.stdin:
    order = order.strip()
    if order == "die": sys.exit(1)
    if order == "garbage": print("???", flush=True); continue
    if order == "denied": print(json.dumps({"error": "Not authorized", "number": -1743}), flush=True); continue
    if order == "closed": print("null", flush=True); continue
    print(json.dumps({"order": order, "pid": os.getpid(), "name": "Canción ñ 🎵"}, ensure_ascii=False), flush=True)
"""

class HelperTest(unittest.TestCase):
    def setUp(self):
        self.helper = Helper([sys.executable, "-X", "utf8", "-u", "-c", FAKE])
        self.addCleanup(self.helper.close)
    def test_one_process_answers_every_order(self):
        a, b = self.helper.ask("now"), self.helper.ask("track")
        self.assertEqual((a["order"], b["order"], a["name"]), ("now", "track", "Canción ñ 🎵"))
        self.assertEqual(a["pid"], b["pid"])
    def test_spotify_closed(self):
        self.assertIsNone(self.helper.ask("closed"))
    def test_opens_another_one_after_it_dies_or_talks_nonsense(self):
        for bad in ("die", "garbage"):
            before = self.helper.ask("now")["pid"]
            with self.assertRaises(SpotifyError):
                self.helper.ask(bad)
            self.assertNotEqual(self.helper.ask("now")["pid"], before)
    def test_a_missing_permission_says_where_to_give_it(self):
        with self.assertRaisesRegex(SpotifyError, "Privacy & Security > Automation"):
            self.helper.ask("denied")

class ScriptTest(unittest.TestCase):
    def test_only_reads(self):
        for word in ("play(", "pause(", "playpause", "nextTrack", "previousTrack", "activate", "launch", "open("):
            self.assertNotIn(word, SCRIPT)
    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_real_script_ends_when_the_server_goes_away(self):   # sin órdenes no le habla a Spotify
        done = subprocess.run(OSASCRIPT, input="", capture_output=True, text=True, timeout=10)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

class CoverTest(unittest.TestCase):
    def test_images(self):
        for body, kind in ((JPEG, "image/jpeg"), (b"\x89PNG\r\n\x1a\n..", "image/png"), (b"RIFF1234WEBPVP8 ", "image/webp")):
            fetch = mock.Mock(return_value=body)
            self.assertEqual(download_cover(URL, fetch), (body, kind))
            fetch.assert_called_once_with(URL, timeout=3, limit=5 * 1024 * 1024)
    def test_other_addresses_are_never_asked(self):
        fetch = mock.Mock()
        for url in ("", "http://i.scdn.co/a", "https://evil.example/a", "https://i.scdn.co.evil.example/a",
                    "https://i.scdn.co@evil.example/a", "https://i.scdn.co:8443/a", "file:///etc/passwd"):
            self.assertIsNone(download_cover(url, fetch), url)
        fetch.assert_not_called()
    def test_something_else_is_not_a_cover(self):
        self.assertIsNone(download_cover(URL, lambda *a, **k: b"<html>"))
```

- [ ] **Step 2:** `/usr/bin/python3 -m unittest tests.test_spotify tests.test_net` → FAIL (`No module named 'vitrina.spotify'`; `unexpected keyword argument 'limit'`).
- [ ] **Step 3:** Implementar. Para el servidor de la tapa, comparar `urlsplit(url).netloc` entero (descarta puerto y usuario). Mensaje del error -1743: `macOS didn't allow it. Turn it on in System Settings > Privacy & Security > Automation.`
- [ ] **Step 4:** Los dos módulos → PASS; suite → verde.
- [ ] **Step 5:** `git add vitrina/spotify.py vitrina/net.py tests/test_spotify.py tests/test_net.py && git commit -m "feat(spotify): read the Spotify app and download the cover"`

---

### Task 2: El último dato, sin frenar a nadie (`Spotify`)

**Files:**
- Modify: `vitrina/spotify.py`, `tests/test_spotify.py`

**Interfaces:**
- Consumes: `Helper.ask`, `SpotifyError`, `download_cover` (Task 1).
- Produces: `WAIT = 1.0`, `STALE = 15.0` y

```python
class Spotify:
    def __init__(self, ask: Callable[[str], dict | None], download: Callable[[str], tuple[bytes, str] | None],
                 log: Callable[[str], None], clock: Callable[[], float] = time.monotonic) -> None: ...
    def start(self) -> None: ...                       # el hilo lector (daemon); espera hasta que alguien pregunte
    def read(self) -> None: ...                        # una lectura; la llama solo ese hilo (y los tests); nunca lanza
    def now(self, wait: float = WAIT) -> dict | None:  # despierta al lector, espera hasta `wait`; None = no suena nada
    def cover(self, code: str) -> tuple[bytes, str] | None: ...
```

- `now()` devuelve `{"playing": True, "id", "name", "artist", "duration", "position", "cover"}`: segundos, `duration` y `cover` pueden ser `None`, y `cover` es `/api/spotify/cover/` + los primeros 16 caracteres del SHA-256 de la dirección.
- Una sola `threading.Condition`: el pedido marca que quiere un dato, avisa y espera a que termine **una lectura posterior a su llamada**. `read()` llama a `ask` y `download` **sin** tener el candado.

- [ ] **Step 1: Write the failing tests** (`SpotifyTest`; `ask` y `download` son `mock.Mock`, `clock` una lista de un número)

```python
NOW = {"state": "playing", "id": "spotify:track:A", "position": 62.3}
TRACK = dict(NOW, name="Monster", artist="Imagine Dragons", duration=249493, art=URL)
CODE = hashlib.sha256(URL.encode()).hexdigest()[:16]
# setUp: self.answers = {"now": NOW, "track": TRACK}; self.ask = Mock(side_effect=lambda o: self.answers[o]);
#        self.download = Mock(return_value=(JPEG, "image/jpeg")); self.logs = []; self.time = [100.0]

def test_a_song_playing(self):
    self.spotify.read()
    self.assertEqual(self.spotify.now(wait=0), {
        "playing": True, "id": "spotify:track:A", "name": "Monster", "artist": "Imagine Dragons",
        "duration": 249.493, "position": 62.3, "cover": f"/api/spotify/cover/{CODE}"})
    self.assertEqual(self.spotify.cover(CODE), (JPEG, "image/jpeg"))
    self.assertIsNone(self.spotify.cover("0" * 16))
def test_nothing_playing(self):
    for answer in (None, {"state": "paused"}, {"state": "stopped"}):
        self.answers["now"] = NOW; self.spotify.read()
        self.answers["now"] = answer; self.spotify.read()
        self.assertIsNone(self.spotify.now(wait=0))
def test_details_and_cover_are_asked_once_per_song(self):
    for _ in range(3): self.spotify.read()
    self.assertEqual([c.args[0] for c in self.ask.call_args_list], ["now", "track", "now", "now"])
    self.answers = {"now": dict(NOW, id="B"), "track": dict(TRACK, id="B")}   # otro tema, misma tapa
    self.spotify.read()
    self.assertEqual(self.download.call_count, 1)
def test_a_song_that_changes_between_the_two_questions(self):
    self.answers["track"] = dict(TRACK, id="B", name="Next", position=0.1)
    self.spotify.read()
    body = self.spotify.now(wait=0)
    self.assertEqual((body["id"], body["name"], body["position"]), ("B", "Next", 0.1))
def test_missing_details(self):
    self.answers["track"] = dict(TRACK, artist=None, duration=0, art=None)
    self.spotify.read()
    body = self.spotify.now(wait=0)
    self.assertEqual((body["artist"], body["duration"], body["cover"]), ("", None, None))
    self.download.assert_not_called()
def test_a_song_without_a_name_is_not_shown(self):
    self.answers["track"] = dict(TRACK, name="")
    self.spotify.read()
    self.assertIsNone(self.spotify.now(wait=0))
def test_very_long_texts_are_cut(self):
    self.answers["track"] = dict(TRACK, name="x" * 1000)
    self.spotify.read()
    self.assertEqual(len(self.spotify.now(wait=0)["name"]), 300)
def test_position_keeps_going_until_the_end(self):
    self.spotify.read()
    self.time[0] += 2
    self.assertAlmostEqual(self.spotify.now(wait=0)["position"], 64.3)
    self.answers["now"] = dict(NOW, position=249.0); self.spotify.read(); self.time[0] += 5
    self.assertEqual(self.spotify.now(wait=0)["position"], 249.493)
def test_an_old_reading_is_not_shown(self):
    self.spotify.read()
    self.time[0] += 15.1
    self.assertIsNone(self.spotify.now(wait=0))
def test_a_failure_hides_the_panel_and_is_logged_once(self):
    self.spotify.read()
    for error in (SpotifyError("nope"), SpotifyError("nope"), RuntimeError("a bug")):
        self.ask.side_effect = error; self.spotify.read()
        self.assertIsNone(self.spotify.now(wait=0))
    self.assertEqual(self.logs, ["Spotify: nope"])
    self.ask.side_effect = lambda o: self.answers[o]; self.spotify.read()
    self.ask.side_effect = SpotifyError("again"); self.spotify.read()
    self.assertEqual(self.logs, ["Spotify: nope", "Spotify: again"])
def test_a_cover_that_fails_leaves_the_song_without_it(self):
    self.download.side_effect = OSError("offline")
    self.spotify.read(); self.spotify.read()
    self.assertIsNone(self.spotify.now(wait=0)["cover"])
    self.assertEqual(self.download.call_count, 1)            # no insiste hasta que cambie la tapa
    self.assertNotIn("Monster", "".join(self.logs))
def test_nobody_asks_nobody_reads(self):
    self.spotify.start(); time.sleep(0.1)
    self.ask.assert_not_called()
    self.assertEqual(self.spotify.now()["name"], "Monster")   # el primer pedido ya trae el dato
def test_a_stuck_spotify_never_blocks_requests(self):
    release = threading.Event(); self.addCleanup(release.set)
    self.ask.side_effect = lambda order: release.wait(10) and None
    self.spotify.start(); began = time.monotonic()
    for _ in range(3): self.assertIsNone(self.spotify.now(wait=0.05))
    self.assertLess(time.monotonic() - began, 1)
    self.assertEqual(self.ask.call_count, 1)                  # los pedidos no se acumulan
```

- [ ] **Step 2:** `/usr/bin/python3 -m unittest tests.test_spotify` → FAIL (`cannot import name 'Spotify'`).
- [ ] **Step 3:** Implementar. El tema nuevo y su tapa se publican juntos; si `track` ya no dice `playing`, no suena nada; textos con `str(v or "")[:300]`; números solo si son finitos y no negativos, y duración 0 es `None`.
- [ ] **Step 4:** El módulo → PASS, 5 veces seguidas (hay hilos); suite → verde.
- [ ] **Step 5:** `git commit -am "feat(spotify): one reader that never holds a request back"`

---

### Task 3: Opción, estado y rutas

**Files:**
- Modify: `vitrina/config.py`, `config.example.json`, `vitrina/state.py`, `vitrina/handler.py`
- Test: `tests/test_config.py`, `tests/test_state.py`, `tests/test_handler.py`

**Interfaces (produce):**
- `Config.spotify: bool = False`, después de `mac`, también en el ejemplo.
- `build_state`: con `config.spotify` y `store.get("spotify")` verdadero, agrega `"spotify"` entre `mac` y `photos`, y `state["spotify"] = {}`.
- `make_server(..., get_metrics=…, get_spotify: Callable[[], dict | None] = lambda: None, get_cover: Callable[[str], tuple[bytes, str] | None] = lambda code: None)`. `/api/spotify` se comporta igual que `/api/metrics` (`None` → 404, JSON con `no-store`): que compartan el código. `/api/spotify/cover/([0-9a-f]{16})` → 200 con el tipo que devuelve `get_cover`, o 404.

- [ ] **Step 1: Write the failing tests**

```python
# test_config.py
def test_spotify_must_be_boolean(self):
    self.write('{"spotify": "yes"}')
    with self.assertRaisesRegex(ConfigError, '"spotify" must be true or false'):
        load_config(self.path, EXAMPLE)

# test_state.py
def test_spotify_panel_goes_between_the_mac_and_the_photos(self):
    store = full_store(); store.set("mac", {"name": "x"}); store.set("spotify", True)
    s = build_state(store, Config(github_user="x", claude=True, mac=True, spotify=True), "es", "usb", NOW, 2)
    self.assertEqual(s["panels"], ["clock", "github", "claude", "mac", "spotify", "photos"])
    self.assertEqual(s["spotify"], {})
def test_spotify_panel_needs_the_option_and_a_song(self):
    store = Store(); store.set("spotify", True)
    self.assertNotIn("spotify", build_state(store, Config(), "es", "usb", NOW, 0)["panels"])
    store.set("spotify", False)
    self.assertNotIn("spotify", build_state(store, Config(spotify=True), "es", "usb", NOW, 0)["panels"])

# test_handler.py — setUp: self.song = {"playing": False}; get_spotify=lambda: self.song;
#                   get_cover=lambda code: (b"\xff\xd8\xffcover", "image/jpeg") if code == "a" * 16 else None
def test_spotify(self):
    resp, body = self.get("/api/spotify")
    self.assertEqual((resp.status, resp.getheader("Cache-Control"), json.loads(body)), (200, "no-store", {"playing": False}))
def test_spotify_turned_off_is_404(self):
    self.song = None
    self.assertEqual(self.get("/api/spotify")[0].status, 404)
def test_cover(self):
    resp, body = self.get("/api/spotify/cover/" + "a" * 16)
    self.assertEqual((resp.status, resp.getheader("Content-Type"), body), (200, "image/jpeg", b"\xff\xd8\xffcover"))
    for old in ("b" * 16, "a" * 15, "a" * 17, "../secret"):
        self.assertEqual(self.get("/api/spotify/cover/" + old)[0].status, 404, old)
def test_spotify_needs_the_key_and_a_local_host(self):
    for path in ("/api/spotify", "/api/spotify/cover/" + "a" * 16):
        self.assertEqual(self.get(path, key=None)[0].status, 401)
        self.assertEqual(self.get(path, {"Host": "evil.example"})[0].status, 403)
```

- [ ] **Step 2:** `/usr/bin/python3 -m unittest tests.test_config tests.test_state tests.test_handler` → FAIL.
- [ ] **Step 3:** Implementar los cuatro cambios.
- [ ] **Step 4:** Los tres módulos → PASS; suite → verde (la demo del sitio no prende la opción).
- [ ] **Step 5:** `git commit -am "feat(spotify): spotify option, routes and the panel in the rotation"`

---

### Task 4: Conectarlo en `main()`

**Files:**
- Modify: `vitrina/app.py`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `Helper`, `Spotify`, `download_cover` (importados en `vitrina.app`) y `make_server(get_spotify=…, get_cover=…)`.
- Con `cfg.spotify`: fuera de macOS, `log("The Spotify panel only works on macOS.")` y nada más; en macOS, `Spotify(Helper().ask, download_cover, log)`, con `start()` después de tomar el puerto. `get_state` hace `store.set("spotify", spotify.now() is not None)` antes de armar el estado; `get_spotify` devuelve `spotify.now() or {"playing": False}`, o `None` con la opción apagada.

- [ ] **Step 1: Write the failing tests** (con `serve_until_long_sleep`; el pedido con clave de `test_each_keyed_request_keeps_the_mac_panel_reading` pasa a ser un método que devuelve estado y cuerpo, y lo usan los dos)

```python
def test_spotify_panel_outside_macos_is_reported(self):
    with mock.patch("vitrina.app.sys.platform", "linux"), mock.patch("vitrina.app.Helper") as helper:
        code, out, *_ = self.serve_until_long_sleep({"port": self.free_port(), "wifi": False, "spotify": True})
    self.assertEqual(code, 0)
    self.assertIn("The Spotify panel only works on macOS.", out)
    helper.assert_not_called()

@unittest.skipUnless(sys.platform == "darwin", "macOS only")
def test_spotify_is_asked_only_by_requests_with_the_key(self):
    playing = {"state": "playing", "id": "A", "position": 1, "name": "Monster", "artist": "", "duration": 9000, "art": ""}
    helper = mock.Mock(); helper.ask.return_value = playing
    port = self.free_port()
    def during():
        self.assertEqual(self.request(port, "/api/spotify", key="wrong")[0], 401)
        helper.ask.assert_not_called()
        self.assertIn("spotify", json.loads(self.request(port, "/api/state")[1])["panels"])
        self.assertEqual(json.loads(self.request(port, "/api/spotify")[1])["name"], "Monster")
        helper.ask.return_value = {"state": "paused"}
        self.assertEqual(json.loads(self.request(port, "/api/spotify")[1]), {"playing": False})
        self.assertNotIn("spotify", json.loads(self.request(port, "/api/state")[1])["panels"])
    with mock.patch("vitrina.app.Helper", return_value=helper):
        code, out, *_ = self.serve_until_long_sleep({"port": port, "wifi": False, "spotify": True}, during=during)
    self.assertEqual(code, 0)
    self.assertNotIn("Monster", out)
```

- [ ] **Step 2:** `/usr/bin/python3 -m unittest tests.test_app` → FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** El módulo → PASS; suite → verde.
- [ ] **Step 5:** `git commit -am "feat(spotify): read Spotify only when the phone asks"`

---

### Task 5: El panel en el celu (`web/`)

**Files:**
- Modify: `web/index.html`, `web/styles.css`, `web/app.js`

**Interfaces:**
- Consumes: `state.panels`, `GET /api/spotify` y la dirección de `cover` (Task 3).
- Produces: `<section class="panel spotify" id="spotify">` entre `#mac` y `#photos`, con `sp-glow`, `sp-art` (`<img alt="">`), `sp-title`, `sp-artist`, `sp-bar` > `sp-fill`, `sp-times` > `sp-at` y `sp-total`. En `app.js`: `fetchSong()`, `showSong(song)`, `prepareSpotify()`, `startSpotify()`, `stopSpotify()`, `songTick()`.

- [ ] **Step 1:** `index.html`: la sección, sin textos fijos.
- [ ] **Step 2:** `styles.css`: portar `.superpowers/brainstorm/72350-1797889102/content/spotify-b.html` (`cqh`→`vh`, `cqw`→`vw`) con los valores de la spec §5. Sin tapa: clase `nocover` en la sección. Con `body[data-panel="spotify"]`, `.link` y la barra de rotación en blanco al 80 % y al 24 %.
- [ ] **Step 3:** `app.js`, el tema:
  - `showSong(song)`: si cambió `cover`, pone la dirección en las dos imágenes y espera `decode()` **antes** de tocar los textos, así cambia todo junto. Si la tapa falla, usa `nocover`. Achica el título desde 28,3vh de a 2px hasta que entre en dos renglones (mínimo 34px; ahí corta con puntos suspensivos). Esconde el artista vacío y, sin duración, la barra y los tiempos.
  - `songTick()`, en `tickers`: posición recibida + tiempo desde que llegó (`performance.now()`), sin pasar la duración. Formato `1:42`, o `1:02:03` desde una hora.
- [ ] **Step 4:** `app.js`, los pedidos:
  - `prepareSpotify()`: pide con 2 s de límite; `false` si falla o no suena nada; si no, espera `showSong` y devuelve `true`.
  - `startSpotify()` y `stopSpotify()`: como los de métricas, cada 2 s, sin segundo intervalo y sin pedir de nuevo si el anterior no terminó. Se llaman desde `show()`.
  - Si llega `playing: false` en pantalla: `state.panels` sin `spotify` y `setPanels(state.panels)`. Si el pedido falla, no cambia nada.
- [ ] **Step 5:** `app.js`, la rotación. `go()` pasa a saltear cualquier panel que no se pueda preparar, y `setPanels()` sigue con el próximo en vez de volver al reloj:

```javascript
const prepare = { photos: () => photoReady || preparePhoto(), spotify: prepareSpotify };

async function go(id) {
  // A panel with nothing to show skips its turn; the clock always has something. A pinned one is prepared too.
  for (let tries = panels.length; tries > 0 && prepare[id]; tries--) {
    const ok = await prepare[id]();
    if (id === 'photos') photoReady = null;
    if (ok) break;
    id = panels[(panels.indexOf(id) + 1) % panels.length];
  }
  show(id);
}
// in setPanels(list), before replacing `panels`:
const after = panels.slice(panels.indexOf(current) + 1).find((p) => next.includes(p));
// ...and at the end: if (panels.includes(current)) show(current); else go(after || panels[0]);
```

- [ ] **Step 6: Vista previa.** En `$S`, un server chico en Python que sirve `web/`, `/api/state` (con `build_state`), `/api/spotify` y una tapa, y anota los pedidos. Capturas con Chrome sin ventana a 890×396 y `?panel=spotify`: tema normal; título largo con `<b>x</b> & "y" 🎵` (se ve tal cual); tapa blanca; sin tapa, artista ni duración. Comparar con la maqueta. La consola no tiene errores.
- [ ] **Step 7: Conteo.** Siempre sonando, paneles reloj y Spotify, 15 s por panel, `--virtual-time-budget=120000`: entre 24 y 40 pedidos a `/api/spotify`. Con un intervalo filtrado serían 60 o más.
- [ ] **Step 8: Cortes.** El server responde el tema A tres veces, B tres veces y después `playing: false` (y saca el panel de `/api/state`). Con `--dump-dom`: `body` termina con `data-panel` distinto de `spotify` y hay un segmento menos en `#progress`. Repetir con `?panel=spotify`: muestra los otros paneles.
- [ ] **Step 9:** Suite → verde (incluye `node --check web/app.js` y la demo del sitio).
- [ ] **Step 10:** `git commit -am "feat(spotify): the Spotify panel on the phone"`

---

### Task 6: README y prueba en la Mac y el Nokia

**Files:**
- Modify: `README.md`, `README.es.md`

- [ ] **Step 1:** En los dos: el panel en la lista de arriba; la fila `spotify` | `false` después de `mac`; y una sección "The Spotify panel" / "El panel de Spotify" después de la de la Mac, que diga:
  - Apagado de entrada. Muestra lo que suena en la app de Spotify **de esta Mac**, y se oculta en pausa o con Spotify cerrado.
  - macOS pregunta una vez si la terminal puede controlar Spotify. vitrina solo lee: nunca lo abre ni toca la música. Se cambia en Ajustes del Sistema, Privacidad y seguridad, Automatización.
  - Pregunta solo cuando el celu pide datos: cada 2 s con el panel en pantalla.
  - La Mac baja la tapa de los servidores de Spotify; al celu le llegan título, artista, tiempos y tapa.
- [ ] **Step 2:** `git commit -am "docs(spotify): document the Spotify panel"`
- [ ] **Step 3:** `"spotify": true` en el `config.json` local (git lo ignora); `vitrina stop` y `vitrina start`.
- [ ] **Step 4 (con el usuario y el Nokia):** se ve como la maqueta B y las transiciones no se traban (si se traban, spec §10). Probar cambio de tema, pausa, cerrar Spotify (no se tiene que abrir solo) y volver a abrirlo, un podcast, una publicidad (si la cuenta las tiene) y un tema sin tapa.
- [ ] **Step 5: Carga.** `ps -o cputime=` del server y de su `osascript` durante 3 min (dos vueltas completas) con música; repetir con `"spotify": false`. La diferencia, llevada a 10 min, tiene que ser **menor a 2 s**.
- [ ] **Step 6:** `vitrina stop` → `pgrep -fl 'osascript -l JavaScript'` y `pgrep -f server.py` no devuelven nada.

---

### Task 7: Auditoría final (fallas y vulnerabilidades)

- [ ] **Step 1:** Suite en verde y `git diff --stat` contra la base sin archivos fuera del mapa.
- [ ] **Step 2:** Una revisión de toda la rama con superpowers:requesting-code-review, con la spec y este plan.
- [ ] **Step 3:** La skill `security-review` sobre la rama. Además, a mano: el guion no recibe datos; ningún pedido sin clave llega a Spotify; la tapa solo sale de `i.scdn.co` por `https` y con tope; el log no tiene nombres de temas; no quedan procesos.
- [ ] **Step 4:** Cada hallazgo importante, con un test que falla antes del arreglo y su commit `fix(spotify): …`.
- [ ] **Step 5:** Informe al usuario. **Frenar acá:** push, PR y merge solo con su OK.
