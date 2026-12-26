# 02 — Arquitectura

Cómo está hecha la aplicación. Describe lo construido; lo previsto y sin hacer se dice en cada
sitio y está reunido en [docs/06](06-MVP-Y-ROADMAP.md).

---

## 1. Vista general

```
┌─────────────────────────────────────────────────────────────────────────────┐
│  CLIENTE · React y TypeScript, la misma interfaz en todas partes            │
│  navegador · instalada desde el navegador · escritorio y móvil (Tauri 2)    │
│  copia de lectura en el dispositivo · gráficos en SVG                       │
└──────────────┬──────────────────────────────────────────▲───────────────────┘
               │ /api/v1, JSON                            │ avisos en directo
┌──────────────▼──────────────────────────────────────────┴───────────────────┐
│  SERVIDOR · FastAPI, un solo proceso que también sirve la interfaz          │
│                                                                             │
│  SEGURIDAD   sesión ► persona ► proyectos que puede ver. Sin excepciones    │
│  ·········································································  │
│  API         recibe, comprueba el permiso y delega                          │
│  SERVICIOS   leen y escriben; cada cambio queda en la auditoría y avisa     │
│  MOTORES     calendario · salud · KPI · previsión · alertas · escenarios    │
│              sin base de datos ni red: mismos datos, mismo resultado        │
│  COPILOTO    herramientas que solo leen o proponen · motor incluido o       │
│              modelo de lenguaje · comprobación de cada frase                │
│  SALIDAS     gráficos · informes en PDF, PowerPoint, Word, Excel, HTML      │
│  SOLO        foto semanal, alertas, rutinas y borrado de lo que caduca      │
└───────┬───────────────────────┬───────────────────────────┬─────────────────┘
        │                       │ si se configura           │ si se configura
┌───────▼───────────┐  ┌────────▼───────────────┐  ┌────────▼────────────────┐
│ SQLite o          │  │ Proveedor de IA        │  │ Microsoft Entra ID      │
│ PostgreSQL        │  │ Anthropic · OpenAI ·   │  │ quién es la persona,    │
│                   │  │ Azure OpenAI · propio  │  │ nada más                │
└───────────────────┘  └────────────────────────┘  └─────────────────────────┘
```

Hay tres puertas más, cada una con su propia llave y solo para leer: `/mcp` para asistentes de IA
de otros programas, `/api/v1/calendar/….ics` para calendarios y `/s/…` para informes compartidos.

---

## 2. Decisiones estructurales

### 2.1 · La autorización ocurre antes del LLM, siempre

```
Petición ──► Sesión ──► Proyectos que puede ver ──► Leer ──► Calcular ──► LLM
                                 ▲
                     aquí termina la seguridad;
                     el LLM ya solo ve datos permitidos
```

El modelo **nunca** recibe un proyecto que la persona no pueda ver, y **nunca** tiene una
herramienta capaz de ampliar su propio alcance. Si inventa un código de proyecto, la herramienta
contesta lo mismo que si no existiera.

Todo acceso pasa por dos funciones, `choose_projects` y `require_project`
(`app/authz/projects.py`). «No existe» y «no es tuyo» dan el mismo error, para no revelar cuál de
las dos cosas pasa.

### 2.2 · Herramientas tipadas y con alcance fijado (tool calling)

El LLM no consulta la base de datos ni escribe SQL. Dispone de un catálogo cerrado de funciones,
todas con la persona inyectada por el servidor (no por el modelo):

