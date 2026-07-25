"""
historial.py — Historial de versiones de diccionarios y reporte de cambios.

Guarda cada diccionario generado en una base SQLite local (historial.db) y
genera un reporte HTML autocontenido comparando la version nueva contra la
anterior.

- SQLite viene incluido en Python: no se instala nada.
- El HTML no usa internet: se abre igual en una maquina sin red.
"""

import html
import json
import os
import sqlite3
from datetime import datetime

NOMBRE_DB = "historial.db"

# Mapeo: columna del diccionario (df) -> columna en la base
COLUMNAS_DB = {
    "Nombre legacy (Campo)": "nombre_legacy",
    "Naming ADA": "naming_ada",
    "Nombre lógico ADA": "nombre_logico",
    "Descripción lógica ADA": "descripcion_logica",
    "Descripción legacy detallada y funcional del campo": "descripcion_legacy",
    "Catálogo (si aplica)": "catalogo",
    "Tipo de Dato": "tipo_dato",
    "Longitud Total del campo": "longitud",
    "Enteros": "enteros",
    "Decimales (Si aplica)": "decimales",
    "Signo": "signo",
    "Formato": "formato",
    "Llave": "llave",
    "Obligatorio": "obligatorio",
    "Tokenizado desde el origen": "tokenizado",
}

# Que se considera un cambio TECNICO (afecta la estructura del dato)
COLUMNAS_TECNICAS = [
    ("tipo_dato", "Tipo de Dato"),
    ("longitud", "Longitud"),
    ("enteros", "Enteros"),
    ("decimales", "Decimales"),
    ("signo", "Signo"),
    ("formato", "Formato"),
    ("llave", "Llave"),
    ("obligatorio", "Obligatorio"),
    ("tokenizado", "Tokenizado"),
    ("catalogo", "Catálogo"),
]

# Que se considera un cambio DESCRIPTIVO (documentacion, no estructura)
COLUMNAS_DESCRIPTIVAS = [
    ("naming_ada", "Naming ADA"),
    ("nombre_logico", "Nombre lógico"),
    ("descripcion_logica", "Descripción lógica"),
    ("descripcion_legacy", "Descripción legacy"),
]


# ─────────────────────────────────────────────────────────────
#  BASE DE DATOS
# ─────────────────────────────────────────────────────────────

def conectar(base_dir):
    """Abre (y crea si hace falta) la base de historial."""
    ruta = os.path.join(base_dir, NOMBRE_DB)
    conn = sqlite3.connect(ruta)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS versiones (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            objeto        TEXT NOT NULL,
            version       TEXT NOT NULL,
            fecha         TEXT NOT NULL,
            total_campos  INTEGER NOT NULL,
            UNIQUE(objeto, version)
        )
    """)
    columnas = ", ".join(f"{c} TEXT" for c in COLUMNAS_DB.values())
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS campos (
            version_id INTEGER NOT NULL,
            posicion   INTEGER NOT NULL,
            {columnas},
            FOREIGN KEY(version_id) REFERENCES versiones(id) ON DELETE CASCADE
        )
    """)
    conn.commit()
    return conn, ruta


def registrar_version(conn, objeto, version, diccionario_df):
    """Guarda un snapshot del diccionario. Si esa version ya existia, la reemplaza."""
    cur = conn.cursor()

    cur.execute("SELECT id FROM versiones WHERE objeto=? AND version=?", (objeto, version))
    fila = cur.fetchone()
    if fila:
        cur.execute("DELETE FROM campos WHERE version_id=?", (fila[0],))
        cur.execute("DELETE FROM versiones WHERE id=?", (fila[0],))

    cur.execute(
        "INSERT INTO versiones (objeto, version, fecha, total_campos) VALUES (?,?,?,?)",
        (objeto, version, datetime.now().strftime("%Y-%m-%d %H:%M"), len(diccionario_df)),
    )
    version_id = cur.lastrowid

    cols_db = list(COLUMNAS_DB.values())
    placeholders = ", ".join("?" for _ in range(len(cols_db) + 2))
    sql = f"INSERT INTO campos (version_id, posicion, {', '.join(cols_db)}) VALUES ({placeholders})"

    for i, (_, fila_df) in enumerate(diccionario_df.iterrows()):
        valores = [version_id, i + 1]
        for col_df in COLUMNAS_DB:
            v = fila_df[col_df]
            valores.append("" if v is None or (isinstance(v, float) and v != v) else str(v))
        cur.execute(sql, valores)

    conn.commit()
    return version_id


