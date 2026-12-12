"""Corrida del recolector.

Uso:
    python -m recolector --datos salida/          # una corrida completa
    python -m recolector --prueba                  # solo lee y muestra un resumen, no guarda nada
    python -m recolector --prueba --solo hyperliquid,lighter

Una corrida:
1. lee el funding de todos los exchanges en paralelo (si uno falla, los demás siguen)
2. graba la tasa de esta hora en el historial
3. rellena historial hacia atrás de a poco (unas pocas monedas por corrida)
4. calcula las diferencias entre pares de exchanges y sus promedios de 7 y 30 días
5. lee el libro de órdenes de las mejores oportunidades para estimar el costo real
6. escribe latest.json.gz (lo que lee la página) y los historiales
"""
import argparse
import gzip
import json
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from . import config
from .calculos import pares, resumen_libro
from .fuentes import SIN_RELLENO, crear_fuente
from .historial import Historial, hora_de
from .util import HORA_MS, ahora_ms


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def leer_json_gz(ruta):
    try:
        with gzip.open(ruta, "rt") as f:
            return json.load(f)
    except Exception:
        return None


def escribir_json_gz(ruta, obj):
    tmp = ruta + ".tmp"
    with gzip.open(tmp, "wt") as f:
        json.dump(obj, f, separators=(",", ":"))
    os.replace(tmp, ruta)


def error_corto(e):
    texto = f"{type(e).__name__}: {e}"
    return texto[:300]


