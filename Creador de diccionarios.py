"""
Creador de Diccionarios 2.1.0
=============================
DATUM.csv  ->  diccionario.csv  +  Diccionario.xlsx (formato Gobierno de Datos)

NOVEDADES 2.1.0:
  - La metadata de cada objeto ya NO se edita dentro del .py.
    Ahora vive en un archivo aparte:  <objeto>_META.txt
  - Procesa VARIOS objetos de una sola corrida: agarra todos los
    *_DATUM.csv de la carpeta y genera un diccionario por cada uno.
  - Si a un DATUM le falta su _META.txt, el script lo crea prellenado
    para que solo completes los datos que falten.

USO:
  1. Deja en la carpeta del script:
       - uno o varios  *_DATUM.csv
       - la plantilla  PLANTILLA_DD.xlsx
  2. Ejecuta:  python "Creador de diccionarios.py"
  3. Si te avisa que creo archivos _META.txt, completalos y volve a ejecutar.

REQUISITOS:  pip install pandas openpyxl
"""

import glob
import os
import re

import openpyxl
import pandas as pd

import historial


# 🔹 BLOQUE 0: Constantes globales

PHYSICAL_NAME = "Physical Name field"
LOGICAL_NAME = "Logical name field"
DESCRIPTION = "Description field"
LOGICAL_FORMAT = "Logical Format"
FORMAT = "Format"
KEY = "Key"
MANDATORY = "Mandatory"
TOKENIZED = "Tokenized at datasource"

TIPO_DATO = "Tipo de Dato"
LONG_TOTAL = "Longitud Total del campo"
DECIMALES = "Decimales (Si aplica)"
ENTEROS = "Enteros"
NOMBRE_LEGACY = "Nombre legacy (Campo)"
CATALOGO = "Catálogo (si aplica)"
FORMATO_SALIDA = "Formato"

PLANTILLA_XLSX = "PLANTILLA_DD.xlsx"

# Carpeta donde vive este script. Todo se busca/genera aca, sin importar
# desde que carpeta ejecutes el .py.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

REQUIRED_FIELDS = [
    PHYSICAL_NAME, LOGICAL_NAME, DESCRIPTION, LOGICAL_FORMAT,
    FORMAT, KEY, MANDATORY, TOKENIZED,
]

# Claves de la metadata de objeto, en el orden en que se escriben en el _META.txt
META_KEYS = [
    "Tipo de Archivo",
    "Nombre Legacy",
    "Nombre Físico (Master)",
    "Nombre Lógico",
    "Descripción objeto",
    "UUAA RAW",
    "UUAA MASTER",
    "Perímetro",
    "Nivel de información",
    "Historico Requerido",
    "Campo(s) Agrupación / Particiones",
    "Tipo archivo origen",
    "Delimitador archivo origen",
    "Version",
]

# Valores que se pre-rellenan al crear un _META.txt nuevo
META_DEFAULTS = {
    "Tipo de Archivo": "DICCIONARIO",
    "Tipo archivo origen": "Parquet",
    "Delimitador archivo origen": "N/A",
    "Historico Requerido": "1",
    "Version": "1.0.0",
}

# Celdas del bloque "Información General" del DD-Object
HEADER_CELLS = {
    "C7": "Tipo de Archivo",
    "C8": "Nombre Legacy",
    "C9": "Nombre Físico (Master)",
    "C10": "Nombre Lógico",
    "C11": "Descripción objeto",
    "C12": "UUAA RAW",
    "F12": "UUAA MASTER",
    "J7": "Perímetro",
    "J8": "Nivel de información",
    "J9": "Historico Requerido",
    "J10": "Campo(s) Agrupación / Particiones",
    "N7": "Tipo archivo origen",
    "N8": "Delimitador archivo origen",
}

