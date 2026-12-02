# Camoufox como backend opcional de navegador — evaluación

> Estado: **experimental, opt-in**. Fecha de la evaluación: 2026-12-02.
> Versiones revisadas: paquete PyPI `camoufox` 0.5.9 (2026-11-01), navegador
> `v158.0.1-beta.41` (el que fija ese paquete; el último release en GitHub es `v159.0-beta.43`).

## Resumen y recomendación

**Recomendación: adoptarlo como backend opcional por fuente, no como navegador por defecto.**

- Patchright (Chromium) sigue siendo el backend por defecto. Camoufox se activa sólo para las
  fuentes públicas donde el WAF rechaza a Chromium automatizado y **no** hay CAPTCHA ni login.
- La integración de este PR está probada con mocks y contra la API real del paquete, pero
  **no se pudo lanzar el navegador real en el entorno donde se escribió** (ver
  [Qué se probó](#qué-se-probó-y-qué-no)). Antes de marcar ninguna fuente como "arreglada con
  Camoufox" hay que correr la prueba de humo y evaluar fuente por fuente.
- Si tras esa evaluación no desbloquea ninguna de las fuentes candidatas, lo razonable es
  retirar el extra: el coste de mantenimiento (segundo motor, binario aparte, pin de
  Playwright) no se justifica sólo "por si acaso".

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

Comportamiento:

- **Caída automática**: si el paquete no está instalado **o** el binario no se ha descargado,
  se registra un aviso y se usa el backend actual. Una consulta nunca dispara una descarga.
  Un nombre de backend desconocido también cae a `patchright`.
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
- **PDF de evidencia de auditoría**: `page.pdf()` sólo existe en Chromium. Con Camoufox la
  auditoría conserva capturas y logs, pero el PDF no se genera (se registra un aviso).
- **API asíncrona**: OpenQuery sólo usa la API síncrona.

### Fuentes candidatas a evaluar (no verificadas)

Marcadas en `docs/test_results.md` como bloqueadas por WAF/403 **sin** CAPTCHA: `co.adres`,
`co.colpensiones`, `co.libreta_militar`, `co.ruaf`, `co.rethus`, `co.seguridad_social`,
`co.inpec`. Para cada una: revisar antes sus condiciones de uso y `robots.txt`, comprobar que
el bloqueo no es por IP, y probar con una consulta puntual. Si aparece CAPTCHA o login,
se documenta como no soportada y se deja como está.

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
  `daijro/camoufox` a `~/.cache/camoufox`, con sha256 fijado. Necesita acceso a
  `api.github.com`; en CI compartido conviene `GITHUB_TOKEN` por el límite de peticiones.
  **Tamaño del binario: no verificado** (la página de releases no lo lista y la descarga
  estaba bloqueada en el entorno de evaluación) — medirlo con `du -sh ~/.cache/camoufox`.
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
- **Uso responsable**: es una herramienta anti-detección. Aquí se limita a fuentes públicas del
  proyecto, respetando sus límites de frecuencia y condiciones de uso; si una fuente bloquea de
  forma deliberada (CAPTCHA, login, veto por IP), se respeta y se documenta.

## Qué se probó y qué no

Probado:

- `tests/test_browser_camoufox.py` (sin red): selección global / por fuente / explícita,
  caída cuando falta el paquete o el binario, cierre del navegador ante excepciones, opciones
  de lanzamiento, separación de credenciales del proxy, y que no se llama al auto-CAPTCHA.
- Con el paquete real `camoufox` 0.5.9 instalado: los argumentos que construye OpenQuery
  existen en `camoufox.utils.launch_options`, y la comprobación de binario ausente
  (`camoufox_path(download_if_missing=False)`) se comporta como se espera.
- Los tests existentes de `BrowserManager` siguen pasando sin cambios.

No probado (el entorno no permitía descargar el binario: `camoufox fetch` → 403 de
`api.github.com`):

- Lanzar Camoufox de verdad y navegar.
- La prueba de humo contra `co.recalls`.
- Que Camoufox desbloquee alguna de las fuentes candidatas.
- `headless=virtual`, `geoip`, `humanize`, proxy y Docker.

La documentación de `camoufox.com` tampoco era accesible; lo aquí descrito sale del README de
GitHub, la descripción en PyPI y el código del wheel 0.5.9.

### Prueba de humo manual

Consulta `co.recalls` (campañas de seguridad de la SIC: página pública, sin CAPTCHA, sin login,
sin datos personales; una sola petición, límite de la fuente 5 rpm):

```bash
uv sync --extra dev --extra camoufox
uv run camoufox fetch
uv run pytest -m integration tests/test_browser_camoufox.py -v
```
