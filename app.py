"""
Tablero del SITP: oferta (buses programados) vs. demanda (validaciones) por hora.

Usa los archivos generados por procesar_datos.py:
  - data/procesados/oferta_vs_demanda_ruta.csv
  - data/procesados/oferta_vs_demanda_paradero.csv

Uso:
    streamlit run app.py
"""

from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

CARPETA = Path(__file__).parent / "data" / "procesados"

# Colores (un solo tono azul para magnitudes; naranja solo para destacar; gris para el resto)
AZUL = "#257de0"
NARANJA = "#f47230"
GRIS = "#b4b4b4"
ESCALA_AZUL = ["#cce3fd", "#84b9f3", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]

HORAS = list(range(4, 24))  # de 4 a.m. a 11 p.m.


def nombre_hora(h):
    """17 -> '5 p.m.'"""
    if h == 0:
        return "12 a.m."
    if h == 12:
        return "12 p.m."
    return f"{h} a.m." if h < 12 else f"{h - 12} p.m."


@st.cache_data
def cargar_datos(fechas_archivos):
    # fechas_archivos (fecha de modificación de los CSV) solo sirve para que Streamlit
    # vuelva a leer los datos cuando se ejecuta de nuevo procesar_datos.py.
    rutas = pd.read_csv(CARPETA / "oferta_vs_demanda_ruta.csv", dtype={"ruta": str})
    paraderos = pd.read_csv(CARPETA / "oferta_vs_demanda_paradero.csv", dtype={"cenefa": str})

    # Algunos paraderos solo tienen validaciones en una hora sin buses programados, y en esa
    # fila no vienen el nombre ni las coordenadas: los completamos con las de otra hora.
    fijos = paraderos.dropna(subset=["lat"]).groupby("cenefa")[["nombre", "lat", "lon"]].first()
    paraderos = paraderos.drop(columns=["nombre", "lat", "lon"]).join(fijos, on="cenefa")
    return rutas, paraderos


def filtrar_busqueda(tabla, columnas, texto):
    """Deja las filas donde alguna de las columnas contiene el texto buscado."""
    if not texto:
        return tabla
    coincide = pd.Series(False, index=tabla.index)
    for columna in columnas:
        coincide |= tabla[columna].fillna("").str.upper().str.contains(texto, regex=False)
    return tabla[coincide]


# --- Página -----------------------------------------------------------------

st.set_page_config(page_title="SITP: oferta vs. demanda", page_icon="🚌", layout="wide")

archivos_faltan = [n for n in ("oferta_vs_demanda_ruta.csv", "oferta_vs_demanda_paradero.csv")
                   if not (CARPETA / n).exists()]
if archivos_faltan:
    st.error("Faltan datos procesados: " + ", ".join(archivos_faltan)
             + ". Ejecuta `python obtener_datos.py` y luego `python procesar_datos.py`.")
    st.stop()

rutas, paraderos = cargar_datos(tuple(
    (CARPETA / n).stat().st_mtime for n in ("oferta_vs_demanda_ruta.csv", "oferta_vs_demanda_paradero.csv")
))
fecha = pd.Timestamp(rutas["fecha_validaciones"].iloc[0])
gtfs = pd.Timestamp(str(rutas["gtfs"].iloc[0]))

# --- Barra lateral: filtros globales ---------------------------------------

with st.sidebar:
    st.header("Filtros")
    hora = st.select_slider("Hora del día", options=HORAS, value=6, format_func=nombre_hora)
    busqueda = st.text_input(
        "Buscar ruta o paradero",
        placeholder="Ej.: CA124, T13 o 644A03",
        help="Filtra rutas por su código y paraderos por su cenefa o nombre.",
    ).strip().upper()
    st.divider()
    st.caption(
        f"Validaciones del **{fecha:%d/%m/%Y}** (día hábil) comparadas con los viajes "
        f"programados en el GTFS del **{gtfs:%d/%m/%Y}**. Solo componente zonal."
    )

