# 08 — Preguntas abiertas y datos necesarios para empezar

Solo está aquí lo que **realmente cambia el trabajo**. Todo lo demás lo resuelvo con
decisiones razonables por defecto y lo documento.

> **Cómo está hoy.** Los apartados A, B, C y E se conservan como se escribieron, antes de empezar.
>
> | Pregunta | Situación |
> | --- | --- |
> | A1 · Qué Copilot · A4 · Qué permisos · B2 · Qué sitio | **Abiertas.** Solo hacen falta para leer SharePoint |
> | A2 · Dónde corre | Cerrada: en un portátil o en cualquier servidor con Docker |
> | A3 · Proveedor de IA | **Abierta, y ya no bloquea.** Funciona sin ninguno; admite Anthropic, OpenAI, Azure OpenAI y los compatibles |
> | B1 · Vuestros Excel | **Abierta.** Se importan con el contrato de §G; con un fichero real se añadirían los nombres que falten |
> | B3 · Cuántos proyectos | Cerrada: los que se quieran |
> | C1 · Proyectos cerrados | **Abierta.** Decide cuándo se puede pasar de simular a aprender (docs/05 §3) |
> | C2 · Qué es «retraso» | **Por confirmar.** De fábrica, pasarse más de cinco días laborables. Se cambia en Ajustes › Espacio |
> | C3 · Umbrales de salud | **Por confirmar.** Los de fábrica están en `backend/app/intelligence/health/rules.yaml` |

---

## A · Bloqueantes (necesarias antes de escribir código)

### A1 · ¿Qué Copilot tenéis exactamente?

- [ ] **Microsoft 365 Copilot** con licencia de pago (grounding en datos de trabajo)
- [ ] **Copilot Chat** incluido con M365 (solo grounding web)
- [ ] No lo sé / lo tengo que consultar con IT

**Por qué importa.** Con licencia de pago podemos usar la **Retrieval API**, que elimina por
completo el riesgo crítico de este proyecto (índice de documentos desincronizado de los
permisos, S2 en `docs/00`). Sin ella, construimos el índice nosotros con las mitigaciones ya
diseñadas. El código está preparado para las dos vías (ADR-003), pero saberlo cambia el orden
de trabajo del sprint 4.

### A2 · ¿Dónde ejecuto el PoC?

- [ ] **Mi portátil corporativo** (recomendado: coste cero, aprobación más sencilla)
- [ ] Hay suscripción de Azure disponible desde ya
- [ ] Otro (servidor interno, etc.)

**Por qué importa.** Determina el despliegue del sprint 1 y qué hay que pedir a IT.

### A3 · ¿Qué proveedor de LLM usamos?

- [ ] **OpenAI Platform** empresarial (ya contratada)
- [ ] **Azure OpenAI / Microsoft Foundry** (el dato no sale del perímetro Microsoft)
- [ ] Ambos disponibles, decide tú

**Por qué importa.** Azure OpenAI es más fácil de defender ante Security (mismas garantías
contractuales que el resto de Azure, despliegues *DataZone* en la UE, monitorización de abuso
modificable). OpenAI Platform requiere confirmar la retención contratada: por defecto son
30 días, y la retención cero exige acuerdo empresarial negociado.

**Sub-pregunta:** ¿la empresa es europea o tiene requisito de residencia de datos en la UE?

### A4 · ¿Qué permisos puede conceder IT?

- [ ] **`Sites.Selected` delegado** + concesión `read` sobre el sitio del PoC (mínimo privilegio real)
- [ ] **`Files.Read.All` + `Sites.Read.All` delegados** (necesarios para la Retrieval API)
- [ ] Todavía no lo sé

**Por qué importa.** Son excluyentes: `Files.Read.All` anula el efecto restrictivo de
`Sites.Selected`. Determina el App Registration y el proveedor de recuperación.

---

## B · Necesarias antes del sprint 3 (ingesta de Excel)

### B1 · Estructura real de vuestros Excel

Es lo que más va a determinar si la ingesta funciona a la primera. Para cada plantilla
(`Project Plan`, `Risks`, `Resources`, `Budget`) necesito:

