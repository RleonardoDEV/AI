# 05 — Cómo se calcula: salud, alertas, previsión, escenarios y KPI

Todo lo de este documento lo hace código propio, sin modelo de lenguaje y siempre igual con los
mismos datos. Los umbrales están en ficheros YAML junto a cada motor, con un número de versión que
se guarda con cada resultado.

| Motor | Código | Umbrales |
| --- | --- | --- |
| Salud | `intelligence/health/engine.py` | `health/rules.yaml` |
| Alertas | `intelligence/warning/engine.py` | `warning/rules.yaml` |
| Previsión | `intelligence/prediction/delay.py` | `prediction/model.yaml` |
| Escenarios | `intelligence/whatif/engine.py` | los de la previsión |
| Plan, reajuste y carga | `intelligence/schedule/` | |
| KPI y valor ganado | `intelligence/kpi/` | `kpi/kpis.yaml` |
| Objetivos | `intelligence/goals.py` | `goals.yaml` |

---

## 1. Project Health — motor de reglas, no LLM

Siete dimensiones y un estado general, cada uno `GREEN / YELLOW / ORANGE / RED / UNKNOWN` y con
**razones explícitas y su evidencia**. `UNKNOWN` es un estado de primera clase: si no hay datos
fiables, se dice; nunca se pinta verde por ausencia de datos.

| Dimensión | Qué mira | Amarillo · naranja · rojo |
| --- | --- | --- |
| **Plazo** | Tareas críticas con retraso | 1 · 3 · 6 |
| | Tareas abiertas con retraso | 10 · 20 · 35 % |
| | Retraso del próximo hito | 3 · 7 · 14 días |
| | Fin previsto después de la fecha comprometida | 3 · 10 · 25 días |
| **Coste** | Gastado por encima de lo previsto | 5 · 15 · 25 % |
| | Horas por encima de lo estimado | 10 · 20 · 30 % |
| | Coste final previsto sobre el presupuesto | 5 · 15 · 25 % |
| **Equipo** | Capacidad presente las próximas cuatro semanas | 90 · 80 · 70 % |
| | Personas asignadas por encima del 100 % | 1 · 2 · 4 |
| | Ausencia de una persona clave | 3 · 5 · 10 días |
| **Dependencias** | Tareas bloqueadas | 1 · 3 · 6 |
| | Bloqueo más antiguo | 5 · 10 · 20 días |
| **Alcance** | Cambios sin resolver | 2 · 4 · 7 |
| | Coste de los cambios aprobados | 5 · 10 · 20 % |
| **Calidad** | Incidencias abiertas graves | 1 · 2 · 4 |
| | Incidencias abiertas | 5 · 10 · 20 |
| | Incidencias que se reabrieron | 10 · 20 · 35 % |
| **Cliente** | Decisiones con la fecha límite superada | 1 · 2 · 4 |
| | Decisión pendiente más antigua | 10 · 20 · 40 días |

Son valores de partida razonables; se ajustan con el juicio de quien dirige los proyectos
(`docs/08`, C3).

**Agregación.** No es una media aritmética: una media convierte un `RED` en `YELLOW` cuando
todo lo demás va bien, y eso oculta exactamente lo que hay que ver. La regla es:

```
general = el peor entre  la media ponderada  y  la peor dimensión menos un nivel
```

Es decir, con el plazo en `RED` el estado general no puede bajar de `ORANGE`. Pesos: plazo 30 %,
coste y equipo 20 %, dependencias 15 %, alcance, calidad y cliente 5 % cada una.

**Cuándo se dice que no se sabe.**

- Una dimensión sin datos queda en `UNKNOWN` y su peso se reparte entre las demás.
- Un plan sin una sola fecha no puede ir en plazo ni fuera de él: plazo queda en `UNKNOWN`.
- Una hoja importada con demasiadas filas dudosas no se usa para juzgar.
- El estado general es `UNKNOWN` si falta más de la mitad de las dimensiones, o si las que se
  conocen pesan menos de la mitad. Sin plazo, coste ni equipo no se puede decir que algo va bien.

