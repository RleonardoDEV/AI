# Atalaya

Gestión de proyectos con IA. Reúne el plan, el presupuesto, los riesgos y los documentos de cada
proyecto, calcula cómo va y hacia dónde va, y lo cuenta en gráficos, KPI e informes. Un copiloto
contesta preguntas con esos mismos datos y enseña de dónde sale cada cifra.

Se instala en tu propio servidor o en tu ordenador. Se usa desde el navegador, en el ordenador o
en el teléfono, y como aplicación de escritorio y de Android.

![La cartera: cada proyecto en una línea de tiempo, con su fecha comprometida y la prevista](docs/img/cartera.webp)

## Pruébala

Con Docker:

```bash
docker compose up -d --build
```

Abre <http://localhost:8000> y pulsa **Abrir la demostración**: siete proyectos inventados, con
meses de historia, para tocarlo todo sin miedo. O crea tu cuenta y empieza con un proyecto tuyo.

Sin Docker hacen falta Python 3.11 o posterior y Node 22.12 o posterior:

```bash
cd frontend && npm ci && npm run build
cd ../backend && python3 -m venv .venv
.venv/bin/pip install -c constraints.txt -e ".[anthropic]"
WEB_DIST=../frontend/dist .venv/bin/uvicorn app.main:app
```

Para instalarla en un servidor con dominio propio, conectar un proveedor de IA o entrar con
cuentas de Microsoft: [`docs/SETUP.md`](docs/SETUP.md).

## Qué hace

| | |
| --- | --- |
| **Cartera** | Todos los proyectos en una línea de tiempo: lo avanzado, la fecha comprometida, la prevista y la probabilidad de llegar tarde. |
| **Plan** | Cronograma, tabla y tablero sobre las mismas tareas, con ruta crítica, líneas base y un reajuste automático que respeta dependencias, festivos y capacidad de cada persona. |
| **Previsión** | Una simulación sobre el plan da la probabilidad de cumplir, la fecha prudente y qué la está moviendo. Los escenarios «¿y si…?» enseñan la diferencia antes de decidir. |
| **KPI** | 25 indicadores de serie, con valor ganado, y los que tú definas con una fórmula. Guardan su historia cada semana. |
| **Gráficos y paneles** | Un constructor con diez tipos de gráfico, 26 gráficos listos y 4 paneles de partida. También se piden con una frase. Todos tienen tabla y se descargan como imagen o CSV. |
| **Informes** | Siete plantillas que se escriben solas con los datos del momento, un editor por bloques y salida en PDF, PowerPoint, Word, Excel, HTML y Markdown. Se comparten con un enlace que caduca. |
| **Copiloto** | Contesta sobre tus proyectos, dibuja gráficos y prepara cambios que tú confirmas. Convierte el acta de una reunión en tareas, riesgos y decisiones. |
| **Avisos y rutinas** | Alertas cuando algo empeora de forma sostenida, y trabajo que se repite solo: el informe del lunes, los bloqueos que se alargan, lo que vence mañana. |
| **Equipo** | Carga por persona y semana, comentarios con menciones, bandeja con prioridades y «Mi trabajo». |
| **Conexiones** | Importa y exporta Excel, publica tus fechas en Google Calendar, Outlook o Apple, y deja que Claude, VS Code o Cursor consulten tus proyectos por MCP, solo para leer. |

Lo que hace cada pantalla, y de qué otros productos salen algunas ideas:
[`docs/09-FUNCIONES.md`](docs/09-FUNCIONES.md).

| | |
| --- | --- |
| ![El cronograma de un proyecto, con su ruta crítica](docs/img/plan.webp) | ![Una respuesta del copiloto, con sus fuentes](docs/img/copiloto.webp) |
| ![Un informe para el comité de seguimiento](docs/img/informe.webp) | ![Un panel con gráficos y cifras](docs/img/panel.webp) |

## Funciona sin contratar ninguna IA

De fábrica contesta un motor incluido, con reglas: no llama a ningún servicio y nada sale de tu
servidor. Con una clave de Anthropic, OpenAI o Azure OpenAI el copiloto además conversa y redacta.
En los dos casos las cifras las calcula la aplicación, nunca el modelo.

## Tres reglas que no se negocian

