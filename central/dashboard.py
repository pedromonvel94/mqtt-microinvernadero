from datetime import datetime, time
import pandas as pd
import plotly.express as px
import streamlit as st
from base_datos import mongo_disponible, consultar_lecturas

# Colores de cada fuente, los mismos del diagrama de arquitectura
COLORES = {"MQTT": "#2E7D32", "Telegram": "#6A1B9A"}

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

if desde > hasta:
    st.warning("La fecha de inicio es posterior a la fecha de fin. Corrige el periodo.")
    st.stop()


# Consulta a MongoDB

lecturas = consultar_lecturas(OPCIONES_FUENTE[fuente_elegida], desde, hasta)
texto_periodo = f"del {desde:%Y-%m-%d %H:%M} al {hasta:%Y-%m-%d %H:%M}"
texto_fuente = "MQTT ni de Telegram" if fuente_elegida == "Ambas" else fuente_elegida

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

# Hace un gráfico de líneas con una serie por fuente; al pasar el mouse muestra fecha, hora, fuente y valor
def grafico(columna, titulo):
    figura = px.line(tabla, x="Fecha y hora", y=columna, color="Fuente", markers=True,
                     color_discrete_map=COLORES, title=titulo)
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