**Ejemplo**, tal como sale en la demostración:

```
Portal de clientes: ORANGE                                      (reglas 1.2.0)

Plazo: ORANGE
  · 2 tareas críticas retrasadas                                → Plan
  · 27 % de las tareas abiertas van con retraso (4 de 15)       → Plan
  · El fin previsto supera en 8 días la fecha comprometida      → Proyección del plan

Coste: YELLOW
  · Al ritmo actual, el coste al cierre superará el presupuesto en un 7 %  → Presupuesto
```

---

## 2. Early Warning — detección de tendencia sobre snapshots

Una alerta no debe dispararse porque un valor es alto, sino porque **está empeorando**. Eso
requiere la serie temporal de `project_snapshot` (ADR-007).

**Condición de disparo** (las tres a la vez, para evitar ruido), sobre la semana actual y las tres
anteriores:

```
empeora de forma sostenida: ninguna semana mejora, al menos dos empeoran,
                            y la pendiente y la media móvil van a peor
  Y  lo acumulado llega al mínimo de la regla
  Y  el nivel de hoy ya importa
```

| Regla | Cambio mínimo | Nivel mínimo | Aviso · crítica |
| --- | --- | --- | --- |
| Probabilidad de llegar tarde | 12 puntos | 30 % | 40 · 70 % |
| Ritmo (SPI) | 0,05 | 0,95 | 0,92 · 0,82 |
| Rendimiento del gasto (CPI) | 0,05 | 0,95 | 0,92 · 0,82 |
| Tareas bloqueadas | 2 | 2 | 3 · 6 |
| Tareas vencidas | 3 | 4 | 5 · 9 |
| Incidencias abiertas | 3 | 4 | 6 · 12 |
| Decisión pendiente más antigua | 14 días | 14 días | 21 · 40 días |

Por debajo de «aviso», la alerta es informativa. El texto cuenta qué ha pasado y qué se ha movido a
la vez, con cifras que salen de la señal:

```
CRÍTICA · Portal de clientes · El riesgo de retraso no deja de subir

La probabilidad de retraso ha subido del 40 % al 80 % en 3 semanas. En el mismo periodo:
tareas abiertas vencidas de 0 a 1; exposición al riesgo de 9 puntos a 16 puntos.
```

### Gobierno de alertas (evitar el spam)

| Mecanismo | Regla |
| --- | --- |
| **Deduplicación** | Una alerta por proyecto, regla y semana |
| **Enfriamiento** | 7 días por regla y proyecto. Solo se rompe si la gravedad **sube** |
| **Una sola viva** | La nueva de una regla sustituye a la anterior; si en la misma semana se agrava, se actualiza |
| **Se cierra sola** | Cuando el valor vuelve por debajo del nivel que importa |
| **Silenciado** | Una regla en un proyecto, con motivo y fecha de fin. Queda en la auditoría |
| **Historial** | Emitida, vista, agravada y resuelta, con quién y cuándo |

Las alertas se ven en su pantalla, en el proyecto y en la bandeja de quien lo dirige, donde solo las
críticas van a la pestaña de prioridad. No se envían por correo ni por Teams: está previsto para
cuando se conozca la tasa real de falsas alarmas.

---

## 3. Previsión — simular hoy, aprender cuando haya con qué

### 3.0 · Lo que hay hoy: una simulación del plan

`delay-montecarlo` recorre el plan **dos mil veces**. En cada una:

- cada tarea pendiente dura un poco más o un poco menos, según una distribución log-normal que parte
  de una dispersión del 25 % y se ajusta con las tareas que el proyecto ya ha cerrado. Un 35 % de esa
  variabilidad es común a todo el proyecto: si no, los retrasos se compensarían entre sí;
- cada tarea bloqueada espera entre 1 y 20 días laborables, lo más probable 5, y más cuanto más
  tiempo lleve bloqueada;
- cada riesgo abierto ocurre o no según su probabilidad (10, 30 o 60 %) y añade 2, 5 o 10 días
  laborables según su impacto. Uno que ya se está mitigando ocurre la mitad de veces;