| Herramienta | Devuelve | Tipo de dato |
| --- | --- | --- |
| `get_portfolio` | Estado de todos los proyectos visibles | `FACT`, `PREDICTION` |
| `get_project_health` | Salud por dimensión y sus razones | `FACT` |
| `get_attention` | Lo más urgente, con el siguiente paso | `FACT`, `PREDICTION`, `RECOMMENDATION` |
| `list_early_warnings` | Alertas activas | `FACT` |
| `get_recent_changes` | Qué se ha movido en los últimos días | `FACT` |
| `list_tasks`, `list_milestones` | Tareas e hitos según su situación | `FACT`, `PREDICTION` |
| `get_my_work` | Lo que quien pregunta tiene a su nombre | `FACT`, `RECOMMENDATION` |
| `compare_with_baseline` | Qué ha cambiado desde una línea base | `FACT` |
| `get_delay_prediction` | Probabilidad, fechas P50 y P80, factores | `PREDICTION` |
| `simulate_changes` | Resultado de un escenario, sin tocar los datos | `PREDICTION` |
| `list_risks`, `list_register` | Riesgos, incidencias, cambios y decisiones | `FACT` |
| `get_kpis`, `get_metric_trend` | KPI y su evolución semanal | `FACT`, `INFERENCE` |
| `get_finance`, `get_team_load` | Presupuesto con valor ganado y carga por persona | `FACT`, `INFERENCE`, `PREDICTION` |
| `get_goals` | Objetivos y si van al ritmo que hace falta | `FACT`, `INFERENCE`, `PREDICTION` |
| `search_documents` | Extractos con cita, o la lista de documentos | `FACT` (cita) |
| `find_similar_projects` | Proyectos parecidos | `INFERENCE` |
| `create_chart` | Gráfico de la capa semántica (`app/charts`) | el de sus datos |
| `propose_changes`, `propose_report`, `propose_routine`, `propose_baseline`, `propose_replan` | **Propuesta** para confirmar | `RECOMMENDATION` |

Ninguna herramienta escribe. Ninguna herramienta accede a la red exterior. Esto elimina la vía
principal de exfiltración por inyección de prompt.

Las propuestas no son una excepción: guardan junto al mensaje un cambio **descrito**, no hecho. Lo
aplica la persona pulsando un botón, con sus permisos de ese momento, por los mismos caminos que
usa la interfaz y una sola vez.

Cada herramienta devuelve sus conclusiones **ya redactadas y con evidencia**. Por eso hay dos
motores intercambiables sobre el mismo catálogo y el mismo validador:

| Motor | Cuándo | Qué hace |
| --- | --- | --- |
| Incluido (`app/assistant/local.py`) | Sin proveedor configurado, o si el proveedor falla antes de haber dicho nada | Reconoce de qué se pregunta, consulta y muestra las conclusiones tal cual. No sale nada del servidor. |
| Modelo de lenguaje (`app/assistant/engine.py`) | `LLM_PROVIDER` distinto de `local` | El modelo elige qué consultar (como mucho 8 rondas, 24 consultas y 4 minutos), combina y redacta. Cada frase se comprueba antes de mostrarse. |

Veinte de estas herramientas, las que no proponen ni dibujan, son también las que ofrece el
conector MCP (`app/mcp/server.py`). La lista es cerrada y explícita: una herramienta nueva no se
publica por descuido.

### 2.3 · Evidence Ledger: el mecanismo de trazabilidad

Cada dato que se muestra se registra como una evidencia con identificador propio:

```json
{
  "evidence_id": "ev_0007",
  "claim_type": "FACT",
  "source_system": "app",
  "source_kind": "record",
  "summary": "Hay 3 tareas críticas con retraso.",
  "locator": "PORTAL · Plan",
  "document_path": "/projects/…/plan",
  "modified_at": "2026-08-21T09:14:00Z",
  "extracted_at": "2026-08-27T22:03:11Z"
}
```

- Un dato importado cita su fichero, su hoja y su fila; uno escrito en la aplicación, la pantalla
  en la que está. Un fichero que nunca existió no se cita.
- Una previsión lleva además el modelo y su versión (`model_id`, `model_version`).
- Un extracto de un documento, el documento y la página o el apartado.

El registro vive lo que dura una respuesta: solo se pueden citar evidencias emitidas en ella.

**Validación de salida (el control contra las invenciones).** El LLM responde con *structured
output* obligatorio:

```json
{
  "statements": [
    {"text": "3 tareas críticas van con retraso",
     "claim_type": "FACT", "evidence_ids": ["ev_0007"]},
    {"text": "La probabilidad de llegar tarde es del 68 %",
     "claim_type": "PREDICTION", "evidence_ids": ["ev_0012"]},
    {"text": "El retraso se concentra en la integración",
     "claim_type": "INFERENCE", "evidence_ids": ["ev_0007", "ev_0009"]}
  ]
}
```

El servidor **comprueba cada frase antes de mostrarla** (`app/assistant/answer.py`):

1. ¿Cita algo que no existe en esta respuesta? Se descarta.
2. ¿No cita nada y no es una recomendación? Se descarta.
3. ¿Dice que es un dato, y lo que cita es una previsión? Manda lo que cita.
4. ¿Tiene una cifra que no está en lo que cita? Se muestra con esa cifra señalada: «Sin contrastar».