def listar_versiones(conn, objeto):
    """Devuelve [(version, fecha, total_campos)] ordenadas de mas vieja a mas nueva."""
    cur = conn.execute(
        "SELECT version, fecha, total_campos FROM versiones WHERE objeto=? ORDER BY id",
        (objeto,),
    )
    return cur.fetchall()


def _campos_de(conn, objeto, version):
    """Devuelve {nombre_legacy: {columna: valor, 'posicion': n}}."""
    cur = conn.execute("SELECT id FROM versiones WHERE objeto=? AND version=?", (objeto, version))
    fila = cur.fetchone()
    if not fila:
        return {}

    cols_db = list(COLUMNAS_DB.values())
    cur = conn.execute(
        f"SELECT posicion, {', '.join(cols_db)} FROM campos WHERE version_id=? ORDER BY posicion",
        (fila[0],),
    )
    resultado = {}
    for row in cur.fetchall():
        registro = {"posicion": row[0]}
        for idx, col in enumerate(cols_db, start=1):
            registro[col] = row[idx]
        resultado[registro["nombre_legacy"]] = registro
    return resultado


# ─────────────────────────────────────────────────────────────
#  COMPARACION
# ─────────────────────────────────────────────────────────────

def comparar(conn, objeto, version_vieja, version_nueva):
    """Compara dos versiones. Identidad del campo = nombre_legacy."""
    viejos = _campos_de(conn, objeto, version_vieja)
    nuevos = _campos_de(conn, objeto, version_nueva)

    altas = [nuevos[k] for k in nuevos if k not in viejos]
    bajas = [viejos[k] for k in viejos if k not in nuevos]

    mod_tecnicos, mod_descriptivos, reordenados = [], [], []

    for nombre in nuevos:
        if nombre not in viejos:
            continue
        antes, ahora = viejos[nombre], nuevos[nombre]

        difs_tec = [
            (etiqueta, antes[col], ahora[col])
            for col, etiqueta in COLUMNAS_TECNICAS
            if antes[col] != ahora[col]
        ]
        if difs_tec:
            mod_tecnicos.append({"campo": nombre, "cambios": difs_tec})

        difs_desc = [
            (etiqueta, antes[col], ahora[col])
            for col, etiqueta in COLUMNAS_DESCRIPTIVAS
            if antes[col] != ahora[col]
        ]
        if difs_desc:
            mod_descriptivos.append({"campo": nombre, "cambios": difs_desc})

        if antes["posicion"] != ahora["posicion"]:
            reordenados.append({
                "campo": nombre,
                "antes": antes["posicion"],
                "ahora": ahora["posicion"],
            })

    modificados = {c["campo"] for c in mod_tecnicos} | {c["campo"] for c in mod_descriptivos}
    sin_cambios = len([k for k in nuevos if k in viejos]) - len(modificados)

    return {
        "objeto": objeto,
        "version_vieja": version_vieja,
        "version_nueva": version_nueva,
        "altas": altas,
        "bajas": bajas,
        "mod_tecnicos": mod_tecnicos,
        "mod_descriptivos": mod_descriptivos,
        "reordenados": reordenados,
        "sin_cambios": sin_cambios,
        "total_nuevo": len(nuevos),
        "total_viejo": len(viejos),
    }


# ─────────────────────────────────────────────────────────────
#  REPORTE HTML  (un archivo por objeto, con selector de versiones)
# ─────────────────────────────────────────────────────────────

