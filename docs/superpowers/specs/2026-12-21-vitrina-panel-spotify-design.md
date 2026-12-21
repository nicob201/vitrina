# vitrina — el panel de Spotify ("lo que está sonando")

> Estado: **aprobado** · 2026-12-21
> Salió del brainstorming del 21 de diciembre. Las maquetas quedaron fuera del repo
> (`.superpowers/brainstorm/72350-1797889102/content/`: `spotify-panel-v2.html` con las tres opciones y
> `spotify-b.html` con la elegida). Lo que importa de ellas está acá.

## 1. Qué es y por qué

Un panel más en la rotación que muestra el tema que está sonando en Spotify en la Mac: tapa, título, artista y
avance. Aparece solo si hay música sonando; si no, no existe.

## 2. Decisiones ya tomadas

| Tema | Decisión |
|---|---|
| Dónde va | **En la rotación**, como un panel más. No salta ni interrumpe a los otros. |
| Cuándo se ve | Solo si Spotify está **reproduciendo**. En pausa, detenido o cerrado, el panel se oculta. |
| Delay | Poco: con el panel en pantalla, el celu consulta cada **2 s**. |
| Diseño | Maqueta **B, "La luz de la tapa"** (§5). |
| De dónde salen los datos | La app de Spotify de la Mac, por AppleScript (en su variante JavaScript). Sin login ni claves. |
| La tapa | La baja la Mac, una vez por tapa, y se la pasa al celu. El celu sigue sin salir a internet. |
| Configuración | `"spotify": false` por defecto, como `claude` y `mac`. |

## 3. Enfoques considerados

1. **Preguntarle a la app de Spotify, con un solo `osascript` que queda abierto. (Elegido.)** Usa la interfaz que
   Spotify publica para esto (`Spotify.sdef`).
2. **Escuchar los avisos que Spotify emite** (`com.spotify.client.PlaybackStateChanged`). La Mac no preguntaría
   nunca, pero no están documentados, obligan a código de bajo nivel y no bajan el delay: el celu tiene que
   consultar igual. Descartado.
3. **La API web de Spotify.** Pide login, registrar una app y salir a internet en cada consulta. Descartado.

**Medido** (M4, macOS 27.2, Spotify abierto; CPU por lectura, sumando la de Spotify):

| Forma | Tema en pausa | Tema sonando |
|---|---|---|
| Abrir `osascript` en cada lectura, todos los datos | 58 ms | — |
| Uno abierto, todos los datos | 18 ms | — |
| **Uno abierto, solo estado, tema y posición** | **6 ms** | **10,5 ms** |

El proceso abierto ocupa unos 31 MB. Cada lectura tarda unos 50 ms. El permiso de macOS funciona también desde un
proceso suelto, como el de `vitrina start`.

## 4. Objetivos, no-objetivos y anti-objetivos

**Objetivos**

- Un cambio de tema se ve en unos 2 s con el panel en pantalla; hasta unos 4 s si justo hay que bajar una tapa lenta.
- El panel entra a la rotación en menos de un minuto desde que empieza la música.
- Si la música se corta con el panel en pantalla, pasa al siguiente en unos 2 s.
- Sin celu, la Mac no le pregunta nada a Spotify.

**No-objetivos (por ahora)**

- Controlar la música desde el celu: el server es de solo lectura.
- Apple Music, el navegador u otros reproductores.
- Música que suena en otro dispositivo con la misma cuenta.
- Letra, cola de temas, nombre del álbum.
- El panel en la demo del sitio web: va aparte, como se hizo con el de la Mac.

**Anti-objetivos (sería un fracaso aunque ande)**

- Que vitrina abra Spotify o toque la reproducción.
- Que Spotify trabado, sin permiso o sin instalar deje lento o roto al resto.
- Que los nombres de los temas queden en el log.

## 5. Diseño visual (maqueta B)

Medidas en `vh`/`vw`, como el resto de `web/styles.css`.

- **Fondo:** la tapa a pantalla completa con `blur(36px) brightness(.38) saturate(1.25)` y `scale(1.25)`. Es más
  oscuro que la primera maqueta (.5) para que el texto tenga contraste de 4,5:1 o más incluso con una tapa blanca.
