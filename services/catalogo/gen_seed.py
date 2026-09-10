#!/usr/bin/env python3
"""
Genera services/inventory/seed.sql — inventario de PRUEBA, ficticio.

    python3 services/inventory/gen_seed.py

Semilla fija: el mismo comando da siempre el mismo inventario, para que las
pruebas sean deterministas. Las unidades del Polo (5/2/7) son las que pidio el
cliente y se fuerzan a estado 'disponible'; el resto se generan al azar, con una
parte apartada o en transito para que el caso realista tambien este cubierto.
"""
import random

random.seed(20260909)

MODELOS = [("Polo","hatchback",1), ("Jetta","sedán",2), ("Tera","SUV subcompacto",3),
           ("Taos","SUV compacto",4), ("Tiguan","SUV mediano",5), ("Touareg","SUV grande",6)]
VERSIONES = ["Trendline", "Comfortline", "Highline"]

MOTOR = {
    "Polo":    {"Trendline":"1.6L 110 hp","Comfortline":"1.6L 110 hp","Highline":"1.6L 110 hp"},
    "Jetta":   {"Trendline":"1.4L TSI 150 hp","Comfortline":"1.4L TSI 150 hp","Highline":"1.4L TSI 150 hp"},
    "Tera":    {"Trendline":"1.0L TSI 116 hp","Comfortline":"1.0L TSI 116 hp","Highline":"1.0L TSI 116 hp"},
    "Taos":    {"Trendline":"1.4L TSI 150 hp","Comfortline":"1.4L TSI 150 hp","Highline":"1.4L TSI 150 hp"},
    "Tiguan":  {"Trendline":"1.4L TSI 150 hp","Comfortline":"2.0L TSI 184 hp","Highline":"2.0L TSI 184 hp"},
    "Touareg": {"Trendline":"3.0L V6 340 hp","Comfortline":"3.0L V6 340 hp","Highline":"3.0L V6 340 hp"},
}
TRANS = {"Trendline":"Manual 5 vel.","Comfortline":"Tiptronic 6 vel.","Highline":"DSG 8 vel."}
EQUIP = {
 "Trendline":"Aire acondicionado, 4 bolsas de aire, frenos ABS, pantalla 8\", control de estabilidad",
 "Comfortline":"Todo lo de Trendline más: rines de aluminio, sensores de reversa, control de crucero, asientos de tela premium, volante multifunción",
 "Highline":"Todo lo de Comfortline más: quemacocos panorámico, asientos de piel con ajuste eléctrico, cámara 360°, faros LED Matrix, asistente de estacionamiento, sonido premium",
}
BASE = {"Polo":315000,"Jetta":465000,"Tera":389000,"Taos":525000,"Tiguan":685000,"Touareg":1490000}
MULT = {"Trendline":1.00,"Comfortline":1.12,"Highline":1.27}
COLORES = ["Blanco Puro","Negro Profundo","Plata Reflex","Gris Platino","Azul Atlantic","Rojo Kings","Beige Sahara"]
UBIC = ["Piso de exhibición","Patio trasero","Bodega norte","Centro de distribución"]

# DISPONIBLES (no totales) indicadas por el cliente.
FIJAS = {("Polo","Trendline"):5, ("Polo","Comfortline"):2, ("Polo","Highline"):7}

ALIAS = {
 "Polo":["polo","vw polo"],
 "Jetta":["jetta","yeta","jeta","vw jetta"],
 "Tera":["tera","terra","vw tera"],
 "Taos":["taos","taus","thaos","taoss"],
 "Tiguan":["tiguan","tigan","tiguam","tiwan","tiguán"],
 "Touareg":["touareg","toureg","tuareg","touareng","turag","touarec","toareg"],
}
VAL = {"Trendline":["trendline","trend","tredline","trendlain"],
       "Comfortline":["comfortline","confortline","comfort","conford","comfortlain"],
       "Highline":["highline","higline","hiline","high","jaigline"]}

out = []
w = out.append
w("-- ============================================================================")
w("--  DATOS DE PRUEBA — ficticios. Semilla fija (20260909). Esquema generico de")
w("--  la Fase 19: catalogo_item + existencias.")
w("--  Las unidades DISPONIBLES del Polo (5/2/7) son las indicadas por el cliente.")
w("--  Regenerar:  python3 services/catalogo/gen_seed.py")
w("-- ============================================================================")
w("")
w("TRUNCATE existencias, item_alias, catalogo_item RESTART IDENTITY CASCADE;")
w("")
for orden, (nombre, seg, _o) in enumerate(MODELOS, 1):
    for v in VERSIONES:
        eq = EQUIP[v].replace("'", "''")
        atr = ('{"motor": "%s", "transmision": "%s", "segmento": "%s"}'
               % (MOTOR[nombre][v], TRANS[v], seg))
        w("INSERT INTO catalogo_item (categoria, nombre, descripcion, atributos, orden) "
          "VALUES ('%s', '%s', '%s', '%s'::jsonb, %d);" % (nombre, v, eq, atr, orden))
w("")

vin_n = 0
def unidad(nombre, v, estado):
    global vin_n
    vin_n += 1
    vin = f"3VW{random.choice('ABCDEFGHJKLMNPRSTUVWXYZ')}{random.randint(10,99)}Z{vin_n:06d}"
    precio = round(BASE[nombre]*MULT[v]*random.uniform(0.98,1.06), -2)
    atr = '{"color": "%s", "anio": %d}' % (random.choice(COLORES),
                                           random.choice([2025,2026,2026,2026]))
    w("INSERT INTO existencias (item_id, referencia, estado, precio, ubicacion, atributos) "
      "SELECT id, '%s', '%s', %s, '%s', '%s'::jsonb FROM catalogo_item "
      "WHERE categoria='%s' AND nombre='%s';"
      % (vin, estado, precio, random.choice(UBIC), atr, nombre, v))

for nombre, _, _ in MODELOS:
    for v in VERSIONES:
        if (nombre, v) in FIJAS:
            for _ in range(FIJAS[(nombre, v)]):
                unidad(nombre, v, "disponible")
            for _ in range(random.randint(0, 2)):
                unidad(nombre, v, random.choice(["apartado", "en_transito"]))
        else:
            for _ in range(random.randint(0, 9)):
                unidad(nombre, v, random.choices(
                    ["disponible","apartado","en_transito"], [0.82,0.10,0.08])[0])
w("")
w("-- Alias: como escribe la gente estos nombres. Es la red que atrapa lo que el")
w("-- enum del esquema NO garantiza (qwen2.5:3b devuelve 'Toureg' sin normalizar).")
vistos = set()
for modelo, alias in ALIAS.items():
    for a in alias:
        if a in vistos: continue
        vistos.add(a)
        w("INSERT INTO item_alias (alias, destino, tipo) VALUES ('%s', '%s', 'categoria');"
          % (a, modelo))
w("")
for v, alias in VAL.items():
    for a in alias:
        w("INSERT INTO item_alias (alias, destino, tipo) VALUES ('%s', '%s', 'nombre');"
          % (a, v))

open("services/catalogo/seed.sql","w",encoding="utf-8").write("\n".join(out)+"\n")
print(f"seed.sql: {vin_n} unidades, {len(vistos)} alias de categoria")
