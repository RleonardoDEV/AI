# 03 — Tecnología y registro de decisiones

---

## 1. Tecnología

| Capa | Elección | Por qué |
| --- | --- | --- |
| Servidor | **Python 3.11 o posterior, FastAPI** | Tipado con Pydantic, asíncrono, contrato OpenAPI automático |
| Validación | **Pydantic 2** | El mismo contrato en la importación, la API y la salida del LLM |
| Base de datos | **SQLite o PostgreSQL**, con **SQLAlchemy 2.1** y **Alembic** | Arranca sin instalar nada y crece sin cambiar una línea (ADR-013) |
| Cálculo | **NumPy** | La simulación de dos mil futuros de un plan tarda milisegundos |
| Identidad | **Argon2** para contraseñas; **MSAL** y **PyJWT** para Microsoft | Librerías de referencia; nada de criptografía propia |
| Excel, Word, PowerPoint, PDF | **openpyxl**, **python-docx**, **python-pptx**, **ReportLab**, **pypdf** | Ficheros nativos y editables, sin LibreOffice ni un navegador en el servidor |
| LLM | **SDK de Anthropic**, y **httpx** para OpenAI, Azure OpenAI y compatibles | Tras una sola interfaz (ADR-010) |
| Interfaz | **React 19**, **TypeScript**, **Vite** | Un sitio estático que sirve la propia API (ADR-011) |
| Datos en la interfaz | **TanStack Query** | Caché, reintentos y copia en el dispositivo (ADR-018) |
| Estilos | **Tailwind CSS 4** con colores propios | Un solo fichero de estilos y tema claro y oscuro |
| Gráficos | **SVG propio** | ADR-016 |
| Escritorio y móvil | **Tauri 2** | La interfaz del sistema, no un Chromium entero por aplicación (ADR-011) |
| Registro | **structlog** | JSON filtrable y sin contenido sensible |
| Pruebas | **pytest**, **Vitest**, **Playwright** con **axe** | Motores, piezas y recorridos completos, con accesibilidad |
| Calidad | **Ruff**, **mypy** estricto, **Biome** | En un proyecto donde los errores silenciosos son caros |
| Contenedores | **Docker Compose**, con **Caddy** para HTTPS | Un comando para instalarla entera |

---

## 2. Registro de decisiones (ADR)

Las diez primeras son de antes de escribir código. Debajo de cada una se dice qué ha sido de ella.

### ADR-001 · Aplicación propia con puerta a integración en Copilot
**Decisión.** Construir el motor propio (Opción B) manteniendo la posibilidad de exponerlo
como agente de Copilot en Fase 3 (Opción D).
**Motivo.** Copilot no puede producir Health reproducible, ML, series temporales ni alertas
proactivas. Análisis completo en `docs/01`.
**Consecuencia.** Asumimos la responsabilidad completa de seguridad y cumplimiento.
**Hoy.** En pie. La puerta existe y es estándar: el conector MCP (ADR-017).