_CSS = """
:root{
  --papel:#FAFAF7; --tinta:#161A22; --tinta-suave:#5C6472;
  --linea:#DEDED6; --linea-fuerte:#B9B9AE;
  --alta:#186B4C; --alta-fondo:#E8F3ED;
  --baja:#9E2A2A; --baja-fondo:#F8EAEA;
  --mod:#8A5A08;  --mod-fondo:#FBF1DE;
  --quieto:#6B7280;
}
*{box-sizing:border-box}
body{
  margin:0; padding:0; background:var(--papel); color:var(--tinta);
  font-family:"Segoe UI",system-ui,-apple-system,Roboto,Helvetica,Arial,sans-serif;
  font-size:14px; line-height:1.5;
}
.envoltura{max-width:1180px; margin:0 auto; padding:32px 24px 72px}
code,.mono{font-family:Consolas,"Cascadia Mono","SF Mono",Menlo,monospace}

.tapa{border-bottom:2px solid var(--tinta); padding-bottom:20px; margin-bottom:24px}
.tapa .etiqueta{
  font-size:11px; letter-spacing:.14em; text-transform:uppercase;
  color:var(--tinta-suave); margin-bottom:10px;
}
.tapa h1{
  margin:0; font-size:26px; font-weight:600; letter-spacing:-.01em;
  font-family:Consolas,"Cascadia Mono",Menlo,monospace; word-break:break-all;
}

/* selector de versiones */
.comparador{
  display:flex; align-items:center; gap:12px; flex-wrap:wrap;
  padding:16px 18px; background:#fff; border:1px solid var(--linea-fuerte);
  margin-bottom:28px;
}
.comparador label{
  font-size:11px; letter-spacing:.1em; text-transform:uppercase;
  color:var(--tinta-suave); margin-right:-6px;
}
.comparador select{
  font-family:Consolas,Menlo,monospace; font-size:14px; font-weight:600;
  padding:6px 10px; border:1px solid var(--linea-fuerte); border-radius:3px;
  background:var(--papel); color:var(--tinta); cursor:pointer;
}
.comparador select:focus{outline:2px solid var(--tinta); outline-offset:-1px}
.comparador .flecha{color:var(--tinta-suave); font-size:16px}
.comparador .conteo{
  margin-left:auto; font-size:12px; color:var(--tinta-suave);
  font-family:Consolas,Menlo,monospace;
}

.resumen{
  display:grid; grid-template-columns:repeat(auto-fit,minmax(132px,1fr));
  gap:1px; background:var(--linea); border:1px solid var(--linea);
  margin-bottom:28px;
}
.tarjeta{background:var(--papel); padding:16px 18px}
.tarjeta .n{font-size:30px; font-weight:600; line-height:1; font-family:Consolas,Menlo,monospace}
.tarjeta .t{
  font-size:11px; letter-spacing:.1em; text-transform:uppercase;
  color:var(--tinta-suave); margin-top:8px;
}
.tarjeta.a .n{color:var(--alta)} .tarjeta.b .n{color:var(--baja)}
.tarjeta.m .n{color:var(--mod)}  .tarjeta.q .n{color:var(--quieto)}

.barra{margin-bottom:28px}
#buscar{
  width:100%; padding:10px 14px; font-size:14px; font-family:inherit;
  border:1px solid var(--linea-fuerte); border-radius:3px; background:#fff;
}
#buscar:focus{outline:2px solid var(--tinta); outline-offset:-1px}

section{margin-bottom:36px}
h2{
  font-size:12px; letter-spacing:.14em; text-transform:uppercase;
  margin:0 0 12px; padding-bottom:8px; border-bottom:1px solid var(--linea-fuerte);
  display:flex; align-items:baseline; gap:10px;
}
h2 .cuenta{
  font-family:Consolas,Menlo,monospace; letter-spacing:0; font-size:12px;
  color:var(--tinta-suave); font-weight:400;
}
table{width:100%; border-collapse:collapse; background:#fff; border:1px solid var(--linea)}
th{
  text-align:left; font-size:11px; letter-spacing:.08em; text-transform:uppercase;
  color:var(--tinta-suave); font-weight:600; padding:9px 12px;
  border-bottom:1px solid var(--linea-fuerte); background:var(--papel);
}
td{padding:9px 12px; border-bottom:1px solid var(--linea); vertical-align:top}
tr:last-child td{border-bottom:none}
.campo{font-family:Consolas,Menlo,monospace; font-weight:600; white-space:nowrap}
.marca{
  display:inline-block; width:3px; height:14px; vertical-align:-2px;
  margin-right:9px; border-radius:1px;
}
.marca.a{background:var(--alta)} .marca.b{background:var(--baja)}
.marca.m{background:var(--mod)}
tr.fila-a{background:var(--alta-fondo)} tr.fila-b{background:var(--baja-fondo)}
tr.fila-m{background:var(--mod-fondo)}

.cambio{display:block; margin-bottom:5px; font-size:13px}
.cambio:last-child{margin-bottom:0}
.cambio .que{color:var(--tinta-suave); margin-right:7px}
.antes{
  font-family:Consolas,Menlo,monospace; text-decoration:line-through;
  color:var(--baja); opacity:.85;
}
.despues{font-family:Consolas,Menlo,monospace; color:var(--alta); font-weight:600}
.a-b{color:var(--tinta-suave); margin:0 5px}
.vacio{font-style:italic; opacity:.6}
.recorte{display:inline-block; max-width:340px; overflow:hidden;
  text-overflow:ellipsis; white-space:nowrap; vertical-align:bottom}

details{border:1px solid var(--linea); background:#fff}
summary{
  padding:10px 14px; cursor:pointer; font-size:12px; letter-spacing:.1em;
  text-transform:uppercase; color:var(--tinta-suave); user-select:none;
}
summary:hover{background:var(--papel)}
details table{border:none; border-top:1px solid var(--linea)}
.nada{
  padding:16px; text-align:center; color:var(--tinta-suave);
  font-style:italic; background:#fff; border:1px solid var(--linea);
}
.aviso{
  padding:20px; background:#fff; border:1px solid var(--linea-fuerte);
  color:var(--tinta-suave); text-align:center;
}
.pie{
  margin-top:48px; padding-top:16px; border-top:1px solid var(--linea);
  font-size:11px; color:var(--tinta-suave);
}
@media(max-width:640px){
  .envoltura{padding:20px 14px 48px}
  .tapa h1{font-size:19px}
  .recorte{max-width:170px}
  .comparador .conteo{margin-left:0; width:100%}
}
"""

