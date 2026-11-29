import os
from datetime import datetime, timezone
from dotenv import load_dotenv
from pymongo import MongoClient, ASCENDING, DESCENDING

# Leo la dirección de MongoDB del .env; si no está, uso la local
load_dotenv()
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")

# Me conecto; tz_aware hace que las fechas vuelvan marcadas como UTC
cliente_mongo = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000, tz_aware=True)
coleccion = cliente_mongo["microinvernadero"]["lecturas"]  # Base "microinvernadero", colección "lecturas"


# Comprueba que MongoDB está prendido antes de arrancar; devuelve True o False
def mongo_disponible():
    try:
        cliente_mongo.admin.command("ping")
        return True
    except Exception:
        return False


# Crea el índice por fuente y fecha, así las consultas del historial no recorren toda la colección
def preparar_indices():
    coleccion.create_index([("fuente", ASCENDING), ("fecha_hora", DESCENDING)])


# Guarda una lectura válida como un documento; la luz solo se agrega si vino
def guardar_lectura(fuente, temperatura, humedad, luz=None):
    documento = {
        "fecha_hora": datetime.now(timezone.utc),  # Hora de recepción en UTC, que es como MongoDB guarda las fechas
        "fuente": fuente,                           # "mqtt" o "telegram"
        "temperatura_c": temperatura,
        "humedad_pct": humedad
    }
    if luz is not None:
        documento["luz_pct"] = luz  # A las lecturas de Telegram nunca les invento la luz
    coleccion.insert_one(documento)
    return documento


# Devuelve la lectura más reciente de una fuente, o None si esa fuente no tiene datos
def ultima_lectura(fuente):
    return coleccion.find_one({"fuente": fuente}, sort=[("fecha_hora", DESCENDING)])


# Trae el historial de las fuentes pedidas entre dos fechas, de la más vieja a la más nueva
def consultar_lecturas(fuentes, desde, hasta):
    filtro = {
        "fuente": {"$in": fuentes},                   # $in: que la fuente sea alguna de la lista
        "fecha_hora": {"$gte": desde, "$lte": hasta}  # $gte: mayor o igual, $lte: menor o igual
    }
    return list(coleccion.find(filtro, {"_id": 0}).sort("fecha_hora", ASCENDING))  # {"_id": 0} no me trae el _id


# Convierte la fecha UTC a la hora de mi computador para mostrarla
def hora_local(fecha):
    return fecha.astimezone().strftime("%Y-%m-%d %H:%M:%S")