- cuentan las dependencias, los festivos, las ausencias y la sobrecarga de cada persona.

El resultado se resume en tres cosas:

| | Qué es |
| --- | --- |
| **Probabilidad de llegar tarde** | En cuántas de las dos mil se pasa de la fecha comprometida en más del margen (5 días laborables, se cambia en Ajustes) |
| **Fecha prudente** (P80) | La que se cumple en 8 de cada 10 casos |
| **Fecha en la mitad de los casos** (P50) | La que se cumple en 5 de cada 10 |

Es distinta de la **fecha prevista**, que sale de seguir el plan tal como está, sin azar.

**Con qué se compara.** Con la fecha comprometida del proyecto. Si no la tiene, con el final de la
línea base de referencia y, si tampoco hay, con la última fecha del plan.

**Cuándo calla.** Si no hay ninguna de las tres, o si todo lo pendiente tiene fechas que nadie ha
puesto, no hay previsión. Una tarea sin fechas, de la que no se sabe cuánto dura o detrás de qué va,
se cuenta como si pudiera empezar ya, pero su fecha no se enseña en ningún sitio: sería inventada.

**Siempre da lo mismo.** La semilla depende del proyecto y cada tarea tiene su propio azar: añadir
una no cambia el de las demás. Con el resultado viajan la versión del modelo y una huella de los
datos con los que se hizo.

Todo lo que sigue, hasta 3.4, es el plan para sustituirla. No está hecho.

### 3.1 · Elección de modelo según los datos disponibles

La pregunta correcta no es "¿qué modelo es mejor?" sino "¿qué modelo es honesto con N
proyectos?".

| Proyectos cerrados y limpios | Enfoque | Modelo | Por qué |
| --- | --- | --- | --- |
| **< 50** | **Nada de ML** | Reglas calibradas por expertos | Cualquier modelo memoriza el nombre del PM. Un modelo con AUC 0,95 en 30 muestras es un modelo roto |
| **50 – 300** | ML simple | **Regresión logística regularizada (L2)** con 5–10 features + calibración | Pocos parámetros, coeficientes interpretables, funciona con N pequeño, se puede auditar coeficiente a coeficiente |
| **300 – 2.000** | Gradient boosting | **LightGBM** + **SHAP** | Captura no linealidades e interacciones; maneja categóricas nativamente; rápido de entrenar y reentrenar |
| **> 2.000** | Boosting afinado | LightGBM / XGBoost, con búsqueda de hiperparámetros | El volumen ya justifica el ajuste fino |
| Cualquier N | **Redes neuronales / Deep Learning** | ❌ **No** | Datos tabulares con N pequeño-medio: el boosting gana consistentemente, es más barato, más rápido y explicable. Deep learning aquí añadiría opacidad y coste sin ganancia |

**Por qué LightGBM antes que XGBoost o Random Forest**, cuando llegue el momento:
entrenamiento más rápido, menor consumo de memoria, soporte nativo de variables categóricas
(cliente, tecnología, PM) sin one-hot, y buen comportamiento con datos desbalanceados. Random
Forest sería una alternativa razonable y más robusta con muy poco ajuste, pero calibra peor
las probabilidades, y aquí la probabilidad *es* el producto.

**Y esto es lo importante:** hoy se está en la primera fila, y es lo que hace la simulación. El
aprendizaje entrará cuando los datos lo permitan, sin reescribir: las fotos semanales que hacen
falta se guardan desde el primer día.

### 3.2 · Las cinco fases