_JS = r"""
(function(){
  var selA = document.getElementById('vA'),
      selB = document.getElementById('vB'),
      buscar = document.getElementById('buscar'),
      cuerpo = document.getElementById('cuerpo'),
      conteo = document.getElementById('conteo');

  function esc(s){
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g,'&amp;').replace(/</g,'&lt;')
      .replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }
  function val(v){
    if(v === null || v === undefined || String(v).trim() === '' ||
       String(v).toLowerCase() === 'nan'){
      return '<span class="vacio">(vacío)</span>';
    }
    return esc(v);
  }
  function corto(v){
    if(v === null || v === undefined || String(v).trim() === '' ||
       String(v).toLowerCase() === 'nan'){
      return '<span class="vacio">(vacío)</span>';
    }
    return '<span class="recorte" title="'+esc(v)+'">'+esc(v)+'</span>';
  }

  function tablaAltas(items){
    if(!items.length) return '<p class="nada">Ningún campo nuevo.</p>';
    var filas = items.map(function(c){
      return '<tr class="fila-a"><td class="campo"><span class="marca a"></span>'+
        esc(c.campo)+'</td><td>'+val(c.tipo)+'</td><td>'+val(c.longitud)+
        '</td><td>'+val(c.obligatorio)+'</td><td>'+corto(c.logico)+
        '</td><td class="mono">'+c.pos+'</td></tr>';
    }).join('');
    return '<table><thead><tr><th>Campo</th><th>Tipo</th><th>Longitud</th>'+
      '<th>Oblig.</th><th>Nombre lógico</th><th>Pos.</th></tr></thead><tbody>'+
      filas+'</tbody></table>';
  }

  function tablaBajas(items){
    if(!items.length) return '<p class="nada">Ningún campo eliminado.</p>';
    var filas = items.map(function(c){
      return '<tr class="fila-b"><td class="campo"><span class="marca b"></span>'+
        esc(c.campo)+'</td><td>'+val(c.tipo)+'</td><td>'+val(c.longitud)+
        '</td><td>'+corto(c.logico)+'</td><td class="mono">'+c.pos+'</td></tr>';
    }).join('');
    return '<table><thead><tr><th>Campo</th><th>Tipo</th><th>Longitud</th>'+
      '<th>Nombre lógico</th><th>Pos. anterior</th></tr></thead><tbody>'+
      filas+'</tbody></table>';
  }

  function tablaMods(items, vacioMsg){
    if(!items.length) return '<p class="nada">'+vacioMsg+'</p>';
    var filas = items.map(function(m){
      var detalle = m.cambios.map(function(c){
        return '<span class="cambio"><span class="que">'+esc(c[0])+'</span>'+
          '<span class="antes">'+corto(c[1])+'</span>'+
          '<span class="a-b">→</span>'+
          '<span class="despues">'+corto(c[2])+'</span></span>';
      }).join('');
      return '<tr class="fila-m"><td class="campo"><span class="marca m"></span>'+
        esc(m.campo)+'</td><td>'+detalle+'</td></tr>';
    }).join('');
    return '<table><thead><tr><th style="width:280px">Campo</th><th>Cambios</th>'+
      '</tr></thead><tbody>'+filas+'</tbody></table>';
  }

  function tablaReord(items){
    if(!items.length) return '';
    var filas = items.map(function(r){
      return '<tr><td class="campo">'+esc(r.campo)+'</td><td class="mono">'+
        r.antes+' <span class="a-b">→</span> '+r.ahora+'</td></tr>';
    }).join('');
    return '<section><h2>Cambios de posición <span class="cuenta">'+items.length+
      '</span></h2><details><summary>Ver campos que cambiaron de posición</summary>'+
      '<table><thead><tr><th style="width:280px">Campo</th><th>Posición</th>'+
      '</tr></thead><tbody>'+filas+'</tbody></table></details></section>';
  }

  function render(){
    var a = selA.value, b = selB.value;

    if(a === b){
      cuerpo.innerHTML = '<p class="aviso">Elegí dos versiones distintas para comparar.</p>';
      conteo.textContent = '';
      return;
    }
    var d = DATOS.diffs[a+'|'+b];
    if(!d){
      cuerpo.innerHTML = '<p class="aviso">'+esc(a)+' es posterior a '+esc(b)+
        '. Invertí el orden para ver los cambios.</p>';
      conteo.textContent = '';
      return;
    }

    var mods = {};
    d.tecnicos.forEach(function(m){mods[m.campo]=1});
    d.documentacion.forEach(function(m){mods[m.campo]=1});
    var totalMod = Object.keys(mods).length;

    conteo.textContent = d.total_viejo + ' → ' + d.total_nuevo + ' campos';

    cuerpo.innerHTML =
      '<div class="resumen">'+
        '<div class="tarjeta a"><div class="n">'+d.altas.length+'</div><div class="t">Altas</div></div>'+
        '<div class="tarjeta b"><div class="n">'+d.bajas.length+'</div><div class="t">Bajas</div></div>'+
        '<div class="tarjeta m"><div class="n">'+totalMod+'</div><div class="t">Modificados</div></div>'+
        '<div class="tarjeta q"><div class="n">'+d.sin_cambios+'</div><div class="t">Sin cambios</div></div>'+
      '</div>'+
      '<div class="barra"><input type="search" id="buscar2" placeholder="Buscar campo, tipo o valor…" autocomplete="off"></div>'+
      '<section><h2>Campos nuevos <span class="cuenta">'+d.altas.length+'</span></h2>'+
        tablaAltas(d.altas)+'</section>'+
      '<section><h2>Campos eliminados <span class="cuenta">'+d.bajas.length+'</span></h2>'+
        tablaBajas(d.bajas)+'</section>'+
      '<section><h2>Cambios técnicos <span class="cuenta">'+d.tecnicos.length+'</span></h2>'+
        tablaMods(d.tecnicos,'Ningún cambio en tipo, longitud, decimales, llave, obligatorio ni formato.')+'</section>'+
      '<section><h2>Cambios de documentación <span class="cuenta">'+d.documentacion.length+'</span></h2>'+
        tablaMods(d.documentacion,'Ningún cambio en nombres lógicos ni descripciones.')+'</section>'+
      tablaReord(d.reordenados);

    var campoBusqueda = document.getElementById('buscar2');
    campoBusqueda.addEventListener('input', function(e){
      var q = e.target.value.toLowerCase().trim();
      cuerpo.querySelectorAll('tbody tr').forEach(function(tr){
        tr.style.display = (!q || tr.textContent.toLowerCase().indexOf(q) !== -1) ? '' : 'none';
      });
      cuerpo.querySelectorAll('section').forEach(function(s){
        var filas = s.querySelectorAll('tbody tr');
        if(!filas.length) return;
        var visibles = Array.prototype.filter.call(filas, function(t){
          return t.style.display !== 'none';
        });
        s.style.display = visibles.length ? '' : 'none';
      });
    });
  }

  selA.addEventListener('change', render);
  selB.addEventListener('change', render);
  render();
})();
"""