def leer_exchange(clave):
    t0 = time.time()
    try:
        fuente = crear_fuente(clave)
        mercados = [m for m in fuente.mercados() if m]
        return clave, fuente, mercados, None, int((time.time() - t0) * 1000)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        return clave, None, [], error_corto(e), int((time.time() - t0) * 1000)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", default="datos", help="carpeta de salida (rama 'datos')")
    ap.add_argument("--solo", default="", help="exchanges separados por coma")
    ap.add_argument("--prueba", action="store_true", help="no guarda nada; muestra un resumen")
    ap.add_argument("--sin-libro", action="store_true")
    ap.add_argument("--sin-relleno", action="store_true")
    args = ap.parse_args(argv)

    claves = [c.strip() for c in args.solo.split(",") if c.strip()] or list(config.EXCHANGES)
    desconocidos = [c for c in claves if c not in config.EXCHANGES]
    if desconocidos:
        sys.exit(f"Exchanges desconocidos: {desconocidos}. Opciones: {list(config.EXCHANGES)}")

    carpeta_hist = os.path.join(args.datos, "hist")
    ruta_latest = os.path.join(args.datos, "latest.json.gz")
    previo = leer_json_gz(ruta_latest) or {}
    ahora = ahora_ms()
    hora = hora_de(ahora)

    # 1. Funding actual de todos los exchanges
    log(f"Leyendo {len(claves)} exchanges...")
    with ThreadPoolExecutor(len(claves)) as pool:
        resultados = list(pool.map(leer_exchange, claves))
    fuentes, mercados, estado = {}, {}, {}
    previo_ex = previo.get("exchanges") or {}
    for clave, fuente, lista, err, ms in resultados:
        cfg = config.EXCHANGES[clave]
        ok = err is None and len(lista) > 0
        if err is None and not lista:
            err = "La API respondió pero sin mercados utilizables."
        fuentes[clave] = fuente
        mercados[clave] = lista if ok else []
        ant = previo_ex.get(clave) or {}
        estado[clave] = {
            "nombre": cfg["nombre"], "tipo": cfg["tipo"], "comision": cfg["comision_taker"],
            "ok": ok, "mercados": len(lista), "ms": ms, "error": err,
            "ultimo_ok": ahora if ok else ant.get("ultimo_ok"),
        }
        log(f"  {cfg['nombre']:12} {'OK ' if ok else 'ERROR'} {len(lista):4} mercados  {ms} ms  {err or ''}")

    if args.prueba:
        mostrar_prueba(mercados)

    # 2. Historial: grabar la tasa de esta hora
    historiales = {c: Historial.cargar(carpeta_hist, c) for c in claves}
    for clave, lista in mercados.items():
        for m in lista:
            historiales[clave].registrar_actual(m["moneda"], hora, m["tasa_h"])

    # 3. Relleno hacia atrás (de a poco, priorizando monedas que están en 2+ exchanges)
    presencia = {}
    for clave, lista in mercados.items():
        for m in lista:
            presencia.setdefault(m["moneda"], []).append(clave)
    hubo_relleno = False
    if not args.sin_relleno and not args.prueba:
        filas_previas = pares(mercados, historiales, hora)[0]
        prioridad = []
        for f in filas_previas:
            for m in (f["m"],):
                if m not in prioridad:
                    prioridad.append(m)
        prioridad += sorted(m for m, ex in presencia.items() if len(ex) >= 2 and m not in prioridad)

        def rellenar(clave):
            fuente = fuentes.get(clave)
            if not fuente or clave in SIN_RELLENO or not mercados[clave]:
                return 0
            h = historiales[clave]
            por_moneda = {m["moneda"]: m for m in mercados[clave]}
            hechos = 0
            for moneda in prioridad:
                if hechos >= config.RELLENOS_POR_CORRIDA:
                    break
                m = por_moneda.get(moneda)
                if not m:
                    continue
                ultima = h.relleno.get(moneda)
                # rellenar si nunca se hizo, o refrescar si pasaron más de 12 h
                if ultima is not None and ultima >= hora - 12:
                    continue
                desde_h = hora - config.DIAS_HISTORIAL * 24 if ultima is None else ultima + 1
                try:
                    filas = fuente.historial(m["simbolo"], desde_h * HORA_MS, m["periodo_h"])
                    h.aplicar_relleno(moneda, filas, config.EXCHANGES[clave]["historial"])
                    if ultima is None and not filas:
                        h.relleno[moneda] = hora  # sin datos: no reintentar en cada corrida
                except Exception as e:  # noqa: BLE001
                    log(f"  relleno {clave} {moneda}: {error_corto(e)}")
                    h.relleno[moneda] = hora - 6  # reintentar más tarde
                hechos += 1
            return hechos

        with ThreadPoolExecutor(len(claves)) as pool:
            hechos = dict(zip(claves, pool.map(rellenar, claves)))
        hubo_relleno = any(hechos.values())
        log("Relleno de historial:", {k: v for k, v in hechos.items() if v})

    # 4. Pares
    filas, tasas = pares(mercados, historiales, hora)
    log(f"{len(filas)} pares con diferencia anual >= {config.APR_MIN_GUARDAR:.0%}")

    # 5. Libros de órdenes de las mejores oportunidades
    libros = {}
    for k, v in (previo.get("libros") or {}).items():
        if v and ahora - v.get("ts", 0) < config.VIGENCIA_LIBRO_MIN * 60_000:
            libros[k] = v
    if not args.sin_libro:
        pedidos = {}
        for f in [f for f in filas if (f["v"] or 0) >= 50_000][:config.PARES_CON_LIBRO]:
            for clave in (f["c"], f["l"]):
                pedidos.setdefault(clave, set()).add(f["m"])

        def leer_libros(clave):
            fuente = fuentes.get(clave)
            if not fuente:
                return {}
            por_moneda = {m["moneda"]: m for m in mercados[clave]}
            res = {}
            for moneda in sorted(pedidos.get(clave, ())):
                m = por_moneda.get(moneda)
                if not m:
                    continue
                try:
                    r = resumen_libro(fuente.libro(m["simbolo"]), ahora_ms())
                    if r:
                        res[f"{clave}|{moneda}"] = r
                except Exception as e:  # noqa: BLE001
                    log(f"  libro {clave} {moneda}: {error_corto(e)}")
            return res

        with ThreadPoolExecutor(max(1, len(pedidos))) as pool:
            for r in pool.map(leer_libros, list(pedidos)):
                libros.update(r)
        log(f"{len(libros)} libros vigentes")

    if args.prueba:
        mostrar_pares(filas, estado)
        return

    # 6. Guardar
    os.makedirs(args.datos, exist_ok=True)
    salida = {
        "v": 1, "generado": ahora, "hora": hora,
        "montos": config.MONTOS_LIBRO,
        "exchanges": estado,
        "pendientes": config.PENDIENTES,
        "pares": filas,
        "tasas": tasas,
        "libros": libros,
    }
    escribir_json_gz(ruta_latest, salida)
    ultima_hora = previo.get("hora_hist")
    if ultima_hora != hora or hubo_relleno:
        for clave, h in historiales.items():
            if mercados[clave] or h.cambiado:
                h.guardar(carpeta_hist, hora)
        salida["hora_hist"] = hora
        escribir_json_gz(ruta_latest, salida)
        log("Historial guardado")
    else:
        salida["hora_hist"] = ultima_hora
        escribir_json_gz(ruta_latest, salida)
    tam = os.path.getsize(ruta_latest)
    log(f"latest.json.gz: {tam / 1024:.0f} KB")
    if not any(e["ok"] for e in estado.values()):
        sys.exit("Ningún exchange respondió.")


def mostrar_prueba(mercados):
    print("\n=== Control de escala: compará estas tasas con lo que muestra cada exchange ===")
    for clave, lista in mercados.items():
        por = {m["moneda"]: m for m in lista}
        for moneda in ("BTC", "ETH"):
            m = por.get(moneda)
            if m:
                print(f"  {config.EXCHANGES[clave]['nombre']:12} {moneda:4} tasa API {m['tasa']:+.6%} "
                      f"cada {m['periodo_h']:g} h  ->  por hora {m['tasa_h']:+.6%}  "
                      f"anual {m['tasa_h'] * 8760:+.1%}  precio {m['precio']}")


def mostrar_pares(filas, estado):
    print("\n=== 15 mejores diferencias ahora ===")
    for f in filas[:15]:
        print(f"  {f['m']:10} corto {estado[f['c']]['nombre']:10} largo {estado[f['l']]['nombre']:10} "
              f"anual {f['apr']:+.1%}  vol min {f['v']}")


if __name__ == "__main__":
    main()