| Fase | Qué produce | Datos que hace falta tener | Cómo se valida |
| --- | --- | --- | --- |
| **1 · Reglas y simulación** (hecha) | Salud, KPI y previsión | El plan del proyecto | Revisión de una persona experta: ¿coincide con su juicio? |
| **2 · Analytics histórico** | Comparación con proyectos anteriores, distribuciones, líneas base por cliente y tecnología | ≥ 10–15 proyectos cerrados con fechas reales | ¿Las líneas base son estables? |
| **3 · ML supervisado** | Probabilidad de retraso aprendida | ≥ 50 proyectos cerrados **o** ≥ 500 snapshots semanales etiquetados | AUC, Brier, calibración vs. baseline de reglas |
| **4 · ML predictivo** | Rango de días de retraso + factores SHAP | Los anteriores + `actual_end` fiable | MAE/RMSE, cobertura del intervalo |
| **5 · Aprendizaje continuo** | Reentrenamiento y monitorización de deriva | Snapshots continuos + resultados reales | Deriva de features, degradación de métricas, reentrenar |

**Regla de oro entre fases:** el modelo de la fase N+1 solo sustituye al de la fase N si
**supera al anterior en datos que no ha visto**. Si LightGBM no mejora a la simulación, se sigue
con la simulación. Esto se evalúa, no se asume.

### 3.3 · Definición del objetivo (crítica)

Predecir "¿este proyecto se retrasará al cierre?" da **una muestra por proyecto**. Con 60
proyectos, 60 filas. Insuficiente.

Objetivo elegido: **"¿el próximo hito se entregará con más de N días de retraso?"**, evaluado
sobre cada snapshot semanal. Con 60 proyectos × 20 semanas se obtienen ~1.200 filas, es más
accionable para el PM, y es la pregunta que realmente importa cada lunes.

### 3.4 · Prevención de fuga de información (leakage)

Es el error que arruina estos modelos, y en el listado de features del encargo está presente:

| Feature del encargo | Problema | Cómo se usa correctamente |
| --- | --- | --- |
| `actual duration` | Solo se conoce al cerrar | Excluida de features; se usa para construir la etiqueta |
| `actual hours` | Válida "as-of" | Solo horas imputadas **hasta la semana t** |
| `delayed tasks` | Válida "as-of" | Retrasos conocidos **en la semana t** |
| `previous delays` | Válida | Retrasos de proyectos **anteriores** del mismo PM/cliente, cerrados antes de t |

Y en la validación:

- **Corte temporal**: entrenar con proyectos anteriores a una fecha, validar con posteriores.
- **`GroupKFold` por `project_id`**: los snapshots del mismo proyecto están muy
  correlacionados; si caen a los dos lados del split, la métrica sube y el modelo no sirve.
- **Baseline obligatorio**: siempre se compara contra la regla determinista y contra la tasa
  base. Un modelo que no bate a "el 40 % de los proyectos se retrasan" no se despliega.

### 3.5 · Datos sintéticos

La demostración y las pruebas usan datos inventados, sin ambigüedad posible:

- Las personas y las empresas no existen; las cuentas acaban en `.demo.invalid`.
- Los proyectos llevan `is_synthetic = true` en la base de datos.
- La aplicación enseña siempre un aviso cuando hay datos inventados en pantalla, y los informes lo
  dicen también.
- Un modelo entrenado con ellos no podrá usarse con proyectos de verdad.

Sirven para comprobar que el código funciona. No sirven para afirmar nada sobre proyectos reales, y
el sistema no debe permitir confundir ambas cosas.

---

## 4. Explicabilidad

Un porcentaje sin explicación no se usa. La previsión dice cuánto pone cada causa: se parte del plan
sin sobresaltos y se activa un factor cada vez, sobre las mismas muestras. Por eso las aportaciones
**suman exactamente** la probabilidad final, y en sus mismas unidades.

```
Portal de clientes: 97 % de llegar tarde            (delay-montecarlo 1.0.0)

  Incertidumbre propia del plan                32 %
  Retrasos ya acumulados                     + 16   4 tareas abiertas con fecha superada
  Tareas bloqueadas                          + 29   2, la más antigua desde hace 13 días
  Ritmo real del equipo                      +  8   1,05 × lo previsto, en 11 tareas cerradas
  Ausencias y sobrecarga                     +  7   2 personas
  Riesgos abiertos                           +  5   4 con probabilidad e impacto
```

Reglas de presentación, no negociables:

- Siempre se ven el punto de partida y todas las aportaciones, en puntos de probabilidad.
- Se dice en qué se basa y con qué supuestos.
- Una previsión se etiqueta como previsión, también dentro de una frase del copiloto o de un informe.
- Cuando haya aprendizaje automático, lo mismo con **SHAP**, que reparte la predicción de forma
  aditiva, y diciendo con qué datos se entrenó y si hay pocos parecidos.

---

## 5. What-If — simulación, no predicción

**Qué NO se hace:** meter el escenario modificado en un modelo predictivo y presentar el resultado
como predicción. Ese modelo no estaría entrenado para razonar sobre intervenciones; sería una
correlación disfrazada de causalidad.

**Qué se hace:** aplicar el cambio a una copia del plan, volver a ejecutar el mismo motor **con el
mismo azar** y enseñar la diferencia. Lo que cambia es el cambio, no la suerte.

| Se puede probar | Cómo se trata |
| --- | --- |
| Que alguien falte unas semanas | El resto absorbe su trabajo, o sus tareas esperan. Se elige |
| Añadir una persona | Los primeros 10 días laborables rinde la mitad |
| Retrasar una tarea | Tantos días laborables |
| Que se resuelva un bloqueo | El día que se diga |
| Que cueste más o menos trabajo | En proporción a lo que queda, en una tarea, una fase o todo el plan |
| Quitar una tarea | Las que iban detrás dejan de esperarla |
| Cambiar la fecha comprometida | Mismo plan, otra meta |

Se compara la fecha prevista, la prudente, la probabilidad, la salud y la carga del equipo, con los
supuestos a la vista. Se pueden combinar varios cambios. Un escenario no toca el plan ni se guarda.

### Reajustar el plan

Es otra cosa: no pregunta qué pasaría, sino qué fechas se pueden cumplir. Coloca cada tarea
pendiente en el primer hueco que respeta sus dependencias, los festivos, las ausencias y las horas
libres de quien la lleva.

- **Nunca** cambia quién lleva una tarea, recorta trabajo ni toca lo terminado.
- Cada movimiento dice por qué: va detrás de otra, está bloqueada, esa semana ya está llena…
- Se enseña antes de aplicar, se puede dejar quieta cualquier tarea y, al aplicarlo, el plan anterior
  queda guardado como línea base para poder volver.
- Es una heurística, no un óptimo: garantiza que el plan es posible, no que sea el más corto.

---

## 6. Cómo saber si el sistema aporta valor

Objetivos propuestos para una prueba con uso real. No se han medido todavía.

### 6.1 · Calidad de las predicciones

| Métrica | Qué mide | Objetivo inicial |
| --- | --- | --- |
| AUC-ROC | Capacidad de ordenar proyectos por riesgo | > 0,70 (batir al baseline) |
| **Brier score** | **Calidad de la probabilidad** | Menor que el baseline. *Más importante que el AUC*: si el sistema dice 70 %, debe acertar ~7 de cada 10 |
| Curva de calibración | Fiabilidad de las probabilidades | Desviación < 10 puntos por decil |
| Precision / Recall / F1 | En el umbral de alerta | Recall > 0,70 con precisión > 0,50 |
| MAE / RMSE | Error en días de retraso estimados | MAE < 5 días |
| Falsos positivos | Alertas que no se materializaron | < 30 % de las alertas emitidas |
| Falsos negativos | Retrasos no anticipados | **< 20 %**. Es el error caro |
| **Early warning lead time** | Días de antelación del primer aviso | **> 14 días.** Es el KPI que justifica el proyecto |

### 6.2 · Valor para el negocio

| Métrica | Cómo se mide | Objetivo |
| --- | --- | --- |
| Reducción del tiempo de reporting | Cronometrar el informe semanal antes/después | −50 % |
| Reducción del tiempo de análisis | Tiempo hasta "sé qué pasa en mi proyecto" | de ~30 min a < 5 min |
| Adopción | Días activos por semana | ≥ 3/5 en el PoC |
| Satisfacción | Encuesta breve mensual (1–5) | ≥ 4,0 |
| Confianza en el dato | % de respuestas que el PM verifica manualmente | Decreciente en el tiempo |
| **Tasa de invención** | % de afirmaciones descartadas por el validador; queda en la auditoría de cada pregunta | < 2 % |