Las frases aparecen según se van comprobando, nunca a medias. Si no queda ninguna, se dice que no
hay datos para contestar, que es la respuesta correcta.

### 2.4 · Los números no los produce el LLM

| Salida | Origen | ¿Reproducible? |
| --- | --- | --- |
| Salud del proyecto | Reglas en Python y umbrales en YAML con versión | Sí |
| «3 tareas críticas con retraso» | Recuento sobre el plan | Sí |
| Probabilidad de llegar tarde: 68 % | Simulación del plan, con semilla fija por proyecto | Sí, con `model_version` |
| Coste final previsto | Valor ganado | Sí |
| «El riesgo ha subido por los bloqueos» | Las reglas o el LLM, a partir de lo anterior | Las reglas, sí. El LLM solo redacta |

### 2.5 · Los motores son funciones puras

`analyze(datos)` (`app/intelligence/analysis.py`) recibe los datos de un proyecto y una fecha, y
devuelve de una vez el calendario, el valor ganado, la previsión, la salud y las métricas. No lee
la base de datos ni el reloj. De ahí salen tres cosas:

- se prueba sin montar nada;
- la pantalla, el copiloto, el informe y la foto semanal enseñan la misma cifra porque es el mismo
  cálculo;
- se guarda en memoria con la **revisión** del proyecto en la clave. Cada cambio estrena revisión,
  así que no hay nada que invalidar.

---

## 3. Qué pasa cuando…

### …se pregunta «¿cómo va el portal?»

```
 1. POST /api/v1/assistant/ask ...... sesión en una cookie que no puede leer ningún script
 2. Persona y espacio ............... la sesión se busca por su huella; caducada, 401
 3. Límite .......................... 60 preguntas por hora, si contesta un proveedor de IA
 4. Caja de herramientas ............ solo con los proyectos que esa persona puede ver
 5. Motor ........................... el modelo elige qué consultar, o lo hacen las reglas
 6. Herramienta ..................... lee, calcula y deja sus frases con evidencia
 7. Comprobación .................... cada frase contra el registro de evidencias
 8. Envío ........................... pasos, frases, gráficos y propuestas según salen (SSE)
 9. Guardado ........................ la conversación, y en la auditoría solo que se preguntó
```

### …alguien mueve una tarea

```
 1. PATCH /projects/{id}/tasks/{id}   permiso de edición en ese proyecto
 2. Reglas del plan ................. fechas en orden, sin dependencias en círculo
 3. Una transacción ................. la tarea, la revisión nueva y la línea de auditoría
 4. Aviso en directo ................ «ha cambiado este proyecto», sin decir qué
 5. Cada pantalla abierta ........... vuelve a pedirlo, con los permisos de cada cual
```

El aviso no lleva datos a propósito: quien no puede ver el proyecto no se entera de nada, y no hay
una segunda vía de autorización que mantener.

### …no mira nadie

Cada hora se toma la foto semanal si falta, se evalúan las alertas, se cierran los objetivos
vencidos y se borra lo que ha caducado. Las rutinas se miran cada minuto. Todo corre dentro del
mismo proceso (ADR-020).

---

## 4. Datos que entran

```
Excel (.xlsx) ──► cabeceras reconocidas por alias (YAML) ──► fila a fila con Pydantic
                  │                                          │
                  │                                          ├─► válidas: vista previa ► guardar
                  │                                          └─► dudosas: apartadas, con el motivo
                  └─ cada dato recuerda de qué fichero y de qué hoja vino

Documentos ─────► texto por página o apartado ──► fragmentos ──► búsqueda por palabras (BM25)
(PDF, Word,       │
 PowerPoint,      └─ texto oculto o con instrucciones: se marca, se avisa y pesa menos
 texto)

Acta pegada ────► tareas, riesgos, decisiones y avances propuestos ──► la persona elige ► guardar

Una frase ──────► tarea con responsable, fecha y duración («mañana», «3 días», «@Lucía»)
```

- **Nada se adivina.** Una fecha o un estado que no se entiende aparta la fila y lo dice. Si se
  apartan demasiadas (`QUARANTINE_RATIO_UNKNOWN`), lo que dependía de esa hoja pasa a UNKNOWN.
- **Importar dos veces no duplica.** Las filas se casan por su clave, y antes de guardar se enseña
  qué entra, qué cambia y qué se quita.
- **Sin embeddings.** La búsqueda es por palabras y no manda nada fuera (ADR-014).