# Columna del DD-Object -> columna del diccionario
XLSX_COL_MAP = {
    "C": NOMBRE_LEGACY,
    "D": "Naming ADA",
    "E": "Nombre lógico ADA",
    "F": "Descripción lógica ADA",
    "G": "Descripción legacy detallada y funcional del campo",
    "H": CATALOGO,
    "I": TIPO_DATO,
    "J": LONG_TOTAL,
    "K": ENTEROS,
    "L": DECIMALES,
    "M": "Signo",
    "N": FORMATO_SALIDA,
    "O": "Llave",
    "P": "Obligatorio",
    "Q": "Tokenizado desde el origen",
}

DATA_START_ROW = 18

COLUMN_ORDER = [
    NOMBRE_LEGACY,
    "Naming ADA",
    "Nombre lógico ADA",
    "Descripción lógica ADA",
    "Descripción legacy detallada y funcional del campo",
    CATALOGO,
    TIPO_DATO,
    LONG_TOTAL,
    ENTEROS,
    DECIMALES,
    "Signo",
    FORMATO_SALIDA,
    "Llave",
    "Obligatorio",
    "Tokenizado desde el origen",
]

# Formato DATE elegido en esta corrida (se pregunta una sola vez para todos)
_formato_date_de_la_corrida = None


# 🔹 BLOQUE 1: Funciones auxiliares (reglas de negocio, sin cambios)

def obtener_tipo_dato(logical_format):
    """Limpia el tipo de dato y lo estandariza."""
    if pd.isna(logical_format):
        return ""
    lf = str(logical_format).strip().upper()

    if "NUMERIC SHORT" in lf:
        return "INT"
    if lf.startswith("ALPHANUMERIC"):
        return "STRING"
    return re.sub(r"\([^)]*\)", "", lf).strip()


def obtener_longitud(logical_format):
    """Extrae la longitud total del formato lógico."""
    if pd.isna(logical_format):
        return ""
    lf = str(logical_format).upper()

    if "NUMERIC SHORT" in lf:
        return 5
    if "DATE" in lf:
        return 10
    if "TIMESTAMP" in lf:
        return 26

    match = re.search(r"\(([^)]+)\)", lf)
    if not match:
        return ""
    contenido = match.group(1)
    try:
        return int(contenido.split(",")[0])
    except Exception:
        return ""


def obtener_decimales(logical_format):
    """Extrae decimales (segundo número dentro de paréntesis)."""
    if pd.isna(logical_format):
        return ""
    lf = str(logical_format).upper()

    if "NUMERIC SHORT" in lf:
        return 0
    if "DATE" in lf or "TIMESTAMP" in lf:
        return ""
    if "DECIMAL" in lf:
        match = re.search(r"\(([^)]+)\)", lf)
        if match:
            contenido = match.group(1)
            partes = contenido.split(",")
            if len(partes) == 2:
                try:
                    return int(partes[1])
                except Exception:
                    return 0
            return 0
    return ""


def calcular_enteros(longitud_total, decimales, tipo_dato):
    """Calcula enteros = LongitudTotal - Decimales. Para NUMERIC SHORT => 5."""
    try:
        if str(tipo_dato).upper() == "NUMERIC SHORT":
            return 5
        if longitud_total == "" or decimales == "":
            return ""
        return int(longitud_total) - int(decimales)
    except Exception:
        return ""


def normalizar_bool(valor):
    """Convierte True/False (en cualquier forma) a S/N."""
    if pd.isna(valor):
        return ""
    v = str(valor).strip().lower()
    if v == "false":
        return "N"
    if v == "true":
        return "S"
    return valor


def catalogo_logic(nombre_campo):
    """_type válido: contiene '_type' pero NO '_type_'."""
    if pd.isna(nombre_campo):
        return ""
    nombre = str(nombre_campo).lower()
    return "No Registra" if re.search(r"_type(?!_)", nombre) else ""


def es_vacio_formato(x):
    """Detecta formato no definido / vacío."""
    if pd.isna(x):
        return True
    v = str(x).strip()
    return v == "" or v.lower() in {"nan", "none", "null", "undefined"}


