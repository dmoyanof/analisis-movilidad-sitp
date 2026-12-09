# 🚌 SITP Bogotá: ¿dónde faltan o sobran buses?

Análisis de oferta y demanda del componente zonal del **Sistema Integrado de Transporte Público (SITP)** de Bogotá, construido únicamente con datos abiertos. El proyecto cruza los **viajes programados** (GTFS) con las **validaciones reales de los pasajeros**, hora por hora, para encontrar rutas saturadas y paraderos donde la flota podría reasignarse.

**Tablero interactivo:** `https://<tu-app>.streamlit.app` *(reemplaza este enlace al desplegar)*

---

## El problema

El SITP zonal mueve cerca de **1,8 millones de validaciones en un día hábil** con más de 450 rutas y unos 7.000 paraderos. Programar la frecuencia de cada ruta es un equilibrio difícil:

- **Pocos buses** en una ruta muy demandada significan buses llenos, largas esperas y pasajeros que no logran subir.
- **Muchos buses** donde casi nadie sube significan kilómetros, combustible y conductores mal aprovechados.

La programación (cuántos buses salen y cuándo) es pública en formato GTFS, y las validaciones de las tarjetas TuLlave también lo son. Pero están en portales distintos, con formatos e identificadores distintos. Este proyecto los une.

## Fuentes de datos