Leer SharePoint y OneDrive está previsto y sin hacer. Lo único que hay es la comprobación, al
arrancar, de que no se piden permisos contradictorios (`app/config.py`). Cuando se haga, cada
fragmento tendrá que guardar además su `driveItem`, para volver a comprobar el acceso antes de
enseñarlo ([docs/04 §2](04-SEGURIDAD-Y-PERMISOS.md)).

---

## 5. Modelo de datos

Todas las tablas llevan `tenant_id`, el espacio al que pertenece cada fila, y todas las consultas
filtran por él.

| Tabla | Qué guarda |
| --- | --- |
| **Personas** | |
| `tenant` | El espacio de un equipo: nombre, moneda, festivos y ajustes |
| `app_user` | Cuenta, función y, si entra con Microsoft, el identificador de su cuenta |
| `user_session` | Sesiones abiertas. De la llave, solo la huella |
| `invitation`, `one_time_key` | Invitaciones, códigos para otro dispositivo y entradas a medias |
| `project_access` | Qué puede hacer cada persona en cada proyecto |
| `audit_log` | Quién hizo qué y cuándo. **Sin contenido** |
| **Proyecto** | |
| `project` | La ficha, con su revisión y de dónde vino cada bloque de datos |
| `task` | El plan: fechas previstas y reales, horas, avance, dependencias, hitos y bloqueos |
| `risk`, `register_item` | Riesgos; incidencias, cambios de alcance y decisiones |
| `resource`, `budget_entry` | Equipo con sus ausencias; presupuesto por partida y periodo |
| `ingestion_run` | Qué se importó, cuántas filas valieron y por qué se apartó el resto |
| `baseline` | Una copia del plan para comparar después |
| **Lo que se calcula y se guarda** | |
| `project_snapshot` | **Foto semanal inmutable**, con la versión de cada motor |
| `alert`, `alert_mute` | Alertas emitidas, su historia y las reglas silenciadas |
| **Lo que crea cada cual** | |
| `kpi_definition`, `dashboard`, `report` | KPI propios, paneles e informes con los datos con que se hicieron |
| `goal`, `routine`, `routine_run` | Objetivos, rutinas y lo que hizo cada una |
| `comment`, `notification` | Comentarios y bandeja |
| `conversation`, `chat_message` | Conversaciones con el copiloto, con sus evidencias |
| `document`, `document_chunk` | Documentos troceados. El fichero original no se guarda |
| `personal_token`, `report_share` | Claves para otras aplicaciones y enlaces públicos. Solo la huella |

La salud y la previsión no tienen tabla: se calculan al momento y lo que queda es la foto semanal.
El esquema lo crea y lo actualiza Alembic al arrancar, y es el mismo en SQLite y en PostgreSQL.

---

## 6. Despliegue

| Dónde | Cómo |
| --- | --- |
| En tu ordenador | Un proceso y un fichero SQLite, con Docker o sin él |
| En un servidor | `compose.yaml` (aplicación y PostgreSQL) y `compose.https.yaml` (Caddy con certificado) |

```
internet ──► Caddy :443 ──► aplicación :8000 ──► PostgreSQL
             certificado    sin puerto público    sin puerto público
```

La imagen lleva la interfaz ya compilada, corre sin privilegios y dice en `/healthz` si está
sana. Los pasos, en [SETUP](SETUP.md).

Un proceso por instalación es una decisión, no un descuido (ADR-020). Si algún día hicieran falta
varios, habría que llevar los avisos en directo a `LISTEN/NOTIFY` de PostgreSQL y elegir quién corre
las rutinas. La opción gestionada en Azure (Container Apps, PostgreSQL Flexible Server, Key Vault)
sigue siendo válida con una sola réplica y no está preparada.

---

## 7. Observabilidad

- **Registro** con `structlog`, en JSON fuera de local: ruta sin parámetros, código, milisegundos
  y un `request_id` que también va en la respuesta. **Nunca** contenido de documentos, preguntas,
  comentarios ni llaves; hay una lista de campos que se tapan aunque alguien los escriba.
- **Auditoría** en la base de datos, separada del registro y con su propia retención. Se consulta
  en Ajustes › Actividad.
- **El copiloto** anota qué motor contestó, cuántas frases dio y cuántas descartó el validador, que
  es el indicador directo de invenciones.
- `/healthz` comprueba también la base de datos.
