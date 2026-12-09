"""
Descarga datos abiertos del SITP (Bogotá) y los guarda en la carpeta data/.

Qué descarga:
  1. Rutas Zonales y Paraderos Zonales  -> data/rutas_zonales.*, data/paraderos_zonales.*
     (servicio ArcGIS REST de TransMilenio, enlazado desde datosabiertos.bogota.gov.co)
  2. Validaciones zonales de un día hábil -> data/validaciones/validacionZonalAAAAMMDD.zip
     (portal de validaciones de TransMilenio; cada fila es un pasajero que pagó al subir)
  3. GTFS estático (viajes programados)  -> data/gtfs/GTFS_AAAAMMDD.zip
     El más reciente, y el que estaba vigente en la fecha de cada archivo de validaciones.

Uso:
    python obtener_datos.py

Si un archivo ya existe en data/, no se vuelve a descargar (bórralo para forzarlo).
Después de descargar, ejecuta:  python procesar_datos.py
"""

from datetime import date
from pathlib import Path
import json
import re
import time

import pandas as pd
import requests

CARPETA_DATOS = Path(__file__).parent / "data"

# --- Fuentes ----------------------------------------------------------------

URL_ARCGIS = "https://gis.transmilenio.gov.co/arcgis/rest/services"
CAPAS = {
    "rutas_zonales": f"{URL_ARCGIS}/Zonal/consulta_rutas_zonales/MapServer/0",
    "paraderos_zonales": f"{URL_ARCGIS}/Zonal/consulta_paraderos_zonales/MapServer/0",
}
TAMANO_PAGINA = 1000

# Buscador del portal de datos abiertos de TransMilenio (ArcGIS Hub)
URL_BUSCAR_GTFS = (
    "https://datosabiertos-transmilenio.hub.arcgis.com/api/search/v1/collections/all/items"
)
URL_ITEM_ARCGIS = "https://www.arcgis.com/sharing/rest/content/items/{}"

# Portal de validaciones de TransMilenio
URL_VALIDACIONES = "https://validaciones.datosabiertos.transmilenio.gov.co"


# --- Utilidades -------------------------------------------------------------

def pedir(url, intentos=6, **kwargs):
    """Hace una solicitud GET. Si el servidor responde 429 ("demasiadas solicitudes")
    o falla la conexión, espera cada vez más tiempo y vuelve a intentar."""
    espera = 30
    for intento in range(1, intentos + 1):
        try:
            respuesta = requests.get(url, timeout=120, **kwargs)
            if respuesta.status_code != 429:
                respuesta.raise_for_status()
                return respuesta
            motivo = "el servidor pide esperar (429)"
        except requests.ConnectionError as error:
            motivo = f"error de conexión ({error})"
        if intento == intentos:
            break
        print(f"    {motivo}; reintento {intento}/{intentos - 1} en {espera} s...")
        time.sleep(espera)
        espera *= 2
    raise RuntimeError(f"No se pudo descargar {url} después de {intentos} intentos")


def descargar_archivo(url, destino):
    """Descarga un archivo grande por partes, mostrando el avance."""
    if destino.exists():
        print(f"  Ya existe {destino.relative_to(CARPETA_DATOS.parent)}, no se descarga de nuevo.")
        return
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(destino.suffix + ".parcial")
    respuesta = pedir(url, stream=True)
    total = int(respuesta.headers.get("content-length", 0))
    descargado = 0
    with open(temporal, "wb") as archivo:
        for bloque in respuesta.iter_content(chunk_size=1024 * 1024):
            archivo.write(bloque)
            descargado += len(bloque)
            if total:
                print(f"\r    {descargado / 1e6:.0f} de {total / 1e6:.0f} MB", end="")
    print()
    temporal.rename(destino)  # solo queda con su nombre final si terminó bien
    print(f"  Guardado en {destino.relative_to(CARPETA_DATOS.parent)}")


# --- 1. Rutas y paraderos ---------------------------------------------------

def descargar_capa(url_capa):
    """Descarga todos los registros de una capa ArcGIS, página por página (GeoJSON)."""
    todos = []
    desde = 0
    while True:
        parametros = {
            "where": "1=1",
            "outFields": "*",
            "outSR": 4326,  # latitud/longitud
            "f": "geojson",
            "resultOffset": desde,
            "resultRecordCount": TAMANO_PAGINA,
            "orderByFields": "objectid",
        }
        datos = pedir(f"{url_capa}/query", params=parametros).json()
        if "error" in datos:
            raise RuntimeError(f"El servidor respondió con un error: {datos['error']}")
        pagina = datos.get("features", [])
        todos.extend(pagina)
        print(f"    ... {len(todos)} registros descargados")
        if len(pagina) < TAMANO_PAGINA:
            break
        desde += TAMANO_PAGINA
    return {"type": "FeatureCollection", "features": todos}