### 6.3 · Cómo evaluarlo (4 semanas de uso real)

1. **Semana 0 — línea base.** El PM registra cuánto tarda hoy en preparar el estado semanal y
   escribe su valoración de riesgo "a mano" para 3 proyectos.
2. **Semanas 1–4 — uso en paralelo.** El sistema calcula su valoración cada semana. Nadie
   cambia decisiones basándose solo en él.
3. **Comparación ciega.** ¿Coincide el Health del sistema con el juicio del PM? Cuando no
   coincide, ¿quién tenía razón?
4. **Evaluación del copiloto.** 30 preguntas con respuesta conocida → medir exactitud, presencia de
   citas correctas y, especialmente, **cuántas veces responde "no lo sé" cuando debía**.
5. **Criterio de éxito** (definido *antes* de empezar):
   - ≥ 80 % de las respuestas fácticas correctas y con cita válida.
   - 0 casos de acceso a información no autorizada.
   - ≥ 1 problema real detectado antes de lo que se habría detectado sin el sistema.
   - Reducción medible del tiempo de reporting.

---

## 7. KPI y valor ganado

### 7.1 · El trabajo, que es la base de todo

El avance de un proyecto no es la media de los porcentajes de sus tareas: una de dos horas no pesa
como una de dos meses. Cada tarea pesa por su **trabajo**: sus horas estimadas o, si no las tiene,
ocho horas por cada día laborable que dura. Los hitos no pesan.

| Cifra | Cómo se calcula |
| --- | --- |
| Avance | trabajo hecho ÷ trabajo total |
| SPI, ritmo | trabajo hecho ÷ trabajo que tocaba tener hecho a hoy. Vale sin presupuesto |
| CPI, rendimiento | valor ganado ÷ gasto real |
| Coste final previsto | presupuesto ÷ CPI |

Sin una sola fecha en el plan no se sabe qué tocaba tener hecho: el SPI no vale 1,00, no existe. Sin
presupuesto, el valor ganado se cuenta en horas. Y si el avance de una tarea en curso no se ha
declarado, se estima, se dice, y la previsión de coste no cuenta para la salud: sería apilar dos
suposiciones.

### 7.2 · De serie y propios

Hay 25 de serie (`kpi/kpis.yaml`): plazo, coste, riesgo, calidad, alcance, cliente y equipo. Los
propios se escriben con una fórmula sobre las mismas métricas:

```
100 * done_on_time / (done_on_time + done_late)
```

La fórmula se analiza y se evalúa con una lista cerrada de operaciones; nunca se ejecuta como código.
Si falta un operando, el KPI no vale cero: no vale nada, y se dice por qué. También se puede pedir
con una frase, y se revisa antes de guardarla.

### 7.3 · La historia de una cartera

Los KPI de varios proyectos se calculan sobre la suma, no como media de medias. Y dos semanas solo se
comparan si son comparables:

- Una semana cuenta si tenía al menos el 80 % de los proyectos habituales. Así, una foto a medias no
  dibuja un salto que no existió, y crear proyectos no borra la historia de los que ya había.
- El cambio respecto a la semana pasada se calcula **solo con los proyectos que ya estaban**. Si
  entra uno nuevo que va mal, la cartera no ha empeorado: ha crecido.
- Si el número de proyectos cambia a lo largo de un gráfico, el gráfico lo dice.
- Con monedas distintas, los importes no se suman: quedan sin valor.

### 7.4 · Objetivos

Un objetivo se mide con KPI. Lo avanzado es la parte del camino entre el valor de partida y la meta, y
se compara con la parte del plazo que ya ha pasado: 10, 20 o 35 puntos por detrás son amarillo, naranja
y rojo. Al acabar el plazo se anota el valor final y deja de moverse.
