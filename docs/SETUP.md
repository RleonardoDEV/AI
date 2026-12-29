# Puesta en marcha

Cómo instalar, configurar, desarrollar, comprobar y publicar Atalaya.

1. [En tu ordenador](#1--en-tu-ordenador)
2. [En un servidor](#2--en-un-servidor)
3. [Configuración](#3--configuración)
4. [Quién entra](#4--quién-entra)
5. [Copias de seguridad y versiones nuevas](#5--copias-de-seguridad-y-versiones-nuevas)
6. [Como aplicación](#6--como-aplicación)
7. [Conectar la IA](#7--conectar-la-ia)
8. [Conectar otras aplicaciones](#8--conectar-otras-aplicaciones)
9. [Traer tus Excel](#9--traer-tus-excel)
10. [Desarrollar](#10--desarrollar)
11. [Comprobaciones](#11--comprobaciones)
12. [Publicar una versión](#12--publicar-una-versión)
13. [Si algo no va](#13--si-algo-no-va)

---

## 1 · En tu ordenador

### Con Docker

```bash
docker compose up -d --build
```

Arranca PostgreSQL y la aplicación en <http://localhost:8000>, que solo se abre desde esa máquina.
Para pararla, `docker compose down`; los datos se quedan en un volumen.

Con un solo contenedor y SQLite, sin base de datos aparte:

```bash
docker build -t atalaya .
docker run -d -p 127.0.0.1:8000:8000 -v atalaya:/data --restart unless-stopped atalaya
```

### Sin Docker

Python 3.11 o posterior y Node 22.12 o posterior.

```bash
cd frontend && npm ci && npm run build
cd ../backend && python3 -m venv .venv
.venv/bin/pip install -c constraints.txt -e ".[anthropic]"
WEB_DIST=../frontend/dist .venv/bin/uvicorn app.main:app
```

En Windows es `.venv\Scripts\pip` y `.venv\Scripts\uvicorn`, y `WEB_DIST` se pone antes con
`$env:WEB_DIST = "../frontend/dist"`.

La base de datos se crea sola en `backend/data/atalaya.db`, y se actualiza sola en cada arranque.

### La primera vez

La pantalla de entrada ofrece crear tu cuenta, que será la de administración, o abrir la
demostración. Cada visita a la demostración recibe su propia copia y se borra al día siguiente:
nada de lo que se haga allí toca tus datos.

---

## 2 · En un servidor

Hacen falta un servidor con Docker, un dominio que apunte a él y los puertos 80 y 443 abiertos.

```bash
git clone https://github.com/rleonardodev/ai.git atalaya && cd atalaya
cp .env.example .env
```

En `.env`, como mínimo:

```bash
# Los dos ficheros, siempre juntos: así basta con «docker compose» en todas las órdenes.
COMPOSE_FILE=compose.yaml:compose.https.yaml
SITE_ADDRESS=proyectos.ejemplo.com
POSTGRES_PASSWORD=una-clave-larga
# Cuentas con contraseña. Para entrar con Microsoft, apartado 4.
AUTH_PROVIDER=local
```

```bash
docker compose up -d --build
```

Caddy pide y renueva el certificado, y nadie llega a la aplicación ni a la base de datos sin pasar
por él.

**La primera cuenta pide un código.** Mientras no haya ninguna, cualquiera que encuentre la
dirección podría quedarse con la administración. El código sale en el registro y cambia en cada
arranque:

```bash
docker compose logs app | grep setup_code
```

**`POSTGRES_PASSWORD` se decide la primera vez.** Cambiarla después en `.env` no cambia la de la
base de datos: hay que hacerlo también dentro, con `ALTER USER aipm PASSWORD '…'`.

### Con otro proxy delante

Si ya tienes Nginx, Traefik o el proxy de tu nube, usa `compose.yaml` y apunta a
`127.0.0.1:8000`. En `.env`:

```bash
APP_ENV=production
PUBLIC_URL=https://proyectos.ejemplo.com
# La dirección del proxy tal como la ve la aplicación, para saber quién llama de verdad. Sin
# esto, los límites de intentos cuentan a todo el mundo como si fuera la misma persona.
FORWARDED_ALLOW_IPS=172.18.0.1
```

Y en el proxy:

- La cabecera `Strict-Transport-Security`, que la aplicación no pone porque no sabe si detrás hay
  HTTPS.
- Las respuestas de `/api/v1/events` y `/api/v1/assistant` llegan poco a poco: el proxy no puede
  guardarlas hasta tenerlas enteras. A Nginx se lo pide la propia aplicación; en otros, mira su
  opción de búfer.
- Un límite de subida de al menos 10 MB, que es el de la aplicación. En Nginx,
  `client_max_body_size 11m;`.

### Una sola copia en marcha

Los avisos en directo, las rutinas y los límites de intentos viven en el proceso. Dos réplicas, o
`uvicorn --workers 2`, repetirían las rutinas y perderían avisos. Un proceso sobra para el tamaño
al que está pensada: un equipo o un departamento.

---

## 3 · Configuración

Todo llega por variables de entorno o por un fichero `.env`, que nunca se sube al repositorio.
[`.env.example`](../.env.example) las explica una a una. Copiado sin tocar nada, arranca igual que
sin él.

El fichero va **en la raíz con Docker** y **en `backend/` sin él**: se lee de la carpeta desde la
que se arranca.

| Variable | Para qué |
| --- | --- |
| `APP_ENV` | `local` en tu ordenador; `production` en un servidor: pide el código de la primera cuenta, quita la demostración y la documentación de la API, y escribe el registro en JSON |
| `PUBLIC_URL` | La dirección con la que se llega desde fuera, para los enlaces que se copian |
| `AUTH_PROVIDER` | `local`, cuentas con contraseña; `entra`, cuentas de Microsoft |
| `SESSION_TTL_DAYS` | Lo que dura una sesión: 30 días con cuentas propias, 7 con Microsoft |
| `DEMO_ENABLED` | La demostración; de fábrica, solo en local |
| `LLM_PROVIDER`, `LLM_API_KEY` | El proveedor de IA (apartado 7) |
| `DATABASE_URL` | SQLite o PostgreSQL |
| `TIMEZONE` | La zona horaria que decide qué día es hoy y a qué hora corren las rutinas |
| `*_RETENTION_DAYS` | Cuánto se guarda cada cosa ([docs/04 §4](04-SEGURIDAD-Y-PERMISOS.md)) |

Lo que es del equipo y no del servidor se cambia dentro, en **Ajustes › Espacio**: moneda,
festivos, a partir de cuántos días se habla de retraso y si se permiten enlaces públicos.

Hay combinaciones que no arrancan, a propósito, y el mensaje dice cuál es el problema: un proveedor
de IA sin clave, entrar con Microsoft sin `PUBLIC_URL`, o aceptar cuentas de cualquier
organización.

---

## 4 · Quién entra

### Con cuentas propias

Administración invita desde **Ajustes › Personas**. La invitación es un enlace que vale siete días
y con el que cada persona elige su contraseña: la aplicación no envía correos, así que el enlace
se manda por donde prefieras.

| Función | Qué puede hacer |
| --- | --- |
| Administración | Todo, en todos los proyectos |
| Miembro | Crear proyectos y trabajar en los que tenga asignados |
| Solo lectura | Ver los que tenga asignados, comentar y preguntar al copiloto |

Dentro de un proyecto se elige, además, quién lo dirige, quién lo edita y quién solo lo ve.

### Con cuentas de Microsoft

Lo que tiene que dar de alta IT está en
[docs/07](07-INSTALACION-IT-Y-DEV.md#21--registro-en-microsoft-entra-id). Con esos datos, en
`.env`:

```bash
AUTH_PROVIDER=entra
PUBLIC_URL=https://proyectos.ejemplo.com
AZURE_TENANT_ID=…
AZURE_API_CLIENT_ID=…
# La ruta, en este servidor, de un .pem con la clave y el certificado, o de un .pfx.
AZURE_API_CERTIFICATE=/etc/atalaya/entra.pem
# O, para probar, un secreto.
# AZURE_API_CLIENT_SECRET=…
```

`compose.https.yaml` lleva el certificado al contenedor. Con otro proxy delante, hazlo con un
`compose.override.yaml` al lado de `compose.yaml`:

```yaml
services:
  app:
    volumes:
      - /etc/atalaya/entra.pem:/etc/atalaya/entra.pem:ro
```

El contenedor no corre como administrador: el fichero tiene que poder leerlo la cuenta 10001 (las
órdenes, en docs/07). Si no puede, si la clave no es la de ese certificado o si la contraseña no
vale, la aplicación no arranca y dice por qué. En **Ajustes › Personas** se ve hasta cuándo vale, y
quienes administran reciben un aviso un mes antes.

Tener cuenta en la organización no basta para entrar. Hace falta una de estas tres cosas:

1. una invitación, como con las cuentas propias;
2. un rol de la aplicación asignado en Entra ID (`Admin`, `Member` o `Viewer`), y entonces la
   cuenta se crea sola y el rol se pone al día en cada entrada;
3. ser la primera cuenta de una instalación nueva, con el código del registro.

### Pasar de cuentas propias a Microsoft

Cada persona conserva su cuenta y lo que hay a su nombre, pero tiene que enlazarla con una
invitación: nunca se hace por coincidir el correo, porque un correo se puede reasignar a otra
persona. Con las variables nuevas puestas, empieza por la tuya:

```bash
docker compose exec app python -m app.cli invite correo@ejemplo.com
```

Ese mismo comando sirve cuando la única cuenta de administración ha perdido la contraseña. Sin
Docker: `cd backend && .venv/bin/python -m app.cli invite correo@ejemplo.com`.

### En otro dispositivo

En **Ajustes › Tu cuenta**, «Entrar en otro dispositivo» da un código de ocho letras y números que
vale cinco minutos y una sola vez. Es también la forma de entrar en la aplicación de escritorio o móvil
con cuentas de Microsoft.

---

## 5 · Copias de seguridad y versiones nuevas

### Con PostgreSQL

```bash
docker compose exec -T db pg_dump -U aipm -Fc aipm > copia.dump
```

Para volver a ella, con la aplicación parada:

```bash
docker compose stop app
docker compose exec -T db pg_restore -U aipm -d aipm --clean --if-exists < copia.dump
docker compose start app
```

### Con SQLite

```bash
sqlite3 backend/data/atalaya.db ".backup copia.db"
```

No copies el fichero a secas con la aplicación en marcha: los últimos cambios están en
`atalaya.db-wal`.

### Una versión nueva

```bash
git pull
docker compose up -d --build
```

La base de datos se actualiza sola al arrancar. Haz antes una copia: no hay vuelta atrás
automática. A quien tenga la aplicación abierta le sale un aviso para actualizar, sin perder lo que
esté escribiendo.

---

## 6 · Como aplicación

### Desde el navegador

La misma dirección se instala como una aplicación, con su icono y su ventana:

- **Chrome y Edge**: el icono de instalar en la barra de direcciones.
- **Safari en iPhone y iPad**: Compartir › Añadir a pantalla de inicio.
- **Safari en Mac**: Archivo › Añadir al Dock.
- **Firefox en Android**: menú › Instalar.

Necesita HTTPS, o `localhost`. Sin conexión se puede leer lo último que se vio, hasta siete días.
No se puede cambiar nada, salvo un informe abierto, que se guarda al volver la conexión.

### De escritorio

Los paquetes salen del flujo de publicación (apartado 12) o de tu propia máquina:

```bash
cd frontend && npm ci
npx tauri build                  # el paquete de este sistema, en src-tauri/target/release/bundle
npm run desktop                  # en desarrollo, contra http://localhost:8000
```

Hacen falta [Rust](https://rustup.rs) 1.95 o posterior y lo que pide
[Tauri en cada sistema](https://v2.tauri.app/start/prerequisites/). En Ubuntu 24.04:

```bash
sudo apt-get install libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev patchelf
```

La primera vez pregunta la dirección del servidor. En Mac, sin HTTPS solo se conecta a la red
local: lo exige el sistema.

### Android

El proyecto está en `frontend/src-tauri/gen/android`. Con Android Studio, o el SDK y el NDK, y
Java 21:

```bash
rustup target add aarch64-linux-android armv7-linux-androideabi x86_64-linux-android
npx tauri android dev            # en un teléfono conectado o en el emulador
npx tauri android build --apk
```

Sin una clave propia se firma con la de pruebas del SDK: se instala, pero no se puede publicar ni
actualizar desde otro ordenador (apartado 12).

El servidor tiene que tener HTTPS: la versión publicada no se conecta sin cifrar. Si es tu
ordenador, un túnel le da una dirección que sirve mientras esté abierto. Con
[Tailscale](https://tailscale.com/docs/features/tailscale-serve), instalado también en el teléfono,
solo la ven tus dispositivos:

```bash
tailscale serve 8000             # escribe la dirección https:// que hay que poner en el teléfono
```

### iPhone y iPad

Solo se puede compilar en un Mac con Xcode, así que aquí no está preparado. Mientras tanto, la
instalada desde Safari hace lo mismo. Para tener la nativa: `npx tauri ios init` y después
`npx tauri ios build`, con una cuenta de desarrollador de Apple.

---

## 7 · Conectar la IA

De fábrica (`LLM_PROVIDER=local`) contesta el motor incluido, con reglas y sin salir del servidor.
Con un proveedor, el copiloto entiende preguntas más libres, conversa y redacta; las cifras siguen
saliendo de la aplicación.

```bash
# Claude, de Anthropic. El modelo se elige solo.
LLM_PROVIDER=anthropic
LLM_API_KEY=…

# OpenAI, o cualquier servidor compatible con Chat Completions, también uno propio.
LLM_PROVIDER=openai
LLM_API_KEY=…
LLM_MODEL_SYNTHESIS=…            # hay que decir cuál
LLM_BASE_URL=…                   # solo si no es el de OpenAI

# Azure OpenAI
LLM_PROVIDER=azure_openai
LLM_API_KEY=…
LLM_BASE_URL=https://RECURSO.openai.azure.com/openai/v1/
LLM_MODEL_SYNTHESIS=…            # el nombre del despliegue
```

**Ajustes › Espacio** dice qué motor contesta y si el proveedor responde. Si falla, contesta el
incluido y se avisa.

Qué sale hacia el proveedor y qué no: [docs/04 §4](04-SEGURIDAD-Y-PERMISOS.md#qué-sale-del-servidor). Antes de
conectarlo con datos de verdad, revisa su contrato: algunos modelos exigen que el proveedor guarde
las peticiones un tiempo.

---

## 8 · Conectar otras aplicaciones

Desde **Ajustes › Conectar otras aplicaciones**. Cada conexión es una clave personal que se enseña
una vez, se puede borrar cuando quieras y ve lo mismo que tú.

**Asistentes de IA, por MCP.** Consultan proyectos, KPI, riesgos o previsiones, y no pueden cambiar
nada. En Claude Code:

```bash
claude mcp add --transport http atalaya https://proyectos.ejemplo.com/mcp \
  --header "Authorization: Bearer atl_mcp_…"
```

En VS Code, Cursor y otros, la pantalla da la configuración ya escrita.

**Calendario.** Una dirección con los hitos de tus proyectos y lo que vence a tu nombre, para
suscribirse desde Google Calendar, Outlook o Apple. Quien tenga la dirección ve esas fechas, y
Google y Outlook tienen que poder llegar al servidor desde fuera.

---

## 9 · Traer tus Excel

«Importar de Excel» lee el plan, los riesgos, el equipo y el presupuesto, y antes de guardar enseña
qué ha entendido, qué cambia y qué filas no se han podido leer. «Descargar en Excel» da el proyecto
entero en un libro que se puede volver a importar.

Se reconocen las columnas en español e inglés, aunque la cabecera no esté en la primera fila. Si
las tuyas se llaman de otra manera, no hay que tocar código: se añaden en
`backend/app/ingestion/excel/mappings/*.yaml`.

```yaml
columns:
  planned_end:
    aliases: ["Planned End", "Fin Planificado", "Entrega prevista"]   # ← aquí
    type: date
    required: true
```

El contrato completo, con las columnas y los estados que se aceptan, está en
[docs/08 §G](08-PREGUNTAS-ABIERTAS.md). Un valor que no se entiende no se adivina: la fila se
aparta y se dice por qué.

Para verlo sin aplicación ni base de datos, con hojas inventadas y estropeadas a propósito:

```bash
cd backend && .venv/bin/python -m app.cli demo
```

---

## 10 · Desarrollar

```bash
# Servidor, en http://localhost:8000
cd backend
python3 -m venv .venv && .venv/bin/pip install -c constraints.txt -e ".[dev]"
.venv/bin/uvicorn app.main:app --reload

# Interfaz, en http://localhost:5173, que habla con el servidor de arriba
cd frontend
npm ci && npm run dev
```

La API se puede probar en <http://localhost:8000/api/docs>, solo con `APP_ENV=local`.

| Carpeta | Qué hay |
| --- | --- |
| `backend/app/api` | Direcciones de la API: reciben, comprueban permisos y delegan |
| `backend/app/services` | Lo que hace cada una, con la base de datos |
| `backend/app/intelligence` | Los motores: salud, KPI, calendario, previsión, alertas, escenarios. Sin base de datos ni red |
| `backend/app/assistant`, `llm`, `mcp` | El copiloto, los proveedores y el conector |
| `backend/app/charts`, `reports` | La capa de gráficos y los informes en cada formato |
| `backend/app/models`, `migrations` | Las tablas y sus cambios |
| `backend/app/dev` | La demostración y los datos inventados |
| `frontend/src/pages` | Una carpeta por pantalla |
| `frontend/src/ui`, `charts`, `project` | Piezas comunes, gráficos y lo que comparten las pantallas de un proyecto |
| `frontend/src/api` | Cliente de la API, con los tipos que salen del servidor |
| `frontend/src-tauri` | La aplicación nativa |

**Si cambias la API**, regenera los tipos de la interfaz con `npm run api`.

**Si cambias una tabla**, crea su migración y revísala antes de guardarla:

```bash
cd backend && .venv/bin/alembic revision --autogenerate -m "Qué cambia"
```

**Los umbrales no están en el código** sino en los ficheros YAML que hay junto a cada motor, con su
número de versión: súbelo al cambiarlos, porque se guarda con cada resultado.

**El nombre.** «Atalaya» se puede cambiar en estos sitios, y una prueba avisa si alguno se queda
atrás: `backend/app/brand.py`, `frontend/src/lib/brand.ts`, `frontend/index.html`,
`frontend/public/manifest.webmanifest`, `frontend/src-tauri/tauri.conf.json` y
`frontend/src-tauri/gen/android/app/src/main/res/values/strings.xml`. Los iconos de las aplicaciones
salen de `frontend/brand` con `npm run icons`; los de la web están en `frontend/public`.

---

## 11 · Comprobaciones

Lo mismo que pasa GitHub en cada subida (`.github/workflows/comprobaciones.yml`):

```bash
cd backend
.venv/bin/ruff check
.venv/bin/mypy app
.venv/bin/pytest -q -n auto

cd ../frontend
npm run check                    # estilo y tipos
npm test                         # piezas sueltas
npm run api -- --check           # los tipos de la API están al día
npm run build
npx playwright install chromium  # solo la primera vez
npm run e2e                      # recorridos en el navegador, con accesibilidad
```

Las pruebas del servidor usan SQLite. Con PostgreSQL, sobre un servidor en el que se puedan crear y
borrar bases de datos:

```bash
TEST_DATABASE_URL=postgresql+asyncpg://usuario:clave@localhost:5432/postgres \
  .venv/bin/pytest -q -n auto
```

Los recorridos arrancan la aplicación con una base de datos vacía. `E2E_ALL=1 npm run e2e` añade
Safari y Firefox, con `npx playwright install webkit firefox` antes.

La parte nativa se comprueba con `cargo fmt --check` y `cargo clippy` en `frontend/src-tauri`.
Cuando cambia, GitHub hace lo mismo y compila además la aplicación de Android.

---

## 12 · Publicar una versión

1. Pon el número nuevo en `backend/app/brand.py`, `frontend/package.json` y
   `frontend/src-tauri/Cargo.toml`. Una prueba falla si no coinciden. Después,
   `npm install --package-lock-only` en `frontend` y `cargo check` en `frontend/src-tauri` ponen al
   día los ficheros de versiones.
2. Sube el cambio y, con las comprobaciones en verde, la etiqueta:

   ```bash
   git tag v1.0.0 && git push origin v1.0.0
   ```

GitHub repite las comprobaciones, compila las aplicaciones de Windows, macOS, Linux y Android,
sube la imagen del servidor a `ghcr.io` y deja un **borrador** de lanzamiento con todo y sus sumas
de comprobación. No se publica nada hasta que lo revises y pulses «Publish release».

Para probar solo la compilación: Actions › Publicar versión › Run workflow. Solo aparece cuando el
flujo está en la rama principal.

### Firmas

Sin firmar, cada sistema avisa de que no conoce a quien publica la aplicación.

**Android.** Crea una clave una sola vez y guárdala bien: sin ella no podrás actualizar la
aplicación.

```bash
keytool -genkeypair -keystore atalaya.jks -alias atalaya -keyalg RSA -keysize 4096 -validity 10000
```

Para GitHub, tres secretos del repositorio: `ANDROID_KEYSTORE` (`base64 -w0 atalaya.jks`),
`ANDROID_KEY_ALIAS` y `ANDROID_KEY_PASSWORD`. Para compilar en tu máquina, un fichero
`frontend/src-tauri/gen/android/keystore.properties`, que Git ignora:

```properties
storeFile=/ruta/a/atalaya.jks
keyAlias=atalaya
password=…
```

**macOS.** Se firma sin identidad, lo mínimo para que arranque en un Mac con procesador de Apple.
Al abrirla la primera vez hay que autorizarla en Ajustes del Sistema › Privacidad y seguridad. Para
evitarlo hace falta una cuenta de desarrollador de Apple:
[firma y notarización con Tauri](https://v2.tauri.app/distribute/sign/macos/).

**Windows.** Sin certificado, SmartScreen avisa la primera vez:
[firma en Windows con Tauri](https://v2.tauri.app/distribute/sign/windows/).

---

## 13 · Si algo no va

| Qué pasa | Qué mirar |
| --- | --- |
| «Faltan AZURE_TENANT_ID…» al arrancar en un servidor | Fuera de local se entra con Microsoft salvo que digas lo contrario: `AUTH_PROVIDER=local` |
| La primera cuenta pide un código | `docker compose logs app \| grep setup_code` |
| Entra ID responde «redirect_uri» o AADSTS50011 | La dirección de vuelta tiene que ser exactamente `{PUBLIC_URL}/api/v1/auth/entra/callback` |
| No llegan los avisos en directo, o el copiloto contesta de golpe al final | El proxy está almacenando la respuesta: apartado 2 |
| «Demasiados intentos» a todo el mundo a la vez | Falta `FORWARDED_ALLOW_IPS`: apartado 2 |
| Un documento «no contiene texto» | Es un escaneo: hay que pasarlo antes por un lector OCR |
| Los colores o el tamaño no gustan | Tema claro u oscuro en Ajustes › Tu cuenta; el tamaño del texto es el del navegador |

`/healthz` dice si está en marcha y qué versión es. Cada respuesta lleva un `X-Request-Id` que
también sale en el registro.