rutas_hora = rutas[rutas["hora"] == hora]
paraderos_hora = paraderos[paraderos["hora"] == hora]
if busqueda:
    # La búsqueda filtra rutas, paraderos o ambos, según dónde encuentre coincidencias
    rutas_encontradas = filtrar_busqueda(rutas_hora, ["ruta"], busqueda)
    paraderos_encontrados = filtrar_busqueda(paraderos_hora, ["cenefa", "nombre"], busqueda)
    if rutas_encontradas.empty and paraderos_encontrados.empty:
        st.sidebar.warning(f"No hay rutas ni paraderos que coincidan con «{busqueda}» en esta hora.")
    if not rutas_encontradas.empty:
        rutas_hora = rutas_encontradas
    if not paraderos_encontrados.empty:
        paraderos_hora = paraderos_encontrados
    st.sidebar.caption(
        f"Rutas: {'filtradas' if not rutas_encontradas.empty else 'todas (sin coincidencias)'} · "
        f"Paraderos: {'filtrados' if not paraderos_encontrados.empty else 'todos (sin coincidencias)'}"
    )

st.title("🚌 SITP Bogotá: ¿dónde faltan o sobran buses?")
st.caption(f"Hora seleccionada: **{nombre_hora(hora)} a {nombre_hora((hora + 1) % 24)}**"
           + (f" · búsqueda: **{busqueda}**" if busqueda else ""))

# Indicadores generales de la hora
c1, c2, c3, c4 = st.columns(4)
viajes_hora = int(rutas_hora["viajes"].sum())
validaciones_hora = int(rutas_hora["validaciones"].sum())
c1.metric("Pasajeros que subieron", f"{validaciones_hora:,}".replace(",", "."))
c2.metric("Viajes programados", f"{viajes_hora:,}".replace(",", "."))
c3.metric("Pasajeros por viaje", f"{validaciones_hora / viajes_hora:.1f}" if viajes_hora else "—")
c4.metric("Paraderos con buses", f"{(paraderos_hora['buses'] > 0).sum():,}".replace(",", "."))

tab_mapa, tab_rutas, tab_fantasma = st.tabs(
    ["🗺️ Mapa de calor de paraderos", "📈 Ranking de rutas saturadas", "👻 Paraderos fantasma"]
)

# --- Pestaña 1: mapa --------------------------------------------------------

with tab_mapa:
    st.subheader("Pasajeros que suben por cada bus que pasa")
    st.caption("Cada punto es un paradero. Más grande y más oscuro = más gente sube a cada bus: "
               "posible congestión en el paradero.")

    mapa = paraderos_hora[(paraderos_hora["buses"] > 0)].dropna(subset=["lat", "lon"]).copy()
    if mapa.empty:
        st.info("No hay paraderos con buses programados para esta hora y búsqueda.")
    else:
        # El tope de la escala es el percentil 99 de la hora, para que unos pocos valores
        # extremos no dejen todo el resto del mapa del mismo color.
        tope = max(mapa["pasajeros_por_bus"].quantile(0.99), 1)
        mapa["tamano"] = mapa["pasajeros_por_bus"].clip(upper=tope) + tope * 0.15
        mapa = mapa.sort_values("pasajeros_por_bus")  # los más congestionados se dibujan encima

        figura = px.scatter_map(
            mapa,
            lat="lat",
            lon="lon",
            color="pasajeros_por_bus",
            size="tamano",
            size_max=11,
            range_color=(0, tope),
            color_continuous_scale=ESCALA_AZUL,
            hover_name="nombre",
            hover_data={"cenefa": True, "buses": True, "validaciones": True,
                        "pasajeros_por_bus": ":.1f", "lat": False, "lon": False, "tamano": False},
            labels={"pasajeros_por_bus": "Pasajeros por bus", "buses": "Buses en la hora",
                    "validaciones": "Validaciones", "cenefa": "Cenefa"},
            map_style="carto-positron",
            zoom=11 if not busqueda else 12.5,
            center={"lat": mapa["lat"].mean(), "lon": mapa["lon"].mean()},
            height=620,
        )
        figura.update_traces(marker={"opacity": 0.8})
        figura.update_layout(margin={"l": 0, "r": 0, "t": 0, "b": 0},
                             coloraxis_colorbar={"title": "Pasajeros<br>por bus"})
        st.plotly_chart(figura, width="stretch")

        st.markdown("**Los 10 paraderos más congestionados en esta hora**")
        top_paraderos = mapa.nlargest(10, "pasajeros_por_bus")
        st.dataframe(
            top_paraderos[["cenefa", "nombre", "buses", "validaciones", "pasajeros_por_bus"]],
            hide_index=True, width="stretch",
            column_config={"cenefa": "Cenefa", "nombre": "Paradero", "buses": "Buses",
                           "validaciones": "Validaciones",
                           "pasajeros_por_bus": st.column_config.NumberColumn("Pasajeros por bus", format="%.1f")},
        )

