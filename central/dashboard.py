from datetime import datetime, time
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from base_datos import mongo_disponible, consultar_lecturas
from resumen import calcular_estadisticas, armar_mensaje, pedir_resumen, enviar_telegram, registro, GEMINI_MODEL

# Colores de cada fuente (verde y morado como en el diagrama, en tonos claros para que se vean en fondo oscuro)
COLORES = {"MQTT": "#4CAF50", "Telegram": "#6A1B9A"}

SEGUNDOS_SIN_DATOS = 30  # El nodo publica cada 10 s; si pasan más de 30 s sin lecturas, corto la línea

# Lo que elijo en el filtro y las fuentes que eso significa en MongoDB
OPCIONES_FUENTE = {
    "Ambas": ["mqtt", "telegram"],
    "MQTT": ["mqtt"],
    "Telegram": ["telegram"]
}

st.set_page_config(page_title="Microinvernadero", layout="wide")
st.title("Microinvernadero: historial de mediciones")
st.caption("Lecturas automáticas (MQTT) y manuales (Telegram) guardadas en MongoDB")

# Sin MongoDB no hay nada que mostrar, así que paro aquí con un aviso
if not mongo_disponible():
    st.error("No pude conectarme a MongoDB. Revisa que el servicio esté prendido y el MONGO_URI del .env.")
    st.stop()


# Filtros (barra lateral)

st.sidebar.header("Filtros")
fuente_elegida = st.sidebar.selectbox("Fuente", list(OPCIONES_FUENTE.keys()))

hoy = datetime.now().date()
st.sidebar.subheader("Periodo")
fecha_desde = st.sidebar.date_input("Desde (fecha)", value=hoy)
hora_desde = st.sidebar.time_input("Desde (hora)", value=time(0, 0), step=60)
fecha_hasta = st.sidebar.date_input("Hasta (fecha)", value=hoy)
hora_hasta = st.sidebar.time_input("Hasta (hora)", value=time(23, 59), step=60)

# Junto fecha y hora; astimezone() les pone mi zona horaria para que MongoDB las compare bien con UTC
desde = datetime.combine(fecha_desde, hora_desde).astimezone()
hasta = datetime.combine(fecha_hasta, hora_hasta).replace(second=59).astimezone()

st.sidebar.button("Actualizar")  # Al pulsarlo Streamlit vuelve a correr el script y trae lo nuevo
resumir = st.sidebar.button("Resumir periodo", type="primary")  # Vale True solo en la ejecución en que lo pulso

if desde > hasta:
    st.warning("La fecha de inicio es posterior a la fecha de fin. Corrige el periodo.")
    st.stop()


# Consulta a MongoDB

fuentes = OPCIONES_FUENTE[fuente_elegida]
lecturas = consultar_lecturas(fuentes, desde, hasta)
texto_periodo = f"del {desde:%Y-%m-%d %H:%M} al {hasta:%Y-%m-%d %H:%M}"
texto_fuente = "MQTT ni de Telegram" if fuente_elegida == "Ambas" else fuente_elegida


# Resumen con IA (solo cuando pulso el botón)

# Pasa las estadísticas a una tabla para mostrarlas al lado del resumen
def tabla_estadisticas(estadisticas):
    filas = []
    for fuente, e in estadisticas.items():
        filas.append({
            "Fuente": "MQTT" if fuente == "mqtt" else "Telegram",
            "Lecturas": e["lecturas"],
            "Temp. mín (°C)": e["temp_min"], "Temp. máx (°C)": e["temp_max"], "Temp. promedio (°C)": e["temp_promedio"],
            "Hum. mín (%)": e["hum_min"], "Hum. máx (%)": e["hum_max"], "Hum. promedio (%)": e["hum_promedio"]
        })
    return pd.DataFrame(filas)


# Calcula las cifras, le pide el texto a Gemini, lo muestra y lo envía por Telegram
def resumir_periodo():
    st.subheader("Resumen del periodo")
    detalle = f"{fuente_elegida}, {texto_periodo}"

    # 1. Sin lecturas no llamo al modelo: aviso en el panel y lo dejo en el registro
    if len(lecturas) == 0:
        st.warning("No hay lecturas en el periodo seleccionado, así que no consulté el modelo de IA.")
        registro.info(f"Resumir periodo ({detalle}): 0 lecturas. No se hizo ninguna solicitud al modelo.")
        return

    # 2. Calculo las estadísticas con Python, sin IA
    estadisticas = calcular_estadisticas(lecturas)
    st.dataframe(tabla_estadisticas(estadisticas), hide_index=True, width="stretch")

    # 3. Le paso a Gemini solo el periodo, las fuentes y las cifras
    registro.info(f"Resumir periodo ({detalle}): {len(lecturas)} lecturas. Envío la solicitud a {GEMINI_MODEL}.")
    try:
        with st.spinner("Gemini está redactando el resumen..."):
            texto = pedir_resumen(armar_mensaje(texto_periodo, fuentes, estadisticas))
    except Exception as error:
        st.error(f"No pude obtener el resumen de Gemini: {error}")
        registro.error(f"Gemini falló: {error}")
        return
    registro.info(f"Gemini respondió: {texto}")
    st.success(texto)

    # 4. Envío exactamente el mismo texto por Telegram
    try:
        enviar_telegram(texto)
        st.caption("El mismo texto se envió por Telegram al operador.")
        registro.info("Resumen enviado por Telegram.")
    except Exception as error:
        st.error(f"No pude enviar el resumen por Telegram: {error}")
        registro.error(f"Telegram falló: {error}")