def _payload(conn, objeto, versiones):
    """Precalcula TODOS los pares de versiones comparables (vieja -> nueva)."""
    lista = [v for v, _, _ in versiones]
    diffs = {}

    for i, vieja in enumerate(lista):
        for nueva in lista[i + 1:]:
            d = comparar(conn, objeto, vieja, nueva)
            diffs[f"{vieja}|{nueva}"] = {
                "altas": [
                    {"campo": c["nombre_legacy"], "tipo": c["tipo_dato"],
                     "longitud": c["longitud"], "obligatorio": c["obligatorio"],
                     "logico": c["nombre_logico"], "pos": c["posicion"]}
                    for c in d["altas"]
                ],
                "bajas": [
                    {"campo": c["nombre_legacy"], "tipo": c["tipo_dato"],
                     "longitud": c["longitud"], "logico": c["nombre_logico"],
                     "pos": c["posicion"]}
                    for c in d["bajas"]
                ],
                "tecnicos": d["mod_tecnicos"],
                "documentacion": d["mod_descriptivos"],
                "reordenados": d["reordenados"],
                "sin_cambios": d["sin_cambios"],
                "total_viejo": d["total_viejo"],
                "total_nuevo": d["total_nuevo"],
            }

    return {
        "objeto": objeto,
        "versiones": [{"v": v, "fecha": f, "campos": n} for v, f, n in versiones],
        "diffs": diffs,
    }