- **Tapa:** cuadrada de 74vh, a la izquierda (`--pad-x`), a 9vh del borde de arriba, radio 10px, con sombra.
- **Texto**, a la derecha de la tapa y apoyado abajo:
  - Título: Big Shoulders 700, hasta 112px en el Nokia (28,3vh), en `--moon`. Se achica hasta entrar en dos
    renglones; si ni así entra, se corta con puntos suspensivos.
  - Artista: 6,4vh, blanco al 80 %, un renglón con puntos suspensivos.
  - Barra de avance: 8px, blanca sobre blanco al 24 %. Debajo, el tiempo actual y el total en 3,6vh
    (`1:42`, o `1:02:03` si pasa la hora).
- **Esquina y barra de rotación:** en su lugar de siempre, con blanco al 80 % y al 24 %.
- **Sin tapa** (archivo propio, descarga fallida): fondo `--night` y el texto usa todo el ancho.
- **Sin artista o sin duración:** esa línea, o la barra con los tiempos, no aparece.

## 6. Cómo funciona

### 6.1 En la Mac (`vitrina/spotify.py`, nuevo)

**El proceso.** Un `/usr/bin/osascript -l JavaScript` con un guion fijo, que lee una orden por línea y responde un
JSON por línea. Se abre con el primer pedido del celu. Cuando el server termina, aunque sea de golpe, se le cierra la
entrada y sale solo (probado). Si muere, se vuelve a abrir en la lectura siguiente.

- `now` → estado, id del tema y posición. Es la única que se repite.
- `track` → título, artista, duración y dirección de la tapa. Se pide solo cuando cambia el id.
- Busca a Spotify de nuevo en cada lectura, por si se cerró y se volvió a abrir (medido: cuesta lo mismo). Primero
  mira si está abierto, así nunca lo abre.

**Se lee solo cuando el celu pregunta.** No hay reloj propio. Cada pedido con clave a `/api/state` (el celu ya lo
hace unas 5 veces por minuto) o a `/api/spotify` (cada 2 s, solo con el panel en pantalla) despierta a un único hilo
lector y espera el resultado **hasta 1 s**. Si no llega, usa el último dato si tiene menos de 45 s; si es más viejo,
es como si no sonara nada. (Eran 15 s, pero fuera del panel el celu consulta cada 30 s: con una tapa lenta, el panel
salía de la rotación con la música sonando.) Así, un Spotify trabado o un permiso sin contestar nunca frenan a la página.

**La tapa.** La baja el hilo lector cuando cambia su dirección, y el tema nuevo se publica junto con ella. Queda en
memoria solo la actual. Condiciones: `https`, servidor `i.scdn.co`, hasta 5 MB, 3 s de espera, y que los primeros
bytes sean de JPEG, PNG o WebP. Si algo falla, el tema va sin tapa hasta que cambie.

**Errores.** Se anotan en el log cuando empiezan, no en cada lectura, y sin nombres de temas. Si falta el permiso
(error -1743), el mensaje dice dónde darlo: Ajustes del Sistema, Privacidad y seguridad, Automatización.

### 6.2 Direcciones nuevas

Misma protección que todo lo demás (HTTPS, clave por cabecera, solo `GET`). Con `"spotify": false`, las dos dan 404.

`GET /api/spotify`, con `Cache-Control: no-store`. Si no suena nada, responde `{"playing": false}`; si no:

```json
{"playing": true, "id": "spotify:track:…", "name": "Monster", "artist": "Imagine Dragons",
 "duration": 249.5, "position": 62.3, "cover": "/api/spotify/cover/1f0c9a…"}
```

- Tiempos en segundos. `cover` y `duration` pueden ser `null`; `artist`, vacío.
- `GET /api/spotify/cover/<código>`: la tapa actual. El código sale de la dirección de la tapa (SHA-256 recortado),
  así cambia con ella y el celu nunca muestra una vieja. Cualquier otro código da 404.

### 6.3 En el estado (`/api/state`)

