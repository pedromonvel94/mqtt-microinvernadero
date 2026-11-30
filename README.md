# Microinvernadero didáctico con MQTT

Proyecto de la asignatura Tecnologías Emergentes (IU Digital de Antioquia). Cada actividad evaluada amplía el mismo sistema:

| Actividad | Qué agrega | Carpetas |
|---|---|---|
| EA1 | Dos nodos Python simulados que publican por MQTT y un suscriptor que valida y analiza los datos (secuencial vs paralelo) | `nodos/`, `suscriptor/`, `resultados/` |
| EA2 | Programa central que recibe la telemetría MQTT de `sim_ambiente_01` y acepta mediciones manuales por Telegram | `central/` |
| EA3 | Historial en MongoDB, dashboard con gráficos y filtros, y resumen del periodo con IA (Gemini) enviado por Telegram | `central/` |

Cada entrega queda marcada con una etiqueta de git (`entrega-ea1`, `entrega-ea2`, ...).

## Requisitos

- Python 3.12
- Broker Mosquitto en el mismo computador (`localhost:1883`)
- Para la EA2: una cuenta de Telegram y un bot creado con @BotFather
- Para la EA3: MongoDB Community Server en el mismo computador (`localhost:27017`) y una API key de Gemini creada en Google AI Studio

## Instalación

Desde la carpeta del proyecto, en PowerShell:

```
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Verificar que Mosquitto y MongoDB estén corriendo:

```
Get-Service mosquitto
Get-Service MongoDB
```

## EA1: nodos simulados y suscriptor

Cada comando en su propia terminal, con el venv activado:

```
python suscriptor/suscriptor.py secuencial      (o paralelo)
python nodos/sim_ambiente_01.py
python nodos/sim_vib_01.py secuencial 5         (o paralelo 5)
```

- `sim_ambiente_01` publica temperatura, humedad y luz cada 10 s en `emergentes/microinvernadero/ambiente/sim_ambiente_01`.
- `sim_vib_01` publica lotes de 100 muestras de vibración por segundo en `emergentes/microinvernadero/vibracion/sim_vib_01`.
- El suscriptor valida cada mensaje, detecta duplicados y saltos de `sequence`, analiza cada lote (RMS, pico y desviación estándar) y guarda el resumen de cada corrida en `resultados/resultados.csv`.

## EA2: mediciones automáticas y manuales con Telegram

### Configuración

1. Copiar `.env.example` con el nombre `.env`.
2. Llenar `TELEGRAM_TOKEN` con el token de @BotFather y `TELEGRAM_CHAT_ID` con el número del chat privado autorizado.

El archivo `.env` está en el `.gitignore`: el token nunca queda en el código ni en el repositorio.

### Ejecución

En dos terminales, con el venv activado:

```
python central/central.py
python nodos/sim_ambiente_01.py
```

El nodo `sim_ambiente_01` de la EA1 se usa sin modificarlo: el programa central solo se suscribe a su topic.

### Comandos del bot

| Comando | Qué hace |
|---|---|
| `/medir <temperatura> <humedad>` | Registra una lectura manual. Ejemplo: `/medir 24.5 68` |
| `/estado` | Muestra la última lectura de MQTT y la de Telegram por separado (o "sin datos todavía") |
| `/ayuda` | Muestra los comandos disponibles |

### Cómo funciona

- MQTT corre en segundo plano (`loop_start`) y Telegram en primer plano (`run_polling`, long polling sin webhook), así los dos canales funcionan al mismo tiempo.
- La última lectura de cada fuente se guarda por separado; ninguna fuente sobrescribe a la otra. En la EA2 se guardaba en memoria; desde la EA3 se guarda en MongoDB.
- `/medir` valida que los dos valores sean números finitos (`math.isfinite`, para rechazar `nan` e `inf`) y que la humedad esté entre 0 y 100. Si la entrada es inválida, responde el motivo y la última lectura no cambia.
- El bot solo atiende el chat autorizado; los mensajes de otras personas se ignoran.
- Solo puede haber un programa usando el bot a la vez; si aparece el error `Conflict`, hay otra instancia abierta.

## EA3: historial en MongoDB, dashboard y resumen con IA

### Configuración

Además de las variables de la EA2, el archivo `.env` necesita:

| Variable | Qué es |
|---|---|
| `MONGO_URI` | Dirección de MongoDB. Por defecto `mongodb://localhost:27017` |
| `GEMINI_API_KEY` | API key de Gemini, creada en Google AI Studio |
| `GEMINI_MODEL` | Modelo que redacta el resumen. Por defecto `gemini-3.5-flash-lite` |