def generar_html(conn, objeto, versiones, ruta_salida):
    """Un HTML por objeto: se sobrescribe y trae todas las comparaciones adentro."""
    datos = _payload(conn, objeto, versiones)

    lista = [v for v, _, _ in versiones]
    # por defecto: penultima -> ultima
    def_a = lista[-2] if len(lista) > 1 else lista[-1]
    def_b = lista[-1]

    opciones_a = "".join(
        f'<option value="{html.escape(v)}"{" selected" if v == def_a else ""}>{html.escape(v)}</option>'
        for v in lista
    )
    opciones_b = "".join(
        f'<option value="{html.escape(v)}"{" selected" if v == def_b else ""}>{html.escape(v)}</option>'
        for v in lista
    )

    filas_hist = "".join(
        f'<tr><td class="mono"><strong>{html.escape(v)}</strong></td>'
        f'<td class="mono">{html.escape(f)}</td><td class="mono">{n}</td></tr>'
        for v, f, n in versiones
    )

    json_datos = json.dumps(datos, ensure_ascii=False).replace("</", "<\\/")

    doc = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Historial · {html.escape(objeto)}</title>
<style>{_CSS}</style></head><body><div class="envoltura">

<div class="tapa">
  <div class="etiqueta">Historial de versiones · Diccionario de datos</div>
  <h1>{html.escape(objeto)}</h1>
</div>

<div class="comparador">
  <label for="vA">Comparar</label>
  <select id="vA">{opciones_a}</select>
  <span class="flecha">→</span>
  <select id="vB">{opciones_b}</select>
  <span class="conteo" id="conteo"></span>
</div>

<div id="cuerpo"></div>

<section><h2>Versiones registradas <span class="cuenta">{len(versiones)}</span></h2>
<details><summary>Ver todas las versiones</summary>
<table><thead><tr><th style="width:200px">Versión</th><th>Generada</th>
<th>Campos</th></tr></thead><tbody>{filas_hist}</tbody></table></details></section>

<div class="pie">
  Generado por Banca Forge · Creador de Diccionarios ·
  Actualizado {datetime.now().strftime('%d/%m/%Y %H:%M')}.
  La identidad de cada campo es su Nombre legacy; el cambio de posición se
  reporta aparte para no confundirlo con una modificación real.
</div>

</div>
<script>var DATOS = {json_datos};</script>
<script>{_JS}</script></body></html>"""

    with open(ruta_salida, "w", encoding="utf-8") as fh:
        fh.write(doc)
    return ruta_salida


# ─────────────────────────────────────────────────────────────
#  API que usa el script principal
# ─────────────────────────────────────────────────────────────

def procesar(base_dir, objeto, version, diccionario_df):
    """Registra la version y regenera el historial HTML del objeto.

    Devuelve (ruta_db, ruta_reporte, resumen_texto).
    """
    conn, ruta_db = conectar(base_dir)
    try:
        previas = [v for v, _, _ in listar_versiones(conn, objeto) if v != version]
        registrar_version(conn, objeto, version, diccionario_df)

        versiones = listar_versiones(conn, objeto)
        ruta_reporte = generar_html(
            conn, objeto, versiones,
            os.path.join(base_dir, f"historial_{objeto}.html")
        )

        if not previas:
            return ruta_db, ruta_reporte, "primera versión registrada"

        version_vieja = previas[-1]
        dif = comparar(conn, objeto, version_vieja, version)
        total_mod = len({c["campo"] for c in dif["mod_tecnicos"]} |
                        {c["campo"] for c in dif["mod_descriptivos"]})
        resumen = (f"vs {version_vieja}: {len(dif['altas'])} altas, "
                   f"{len(dif['bajas'])} bajas, {total_mod} modificados")
        return ruta_db, ruta_reporte, resumen
    finally:
        conn.close()
