"""
Convierte los datos descargados por obtener_datos.py en tablas pequeñas y listas para
analizar, y cruza la OFERTA (buses programados en el GTFS) con la DEMANDA
(pasajeros que validaron su tarjeta al subir a un bus zonal).

Genera en data/procesados/:
  Oferta actual (GTFS más reciente):
  - oferta_ruta_hora.csv            Viajes programados por ruta, tipo de día y hora.
  - oferta_paradero_hora.csv        Buses programados por paradero, tipo de día y hora.
  Demanda (día del archivo de validaciones):
  - demanda_ruta_hora.csv           Validaciones por código de ruta y hora.
  - demanda_paradero_hora.csv       Validaciones por paradero (cenefa) y hora.
  Cruce (demanda vs. el GTFS vigente ese mismo día, en día hábil):
  - oferta_vs_demanda_ruta.csv      Pasajeros por viaje, por ruta y hora.
  - oferta_vs_demanda_paradero.csv  Pasajeros por bus, por paradero y hora.

Uso:
    python procesar_datos.py
"""

from pathlib import Path
import re
import zipfile

import pandas as pd

CARPETA_DATOS = Path(__file__).parent / "data"
CARPETA_SALIDA = CARPETA_DATOS / "procesados"

# Los archivos grandes (más de 10 millones de filas) se leen por bloques para no
# llenar la memoria del computador.
FILAS_POR_BLOQUE = 2_000_000

# Las validaciones descargadas son solo del componente zonal (buses azules), así que en
# el cruce usamos solo la oferta zonal. Se dejan por fuera los troncales, el cable, los
# duales (tienen su propio archivo de validaciones) y los alimentadores, que son gratuitos
# y en los que nadie valida al subir: si se incluyeran, sus paraderos parecerían vacíos.
AGENCIAS_ZONALES = ["Zonal-Urbano", "Zonal-Complementario", "Zonal-Especial"]


def guardar(tabla, nombre):
    tabla.to_csv(CARPETA_SALIDA / nombre, index=False, encoding="utf-8-sig")
    print(f"  {nombre}: {len(tabla):,} filas")


def fecha_en_nombre(ruta_archivo):
    """'GTFS_20260318.zip' -> '20260318'"""
    return re.search(r"(\d{8})", ruta_archivo.name).group(1)


def hora_desde_texto(serie):
    """'14:12:32' -> 14. En GTFS las horas pueden pasar de 24 (ej. '25:10:00' es la
    1:10 a.m. del día siguiente), así que se usa el residuo de dividir entre 24."""
    return pd.to_numeric(serie.str.slice(0, 2), errors="coerce") % 24


def cenefa_desde_codigo(serie):
    """Extrae la cenefa (código del paradero, ej. '644A03') de textos como
    '644A03_TM' (GTFS) o '(55154) 644A03_TM|644A03_Urb. Veracruz' (validaciones)."""
    return serie.str.extract(r"(?:^|\)\s*)([0-9]{3}[A-Z][0-9]{2})_", expand=False)


# --- Oferta: GTFS -----------------------------------------------------------

def tipo_de_dia(calendario):
    """Traduce cada service_id del GTFS a 'habil', 'sabado', 'domingo' u 'otro'."""
    semana = ["monday", "tuesday", "wednesday", "thursday", "friday"]

    def clasificar(fila):
        lun_a_vie = [fila[d] for d in semana]
        if all(lun_a_vie) and not fila["saturday"] and not fila["sunday"]:
            return "habil"
        if not any(lun_a_vie) and fila["saturday"] and not fila["sunday"]:
            return "sabado"
        if not any(lun_a_vie) and fila["sunday"] and not fila["saturday"]:
            return "domingo"
        return "otro"

    return dict(zip(calendario["service_id"], calendario.apply(clasificar, axis=1)))