### ADR-002 · Permisos delegados exclusivamente; nunca de aplicación
**Decisión.** Todo acceso a Graph se hará con el token del usuario mediante On-Behalf-Of.
Ningún permiso de aplicación (`application permission`).
**Motivo.** Garantiza por construcción que el sistema **nunca puede acceder a más de lo que el
usuario ya podía ver**. Es el argumento más fuerte ante Security. En modo delegado *"the
application can never exceed the user's permissions"*
([Selected permissions overview](https://learn.microsoft.com/graph/permissions-selected-overview)).
**Consecuencia.** No hay trabajos desatendidos contra Graph (ver P7 en `docs/00`).
**Hoy.** Sin estrenar: todavía no se lee nada de Graph. El acceso con Microsoft solo pide saber
quién es la persona (ADR-012).

### ADR-003 · `RetrievalProvider` como interfaz con dos implementaciones
**Decisión.** Abstraer la recuperación documental; `M365RetrievalProvider` (Retrieval API) y
una búsqueda local, seleccionables por configuración.
**Motivo.** La disponibilidad de licencia Microsoft 365 Copilot es una incógnita bloqueante.
La abstracción la convierte en un parámetro.
**Consecuencia.** Un poco más de código; ninguna reescritura si cambia la licencia.
**Hoy.** Aplazada. Existe la búsqueda local (ADR-014) y no la interfaz: con una sola
implementación sería código sin uso. `RETRIEVAL_PROVIDER=m365` se rechaza al arrancar.

### ADR-004 · No usar la Excel REST API de Graph; descargar y parsear localmente
**Decisión.** `GET /drives/{driveId}/items/{itemId}/content` + `openpyxl`.
**Motivo.** Las páginas de referencia de las operaciones de rango de Graph declaran
`Files.ReadWrite` como permiso de mínimo privilegio, y sin cabecera de sesión los cambios se
persisten en el fichero. Un sistema de solo lectura no debe pedir permisos de escritura.
**Consecuencia.** No se evalúan fórmulas; se lee el valor cacheado. Las celdas de fórmula sin
valor cacheado se reportan como incidencia de calidad, no se rellenan con ceros.
**Hoy.** La lectura local está hecha y es la que usa la importación. La descarga, no.

### ADR-005 · Health, predicción y Early Warning se calculan en código, no con el LLM
**Decisión.** El LLM no produce ninguna cifra. Solo recupera, resume, cita y explica.
**Motivo.** Reproducibilidad, auditabilidad y defensa ante cliente.
**Consecuencia.** Más código de reglas; cero variabilidad en las cifras.
**Hoy.** En pie, y extendida a KPI, costes, escenarios y gráficos.

### ADR-006 · pgvector en la misma base de datos para el PoC
**Decisión.** Vectores en PostgreSQL, no en un servicio dedicado.
**Motivo.** Una sola tecnología que asegurar, respaldar y auditar; transaccionalidad entre
metadatos y vectores; sin coste ni superficie adicional.
**Alternativa considerada.** **Azure AI Search**, que ofrece control de acceso a nivel de
documento con ACLs de Entra y con ACLs de SharePoint, y filtros de seguridad
([Document-level access control](https://learn.microsoft.com/azure/search/search-document-level-access-overview)).
Es la opción correcta cuando haya que respetar los permisos de cada documento de SharePoint.
**Hoy.** Sustituida por ADR-014: no hay vectores. Vuelve a valer si se añaden.

### ADR-007 · Snapshot semanal desde el MVP
**Decisión.** Implementar `project_snapshot` en el MVP aunque no se use para entrenar todavía.
**Motivo.** Sin serie temporal no hay Early Warning ni dataset de ML, y el histórico no se
puede reconstruir a posteriori.
**Consecuencia.** Coste bajo ahora, habilita las fases 2 a 4.
**Hoy.** En pie. De las fotos salen también la evolución de los KPI, la comparación entre semanas y
los objetivos.

### ADR-008 · Salida del LLM estructurada y validada contra el Evidence Ledger
**Decisión.** *Structured outputs* obligatorios con `claim_type` y `evidence_ids`; el servidor
descarta toda afirmación no fundamentada antes de mostrarla.
**Motivo.** Es el único control efectivo contra la alucinación en un contexto empresarial.
**Consecuencia.** Respuestas a veces más cortas, y a veces un "no dispongo de información
suficiente". Es el comportamiento deseado.
**Hoy.** En pie: `app/assistant/answer.py`. El motor incluido pasa por el mismo validador.

### ADR-009 · El LLM no dispone de herramientas de escritura ni de acceso a red
**Decisión.** Catálogo cerrado de herramientas de solo lectura, con el usuario inyectado por
el servidor.
**Motivo.** Elimina la vía principal de explotación de una inyección de prompt indirecta.
**Consecuencia.** Funciones como "envía este correo" quedan fuera del alcance del LLM; se
implementarían como acciones explícitas confirmadas por el usuario.
**Hoy.** En pie. Los cambios que prepara el copiloto son propuestas: los aplica la persona.

### ADR-010 · Abstraer el proveedor de LLM tras `LLMClient`
**Decisión.** Una interfaz con varias implementaciones.
**Motivo.** La elección depende de la residencia de datos y del contrato vigente. También protege
frente a la rotación de modelos.
**Consecuencia.** Los identificadores de modelo son **configuración**, nunca literales en el
código.
**Hoy.** En pie: `app/llm/`, con Claude (SDK oficial), OpenAI, Azure OpenAI y cualquier servidor
compatible con Chat Completions, incluido uno propio con `LLM_BASE_URL`. Sin proveedor
(`LLM_PROVIDER=local`, el valor por defecto) la aplicación funciona entera con el motor incluido.
El bucle de herramientas lo lleva la aplicación y no el proveedor: así la autorización, el
validador y los límites son los mismos con todos.

### ADR-011 · Una sola interfaz en React, servida por la API y empaquetada con Tauri
**Decisión.** Una aplicación de página única en React con Vite, en lugar de Next.js. La sirve el
propio servidor. Para escritorio y móvil, la misma interfaz dentro de Tauri 2.
**Motivo.** Todo está detrás de un inicio de sesión: renderizar en el servidor no aporta nada y
añadiría un segundo proceso que asegurar y desplegar. Con un solo origen no hay CORS ni tokens en
el navegador (ADR-012).
**Alternativas.** Electron lleva un Chromium entero en cada aplicación. React Native o Flutter
obligarían a escribir la interfaz dos veces.
**Consecuencia.** La aplicación nativa usa el motor web de cada sistema: WebKit en macOS, iOS y
Linux, Chromium en Windows y Android. Por eso los recorridos se prueban también en WebKit.

### ADR-012 · Sesiones propias en el servidor, también con Microsoft
**Decisión.** La sesión es una llave al azar en una cookie que ningún script puede leer, y en la
base de datos solo está su huella. Con Entra ID, quien habla con Microsoft es el servidor (patrón
BFF): el navegador nunca recibe un token.
**Motivo.** Una sesión propia se puede cerrar desde otro dispositivo y se corta al desactivar a
alguien. Un JWT vale hasta que caduca. Y un token que no llega al navegador no se puede robar allí.
**Consecuencia.** Un solo registro de aplicación en Entra ID, de tipo web, en vez de los dos
previstos. Leer SharePoint en nombre de la persona exigirá guardar sus tokens en el servidor, y eso
sigue siendo una decisión de Security (A12 en `docs/04`).
**Nunca se enlaza una cuenta por coincidir el correo**, como pide la
[guía de validación de Microsoft](https://learn.microsoft.com/entra/identity-platform/claims-validation).

### ADR-013 · SQLite de fábrica, PostgreSQL en servidor
**Decisión.** El mismo esquema y el mismo código en los dos. Se actualiza solo al arrancar.
**Motivo.** Probarla no puede exigir instalar una base de datos, y un equipo merece una de verdad.
**Consecuencia.** Nada específico de un motor en las consultas. Todas las pruebas del servidor
pasan en ambos en cada subida.

### ADR-014 · Buscar en los documentos por palabras, sin embeddings
**Decisión.** BM25 en memoria sobre los fragmentos de los proyectos visibles, sin acentos y con los
plurales unidos. Sustituye a ADR-006.
**Motivo.** Con embeddings, cada documento entero saldría hacia un proveedor nada más subirlo, y la
aplicación no funcionaría sin contratar uno. Con los documentos de un equipo, buscar por palabras
responde en milisegundos y encuentra lo que se pregunta en gestión de proyectos: nombres, cláusulas,
fechas, códigos.
**Consecuencia.** «Coste» no encuentra «presupuesto». Con proveedor de IA lo compensa el modelo, que
reformula la búsqueda. Si algún día no basta, los fragmentos ya están troceados.

### ADR-015 · Prever simulando el plan
**Decisión.** La probabilidad de llegar tarde sale de recorrer el plan dos mil veces, cambiando la
duración de cada tarea, la salida de los bloqueos y los riesgos. No de una puntuación.
**Motivo.** Una puntuación dice «riesgo 68» y no dice de qué. La simulación da una probabilidad, una
fecha y qué la mueve, y contesta a «¿y si…?» con el mismo motor.
**Consecuencia.** Es tan buena como el plan. Por eso se dice en qué se apoya y se calla cuando no
hay fechas. Cuando haya proyectos cerrados con los que comparar, se calibra o se sustituye
(`docs/05` §3).

### ADR-016 · Gráficos propios sobre una capa semántica
**Decisión.** Un gráfico es una definición (qué datos, qué medida, por qué se agrupa, con qué
filtros) que el servidor calcula y la interfaz y los informes dibujan en SVG. Sin librería.
**Motivo.** El constructor, el copiloto, los paneles y los informes hablan el mismo idioma: el
modelo elige una definición válida, no escribe código. Y el mismo gráfico tiene que salir en
pantalla, en PDF y como gráfico nativo de PowerPoint y Excel.
**Consecuencia.** Dos dibujantes que mantener a la par, `frontend/src/charts` y
`backend/app/reports`, con las mismas reglas de ejes. A cambio, accesibilidad, tema oscuro y tabla
en todos.

### ADR-017 · Conector MCP de solo lectura y sin sesiones
**Decisión.** `POST /mcp` según la
[especificación](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http),
con veinte de las herramientas del copiloto y una clave personal por conexión.
**Motivo.** Es como los asistentes de otros programas consultan datos hoy, y las herramientas ya
existían, con sus permisos.
**Consecuencia.** No se puede cambiar nada desde fuera: la confirmación de una persona (ADR-009) no
se puede garantizar en un programa ajeno.

### ADR-018 · Sin conexión se lee, no se escribe
**Decisión.** Lo último que se ha visto se guarda en el dispositivo hasta siete días. Sin conexión
se enseña con un aviso, y un cambio que no llega al servidor se dice al momento: lo escrito sigue en
su campo, con un botón para reintentarlo.
**Motivo.** Un plan lo tocan varias personas a la vez. Dos cambios sin conexión sobre las mismas
fechas no se pueden juntar bien sin preguntar, y hacerlo mal es peor que no poder.
**Excepción.** Un informe que se está escribiendo se guarda solo cuando vuelve la conexión, aunque se
haya pasado a otra pantalla: sus bloques sí se pueden juntar con lo que otra persona haya cambiado.
**Consecuencia.** Al cerrar la sesión se borra la copia. Las claves, las sesiones y las
conversaciones no se guardan.

### ADR-019 · Navegadores: lo que ya funciona en todos
**Decisión.** Se usa lo que está en la última versión de Chrome, Edge, Firefox y Safari
([Baseline](https://web.dev/baseline) «newly available»). Lo que falte en alguno tiene que poder
faltar sin romper nada.
**Motivo.** Ventanas, menús y avisos nativos en vez de miles de líneas de JavaScript.
**Consecuencia.** Un navegador de hace dos años puede no servir. Cada subida se prueba en Chromium,
Firefox y WebKit.

### ADR-020 · Un proceso por instalación
**Decisión.** Avisos en directo, rutinas, límites de intentos y caché viven en la memoria de un
solo proceso.
**Motivo.** Redis y una cola añadirían dos piezas que instalar, asegurar y vigilar para servir a un
equipo o a un departamento.
**Consecuencia.** No se puede poner una segunda réplica (`docs/02` §6). Al reiniciar se cortan unos
segundos los avisos y los clientes los retoman solos.

### ADR-021 · Un informe es una foto
**Decisión.** Un informe guarda los datos con los que se hizo. Actualizarlo es una acción, y los
seis formatos salen del mismo documento.
**Motivo.** El informe que se enseñó al comité en marzo tiene que seguir diciendo lo mismo en mayo.
**Consecuencia.** Quien lo abre ve de cuándo son los datos. Un enlace público enseña lo último
guardado, no lo que esté pasando ahora.

---

## 3. Modelos de lenguaje: qué elegir y qué comprobar

El modelo es configuración y no aparece en el código. Con Anthropic, si no se dice ninguno, se toma
el más reciente de la gama alta entre los que publica el proveedor; con OpenAI y Azure OpenAI hay
que decirlo.

Lo que se le pide es acotado: elegir consultas, combinar conclusiones ya calculadas y redactar un
JSON con un esquema. Tiene que soportar **uso de herramientas** y **salida estructurada**. Un modelo
de gama media suele bastar; conviene medirlo con preguntas propias (`docs/05` §6.3).

### Retención y residencia

- **OpenAI Platform**: por defecto se retienen datos hasta 30 días para monitorización de
  abuso. La **retención cero (ZDR)** requiere un acuerdo empresarial negociado, no está
  disponible en el plan de pago por uso estándar. Existe también residencia de datos europea
  por proyecto. → **Hay que comprobar qué tiene contratado la empresa.** `[VERIFICAR]`
- **Azure OpenAI / Microsoft Foundry**: Microsoft documenta que prompts, completions,
  embeddings y datos de entrenamiento **no** están disponibles para OpenAI ni se usan para
  entrenar modelos base, y ofrece despliegues *DataZone* que mantienen el procesamiento
  dentro de la UE, claves gestionadas por el cliente y la posibilidad de solicitar
  **monitorización de abuso modificada** (sin almacenamiento para revisión humana)
  ([Data, privacy, and security](https://learn.microsoft.com/azure/foundry/responsible-ai/openai/data-privacy)).
- **Anthropic**: algunos modelos exigen que el proveedor conserve las peticiones 30 días. Quien
  tenga contratada la retención cero puede no poder usarlos: hay que elegir otro en
  `LLM_MODEL_SYNTHESIS`. `[VERIFICAR]` en el contrato.
- **Un servidor propio** compatible con Chat Completions no manda nada fuera.

Si el criterio dominante es "el dato no sale del perímetro Microsoft", **Azure OpenAI es la
opción más fácil de defender**. Si no se puede sacar nada, el motor incluido.

---

## 4. Estructura de carpetas

```
├─ backend/
│  ├─ app/
│  │  ├─ main.py  config.py  context.py  web.py
│  │  ├─ auth/  authz/          # quién es; qué proyectos ve
│  │  ├─ api/                   # direcciones: reciben, comprueban y delegan
│  │  ├─ services/              # lo que hace cada una, con la base de datos
│  │  ├─ intelligence/          # motores puros
│  │  │  ├─ health/             #   salud: reglas y umbrales
│  │  │  ├─ schedule/           #   red del plan, reajuste, líneas base, carga
│  │  │  ├─ kpi/                #   valor ganado, KPI y fórmulas
│  │  │  ├─ prediction/         #   simulación
│  │  │  ├─ warning/  whatif/   #   alertas; escenarios
│  │  │  └─ rag/                #   búsqueda en documentos
│  │  ├─ assistant/  llm/  mcp/ # copiloto; proveedores; conector
│  │  ├─ charts/  reports/      # gráficos; informes en cada formato
│  │  ├─ ingestion/             # Excel y documentos
│  │  ├─ models/  migrations/   # tablas y sus cambios
│  │  ├─ observability/         # registro, sin contenido
│  │  └─ dev/                   # demostración y datos inventados
│  └─ tests/
├─ frontend/
│  ├─ src/
│  │  ├─ pages/                 # una carpeta por pantalla
│  │  ├─ ui/  charts/  project/ # piezas, gráficos y lo común de un proyecto
│  │  ├─ assistant/  comments/  shell/
│  │  ├─ api/                   # cliente, con los tipos que salen del servidor
│  │  └─ sw.ts                  # abrir sin conexión
│  ├─ src-tauri/                # escritorio y móvil
│  └─ e2e/                      # recorridos en el navegador
├─ docs/
├─ .github/workflows/           # comprobaciones y publicación
├─ Dockerfile  compose.yaml  compose.https.yaml
└─ .env.example
```

---

## 5. Variables de entorno

Ningún secreto en el código ni en el repositorio. [`.env.example`](../.env.example) las enumera
todas, con para qué sirve cada una; una prueba comprueba que no falta ninguna. Las más
importantes, explicadas, en [SETUP §3](SETUP.md#3--configuración).