if resumir:
    resumir_periodo()

# Si no hay registros muestro un mensaje, nunca gráficos ni valores en cero
if len(lecturas) == 0:
    st.info(f"No hay lecturas de {texto_fuente} {texto_periodo}.")
    st.stop()

# Paso los documentos a una tabla con nombres claros y la hora en mi zona horaria
tabla = pd.DataFrame({
    "Fecha y hora": [l["fecha_hora"].astimezone().replace(tzinfo=None) for l in lecturas],
    "Fuente": ["MQTT" if l["fuente"] == "mqtt" else "Telegram" for l in lecturas],
    "Temperatura (°C)": [l["temperatura_c"] for l in lecturas],
    "Humedad (%)": [l["humedad_pct"] for l in lecturas],
    "Luz (%)": [l.get("luz_pct") for l in lecturas]  # Las de Telegram no tienen luz, quedan vacías
})

cantidad_mqtt = (tabla["Fuente"] == "MQTT").sum()
cantidad_telegram = (tabla["Fuente"] == "Telegram").sum()
st.write(f"**{len(tabla)} lecturas** {texto_periodo}: {cantidad_mqtt} de MQTT y {cantidad_telegram} de Telegram.")


# Gráficos

# Mete un valor vacío donde el nodo dejó de publicar; Plotly corta la línea en cada vacío
def cortar_huecos(datos, columna):
    fechas = []
    valores = []
    anterior = None
    for fecha, valor in zip(datos["Fecha y hora"], datos[columna]):
        if anterior is not None and (fecha - anterior).total_seconds() > SEGUNDOS_SIN_DATOS:
            fechas.append(anterior)
            valores.append(None)  # None = aquí no hubo datos
        fechas.append(fecha)
        valores.append(valor)
        anterior = fecha
    return fechas, valores


# Hace el gráfico: MQTT como línea (cortada en los huecos) y Telegram como puntos sueltos
def grafico(columna, titulo):
    figura = go.Figure()
    mqtt = tabla[tabla["Fuente"] == "MQTT"]
    telegram = tabla[tabla["Fuente"] == "Telegram"]

    if len(mqtt) > 0:
        fechas, valores = cortar_huecos(mqtt, columna)
        figura.add_trace(go.Scatter(x=fechas, y=valores, name="MQTT", mode="lines+markers",
                                    line=dict(color=COLORES["MQTT"], width=1.5), marker=dict(size=3), connectgaps=False))

    # Las manuales son lecturas aisladas: si las uno con una línea parecería que medí todo el tiempo
    if len(telegram) > 0:
        figura.add_trace(go.Scatter(x=telegram["Fecha y hora"], y=telegram[columna], name="Telegram",
                                    mode="markers", marker=dict(color=COLORES["Telegram"], size=11)))

    # Le dejo margen arriba y abajo al eje, así ningún dato queda pegado o cortado en el borde
    minimo = tabla[columna].min()
    maximo = tabla[columna].max()
    margen = max((maximo - minimo) * 0.25, 1)  # Un cuarto del rango, y mínimo 1 unidad
    figura.update_yaxes(range=[minimo - margen, maximo + margen])

    figura.update_layout(title=titulo, xaxis_title="Fecha y hora", yaxis_title=columna, legend_title="Fuente")
    figura.update_xaxes(tickformat="%Y-%m-%d\n%H:%M")
    figura.update_traces(hovertemplate="Fuente: %{fullData.name}<br>Fecha: %{x|%Y-%m-%d %H:%M:%S}<br>"
                                       + columna + ": %{y}<extra></extra>")
    return figura


columna_izquierda, columna_derecha = st.columns(2)
columna_izquierda.plotly_chart(grafico("Temperatura (°C)", "Temperatura (°C)"), width="stretch")
columna_derecha.plotly_chart(grafico("Humedad (%)", "Humedad relativa (%)"), width="stretch")


# Tabla con el detalle de cada medición

st.subheader("Detalle de las mediciones")
st.dataframe(
    tabla,
    hide_index=True,
    width="stretch",
    column_config={"Fecha y hora": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm:ss")}
)