def procesar_gtfs(ruta_zip):
    """Lee un GTFS y devuelve dos tablas: viajes por ruta/hora y buses por paradero/hora."""
    print(f"\nProcesando {ruta_zip.name} ...")

    with zipfile.ZipFile(ruta_zip) as gtfs:
        rutas = pd.read_csv(gtfs.open("routes.txt"), dtype=str)
        viajes = pd.read_csv(gtfs.open("trips.txt"), dtype=str)
        paradas = pd.read_csv(gtfs.open("stops.txt"), dtype=str)
        agencias = pd.read_csv(gtfs.open("agency.txt"), dtype=str)
        calendario = pd.read_csv(gtfs.open("calendar.txt"), dtype={"service_id": str})

        # A cada viaje le pegamos su ruta y su tipo de día
        viajes["tipo_dia"] = viajes["service_id"].map(tipo_de_dia(calendario))
        viaje_a_ruta = viajes.set_index("trip_id")["route_id"]
        viaje_a_dia = viajes.set_index("trip_id")["tipo_dia"]
        ruta_a_agencia = rutas.set_index("route_id")["agency_id"].map(
            agencias.set_index("agency_id")["agency_name"])
        viaje_a_agencia = viaje_a_ruta.map(ruta_a_agencia)

        conteos_paradero = []  # buses por paradero y hora (de cada bloque)
        primeras_paradas = []  # hora de salida de cada viaje (de cada bloque)

        bloques = pd.read_csv(
            gtfs.open("stop_times.txt"),
            usecols=["trip_id", "departure_time", "stop_id", "stop_sequence"],
            dtype={"trip_id": str, "departure_time": str, "stop_id": str},
            chunksize=FILAS_POR_BLOQUE,
        )
        for numero, bloque in enumerate(bloques, start=1):
            print(f"  stop_times: bloque {numero}")
            bloque["hora"] = hora_desde_texto(bloque["departure_time"])
            bloque["tipo_dia"] = bloque["trip_id"].map(viaje_a_dia)
            bloque["agency_name"] = bloque["trip_id"].map(viaje_a_agencia)

            conteos_paradero.append(
                bloque.groupby(["stop_id", "agency_name", "tipo_dia", "hora"]).size().rename("buses")
            )
            # La parada con menor stop_sequence de cada viaje = su salida
            salida = bloque.loc[bloque.groupby("trip_id")["stop_sequence"].idxmin(),
                                ["trip_id", "stop_sequence", "hora"]]
            primeras_paradas.append(salida)

    # Un viaje puede quedar repartido entre dos bloques: nos quedamos con su primera parada
    salidas = pd.concat(primeras_paradas).sort_values("stop_sequence").drop_duplicates("trip_id")
    salidas["route_id"] = salidas["trip_id"].map(viaje_a_ruta)
    salidas["tipo_dia"] = salidas["trip_id"].map(viaje_a_dia)

    # --- Viajes por ruta ---
    oferta_ruta = (salidas.groupby(["route_id", "tipo_dia", "hora"]).size()
                   .rename("viajes").reset_index())
    rutas = rutas.merge(agencias[["agency_id", "agency_name"]], on="agency_id", how="left")
    oferta_ruta = oferta_ruta.merge(
        rutas[["route_id", "route_short_name", "route_long_name", "agency_name"]],
        on="route_id", how="left",
    )
    oferta_ruta["hora"] = oferta_ruta["hora"].astype(int)
    oferta_ruta["intervalo_min"] = (60 / oferta_ruta["viajes"]).round(1)

    # --- Buses por paradero ---
    oferta_paradero = (pd.concat(conteos_paradero).groupby(level=[0, 1, 2, 3]).sum()
                       .reset_index())
    paradas["cenefa"] = cenefa_desde_codigo(paradas["stop_code"])
    oferta_paradero = oferta_paradero.merge(
        paradas[["stop_id", "cenefa", "stop_name", "stop_lat", "stop_lon"]],
        on="stop_id", how="left",
    )
    oferta_paradero["hora"] = oferta_paradero["hora"].astype(int)

    return oferta_ruta, oferta_paradero


# --- Demanda: validaciones --------------------------------------------------

def codigo_de_ruta(serie):
    """'(12691) G157_Vuelta_NS_V2' -> 'G157'. Así se llama la ruta en el GTFS
    (route_short_name). Se suman todas sus variantes (ida, vuelta, versiones)."""
    return serie.str.extract(r"^\(\d+\)\s*([^_]+)", expand=False).str.strip()