def descargar_rutas_y_paraderos():
    for nombre, url_capa in CAPAS.items():
        print(f"\nDescargando '{nombre}'...")
        geojson = descargar_capa(url_capa)

        with open(CARPETA_DATOS / f"{nombre}.geojson", "w", encoding="utf-8") as archivo:
            json.dump(geojson, archivo, ensure_ascii=False)

        tabla = pd.DataFrame([f["properties"] for f in geojson["features"]])
        tabla.to_csv(CARPETA_DATOS / f"{nombre}.csv", index=False, encoding="utf-8-sig")

        print(f"  Filas: {len(tabla)}  |  Columnas ({len(tabla.columns)}): "
              + ", ".join(tabla.columns))


# --- 2. GTFS ----------------------------------------------------------------

def listar_publicaciones_gtfs():
    """Devuelve las publicaciones 'GTFS Estáticos AAAA-MM-DD' del portal de TransMilenio
    como una lista ordenada de (fecha 'AAAAMMDD', id_del_item)."""
    resultado = pedir(URL_BUSCAR_GTFS, params={"q": "GTFS Estáticos", "limit": 100}).json()
    publicaciones = []
    for item in resultado.get("features", []):
        titulo = item["properties"].get("title", "")
        encontrado = re.search(r"GTFS Est[aá]ticos (\d{4})-(\d{2})-(\d{2})", titulo)
        if encontrado:
            publicaciones.append(("".join(encontrado.groups()), item["id"]))
    if not publicaciones:
        raise RuntimeError("No se encontraron publicaciones GTFS en el portal")
    return sorted(publicaciones)


def descargar_version_gtfs(fecha, id_item):
    url = pedir(URL_ITEM_ARCGIS.format(id_item), params={"f": "json"}).json()["url"]
    descargar_archivo(url, CARPETA_DATOS / "gtfs" / f"GTFS_{fecha}.zip")


def descargar_gtfs():
    """Descarga el GTFS más reciente y, para cada archivo de validaciones que haya en
    data/validaciones/, el GTFS que estaba vigente ese día (para compararlos con justicia)."""
    print("\nDescargando GTFS (viajes programados)...")
    publicaciones = listar_publicaciones_gtfs()

    fecha, id_item = publicaciones[-1]
    print(f"  Publicación más reciente: {fecha}")
    descargar_version_gtfs(fecha, id_item)

    for archivo in sorted((CARPETA_DATOS / "validaciones").glob("validacionZonal*.zip")):
        dia = re.search(r"(\d{8})", archivo.name).group(1)
        anteriores = [p for p in publicaciones if p[0] <= dia]
        if anteriores:
            fecha, id_item = anteriores[-1]
            print(f"  Vigente el {dia} (para {archivo.name}): {fecha}")
            descargar_version_gtfs(fecha, id_item)


# --- 3. Validaciones --------------------------------------------------------

def descargar_validaciones():
    """Descarga el archivo diario de validaciones zonales más reciente que sea de un
    día hábil (lunes a viernes), para compararlo con los viajes programados en día hábil."""
    print("\nDescargando validaciones zonales (demanda)...")
    pagina = pedir(f"{URL_VALIDACIONES}/ValidacionZonal.html").text
    fechas = sorted(set(re.findall(r"validacionZonal(\d{8})\.zip", pagina)), reverse=True)
    if not fechas:
        raise RuntimeError("No se encontraron archivos de validaciones en el portal")

    for texto in fechas:
        dia = date(int(texto[:4]), int(texto[4:6]), int(texto[6:]))
        if dia.weekday() < 5:  # 0 = lunes ... 4 = viernes
            break
    else:
        texto = fechas[0]
    print(f"  Archivo elegido: validacionZonal{texto}.zip")
    descargar_archivo(
        f"{URL_VALIDACIONES}/ValidacionZonal/validacionZonal{texto}.zip",
        CARPETA_DATOS / "validaciones" / f"validacionZonal{texto}.zip",
    )


def main():
    CARPETA_DATOS.mkdir(exist_ok=True)
    descargar_rutas_y_paraderos()
    try:
        descargar_validaciones()
    except Exception as error:
        # El portal de validaciones a veces bloquea descargas automáticas.
        print(f"\n  No se pudo descargar automáticamente: {error}")
        print("  Descárgalo a mano desde el navegador:")
        print(f"    1. Abre {URL_VALIDACIONES}/ValidacionZonal.html")
        print("    2. Descarga un archivo validacionZonalAAAAMMDD.zip de un día hábil (lunes a viernes)")
        print(f"    3. Guárdalo, sin descomprimir, en {CARPETA_DATOS / 'validaciones'}")
        print("    4. Vuelve a ejecutar este script para bajar el GTFS vigente en esa fecha")
    # El GTFS va después de las validaciones para saber qué fechas se necesitan
    descargar_gtfs()
    print("\nListo. Ahora ejecuta:  python procesar_datos.py")


if __name__ == "__main__":
    main()
