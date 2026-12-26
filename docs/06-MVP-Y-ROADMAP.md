# 06 — Qué está hecho y qué viene después

El plan de partida era un MVP de una persona, en su portátil, en seis sprints. Se ha llegado más
lejos en casi todo —varias personas, servidor, web, escritorio— y se queda corto en una cosa: **no
lee SharePoint**. Los ficheros se suben a mano.

---

## 1. Los 14 requisitos del MVP

| # | Requisito | Estado |
| --- | --- | --- |
| 1 | Login con Microsoft | **Hecho.** Probado contra un Entra ID simulado que firma como el de verdad; falta probarlo en una organización real |
| 2 | Identificar al usuario | **Hecho.** Por su identificador de Entra (`oid`), nunca por el correo |
| 3 | Acceder a un SharePoint autorizado | **Falta** |
| 4 | Seleccionar carpeta o proyecto | **A medias.** Los proyectos se dan de alta o se crean desde un Excel; la carpeta llegará con SharePoint |
| 5 | Leer Excel | **Hecho**, subiendo el fichero: plan, riesgos, equipo y presupuesto, con vista previa antes de guardar |
| 6 | Leer documentos | **Hecho**: PDF, Word, PowerPoint y texto |
| 7 | Indexar documentos | **Hecho**, por palabras ([ADR-014](03-STACK-Y-DECISIONES.md#adr-014--buscar-en-los-documentos-por-palabras-sin-embeddings)) |
| 8 | Analizar la información | **Hecho** |
| 9 | Preguntar al asistente | **Hecho**, con el motor incluido o con un proveedor de IA |
| 10 | Project Health | **Hecho.** Siete dimensiones con sus razones ([docs/05 §1](05-ML-Y-ANALYTICS.md#1-project-health--motor-de-reglas-no-llm)) |
| 11 | Riesgos | **Hecho**, del registro y de señales calculadas |
| 12 | Early Warnings | **Hecho** ([docs/05 §2](05-ML-Y-ANALYTICS.md#2-early-warning--detección-de-tendencia-sobre-snapshots)) |
| 13 | Predicción de retraso | **Hecho**, simulando el plan ([ADR-015](03-STACK-Y-DECISIONES.md#adr-015--prever-simulando-el-plan)) |
| 14 | Mostrar las fuentes | **Hecho**, en todas las pantallas y en los informes |

---

## 2. Lo que se ha añadido al plan

Lo que hace cada parte y de dónde sale la idea está en [docs/09](09-FUNCIONES.md).

- **Un plan que se trabaja aquí**, no solo se lee: tabla, tablero y Gantt, camino crítico, líneas
  base y reajuste automático con la capacidad del equipo.
- **Indicadores y paneles propios**: 25 KPI de serie, los que se quieran añadir con una fórmula, y
  gráficos que se construyen eligiendo qué medir.
- **Informes** por bloques, en PDF, PowerPoint, Word, Excel, HTML y Markdown, que se pueden compartir
  con un enlace que caduca.
- **Objetivos** ligados a KPI y **rutinas** que vigilan y avisan.
- **De un acta a tareas propuestas**, que revisa una persona antes de guardarlas.
- **Varias personas** con roles, comentarios, menciones y una bandeja que separa lo que pide respuesta
  de lo que solo informa.
- **En cualquier dispositivo**: navegador, aplicación instalable, escritorio y Android, con lectura
  sin conexión.
- **Conectada con lo demás**: calendario al que suscribirse y un conector de solo lectura para usar
  los datos desde otros asistentes.

---

## 3. Lo que falta, y qué hace falta para cada cosa

### Lo siguiente

| Qué | Qué hace falta antes |
| --- | --- |
| Leer SharePoint y OneDrive | Que IT elija cómo dar el permiso ([docs/04 §2](04-SEGURIDAD-Y-PERMISOS.md#2-permisos-de-microsoft-graph-para-cuando-se-lea-sharepoint)) y un sitio de prueba |
| Avisos por correo o Teams | Lo mismo, y decidir si el servidor puede guardar permisos para actuar sin la persona delante (docs/04, punto A12) |
| Aplicaciones firmadas | Cuentas de desarrollador de Apple y Google, y un certificado para Windows ([SETUP §12](SETUP.md#firmas)) |
| Aplicación para iPhone y iPad | Un Mac con Xcode. Mientras tanto, desde Safari se añade a la pantalla de inicio |

### Cuando haya datos

| Qué | Qué hace falta antes |
| --- | --- |
| Previsión que aprende de vuestra historia | Al menos 50 proyectos cerrados o 500 fotos semanales, y que acierte más que la simulación ([docs/05 §3](05-ML-Y-ANALYTICS.md#31--elección-de-modelo-según-los-datos-disponibles)) |
| Comparar con proyectos parecidos | Entre 10 y 15 proyectos cerrados |
| Buscar por significado, además de por palabras | Preguntas reales que hoy no se encuentren |

### Si se echa en falta

- **Partes de horas.** El avance y el coste se anotan en cada tarea, no por día y persona.
- **Notificaciones en el móvil** con la aplicación cerrada. Exigen un servicio externo que las
  entregue.
- **Más de un servidor a la vez** ([ADR-020](03-STACK-Y-DECISIONES.md#adr-020--un-proceso-por-instalación)).
- **Conectar Jira, Azure DevOps, ServiceNow, MS Project o Power BI.**
- **Planon, IBM TRIRIGA y 3DEXPERIENCE.** Son las plataformas del negocio y, a la larga, la
  integración más valiosa: datos de proyecto reales en vez de Excel intermedios. Van al final por lo
  que cuesta estudiar la API, las licencias y los permisos de cada una, no por falta de valor.

Cada conexión nueva tiene su propia forma de identificarse y necesita su propio análisis de seguridad.

---

## 4. Cuándo dar cada paso

No por calendario, sino por lo que se haya comprobado:

| Paso | Condición |
| --- | --- |
| Usarla en serio | Cuatro semanas con proyectos reales y los criterios de [docs/05 §6.3](05-ML-Y-ANALYTICS.md#63--cómo-evaluarlo-4-semanas-de-uso-real) cumplidos |
| Mandar alertas por correo o Teams | Menos de un 30 % de falsas alarmas |
| Pasar de simular a aprender | El modelo gana a la simulación en proyectos que no ha visto |
| Abrirla a toda la organización | Revisión de Security ([docs/04 §6](04-SEGURIDAD-Y-PERMISOS.md#6-puntos-que-it--security-deben-validar)) y una prueba con dos personas de permisos distintos: ninguna ve lo de la otra |