def procesar_validaciones(ruta_zip):
    dia = pd.Timestamp(fecha_en_nombre(ruta_zip)).date()
    print(f"\nProcesando {ruta_zip.name} (día {dia}) ...")

    por_ruta, por_paradero = [], []
    fuera_del_dia = 0
    with zipfile.ZipFile(ruta_zip) as archivo_zip:
        nombre_csv = next(n for n in archivo_zip.namelist() if n.lower().endswith(".csv"))
        bloques = pd.read_csv(
            archivo_zip.open(nombre_csv),
            usecols=["Fecha_Transaccion", "Ruta", "Estacion_Parada"],
            dtype=str,
            chunksize=FILAS_POR_BLOQUE,
        )
        for numero, bloque in enumerate(bloques, start=1):
            print(f"  validaciones: bloque {numero}")
            fecha_hora = pd.to_datetime(bloque["Fecha_Transaccion"], errors="coerce")
            # El archivo trae unas pocas transacciones de otros días: las quitamos
            del_dia = fecha_hora.dt.date == dia
            fuera_del_dia += int((~del_dia).sum())
            bloque = bloque[del_dia].assign(hora=fecha_hora[del_dia].dt.hour)

            bloque["ruta"] = codigo_de_ruta(bloque["Ruta"])
            bloque["cenefa"] = cenefa_desde_codigo(bloque["Estacion_Parada"])
            por_ruta.append(bloque.groupby(["ruta", "hora"]).size())
            por_paradero.append(bloque.groupby(["cenefa", "hora"]).size())

    def sumar(partes):
        return (pd.concat(partes).groupby(level=[0, 1]).sum()
                .rename("validaciones").reset_index())

    demanda_ruta, demanda_paradero = sumar(por_ruta), sumar(por_paradero)
    total = demanda_ruta["validaciones"].sum()
    print(f"  {total:,} validaciones del {dia} en {demanda_ruta['ruta'].nunique()} rutas "
          f"({fuera_del_dia:,} de otros días descartadas)")
    print(f"  {demanda_paradero['validaciones'].sum() / total:.1%} traen un paradero reconocible")
    return dia, demanda_ruta, demanda_paradero


# --- Cruce ------------------------------------------------------------------

def cruzar_rutas(oferta_ruta, demanda_ruta):
    """Une viajes programados (día hábil) y validaciones por código de ruta y hora."""
    oferta = oferta_ruta[(oferta_ruta["tipo_dia"] == "habil")
                         & oferta_ruta["agency_name"].isin(AGENCIAS_ZONALES)]
    # Un mismo código puede tener varios route_id en el GTFS: los sumamos
    oferta = (oferta.groupby(["route_short_name", "hora"])
              .agg(viajes=("viajes", "sum"),
                   nombre=("route_long_name", "first"),
                   tipo=("agency_name", "first"))
              .reset_index().rename(columns={"route_short_name": "ruta"}))

    cruce = oferta.merge(demanda_ruta, on=["ruta", "hora"], how="outer")
    cruce[["viajes", "validaciones"]] = cruce[["viajes", "validaciones"]].fillna(0).astype(int)
    cruce["intervalo_min"] = (60 / cruce["viajes"].where(cruce["viajes"] > 0)).round(1)
    cruce["pasajeros_por_viaje"] = (cruce["validaciones"]
                                    / cruce["viajes"].where(cruce["viajes"] > 0)).round(1)

    # Resumen de qué tan bien se cruzaron
    con_oferta = set(oferta["ruta"])
    por_ruta = demanda_ruta.groupby("ruta")["validaciones"].sum()
    cruzadas = por_ruta.index.isin(con_oferta)
    print(f"\nCruce por ruta: {cruzadas.sum()} de {len(por_ruta)} rutas con validaciones "
          f"están en el GTFS ({por_ruta[cruzadas].sum() / por_ruta.sum():.1%} de las validaciones)")
    return cruce.sort_values(["ruta", "hora"])


