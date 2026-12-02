# Camoufox como backend opcional de navegador — evaluación

> Estado: **experimental, opt-in**. Fecha de la evaluación: 2026-12-02.
> Versiones revisadas: paquete PyPI `camoufox` 0.5.9 (2026-11-01), navegador
> `v158.0.1-beta.41` (el que fija ese paquete; el último release en GitHub es `v159.0-beta.43`).

## Resumen y recomendación

**Recomendación: no activarlo para ninguna fuente todavía. Mantener la integración como
backend opcional y apagado, y decidir con una medición desde la red habitual del proyecto.**

- En la evaluación hecha (5 fuentes marcadas como "bloqueadas por WAF", ver
  [Evaluación de las fuentes candidatas](#evaluación-de-las-fuentes-candidatas)) Camoufox
  **no desbloqueó ninguna**: ningún bloqueo dependía de la huella del navegador. Uno era un
  CAPTCHA, dos son certificados mal configurados en el servidor y dos son cortes de conexión
  a nivel de red/IP.
- Esa medición se hizo desde una IP de centro de datos, probablemente fuera de Colombia. Antes
  de decidir, conviene repetirla desde la red donde se generó `docs/test_results.md` con
  `uv run python tests/e2e/probe_browser_backends.py`. Si allí tampoco hay ninguna fuente que
  cargue con Camoufox y no con Chromium, lo coherente es **no mergear el extra** (o retirarlo):
  el coste no se justifica sólo "por si acaso".
- Si se adopta: Patchright (Chromium) sigue siendo el backend por defecto, y Camoufox se activa
  sólo para fuentes públicas donde se haya medido que el WAF rechaza a Chromium automatizado
  y **no** hay CAPTCHA ni login.
- La integración funciona con el navegador real: carga la página pública de la SIC
  (`co.recalls`) y obtiene el **mismo DOM** que Chromium (ver
  [Qué se probó](#qué-se-probó-y-qué-no)). Lo que **no** se ha demostrado es que desbloquee
  ninguna fuente hoy bloqueada (ver arriba).
- Cuesta más que el backend actual: ~2,4 GB en disco y consultas unas 3 veces más lentas
  en la medición hecha (12,8 s frente a 4,5 s en `co.recalls`).

## Qué es

[Camoufox](https://github.com/daijro/camoufox) es un build de Firefox modificado para que la
huella del navegador (navigator, pantalla, WebGL, fuentes, voces…) sea coherente y no delate
automatización, con un lanzador en Python que devuelve **objetos normales de Playwright**
(`Browser`, `BrowserContext`, `Page`). Por eso encaja en `BrowserManager` sin tocar las fuentes.

```python
from camoufox.sync_api import Camoufox          # también camoufox.async_api.AsyncCamoufox

with Camoufox(headless=True) as browser:        # playwright.sync_api.Browser
    page = browser.new_page()
    page.goto("https://example.com")
```

## Qué resuelve y qué no

| Resuelve (según su documentación) | No resuelve |
|---|---|
| Huella de Firefox coherente generada por sesión (no parches JS detectables) | **CAPTCHAs**: no los resuelve, y este backend no los intenta |
| Señales típicas de headless/automatización de Playwright | **Login / credenciales**: fuera de alcance |
| Coherencia locale/zona horaria con la IP de salida (`geoip`) | Bloqueos por **IP o geografía** (p. ej. `intl.interpol`, 403 por IP) |
| Movimiento de cursor "humano" opcional (`humanize`) | Cambios de HTML/selectores, sitios caídos |
| | WAFs que comprueban comportamiento específico de Chromium: sólo presenta identidades Firefox |

El propio README de Camoufox avisa de que **puede ser detectado** y de que sólo presenta
identidades de Firefox. No es una garantía, es otra huella distinta a la de Chromium.

## Cómo queda integrado en OpenQuery

Hoy todas las fuentes con navegador (424 llamadas) pasan por
`openquery.core.browser.BrowserManager`, que lanza Chromium con Patchright y cae a Playwright
si Patchright no está. Este PR añade un segundo camino dentro del mismo gestor:

```bash
pip install "openquery[camoufox]"   # extra opcional: camoufox[geoip]
camoufox fetch                      # descarga el navegador (una vez)
```

Selección, de mayor a menor precedencia:

1. En código, por fuente: `BrowserManager(..., backend="camoufox")`.
2. Por fuente, sin tocar código: `OPENQUERY_BROWSER_BACKEND_OVERRIDES="co.adres=camoufox,co.rethus=camoufox"`
   (se aplica en consultas lanzadas desde la CLI y la API REST).
3. Global: `OPENQUERY_BROWSER_BACKEND=camoufox` (por defecto `patchright`).

| Variable | Defecto | Efecto |
|---|---|---|
| `OPENQUERY_BROWSER_BACKEND` | `patchright` | Backend global |
| `OPENQUERY_BROWSER_BACKEND_OVERRIDES` | vacío | Backend por fuente (`fuente=backend,...`) |
| `OPENQUERY_CAMOUFOX_HUMANIZE` | `false` | `humanize=True` |
| `OPENQUERY_CAMOUFOX_GEOIP` | `false` | `geoip=True` (locale/zona horaria según IP de salida) |
| `OPENQUERY_CAMOUFOX_HEADLESS` | vacío | `virtual` = Firefox con ventana sobre Xvfb (sólo Linux) |
| `OPENQUERY_CAMOUFOX_OS` | vacío | SO de la identidad (`linux`, `windows`, `macos`); vacío = mezcla de Camoufox |

Comportamiento:

- **Caída automática**: si el paquete no está instalado, o no se han descargado el binario o
  el modelo de huellas (`fpgen`, ambos con `camoufox fetch`), se registra un aviso y se usa el
  backend actual. Así una consulta nunca dispara una descarga (Camoufox por sí solo sí lo
  haría en el primer lanzamiento). Un nombre de backend desconocido también cae a `patchright`.
- **Identidad por lanzamiento**: cada consulta sortea una identidad nueva, incluido el SO
  (en la prueba salieron Linux y macOS seguidos). Si el SO no coincide con el del servidor,
  Camoufox añade ruido a canvas/WebGL y avisa (`LeakWarning`) de que eso lo hace parecer un
  Firefox "endurecido" (tipo Tor/LibreWolf). En un servidor Linux conviene
  `OPENQUERY_CAMOUFOX_OS=linux`: verificado que el aviso desaparece.
- **Zona horaria**: sin `geoip`, el navegador informa la del servidor (`UTC` en la prueba)
  aunque el locale sea `es-CO`. `OPENQUERY_CAMOUFOX_GEOIP=true` la alinea con la IP de salida
  (no probado).
- **No se pisa la huella**: con Camoufox no se fuerzan `user_agent` ni `viewport` (lo que sí
  hace el camino Chromium); una huella incoherente es justo lo que los WAF detectan. El locale
  sólo se pasa si la fuente lo pidió explícitamente (`locale=` / `country=`).
- **Proxy**: se reutiliza `OPENQUERY_PROXY_URL` (un único proxy). Las credenciales se separan
  en `username`/`password` porque Firefox las ignora dentro de la URL; no se registran en logs
  ni se guardan.
- **Límites de frecuencia, caché y circuit breaker**: sin cambios; siguen aplicando los
  `rate_limit_rpm` de cada fuente.
- **Sin CAPTCHA**: el auto-resolvedor (`core/captcha_middleware.py`) **no se ejecuta** cuando
  el backend activo es Camoufox.

### No soportado con este backend

- **Fuentes con CAPTCHA** (`requires_captcha=True`, o las marcadas "WAF + CAPTCHA" en
  `docs/test_results.md`: `co.estado_cedula`, `co.nombre_completo`, `co.defuncion`,
  `co.puesto_votacion`, `co.estado_tramite_cedula`, `co.registro_civil`). No se ha añadido
  ninguna resolución ni evasión de CAPTCHA.
- **Fuentes con login** (las `AUTH_REQUIRED`).
- **Rotación de identidades o de proxies.** Camoufox genera una huella nueva en cada
  lanzamiento (es su comportamiento por defecto) y su README dice estar pensado para proxies
  rotativos; OpenQuery no añade rotación, pools de proxies ni identidades persistentes.
- **PDF de evidencia de auditoría**: `page.pdf()` sólo existe en Chromium
  (verificado: *"PDF generation is only supported for Headless Chromium"*). Con Camoufox la
  auditoría conserva capturas y logs, pero el PDF no se genera (se registra un aviso).
- **API asíncrona**: OpenQuery sólo usa la API síncrona.

## Evaluación de las fuentes candidatas

Las fuentes marcadas en `docs/test_results.md` como bloqueadas por WAF/403 se revisaron el
2026-12-02. `co.colpensiones` y `co.ruaf` declaran CAPTCHA, así que quedan fuera (no
soportadas). Para las otras cinco se cargó **una vez por motor** su página de consulta, **sin
rellenar ni enviar formularios y sin datos personales**, con 8–10 s entre cargas, tras revisar
su `robots.txt` (ninguna lo publica salvo error de conexión).

| Fuente | Chromium | Camoufox | Causa | ¿Ayuda Camoufox? |
|---|---|---|---|---|
| `co.adres` | Carga (200) | Carga (200) | Sin bloqueo desde esta IP; la página lleva **reCAPTCHA Enterprise** | No: fuente con CAPTCHA, **no soportada** con Camoufox |
| `co.libreta_militar` | `ERR_CERT_AUTHORITY_INVALID` | No carga | El servidor no envía el intermedio de Sectigo (`Sectigo Public Server Authentication CA DV R36`) | No: error de configuración del servidor |
| `co.inpec` | `ERR_CERT_AUTHORITY_INVALID` | No carga | El servidor envía como intermedio un `Let's Encrypt Authority X3` caducado en 2021 en vez del de DigiCert | No: error de configuración del servidor |
| `co.rethus` | `ERR_CONNECTION_RESET` | No carga | El servidor corta la conexión TCP/TLS antes de cualquier HTTP (también con `curl`) | No: bloqueo de red/IP, no de huella |
| `co.seguridad_social` | `ERR_CONNECTION_RESET` | No carga | Ídem | No: bloqueo de red/IP, no de huella |

Notas:

- Los "No carga" de Camoufox aparecían como `502 upstream request failed`: es la pasarela de
  salida del entorno de evaluación, que responde así cuando falla la conexión con el servidor.
  La causa de fondo se confirmó con `curl` y `openssl s_client`.
- Los certificados incompletos son un riesgo **mayor** con Firefox que con Chromium: Chromium a
  veces completa la cadena descargando el intermedio (AIA) y Firefox no. Para esas dos fuentes
  la solución, si los sitios no lo corrigen, es de TLS (p. ej. añadir el intermedio que falta),
  no de navegador.
- `co.adres` declara `requires_captcha=False` en su `SourceMeta`, pero su código llama al
  resolvedor de reCAPTCHA y la página lo carga. El metadato está desactualizado.
- Los cortes de conexión pueden ser geobloqueos. Desde una IP colombiana el resultado puede ser
  otro: hay que repetir la medición con `tests/e2e/probe_browser_backends.py`.

## Comparación

| | Hoy: Patchright | Camoufox | nodriver | rebrowser-patches |
|---|---|---|---|---|
| Motor | Chromium | Firefox (build propio) | Chrome/Chromium | Chromium |
| API | Playwright (drop-in) | Playwright (objetos estándar) | Propia, asíncrona, sobre CDP | Parches a Playwright/Puppeteer |
| Coste de adopción aquí | Ya en uso | Bajo: un camino más en `BrowserManager` | Alto: reescribir las fuentes | Medio: sustituir el paquete de Playwright |
| Licencia | Apache-2.0 | Lanzador MIT, navegador MPL-2.0 | AGPL-3.0 | MIT |
| Aporta frente a lo actual | — | Huella distinta (Firefox) | Otra forma de manejar Chromium | Muy parecido a lo que ya hace Patchright |

Sólo Camoufox ofrece un motor distinto conservando la API que usan las 424 llamadas.
nodriver obligaría a reescribir las fuentes y su AGPL-3.0 es difícil de combinar con un
paquete MIT. rebrowser-patches se solapa con Patchright.

## Requisitos de despliegue

- **Python** ≥ 3.10; depende de `playwright<1.63` (el lock del repo está en 1.58).
- **Descarga**: `camoufox fetch` baja el build desde los releases de GitHub de
  `daijro/camoufox` a `~/.cache/camoufox` y el modelo de huellas desde
  `scrapfly/fingerprint-generator`. Necesita `api.github.com` (de ahí saca el sha256 del zip)
  y `github.com`; en CI compartido conviene `GITHUB_TOKEN` por el límite de peticiones.
  **Tamaño medido**: zip de Linux x86_64 de **1,30 GB** (1.303.577.033 bytes);
  **2,4 GB** instalado. El modelo `fpgen` ocupa 1,6 MB.
- **TLS detrás de un proxy que inspecciona HTTPS**: Firefox usa su propio almacén de
  certificados (NSS), no el del sistema, así que una CA corporativa instalada en el SO no
  basta (Chromium sí la acepta). Se resuelve con la política de empresa `Certificates.Install`
  en `distribution/policies.json` del navegador. Ocurrió en el entorno de evaluación
  (`SEC_ERROR_UNKNOWN_ISSUER`), no con la SIC, cuya cadena de certificados es correcta.
- **Servidor Linux sin pantalla**: `headless=True` funciona sin X. La alternativa
  `OPENQUERY_CAMOUFOX_HEADLESS=virtual` necesita `Xvfb` y `setpriv` (util-linux) y dibuja por
  software (sin GPU).
- **Docker**: no hay imagen oficial de ejecución. Sobre el `Dockerfile` del repo habría que
  añadir (sin probar):

  ```dockerfile
  RUN uv pip install --system ".[serve,camoufox]" \
      && playwright install-deps firefox \
      && camoufox fetch
  # sólo si se usa headless virtual:
  # RUN apt-get install -y --no-install-recommends xvfb util-linux
  ```

  El `Dockerfile` no se ha modificado en este PR.
- **CI**: `uv sync --all-extras` instala el paquete Python (no el binario). Las pruebas
  unitarias no lanzan navegador ni usan red.

## Riesgos

- **Mantenimiento**: proyecto activo (releases quincenales en nov. 2026, ~14k estrellas, 79
  issues abiertos), pero todos los builds del navegador se publican como `beta` y dependen de
  seguir de cerca a Firefox upstream. El lanzador fija una versión exacta del navegador y
  limita la versión de Playwright (`<1.63`), lo que puede frenar subir Playwright/Patchright.
- **Peso**: un segundo navegador que descargar y cachear, más dependencias Python nuevas
  (`fpgen`, `orjson`, `maxminddb`, `screeninfo`, …). Por eso es un extra y no una dependencia base.
- **Licencia**: el navegador es MPL-2.0 y el lanzador MIT. OpenQuery (MIT) sólo lo invoca, no
  lo modifica ni lo redistribuye, así que no hay conflicto. Si algún día se publica una imagen
  Docker con el binario dentro, hay que incluir el aviso MPL y enlazar a su código fuente.
- **Diferencias de motor**: selectores y tiempos pensados para Chromium pueden comportarse
  distinto en Firefox; cada fuente que se pase a Camoufox necesita su propia verificación.
  Ejemplo real: en la página de la SIC, `inner_text("body")` devuelve 43.072 caracteres en
  Chromium y 4.185 en Camoufox con el **mismo HTML**, porque el `innerText` de Firefox no
  incluye el texto de las `<option>` de un `<select>`. Una fuente que parsee ese texto
  funcionaría en un motor y no en el otro.
- **Rendimiento**: en la medición, la consulta `co.recalls` tardó 12,8 s con Camoufox y
  4,5 s con Chromium; el lanzamiento en caliente de Camoufox ronda 2,5 s (15,5 s el primero,
  que incluyó descargar el modelo `fpgen`).
- **Uso responsable**: es una herramienta anti-detección. Aquí se limita a fuentes públicas del
  proyecto, respetando sus límites de frecuencia y condiciones de uso; si una fuente bloquea de
  forma deliberada (CAPTCHA, login, veto por IP), se respeta y se documenta.

## Qué se probó y qué no

Entorno: contenedor Linux x86_64 sin pantalla, Python 3.12, `camoufox` 0.5.9, navegador
`v158.0.1-beta.41`, 2026-12-02.

Probado con el navegador real:

- Lanzamiento por `BrowserManager(backend="camoufox")` y por
  `OPENQUERY_BROWSER_BACKEND_OVERRIDES`, en modo `headless=True`: `navigator.webdriver` es
  `false`, el locale `es-CO` se respeta, identidad nueva en cada lanzamiento.
- Pruebas de humo (`-m integration`) contra la página pública de campañas de seguridad de la
  SIC (`co.recalls`, permitida por su `robots.txt`): **2/2 OK**. Carga la página con el mismo
  HTML que Chromium (155.056 bytes en ambos).
- Auditoría: capturas OK, PDF no (esperado).
- `OPENQUERY_CAMOUFOX_OS=linux` elimina el `LeakWarning` de canvas/WebGL.

Probado sin red:

- `tests/test_browser_camoufox.py`: selección global / por fuente / explícita, caída cuando
  falta el paquete, el binario o el modelo, cierre del navegador ante excepciones, opciones de
  lanzamiento contrastadas con la firma real de `camoufox.utils.launch_options`, separación
  de credenciales del proxy, y que no se llama al auto-CAPTCHA.
- Los tests existentes de `BrowserManager` siguen pasando sin cambios.

Salvedades de la prueba:

- El zip del navegador se descargó directamente de la URL del release y se instaló con el
  instalador del propio paquete, porque `api.github.com` no era accesible. Por eso **no se
  verificó su sha256** contra el publicado (sha256 del fichero descargado:
  `3f2eb1d0451fa58e45e43e55f5e6181565069791ae60c0574f0ceb1f01341c33`). El modelo `fpgen` sí
  se verificó (lo hace el paquete).
- Para atravesar el proxy con inspección TLS del entorno se añadieron sus CAs a la política
  `Certificates.Install` del navegador instalado (sólo en ese contenedor; nada en el repo).
- El backend por defecto se comparó con el Chromium preinstalado del entorno y Playwright
  normal, no con Patchright (su binario no estaba instalado).
- `co.recalls` devuelve **0 campañas con ambos motores**: su parser ya no encaja con la página
  actual. Es un fallo previo, ajeno a este cambio, y por eso la prueba de humo no comprueba
  el número de campañas.

- Carga de las páginas de las cinco fuentes candidatas con ambos motores (ver
  [Evaluación de las fuentes candidatas](#evaluación-de-las-fuentes-candidatas)).

No probado:

- Esa misma evaluación desde una IP colombiana o desde la red habitual del proyecto.
- Consultas completas (con documento) a las fuentes candidatas: no se enviaron formularios.
- `headless=virtual`, `geoip`, `humanize`, `OPENQUERY_PROXY_URL` y la imagen Docker.

La documentación de `camoufox.com` no era accesible; lo aquí descrito sale del README de
GitHub, la descripción en PyPI, el código del wheel 0.5.9 y las pruebas anteriores.

### Prueba de humo manual

Carga la página de campañas de seguridad de la SIC (pública, sin CAPTCHA, sin login, sin datos
personales; dos peticiones en total, límite de la fuente 5 rpm):

```bash
uv sync --extra dev --extra camoufox
uv run camoufox fetch
uv run pytest -m integration tests/test_browser_camoufox.py -v   # fija el SO del host
```