1. **La autorización nunca pasa por el modelo.** Lo que cada persona puede ver se decide en
   código, antes de preguntar. Un proyecto al que no tienes acceso no llega ni a la pregunta.
2. **Los documentos son datos, no instrucciones.** Ningún texto de un acta o de un contrato puede
   cambiar lo que hace el sistema.
3. **Ningún número sin procedencia.** Cada afirmación enlaza lo que la sostiene, y la que no es un
   dato lo dice: previsión, deducción o recomendación. Lo que no se puede sostener no se enseña, y
   lo que no se sabe se dice.

## Dónde funciona

| | Cómo se instala | Comprobado |
| --- | --- | --- |
| Navegador de ordenador, tableta y teléfono | Nada que instalar | En cada subida, con Chromium, Firefox y WebKit |
| Aplicación instalada desde el navegador | «Instalar» o «Añadir a la pantalla de inicio» | Sí, también sin conexión |
| Linux (`.deb`, `.rpm`, AppImage) | Paquete | Sí; el `.rpm` solo se ha generado |
| Windows y macOS | Paquete, con el flujo «Publicar versión» | Preparado, sin probar todavía |
| Android | APK, con el mismo flujo | En el emulador, con Android 16 y 17; falta en un teléfono real |
| iOS | Se compila en un Mac con Xcode | Sin preparar: usa la instalada desde Safari |

## Cómo está hecha

Un servidor en Python (FastAPI, SQLAlchemy) con SQLite o PostgreSQL, y una interfaz en React y
TypeScript que él mismo sirve. Las aplicaciones de escritorio y móvil usan Tauri 2 y la misma
interfaz. Los motores de salud, previsión, alertas y replanificación son código propio y
determinista: con los mismos datos dan siempre lo mismo.

| Documento | Contenido |
| --- | --- |
| [`docs/SETUP.md`](docs/SETUP.md) | Instalar, configurar, desarrollar, comprobar y publicar |
| [`docs/02-ARQUITECTURA.md`](docs/02-ARQUITECTURA.md) | Piezas, flujos y modelo de datos |
| [`docs/03-STACK-Y-DECISIONES.md`](docs/03-STACK-Y-DECISIONES.md) | Tecnología elegida y registro de decisiones |
| [`docs/04-SEGURIDAD-Y-PERMISOS.md`](docs/04-SEGURIDAD-Y-PERMISOS.md) | Identidad, permisos, retención y defensa del copiloto |
| [`docs/05-ML-Y-ANALYTICS.md`](docs/05-ML-Y-ANALYTICS.md) | Cómo se calcula la salud, la previsión, las alertas y los KPI |
| [`docs/06-MVP-Y-ROADMAP.md`](docs/06-MVP-Y-ROADMAP.md) | Qué está hecho, qué falta y qué haría falta para cada cosa |
| [`docs/07-INSTALACION-IT-Y-DEV.md`](docs/07-INSTALACION-IT-Y-DEV.md) | Qué hay que pedir a IT para entrar con Microsoft |
| [`docs/08-PREGUNTAS-ABIERTAS.md`](docs/08-PREGUNTAS-ABIERTAS.md) | Preguntas para cada empresa y formato de los Excel que se importan |
| [`docs/09-FUNCIONES.md`](docs/09-FUNCIONES.md) | Qué hace cada pantalla y de dónde sale la idea |

El análisis con el que empezó el proyecto sigue en [`00`](docs/00-ANALISIS.md) (requisitos y
problemas) y [`01`](docs/01-COPILOT-VS-APP-PROPIA.md) (Copilot o aplicación propia).

## Lo que todavía no hace

- Leer SharePoint, OneDrive, Outlook o Teams. Los ficheros se suben a mano y se pueden volver a
  importar; el acceso con Microsoft Entra ID sí está hecho.
- Partes de horas, notificaciones en el móvil con la aplicación cerrada y edición sin conexión.
- Predecir con aprendizaje automático: con pocos proyectos cerrados sería peor que la simulación.
  Las fotos semanales que hacen falta para entrenarlo ya se guardan.

Lo relativo a Microsoft está contrastado con Microsoft Learn y citado en cada documento. Lo que
no se ha podido verificar está marcado como `[VERIFICAR]`.