def pedir_formato_date():
    """Pregunta UNA sola vez por corrida qué formato usar para DATE sin 'Format'."""
    global _formato_date_de_la_corrida
    if _formato_date_de_la_corrida:
        return _formato_date_de_la_corrida

    while True:
        resp = input(
            "\n⚠️ Hay campos DATE sin formato definido.\n"
            "¿Qué formato deseas aplicar en la columna 'Formato'?\n"
            "  1) yyyy-MM-dd\n"
            "  2) dd-MM-yyyy\n"
            "Selecciona 1 o 2: "
        ).strip()
        if resp == "1":
            _formato_date_de_la_corrida = "yyyy-MM-dd"
            return _formato_date_de_la_corrida
        if resp == "2":
            _formato_date_de_la_corrida = "dd-MM-yyyy"
            return _formato_date_de_la_corrida
        print("❌ Opción inválida. Escribe 1 o 2.")


# 🔹 BLOQUE 2: Metadata de objeto en archivo aparte

def ruta_meta(objeto):
    return os.path.join(BASE_DIR, f"{objeto}_META.txt")


def crear_meta_plantilla(objeto):
    """Crea un <objeto>_META.txt prellenado con lo que se puede deducir."""
    ruta = ruta_meta(objeto)
    lineas = [
        "# Metadata del objeto (bloque 'Información General' del diccionario).",
        "# Completa los valores despues de los dos puntos. Una clave por linea.",
        "# Las lineas que empiezan con # se ignoran.",
        "",
    ]
    for clave in META_KEYS:
        if clave in META_DEFAULTS:
            valor = META_DEFAULTS[clave]
        elif clave in ("Nombre Legacy", "Nombre Físico (Master)"):
            valor = objeto  # se deduce del nombre del DATUM
        else:
            valor = ""
        lineas.append(f"{clave}: {valor}")

    with open(ruta, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lineas) + "\n")
    return ruta


def leer_meta(objeto):
    """Lee <objeto>_META.txt. Devuelve dict, o None si no existe."""
    ruta = ruta_meta(objeto)
    if not os.path.exists(ruta):
        return None

    meta = {}
    with open(ruta, encoding="utf-8") as fh:
        for linea in fh:
            linea = linea.strip()
            if not linea or linea.startswith("#"):
                continue
            if ":" not in linea:
                continue
            clave, _, valor = linea.partition(":")
            meta[clave.strip()] = valor.strip()
    return meta


# 🔹 BLOQUE 3: Construcción del diccionario (reglas sin cambios)

