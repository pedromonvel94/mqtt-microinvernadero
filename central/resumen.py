import os
import asyncio
import logging
from dotenv import load_dotenv
from google import genai
from google.genai import types
from telegram import Bot

# Leo las llaves del .env, igual que en central.py
load_dotenv()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
TOKEN = os.getenv("TELEGRAM_TOKEN")
CHAT_AUTORIZADO = os.getenv("TELEGRAM_CHAT_ID")

# Cómo nombro cada fuente cuando le hablo al modelo
NOMBRES = {
    "mqtt": "MQTT (lecturas automáticas del nodo sim_ambiente_01)",
    "telegram": "Telegram (lecturas manuales del operador)"
}

# Instrucciones de sistema: las reglas que el modelo debe seguir siempre
INSTRUCCIONES = (
    "Eres el asistente del operador de un microinvernadero. "
    "Redacta un resumen breve en español (máximo 4 oraciones) con las estadísticas que te doy. "
    "Menciona el periodo. Habla solo de las fuentes consultadas; no menciones una fuente que no se consultó. "
    "Distingue las lecturas automáticas (MQTT) de las manuales (Telegram) y no mezcles sus cifras. "
    "Usa solo las cifras proporcionadas, con sus unidades (°C y %), sin cambiarlas ni redondearlas de otra forma. "
    "No inventes mediciones, tendencias, causas ni recomendaciones: los promedios no muestran cómo cambiaron los valores en el tiempo. "
    "Si una fuente no tiene lecturas, dilo. Escribe texto plano, sin Markdown ni viñetas."
)


# Registro de la aplicación: escribe en la consola y en el archivo registro.log
ARCHIVO_REGISTRO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "registro.log")
registro = logging.getLogger("microinvernadero")
if not registro.handlers:  # Así no se duplican las líneas si el módulo se carga otra vez
    registro.setLevel(logging.INFO)
    formato = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")
    for salida in [logging.StreamHandler(), logging.FileHandler(ARCHIVO_REGISTRO, encoding="utf-8")]:
        salida.setFormatter(formato)
        registro.addHandler(salida)


# Calcula, sin IA, las cifras de cada fuente que tenga datos
def calcular_estadisticas(lecturas):
    estadisticas = {}
    for fuente in ["mqtt", "telegram"]:
        temperaturas = [l["temperatura_c"] for l in lecturas if l["fuente"] == fuente]
        humedades = [l["humedad_pct"] for l in lecturas if l["fuente"] == fuente]
        if len(temperaturas) == 0:
            continue  # Esta fuente no tiene datos en el periodo, no calculo nada
        estadisticas[fuente] = {
            "lecturas": len(temperaturas),
            "temp_min": min(temperaturas),
            "temp_max": max(temperaturas),
            "temp_promedio": round(sum(temperaturas) / len(temperaturas), 2),
            "hum_min": min(humedades),
            "hum_max": max(humedades),
            "hum_promedio": round(sum(humedades) / len(humedades), 2)
        }
    return estadisticas


# Arma el mensaje para el modelo: periodo, fuentes y estadísticas (nunca las lecturas sueltas)
def armar_mensaje(texto_periodo, fuentes, estadisticas):
    consultadas = " y ".join("MQTT" if f == "mqtt" else "Telegram" for f in fuentes)
    lineas = [
        f"Periodo: {texto_periodo} (hora de Colombia).",
        f"Fuentes consultadas: {consultadas}.",
        "Estadísticas por fuente:"
    ]
    for fuente in fuentes:
        if fuente in estadisticas:
            e = estadisticas[fuente]
            lineas.append(
                f"- {NOMBRES[fuente]}: {e['lecturas']} lecturas; "
                f"temperatura mínima {e['temp_min']:g} °C, máxima {e['temp_max']:g} °C, promedio {e['temp_promedio']:g} °C; "
                f"humedad mínima {e['hum_min']:g} %, máxima {e['hum_max']:g} %, promedio {e['hum_promedio']:g} %."
            )
        else:
            lineas.append(f"- {NOMBRES[fuente]}: sin lecturas en el periodo.")
    return "\n".join(lineas)


# Le pide a Gemini que redacte el resumen y devuelve solo el texto
def pedir_resumen(mensaje):
    # Máximo 30 s y 2 intentos, así el dashboard no se queda colgado si Gemini está saturado
    opciones = types.HttpOptions(timeout=30000, retry_options=types.HttpRetryOptions(attempts=2))
    cliente = genai.Client(api_key=GEMINI_API_KEY, http_options=opciones)
    respuesta = cliente.models.generate_content(
        model=GEMINI_MODEL,
        contents=mensaje,
        config=types.GenerateContentConfig(system_instruction=INSTRUCCIONES, temperature=0.2)  # Temperatura baja = menos creatividad
    )
    if not respuesta.text:
        raise ValueError("Gemini respondió vacío")
    return respuesta.text.strip()


# Envía el texto a mi chat de Telegram; solo envía, así no choca con el bot de central.py
async def enviar(texto):
    async with Bot(TOKEN) as bot:
        await bot.send_message(chat_id=int(CHAT_AUTORIZADO), text=texto)


def enviar_telegram(texto):
    asyncio.run(enviar(texto))  # El dashboard no es async, por eso lo corro con asyncio.run