`"spotify"` entra en `panels` solo si suena algo, entre `mac` y `photos`. Los datos del tema no van ahí.

### 6.4 En el celu (`web/`)

- **Antes de mostrar el panel**, pide `/api/spotify` y decodifica la tapa, como ya hace con las fotos, para que
  entre completo. Si no suena nada, saltea el turno.
- **En pantalla**, pide cada 2 s. Al cambiar el tema, cambia todo junto cuando la tapa nueva está lista.
- **El avance lo mueve el celu**, un paso por segundo desde la última posición recibida, sin pasarse del total.
- **Si deja de sonar**, saca el panel de la rotación y pasa al siguiente. Vuelve con el próximo `/api/state`.
- **Si un pedido falla**, queda lo último que se vio, como en el resto de la página.
- Los textos se ponen con `textContent`: vienen de afuera y nunca se interpretan como HTML.
- La app Android no cambia, así que no hace falta un APK nuevo.

## 7. Seguridad y privacidad

- **Permiso nuevo:** macOS pregunta una vez si la terminal puede controlar Spotify. vitrina solo lee: el guion es
  fijo y no incluye ninguna orden de reproducción.
- **Sale a internet una sola cosa nueva:** el pedido de la tapa a los servidores de Spotify.
- **Al celu le llegan** título, artista, tiempos y tapa, por HTTPS y con la clave de siempre.
- El README explica las tres cosas.

## 8. Archivos

| Archivo | Cambio |
|---|---|
| `vitrina/spotify.py` | Nuevo: el guion, el hilo lector, la tapa y el cuerpo de `/api/spotify`. |
| `vitrina/app.py` | Lo arma si `cfg.spotify` y es una Mac; si no es una Mac, avisa como con el panel Mac. |
| `vitrina/handler.py` | Las dos rutas nuevas. |
| `vitrina/net.py` | `fetch` acepta un tamaño máximo. |
| `vitrina/state.py`, `vitrina/config.py`, `config.example.json` | El panel y la opción `"spotify": false`. |
| `web/index.html`, `web/app.js`, `web/styles.css` | El panel. |
| `README.md`, `README.es.md` | El panel, la opción, el permiso y qué sale a internet. |
| `tests/test_spotify.py` y los de handler, state, config, net y app | Ver §9. |

No hay textos nuevos para traducir: el panel solo muestra datos.

## 9. Pruebas y criterios de aceptación

**Tests (TDD, `unittest`, con un `osascript` de mentira)**

- Sonando, en pausa, cerrado, sin instalar y sin permiso: qué se publica en cada caso.
- `track` se pide solo cuando cambia el id, y la tapa se baja solo cuando cambia su dirección.
- Con el lector trabado, un pedido vuelve en 1 s, y un dato de más de 45 s no se muestra.
- Si el proceso muere, la lectura siguiente lo abre de nuevo. Un error repetido se anota una sola vez.
- La tapa se rechaza si es de otro servidor, sin `https`, muy grande o no es una imagen.
- Rutas: 401 sin clave, 404 con la opción apagada, `no-store`, y 404 para un código de tapa viejo.
- Estado: el panel aparece solo si suena algo, y en su lugar de la rotación.
- En macOS: el guion real compila y termina cuando se le cierra la entrada, sin hablarle a Spotify.

**En la Mac y el Nokia**

- Se ve como la maqueta B, y el fondo desenfocado no traba las transiciones.
- Cambio de tema, pausa, cerrar y volver a abrir Spotify, un podcast, una publicidad (si la cuenta las tiene) y un tema sin tapa.
- **Carga:** con música y el panel en la rotación, vitrina y su proceso suman menos de 2 s de CPU cada 10 min por
  encima de lo que gasta con la opción apagada.
- Después de `vitrina stop` no queda ningún `osascript`.

## 10. Lo que queda a criterio de quien lo construya

- La forma del código en `spotify.py`, mientras se pueda probar sin Spotify.
- Si el desenfoque resulta pesado en el Nokia: achicar la imagen antes de desenfocarla, sin cambiar cómo se ve.