def construir_diccionario(df, objeto):
    diccionario_df = pd.DataFrame({
        NOMBRE_LEGACY: df[PHYSICAL_NAME],
        "Naming ADA": df[PHYSICAL_NAME],
        "Nombre lógico ADA": df[LOGICAL_NAME],
        "Descripción lógica ADA": df[DESCRIPTION],
        "Descripción legacy detallada y funcional del campo": df[DESCRIPTION],
    })

    diccionario_df[CATALOGO] = diccionario_df[NOMBRE_LEGACY].apply(catalogo_logic)

    diccionario_df[TIPO_DATO] = df[LOGICAL_FORMAT].apply(obtener_tipo_dato)
    diccionario_df[LONG_TOTAL] = df[LOGICAL_FORMAT].apply(obtener_longitud)
    diccionario_df[DECIMALES] = df[LOGICAL_FORMAT].apply(obtener_decimales)
    diccionario_df[ENTEROS] = diccionario_df.apply(
        lambda r: calcular_enteros(r[LONG_TOTAL], r[DECIMALES], r[TIPO_DATO]),
        axis=1
    )

    diccionario_df["Signo"] = "N"
    # astype(object) evita el error de pandas cuando la columna Format viene
    # toda vacia (la lee como float64 y no acepta asignarle texto despues)
    diccionario_df[FORMATO_SALIDA] = df[FORMAT].astype(object)
    diccionario_df["Llave"] = df[KEY].apply(normalizar_bool)
    diccionario_df["Obligatorio"] = df[MANDATORY].apply(normalizar_bool)
    diccionario_df["Tokenizado desde el origen"] = df[TOKENIZED].apply(normalizar_bool)

    # --- Validaciones y ajustes ---

    mask_date = diccionario_df[TIPO_DATO].astype(str).str.upper().eq("DATE")
    mask_date_sin_formato = mask_date & diccionario_df[FORMATO_SALIDA].apply(es_vacio_formato)

    if mask_date_sin_formato.any():
        campos = diccionario_df.loc[mask_date_sin_formato, NOMBRE_LEGACY].tolist()
        print(f"\n  🚨 Campos DATE sin formato definido en 'Format':")
        for c in campos:
            print(f"     - {c}")
        formato_elegido = pedir_formato_date()
        diccionario_df.loc[mask_date_sin_formato, FORMATO_SALIDA] = formato_elegido
        print(f"  ✅ Aplicado formato '{formato_elegido}' a {len(campos)} campos DATE.")

    mask_num_short = diccionario_df[TIPO_DATO].astype(str).str.upper().eq("NUMERIC SHORT")
    if mask_num_short.any():
        campos_ns = diccionario_df.loc[mask_num_short, NOMBRE_LEGACY].tolist()
        print(f"\n  🚨 Campos 'NUMERIC SHORT' detectados (se fuerza Longitud=5):")
        for c in campos_ns:
            print(f"     - {c}")
        diccionario_df.loc[mask_num_short, LONG_TOTAL] = 5
        diccionario_df.loc[mask_num_short, DECIMALES] = 0
        diccionario_df.loc[mask_num_short, ENTEROS] = 5

    mask_int = diccionario_df[TIPO_DATO].astype(str).str.upper().eq("INT")
    if mask_int.any():
        campos_int = diccionario_df.loc[mask_int, NOMBRE_LEGACY].tolist()
        print(f"\n  🚨 Campos INT detectados (Longitud=5, Enteros y Decimales vacíos):")
        for c in campos_int:
            print(f"     - {c}")
        diccionario_df.loc[mask_int, LONG_TOTAL] = 5
        diccionario_df.loc[mask_int, ENTEROS] = ""
        diccionario_df.loc[mask_int, DECIMALES] = ""

    return diccionario_df[COLUMN_ORDER]


# 🔹 BLOQUE 4: Exportar XLSX

def _limpiar_valor(v):
    """openpyxl no acepta NaN: pasa '' para vacios."""
    if v is None or (isinstance(v, float) and v != v):
        return ""
    return v


def exportar_xlsx(diccionario_df, meta, objeto, ruta_plantilla, version=""):
    wb = openpyxl.load_workbook(ruta_plantilla)
    if "DD-Object" not in wb.sheetnames:
        raise ValueError(f"La plantilla no tiene hoja 'DD-Object'.")
    ws = wb["DD-Object"]

    # 1) metadata de objeto
    for cell_ref, meta_key in HEADER_CELLS.items():
        if meta_key in meta and meta[meta_key] != "":
            ws[cell_ref] = meta[meta_key]

    # 2) limpiar filas de datos viejas de la plantilla
    r = DATA_START_ROW
    while ws.cell(row=r, column=3).value not in (None, ""):
        for col in "BCDEFGHIJKLMNOPQRSTU":
            ws[f"{col}{r}"] = None
        r += 1

    # 3) escribir las filas nuevas
    for i, (_, fila) in enumerate(diccionario_df.iterrows()):
        row_idx = DATA_START_ROW + i
        ws[f"B{row_idx}"] = i + 1
        for col, df_col in XLSX_COL_MAP.items():
            ws[f"{col}{row_idx}"] = _limpiar_valor(fila[df_col])

    sufijo = f"_{version.replace(chr(46), chr(95))}" if version else ""
    output_xlsx = os.path.join(BASE_DIR, f"Diccionario_{objeto}{sufijo}.xlsx")
    wb.save(output_xlsx)
    return output_xlsx


# 🔹 BLOQUE 5: Procesar un objeto