# --- Pestaña 2: ranking de rutas ------------------------------------------

with tab_rutas:
    st.subheader("Top 15 rutas con más pasajeros por viaje")
    col_a, col_b = st.columns([2, 1])
    destacar_texto = col_a.text_input("Rutas críticas a destacar", value="CA124, T13")
    minimo_viajes = col_b.number_input(
        "Mínimo de viajes en la hora", min_value=1, max_value=10, value=2,
        help="Evita que una ruta con un solo viaje en la hora aparezca arriba por casualidad.",
    )
    destacadas = {r.strip().upper() for r in destacar_texto.split(",") if r.strip()}

    candidatas = rutas_hora[(rutas_hora["viajes"] >= minimo_viajes) & (rutas_hora["validaciones"] > 0)]
    top = candidatas.nlargest(15, "pasajeros_por_viaje").copy()

    if top.empty:
        st.info("No hay rutas con viajes y validaciones para esta hora y búsqueda.")
    else:
        top["es_destacada"] = top["ruta"].isin(destacadas)
        top["etiqueta"] = top["ruta"] + " · cada " + top["intervalo_min"].map("{:.0f}".format) + " min"
        top = top.sort_values("pasajeros_por_viaje")  # la más cargada queda arriba

        barras = go.Figure(go.Bar(
            x=top["pasajeros_por_viaje"],
            y=top["etiqueta"],
            orientation="h",
            marker={"color": [NARANJA if d else AZUL for d in top["es_destacada"]],
                    "cornerradius": 4},
            customdata=top[["nombre", "viajes", "validaciones", "intervalo_min"]],
            hovertemplate=("<b>%{y}</b><br>%{customdata[0]}<br>"
                           "Pasajeros por viaje: %{x:.1f}<br>Viajes en la hora: %{customdata[1]}<br>"
                           "Validaciones: %{customdata[2]}<br>Intervalo: %{customdata[3]} min<extra></extra>"),
        ))
        barras.update_layout(
            height=90 + 30 * len(top), margin={"l": 10, "r": 10, "t": 10, "b": 40}, bargap=0.25,
            xaxis={"title": "Pasajeros por viaje", "gridcolor": "rgba(128,128,128,0.2)"},
            yaxis={"title": None},
        )
        st.plotly_chart(barras, width="stretch")
        if destacadas & set(top["ruta"]):
            st.caption("🟧 En naranja: rutas críticas destacadas. La etiqueta indica cada cuánto pasa un bus.")

        # Dispersión: todas las rutas de la hora, intervalo vs. pasajeros por viaje
        st.markdown("**Todas las rutas de la hora: intervalo entre buses vs. pasajeros por viaje**")
        st.caption("Arriba a la derecha = buses que pasan poco y llegan muy llenos: candidatas a más frecuencia.")
        todas = candidatas.copy()
        todas["grupo"] = "Otras rutas"
        todas.loc[todas["ruta"].isin(top["ruta"]), "grupo"] = "Top 15"
        todas.loc[todas["ruta"].isin(destacadas), "grupo"] = "Destacadas"
        dispersion = px.scatter(
            todas.sort_values("grupo", key=lambda s: s.map({"Otras rutas": 0, "Top 15": 1, "Destacadas": 2})),
            x="intervalo_min", y="pasajeros_por_viaje", color="grupo",
            color_discrete_map={"Otras rutas": GRIS, "Top 15": AZUL, "Destacadas": NARANJA},
            hover_name="ruta",
            hover_data={"nombre": True, "viajes": True, "validaciones": True, "grupo": False},
            labels={"intervalo_min": "Intervalo entre buses (min)",
                    "pasajeros_por_viaje": "Pasajeros por viaje", "nombre": "Recorrido",
                    "viajes": "Viajes", "validaciones": "Validaciones", "grupo": ""},
            height=420,
        )
        dispersion.update_traces(marker={"size": 9, "line": {"width": 1, "color": "white"}})
        for _, fila in todas[todas["grupo"] == "Destacadas"].iterrows():
            dispersion.add_annotation(x=fila["intervalo_min"], y=fila["pasajeros_por_viaje"],
                                      text=f"<b>{fila['ruta']}</b>", showarrow=False, yshift=14)
        dispersion.update_layout(margin={"l": 10, "r": 10, "t": 10, "b": 40},
                                 legend={"orientation": "h", "y": 1.08, "x": 0})
        st.plotly_chart(dispersion, width="stretch")

        # Ficha de las rutas destacadas, aunque no estén en el top
        fichas = rutas_hora[rutas_hora["ruta"].isin(destacadas)]
        if not fichas.empty:
            st.markdown("**Rutas destacadas en esta hora**")
            columnas = st.columns(min(len(fichas), 4))
            for columna, (_, fila) in zip(columnas, fichas.iterrows()):
                columna.metric(
                    f"{fila['ruta']} — {fila['nombre']}",
                    f"{fila['pasajeros_por_viaje']:.0f} pasajeros/viaje" if fila["viajes"] else "sin viajes",
                )
                if fila["viajes"]:
                    columna.caption(f"Un bus cada {fila['intervalo_min']:.0f} min "
                                    f"({fila['viajes']} viajes, {fila['validaciones']} validaciones)")