La API key, igual que el token del bot, solo vive en el `.env`.

### Ejecución

En tres terminales, con el venv activado:

```
python nodos/sim_ambiente_01.py
python central/central.py
streamlit run central/dashboard.py
```

El dashboard se abre en el navegador en `http://localhost:8501`. El programa central y el dashboard son dos procesos separados que comparten la misma base de datos.

### Archivos

| Archivo | Qué hace |
|---|---|
| `central/central.py` | Recibe las lecturas por MQTT y por Telegram, las valida y las guarda en MongoDB. Atiende `/medir`, `/estado` y `/ayuda` |
| `central/base_datos.py` | Conexión con MongoDB: guardar una lectura, última lectura por fuente y consulta del historial con filtros |
| `central/dashboard.py` | Dashboard en Streamlit: filtros, gráficos, tabla y botón Resumir periodo |
| `central/resumen.py` | Estadísticas por fuente, solicitud a Gemini, envío por Telegram y registro de la aplicación |

### Almacenamiento en MongoDB

Base `microinvernadero`, colección `lecturas`. Se guarda un documento por cada lectura válida:

```
{ fecha_hora: ISODate("2026-11-29T22:50:57Z"), fuente: "mqtt", temperatura_c: 24.34, humedad_pct: 55.83, luz_pct: 62.9 }
{ fecha_hora: ISODate("2026-11-29T22:49:25Z"), fuente: "telegram", temperatura_c: 24.5, humedad_pct: 68 }
```

- `fecha_hora` es la hora de recepción en el programa central, guardada en UTC y mostrada en hora local.
- `luz_pct` solo existe si vino en el mensaje MQTT; a las lecturas de Telegram no se les inventa.
- Las lecturas de MQTT y Telegram pasan por la misma validación: temperatura y humedad numéricas y finitas, y humedad entre 0 y 100. Las inválidas no se guardan.
- `/estado` consulta MongoDB, por eso muestra las últimas lecturas aunque el programa se haya reiniciado.

Para revisar los datos desde la terminal:

```
mongosh
use microinvernadero
db.lecturas.countDocuments()
db.lecturas.find({ fuente: "telegram" })
db.lecturas.find().sort({ fecha_hora: -1 }).limit(5)
```

### Dashboard

- Filtro por fuente (Ambas, MQTT o Telegram) y por periodo (fecha y hora de inicio y fin).
- Gráficos de temperatura (°C) y humedad (%) ordenados por fecha y hora. MQTT se dibuja como línea, cortada donde el nodo dejó de publicar, y Telegram como puntos sueltos.
- Al pasar el mouse por un punto se ve la fuente, la fecha, la hora y el valor. La tabla de abajo muestra el detalle de cada medición.
- Si no hay lecturas en el periodo, se muestra un mensaje en lugar de gráficos o valores en cero.

### Resumen con IA

Al pulsar **Resumir periodo**:

1. Se consultan en MongoDB las lecturas que coinciden con los filtros.
2. Si no hay lecturas, el panel lo indica, no se llama al modelo y queda registrado en `registro.log`.
3. Python calcula por cada fuente con datos el número de lecturas y el mínimo, máximo y promedio de temperatura y humedad.
4. Se envían a Gemini solo el periodo, las fuentes consultadas y esas estadísticas, con instrucciones de usar únicamente esas cifras y no inventar mediciones, tendencias ni causas.
5. El texto que devuelve el modelo se muestra junto a la tabla de estadísticas y se envía igual por Telegram al chat autorizado.

El dashboard envía el resumen con una llamada directa a la API del bot, sin escuchar mensajes, así no entra en conflicto con `central.py`.

### Registro de la aplicación

Cada solicitud de resumen queda en la consola del dashboard y en el archivo `registro.log` de la raíz del proyecto (no se sube al repositorio):

```
2026-11-29 18:25:03 [INFO] Resumir periodo (Ambas, del 2026-01-01 00:00 al 2026-01-01 23:59): 0 lecturas. No se hizo ninguna solicitud al modelo.
2026-11-29 18:29:47 [INFO] Resumir periodo (Ambas, del 2026-11-29 00:00 al 2026-11-29 23:59): 131 lecturas. Envío la solicitud a gemini-3.5-flash-lite.
```