def procesar_datum(csv_path, ruta_plantilla):
    """Procesa un *_DATUM.csv. Devuelve True si se completo, False si falta META."""
    objeto = os.path.basename(csv_path)
    objeto = re.sub(r"_DATUM\.csv$", "", objeto, flags=re.IGNORECASE)
    objeto = objeto.replace(".csv", "")

    print(f"\n{'='*60}")
    print(f"📂 {os.path.basename(csv_path)}")

    df = pd.read_csv(csv_path, sep=";", encoding="utf-8", engine="python")

    normalized_headers = [c.strip().lower() for c in df.columns]
    missing = [r for r in REQUIRED_FIELDS if r.lower() not in normalized_headers]
    if missing:
        print("  ❌ Faltan campos requeridos en el CSV:")
        for f in missing:
            print(f"     - {f}")
        return False

    diccionario_df = construir_diccionario(df, objeto)

    # CSV siempre
    output_csv = os.path.join(BASE_DIR, f"diccionario_{objeto}.csv")
    diccionario_df.to_csv(output_csv, sep=";", index=False, encoding="utf-8")
    print(f"\n  📘 CSV:  {os.path.basename(output_csv)}  ({len(diccionario_df)} campos)")

    # XLSX si hay metadata y plantilla
    meta = leer_meta(objeto)
    if meta is None:
        ruta = crear_meta_plantilla(objeto)
        print(f"  📝 Falta la metadata: cree {os.path.basename(ruta)}")
        print(f"     Completalo y volve a ejecutar para generar el XLSX.")
        return False

    faltantes = [k for k in ("Nombre Lógico", "Descripción objeto", "UUAA RAW")
                 if not meta.get(k)]
    if faltantes:
        print(f"  ⚠️  {os.path.basename(ruta_meta(objeto))} incompleto, falta: {', '.join(faltantes)}")
        print(f"     Se genero el CSV; completa el META para el XLSX.")
        return False

    version = meta.get("Version", "").strip() or "1.0.0"

    # Historial: registra esta version y compara contra la anterior
    try:
        _, ruta_reporte, resumen = historial.procesar(
            BASE_DIR, objeto, version, diccionario_df
        )
        print(f"  🗂️  Historial: v{version} registrada ({resumen})")
        if ruta_reporte:
            print(f"  📊 Cambios: {os.path.basename(ruta_reporte)}")
    except Exception as exc:
        print(f"  ⚠️  No se pudo actualizar el historial: {exc}")

    if not ruta_plantilla:
        print(f"  ⚠️  Sin plantilla '{PLANTILLA_XLSX}': no se genera XLSX.")
        return False

    output_xlsx = exportar_xlsx(diccionario_df, meta, objeto, ruta_plantilla, version)
    print(f"  📗 XLSX: {os.path.basename(output_xlsx)}")
    return True


# 🔹 BLOQUE 6: Main - procesa TODOS los DATUM de la carpeta

def main():
    datums = sorted(glob.glob(os.path.join(BASE_DIR, "*_DATUM.csv")))
    if not datums:
        # fallback: buscar tambien en la carpeta desde donde se ejecuta
        datums = sorted(glob.glob(os.path.join(os.getcwd(), "*_DATUM.csv")))
    if not datums:
        print("⚠️ No se encontró ningún archivo '*_DATUM.csv'.")
        print(f"   Buscado en:\n     - {BASE_DIR}\n     - {os.getcwd()}")
        return

    ruta_plantilla = None
    for carpeta in (BASE_DIR, os.getcwd()):
        candidata = os.path.join(carpeta, PLANTILLA_XLSX)
        if os.path.exists(candidata):
            ruta_plantilla = candidata
            break

    print(f"🏭 {len(datums)} objeto(s) para procesar")
    if not ruta_plantilla:
        print(f"⚠️  No se encontró '{PLANTILLA_XLSX}': solo se generaran los CSV.")

    completos = 0
    for csv_path in datums:
        try:
            if procesar_datum(csv_path, ruta_plantilla):
                completos += 1
        except Exception as exc:
            print(f"  ❌ Error procesando {os.path.basename(csv_path)}: {exc}")

    print(f"\n{'='*60}")
    print(f"✅ Listo: {completos} de {len(datums)} objeto(s) con diccionario completo (CSV + XLSX)")
    if completos < len(datums):
        print(f"   Revisa los avisos de arriba: normalmente falta completar algun _META.txt")


if __name__ == "__main__":
    main()