| Dato | Fuente | Qué aporta |
|---|---|---|
| Rutas y paraderos zonales | [Datos Abiertos Bogotá](https://datosabiertos.bogota.gov.co) (servicio ArcGIS REST de TransMilenio) | Ubicación, cenefa y atributos de cada paradero y ruta |
| GTFS estático | [Portal de datos abiertos de TransMilenio](https://datosabiertos-transmilenio.hub.arcgis.com) | Horario de cada viaje en cada paradero (≈10 millones de registros) |
| Validaciones zonales | [Portal de validaciones de TransMilenio](https://validaciones.datosabiertos.transmilenio.gov.co) | Cada pasajero que pagó al subir: ruta, paradero y hora |

El análisis actual usa las validaciones del **viernes 20 de marzo de 2026** y el GTFS **vigente ese día** (publicado el 18 de marzo de 2026).

## Metodología

```
obtener_datos.py ──► data/ (crudos) ──► procesar_datos.py ──► data/procesados/ ──► app.py
```

1. **Oferta (GTFS).** Se lee `stop_times.txt` por bloques para no agotar la memoria. Para cada viaje se toma la hora de salida desde su primera parada, y se cuentan:
   - **viajes por ruta y hora**, de donde sale el intervalo promedio entre buses (60 / viajes);
   - **buses que pasan por cada paradero en cada hora**.
2. **Demanda (validaciones).** Se agrupan las transacciones por ruta y hora y por paradero y hora. Se descartan las pocas transacciones con fecha distinta a la del archivo.
3. **Cruce.** Los identificadores no coinciden directamente, y esa fue la parte más delicada:
   - **Rutas.** Las validaciones traen textos como `(12691) G157_Vuelta_NS_V2`. El número entre paréntesis cambia entre versiones del GTFS, así que solo cruzaba el 53 % de los datos. En cambio, el **código comercial** (`G157`) coincide con el `route_short_name` del GTFS y cruza el **99,9 % de las validaciones**. Se suman todas las variantes de cada ruta (ida, vuelta y versiones).
   - **Paraderos.** El campo `Estacion_Parada` contiene la **cenefa** (por ejemplo `644A03`), que coincide con el `stop_code` del GTFS sin el sufijo `_TM`. Cruza el **100 %** de las validaciones con paradero identificado.
   - **Misma fecha.** Se usa el GTFS que estaba vigente el día de las validaciones, no el más reciente, para no comparar la demanda de marzo con la programación de octubre.
4. **Indicadores.**
   - **Pasajeros por viaje** = validaciones de la ruta en la hora ÷ viajes que salieron en esa hora.
   - **Pasajeros por bus en un paradero** = validaciones en el paradero ÷ buses programados que pasan por él.

## Hallazgos principales

### 1. Los alimentadores distorsionaban el análisis
En la primera versión, muchos paraderos con más de 1.000 buses al día aparecían sin pasajeros. La causa: los **alimentadores son gratuitos y nadie valida al subir**, pero sus buses sí estaban en el GTFS. Al dejar solo los servicios zonales (urbanos, complementarios y especiales) en el cruce, el promedio de la hora pico de la mañana pasó de **40 a 52 pasajeros por viaje**. Es la diferencia entre una conclusión correcta y una equivocada.

### 2. Dos horas pico con carga similar
| Hora | Viajes programados | Validaciones | Pasajeros por viaje |
|---|---:|---:|---:|
| 6–7 a.m. | 3.279 | 170.381 | **52,0** |
| 7–8 a.m. | 2.847 | 137.099 | 48,2 |
| 12–1 p.m. | 2.356 | 91.289 | 38,7 |
| 5–6 p.m. | 2.494 | 133.129 | **53,4** |

La tarde (5 p.m.) tiene **menos viajes que la mañana, pero igual o más carga por viaje**.

### 3. Rutas críticas: la frecuencia baja antes que la demanda
| Ruta | Hora | Viajes | Un bus cada | Validaciones | Pasajeros por viaje |
|---|---|---:|---:|---:|---:|
| **T13** (Villa Cindy – Hsp. San Blas) | 6 a.m. | 11 | 5,5 min | 1.253 | 114 |
| | **8 a.m.** | **4** | **15 min** | 1.025 | **256** |
| **CA124** (Germania – Bilbao) | 6 a.m. | 8 | 7,5 min | 822 | 103 |
| | **5 p.m.** | **3** | **20 min** | 890 | **297** |

- La **T13** pierde casi dos tercios de sus viajes entre las 6 y las 8 a.m., mientras su demanda cae menos del 20 %.
- La **CA124** tiene su mayor demanda a las 5 p.m. con menos de la mitad de los buses de la mañana.

Otras rutas con la misma situación son la **94**, **H907**, **CA151** y **HC612**. Todas son candidatas directas a reforzar la frecuencia en esas franjas.

### 4. "Paraderos fantasma": flota sin pasajeros en ciertas horas
A las 6 a.m., **561 paraderos** (8 % de los que tienen buses zonales) tienen buses programados pero **cero validaciones en esa hora**, aunque sí registran pasajeros en otras horas del día. Son candidatos a ajustar la flota en esas franjas.

Otros ~790 paraderos casi no registran validaciones en **todo el día** a pesar de tener muchos buses. Lo más probable es un problema de registro (la validación queda asignada a un paradero vecino) o puntos de inicio y fin de ruta. El tablero los separa para no confundirlos con oportunidades reales.

## El tablero

- **🗺️ Mapa de calor de paraderos:** cada paradero coloreado y escalado según los pasajeros que suben por cada bus.
- **📈 Ranking de rutas saturadas:** el top 15 de pasajeros por viaje con su intervalo entre buses, una dispersión de todas las rutas y fichas de las rutas críticas.
- **👻 Paraderos fantasma:** tabla descargable de paraderos con buses y sin pasajeros en la hora elegida.

Los filtros globales permiten elegir la hora (de 4 a.m. a 11 p.m.) y buscar por código de ruta o cenefa.

## Cómo ejecutarlo

Requisitos: Python 3.10 o superior.

```bash
git clone https://github.com/<tu-usuario>/analisis-movilidad-sitp.git
cd analisis-movilidad-sitp
python3 -m venv .venv
source .venv/bin/activate        # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

El repositorio ya incluye los datos procesados que usa el tablero, así que no hace falta descargar nada para verlo.

### Regenerar los datos (opcional)

```bash
python obtener_datos.py     # descarga rutas, paraderos, GTFS (~120 MB) y validaciones
python procesar_datos.py    # resume y cruza (unos 30 segundos)
```

> **Nota:** el portal de validaciones bloquea las descargas automáticas. Si `obtener_datos.py` no puede descargarlas, muestra cómo bajar a mano un archivo `validacionZonalAAAAMMDD.zip` de un día hábil y dónde guardarlo. Al volver a ejecutar el script, se descarga el GTFS vigente en esa fecha.

## Estructura

```
├── app.py                 # Tablero de Streamlit
├── obtener_datos.py       # Descarga de datos abiertos
├── procesar_datos.py      # Resumen de oferta y demanda, y cruce
├── requirements.txt
└── data/
    └── procesados/        # Tablas listas para el tablero (incluidas en el repo)
        ├── oferta_vs_demanda_ruta.csv
        ├── oferta_vs_demanda_paradero.csv
        ├── oferta_ruta_hora.csv
        ├── demanda_ruta_hora.csv
        └── demanda_paradero_hora.csv
```

## Limitaciones

- **Un solo día hábil.** Antes de recomendar cambios conviene repetir el análisis con varios días y con sábados y domingos.
- **Abordajes, no ocupación.** "Pasajeros por viaje" cuenta a quienes **suben** en una hora, divididos por los viajes que **salen** en esa hora. En rutas largas la gente sube y baja a lo largo del recorrido, así que no equivale a cuántas personas van dentro del bus.
- **Programado, no operado.** El GTFS describe lo programado; los viajes reales pueden variar.
- **Evasión.** Las personas que suben sin pagar no aparecen en las validaciones, así que la demanda real es mayor.

## Licencia de los datos

Los datos provienen de los portales de datos abiertos de Bogotá y TransMilenio S.A., publicados bajo licencia **CC BY 4.0**.