# --- Pestaña 3: paraderos fantasma -----------------------------------------

with tab_fantasma:
    st.subheader("Paraderos con buses programados y nadie que suba")
    # Validaciones de cada paradero en todo el día, para separar dos casos distintos
    validaciones_dia = paraderos.groupby("cenefa")["validaciones"].sum().rename("validaciones_dia")
    fantasmas = paraderos_hora[(paraderos_hora["buses"] > 0) & (paraderos_hora["validaciones"] == 0)]
    fantasmas = fantasmas.join(validaciones_dia, on="cenefa")

    minimo_dia = st.number_input(
        "Ocultar paraderos con menos de estas validaciones en todo el día",
        min_value=0, max_value=500, value=5, step=5,
        help="Si un paradero con muchos buses casi no registra validaciones en ningún momento del "
             "día, lo más probable es un problema de registro (la validación queda asignada a un "
             "paradero vecino) o que sea un punto de inicio/fin de ruta, no que nadie lo use. "
             "Pon 0 para verlos todos.",
    )
    total_fantasmas = len(fantasmas)
    fantasmas = fantasmas[fantasmas["validaciones_dia"] >= minimo_dia]
    fantasmas = fantasmas.sort_values("buses", ascending=False)

    con_buses = (paraderos_hora["buses"] > 0).sum()
    m1, m2, m3 = st.columns(3)
    m1.metric("Paraderos fantasma en esta hora", f"{len(fantasmas):,}".replace(",", "."))
    m2.metric("Porcentaje de los paraderos con buses", f"{len(fantasmas) / con_buses:.0%}" if con_buses else "—")
    m3.metric("Ocultos por falta de registro", f"{total_fantasmas - len(fantasmas):,}".replace(",", "."))

    st.caption(
        "Estos paraderos sí tienen pasajeros en otras horas del día, pero ninguno en la hora "
        "elegida: candidatos a ajustar la flota en esa franja. Ojo: un paradero sin validaciones "
        "puede ser uno donde la gente sobre todo se baja. Úsalo como lista para revisar, no como "
        "decisión final."
    )
    st.dataframe(
        fantasmas[["cenefa", "nombre", "buses", "validaciones", "validaciones_dia", "lat", "lon"]],
        hide_index=True, width="stretch", height=480,
        column_config={"cenefa": "Cenefa", "nombre": "Paradero",
                       "buses": st.column_config.NumberColumn("Buses programados en la hora"),
                       "validaciones": "Validaciones en la hora",
                       "validaciones_dia": "Validaciones en todo el día",
                       "lat": "Latitud", "lon": "Longitud"},
    )
    st.download_button(
        "⬇️ Descargar lista (CSV)",
        fantasmas.to_csv(index=False).encode("utf-8-sig"),
        file_name=f"paraderos_fantasma_{hora:02d}h.csv",
        mime="text/csv",
    )