def cruzar_paraderos(oferta_paradero, demanda_paradero):
    """Une buses programados (día hábil) y validaciones por paradero (cenefa) y hora."""
    oferta = oferta_paradero[(oferta_paradero["tipo_dia"] == "habil")
                             & oferta_paradero["agency_name"].isin(AGENCIAS_ZONALES)
                             & oferta_paradero["cenefa"].notna()]
    oferta = (oferta.groupby(["cenefa", "hora"])
              .agg(buses=("buses", "sum"), nombre=("stop_name", "first"),
                   lat=("stop_lat", "first"), lon=("stop_lon", "first"))
              .reset_index())

    cruce = oferta.merge(demanda_paradero, on=["cenefa", "hora"], how="outer")
    cruce[["buses", "validaciones"]] = cruce[["buses", "validaciones"]].fillna(0).astype(int)
    cruce["pasajeros_por_bus"] = (cruce["validaciones"]
                                  / cruce["buses"].where(cruce["buses"] > 0)).round(1)

    por_paradero = demanda_paradero.groupby("cenefa")["validaciones"].sum()
    cruzados = por_paradero.index.isin(set(oferta["cenefa"]))
    print(f"Cruce por paradero: {cruzados.sum()} de {len(por_paradero)} paraderos con validaciones "
          f"están en el GTFS ({por_paradero[cruzados].sum() / por_paradero.sum():.1%} de las validaciones)")
    return cruce.sort_values(["cenefa", "hora"])


# --- Programa principal -----------------------------------------------------

def main():
    CARPETA_SALIDA.mkdir(parents=True, exist_ok=True)

    archivos_gtfs = sorted((CARPETA_DATOS / "gtfs").glob("GTFS_*.zip"))
    if not archivos_gtfs:
        raise SystemExit("No hay GTFS en data/gtfs. Ejecuta primero obtener_datos.py")

    # 1) Oferta actual: GTFS más reciente
    gtfs_reciente = archivos_gtfs[-1]
    oferta_ruta, oferta_paradero = procesar_gtfs(gtfs_reciente)
    guardar(oferta_ruta, "oferta_ruta_hora.csv")
    guardar(oferta_paradero, "oferta_paradero_hora.csv")

    # 2) Demanda: archivo de validaciones más reciente
    archivos_validaciones = sorted((CARPETA_DATOS / "validaciones").glob("validacionZonal*.zip"))
    if not archivos_validaciones:
        print("\nNo hay validaciones en data/validaciones: se omite la demanda y el cruce.")
        return
    dia, demanda_ruta, demanda_paradero = procesar_validaciones(archivos_validaciones[-1])
    guardar(demanda_ruta, "demanda_ruta_hora.csv")
    guardar(demanda_paradero, "demanda_paradero_hora.csv")

    # 3) Cruce con el GTFS que estaba vigente el día de las validaciones
    texto_dia = dia.strftime("%Y%m%d")
    vigentes = [g for g in archivos_gtfs if fecha_en_nombre(g) <= texto_dia]
    if vigentes:
        gtfs_vigente = vigentes[-1]
    else:
        gtfs_vigente = archivos_gtfs[0]
        print(f"\nAviso: no hay un GTFS vigente el {dia}; se usa {gtfs_vigente.name}. "
              "Ejecuta obtener_datos.py para descargarlo.")
    if gtfs_vigente != gtfs_reciente:
        oferta_ruta, oferta_paradero = procesar_gtfs(gtfs_vigente)

    cruce_rutas = cruzar_rutas(oferta_ruta, demanda_ruta)
    cruce_paraderos = cruzar_paraderos(oferta_paradero, demanda_paradero)
    for tabla in (cruce_rutas, cruce_paraderos):
        tabla.insert(0, "gtfs", fecha_en_nombre(gtfs_vigente))
        tabla.insert(1, "fecha_validaciones", dia)
    guardar(cruce_rutas, "oferta_vs_demanda_ruta.csv")
    guardar(cruce_paraderos, "oferta_vs_demanda_paradero.csv")

    print("\nListo. Resultados en data/procesados/")


if __name__ == "__main__":
    main()