- Nombre exacto del fichero y de las pestañas relevantes
- **En qué fila está la cabecera** (rara vez es la 1)
- Nombres exactos de las columnas, tal cual aparecen
- Valores posibles de `Status` (¿`Blocked`? ¿`Bloqueado`? ¿`On Hold`? ¿`En curso`?)
- Formato de las fechas (`dd/mm/aaaa`, texto, número de serie de Excel…)
- Si hay celdas combinadas, filas de subtotal o filas de agrupación

**La forma más eficiente:** enviar un fichero real **anonimizado** (nombres de cliente y
personas sustituidos, cifras alteradas), conservando la estructura. Con eso escribo el
`schema mapping` correcto en lugar de adivinar. Si no es posible, una captura de las 10
primeras filas de cada pestaña ya ayuda mucho.

### B2 · Sitio y carpeta del PoC

- URL exacta del sitio de SharePoint
- Ruta de la carpeta del proyecto de prueba
- ¿Es un sitio de equipo o una biblioteca en tu OneDrive? *(afecta a los permisos y a si la
  modalidad PAYG de la Retrieval API es aplicable — OneDrive queda fuera)*

### B3 · Uno o varios proyectos

¿Empezamos con **un** proyecto o con dos o tres? Con tres se ve el valor del dashboard de
cartera; con uno se avanza más rápido. **Recomendación: uno para construir, tres para probar.**

---

## C · Necesarias antes del sprint 6 (predicción y Early Warning)

### C1 · ¿Cuántos proyectos históricos cerrados hay, y en qué estado?

- Número aproximado de proyectos **cerrados** con fechas reales de inicio y fin
- ¿Están en el mismo formato de Excel que los actuales?
- ¿Hay registro de la **fecha planificada original** (línea base) o solo la final?

**Por qué importa.** Es lo que decide si estamos en la Fase 1, 2 o 3 de `docs/05` §3.2.
Sin línea base original no se puede calcular el retraso, que es la etiqueta del modelo.

**Si la respuesta es "pocos o ninguno limpio", no es un problema**: el diseño lo contempla.
Empezamos con reglas y los snapshots semanales construyen el dataset a partir de hoy.

### C2 · ¿Qué es "retraso" para vuestro negocio?

¿Un proyecto se considera retrasado si se pasa de la fecha de fin? ¿Si se pasa un hito
contractual? ¿Cuántos días de tolerancia hay? Esto define la etiqueta del modelo, y si se
define mal, todo lo demás sobra.

### C3 · Umbrales de Health

¿Tienes criterios propios ya en uso? Por ejemplo: *"a partir del 15 % de desviación es
ámbar; a partir del 25 %, rojo"*. Si los hay, los uso. Si no, propongo unos por defecto,
documentados y ajustables, y los calibramos con tu juicio durante las primeras semanas.

---

## D · Decisiones que tomo yo salvo que digas lo contrario

Para no bloquear el arranque, asumo estas por defecto. Son las vigentes:

| Decisión | Por defecto | Dónde se cambia |
| --- | --- | --- |
| Nombre de la aplicación | Atalaya, provisional | [SETUP §10](SETUP.md#10--desarrollar) dice en qué ficheros está |
| Idioma de la interfaz y de la documentación | Español | — |
| Idioma de las respuestas del asistente | Español | — |
| Búsqueda en documentos | Por palabras, sin embeddings (ADR-014) | — |
| Periodicidad de la foto del proyecto | Semanal: se actualiza durante la semana y queda cerrada al acabar | — |
| Retención del texto de los documentos | 180 días | `CHUNK_RETENTION_DAYS` |
| Zona horaria | Europa/Madrid | `TIMEZONE` |
| Calendario laboral | Lunes a viernes, sin festivos | Los festivos, en Ajustes › Espacio |
| Moneda | Euro | Ajustes › Espacio, y en cada proyecto |

---

## E · Qué hago mientras tanto

Puedo empezar **hoy** sin ninguna de las respuestas anteriores, porque lo siguiente no depende
de ellas:

1. Estructura del repositorio, `docker compose`, configuración tipada y `.env.example`
2. Esquema completo de base de datos y migraciones de Alembic
3. Motor de reglas de Health con umbrales en YAML + tests con datos sintéticos
4. Parser de Excel con `schema mapping` genérico + suite de tests con ficheros de ejemplo
   deliberadamente sucios (cabeceras desplazadas, fechas como texto, celdas combinadas)
5. Evidence Ledger, validador de salida y audit log
6. Simulador What-If determinista
7. Esqueleto del frontend y del dashboard con datos de ejemplo

Es aproximadamente el 60 % del sprint 1 al 3, y ninguna línea se pierde según cuáles sean las
respuestas.

**Lo único que sí necesito antes de empezar la parte de Microsoft (sprint 2) es A4**, porque
determina cómo se construye el App Registration.

---

## F · Decisiones cerradas (28 ago 2026)

Respuestas recibidas. Estas decisiones dejan de estar abiertas y pasan a `docs/03` como ADR.

| Pregunta | Decisión | Consecuencia |
| --- | --- | --- |
| **A1 · Copilot** | Pendiente de consultar con IT | Se arranca con `LocalVectorProvider` (pgvector). La abstracción `RetrievalProvider` permite migrar a la Retrieval API sin reescribir, si IT confirma licencia |
| **A2 · Dónde** | **Portátil corporativo** | `docker compose` en local. Sin Azure, sin nada publicado en Internet. Coste de infraestructura cero |
| **A3 · LLM** | **Sin decidir todavía** | Se implementa `LLMClient` con implementaciones para OpenAI Platform y Azure OpenAI, más una `FakeLLMClient` determinista para tests. Ninguna decisión de diseño depende de esto |
| **A4 · Permisos** | **`Sites.Selected` delegado** + concesión `read` al sitio del PoC | App Registration configurado con el ámbito estrecho. **No se pide `Files.Read.All`** (anularía la restricción). La Retrieval API queda descartada mientras esta opción esté vigente |
| **B1 · Excel** | **Plantilla canónica propia** | Se define un contrato de datos estándar (§G) y el mapeo a los ficheros reales se ajusta después mediante YAML, sin tocar código |

### Consecuencia sobre el orden de trabajo

El sprint 2 (Microsoft Graph) queda desbloqueado en cuanto IT entregue los identificadores del
App Registration. Todo lo demás se puede construir ya.

---

## G · Contrato de datos canónico (plantilla estándar)

Formato que el sistema espera por defecto. Los ficheros reales se adaptan **modificando el YAML
de mapeo**, nunca el código: `backend/app/ingestion/excel/mappings/*.yaml`.

Puede venir todo en un libro, con una hoja por tema, o en un fichero para cada cosa. Las hojas y
las columnas se reconocen en inglés y en español, sin distinguir mayúsculas ni acentos, y la
cabecera se busca en las treinta primeras filas. Hay una plantilla vacía en **Importar de Excel ›
Descargar la plantilla**, y «Descargar en Excel» da un libro con este mismo formato. Ese libro trae
además la hoja `Registro`, con incidencias, decisiones y cambios, que no se vuelve a importar.

| Tema | Nombres de hoja que se reconocen |
| --- | --- |
| Plan | `Tasks`, `Task List`, `Plan`, `Project Plan`, `Tareas`, `Planificación` |
| Riesgos | `Risks`, `Risk Register`, `Riesgos`, `Registro de Riesgos` |
| Equipo | `Resources`, `Team`, `Allocation`, `Recursos`, `Equipo` |
| Presupuesto | `Budget`, `Costs`, `Financials`, `Presupuesto`, `Costes` |

### `Project Plan.xlsx` · hoja `Tasks` o `Tareas`

| Columna | En español | Tipo | Obligatoria | Notas |
| --- | --- | --- | --- | --- |
| `Task ID` | `Id Tarea`, `ID` | texto | Sí | Único dentro del proyecto |
| `Task` | `Tarea` | texto | Sí | Descripción |
| `Phase` | `Fase` | texto | No | Agrupa el plan |
| `Owner` | `Responsable` | texto | No | |
| `Status` | `Estado` | estado | Sí | Ver tabla de estados |
| `Priority` | `Prioridad` | nivel | No | |
| `Progress` | `Avance (%)` | número 0–100 | No | |
| `Planned Start` | `Inicio Planificado` | fecha | No | |
| `Planned End` | `Fin Planificado` | fecha | Sí | Base del cálculo de retraso |
| `Actual Start` | `Inicio Real` | fecha | No | |
| `Actual End` | `Fin Real` | fecha | No | Vacío = no terminada |
| `Estimated Hours` | `Horas Estimadas` | número | No | |
| `Actual Hours` | `Horas Reales` | número | No | |
| `Milestone` | `Hito` | sí/no | No | |
| `Depends On` | `Depende De` | texto | No | `Task ID` separados por coma |
| `Critical` | `Crítica` | sí/no | No | |
| `Blocked Since` | `Bloqueada Desde` | fecha | No | |
| `Blocked Reason` | `Motivo del Bloqueo` | texto | No | |

### `Risks.xlsx` · hoja `Risks` o `Riesgos`

| Columna | En español | Tipo | Obligatoria |
| --- | --- | --- | --- |
| `Risk ID` · `Description` · `Status` | `Id Riesgo` · `Descripción` · `Estado` | texto / texto / estado | Sí |
| `Category` · `Owner` · `Mitigation` | `Categoría` · `Responsable` · `Mitigación` | texto | No |
| `Probability` · `Impact` | `Probabilidad` · `Impacto` | nivel | No |
| `Identified On` · `Due Date` | `Fecha Identificación` · `Fecha Límite` | fecha | No |

### `Resources.xlsx` · hoja `Resources` o `Equipo`

| Columna | En español | Tipo | Obligatoria |
| --- | --- | --- | --- |
| `Resource` · `Role` | `Nombre` · `Rol` | texto | La primera, sí |
| `Allocation %` | `Dedicación` | número 0–100 | No |
| `Available From` · `Available To` | `Disponible Desde` · `Disponible Hasta` | fecha | No |
| `Absence Days` | `Días Ausencia` | número | No |
| `Key Resource` | `Recurso Clave` | sí/no | No |

### `Budget.xlsx` · hoja `Budget` o `Presupuesto`

| Columna | En español | Tipo | Obligatoria |
| --- | --- | --- | --- |
| `Item` | `Concepto` | texto | Sí |
| `Category` · `Currency` · `Period` | `Categoría` · `Moneda` · `Periodo` | texto | No |
| `Planned Amount` · `Actual Amount` | `Importe Planificado` · `Importe Real` | número | No |
| `Planned Hours` · `Actual Hours` | `Horas Planificadas` · `Horas Reales` | número | No |

### Estados canónicos y sinónimos aceptados

| Canónico | Sinónimos reconocidos (sin distinguir mayúsculas) |
| --- | --- |
| `NOT_STARTED` | `not started`, `pending`, `to do`, `todo`, `new`, `open`, `pendiente`, `no iniciada`, `no iniciado`, `sin empezar` |
| `IN_PROGRESS` | `in progress`, `wip`, `ongoing`, `started`, `active`, `en curso`, `en progreso`, `iniciada` |
| `BLOCKED` | `blocked`, `on hold`, `waiting`, `impediment`, `bloqueada`, `bloqueado`, `en espera` |
| `DONE` | `done`, `completed`, `complete`, `closed`, `finished`, `completada`, `completado`, `cerrada`, `finalizada`, `terminada` |
| `CANCELLED` | `cancelled`, `canceled`, `dropped`, `descartada`, `cancelada` |

En los riesgos:

| Canónico | Sinónimos reconocidos |
| --- | --- |
| `OPEN` | `open`, `new`, `identified`, `abierto`, `abierta` |
| `MITIGATING` | `mitigating`, `in progress`, `monitoring`, `mitigando`, `en mitigación` |
| `CLOSED` | `closed`, `resolved`, `cerrado`, `cerrada` |
| `ACCEPTED` | `accepted`, `aceptado`, `aceptada` |

Los niveles (prioridad, probabilidad, impacto) se escriben `Low/Medium/High`, `baja/media/alta` o
`1/2/3`; y sí o no, `yes/no`, `sí/no`, `1/0` o una `x`.

Un valor no reconocido **no se convierte en `NOT_STARTED`**: la fila va a cuarentena con el
motivo `unknown_status`, y aparece en el informe de calidad de datos.

### Fechas

Se aceptan, en este orden: fecha nativa de Excel, número de serie de Excel, `dd/mm/aaaa`,
`dd/mm/aa`, `aaaa-mm-dd`, `dd-mm-aaaa`, `dd.mm.aaaa` y `aaaa/mm/dd`, con o sin ceros delante.
Cualquier otro formato manda la fila a cuarentena con el motivo `unparseable_date`, **nunca se
adivina**.
