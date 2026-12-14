"""Cálculo de oportunidades entre pares de exchanges y del costo de ejecución."""
from itertools import combinations

from . import config

HORAS_ANIO = 24 * 365


def deslizamiento(niveles, monto_usd, mid):
    """Costo de ejecutar `monto_usd` a mercado recorriendo el libro, como fracción del precio medio.

    niveles: [[precio, cantidad], ...] del lado que se consume (asks para comprar, bids para vender).
    Devuelve None si el libro no alcanza para ese monto.
    """
    if not niveles or not mid:
        return None
    restante, costo, cantidad = monto_usd, 0.0, 0.0
    for nivel in niveles:
        if len(nivel) < 2 or nivel[0] is None or nivel[1] is None:
            continue
        precio, cant = float(nivel[0]), float(nivel[1])
        if precio <= 0 or cant <= 0:
            continue
        valor = precio * cant
        tomo = min(valor, restante)
        costo += tomo
        cantidad += tomo / precio
        restante -= tomo
        if restante <= 1e-9:
            break
    if restante > 1e-6 or cantidad <= 0:
        return None
    vwap = costo / cantidad
    return abs(vwap - mid) / mid


def resumen_libro(libro, ts):
    bids = sorted((x for x in libro.get("bids") or [] if x and x[0]), key=lambda x: -float(x[0]))
    asks = sorted((x for x in libro.get("asks") or [] if x and x[0]), key=lambda x: float(x[0]))
    if not bids or not asks:
        return None
    mid = (float(bids[0][0]) + float(asks[0][0])) / 2
    redondeo = lambda v: None if v is None else round(v, 6)  # noqa: E731
    return {
        "mid": mid,
        "c": [redondeo(deslizamiento(asks, m, mid)) for m in config.MONTOS_LIBRO],  # comprar
        "v": [redondeo(deslizamiento(bids, m, mid)) for m in config.MONTOS_LIBRO],  # vender
        "ts": ts,
    }


def _estadistica(hist_c, hist_l, moneda, desde, hasta):
    """Promedio de la diferencia (corto - largo) por hora y % de horas a favor."""
    suma, n, a_favor = 0.0, 0, 0
    sc = hist_c.datos.get(moneda) or {}
    sl = hist_l.datos.get(moneda) or {}
    for h in range(desde, hasta):
        a, b = sc.get(h), sl.get(h)
        if a is None or b is None:
            continue
        d = a - b
        suma += d
        n += 1
        a_favor += d > 0
    if n == 0:
        return None, None, 0
    return suma / n * HORAS_ANIO, a_favor / n, n


def pares(mercados, historiales, hora_actual):
    """mercados: {exchange: [mercado, ...]}; historiales: {exchange: Historial}.

    Devuelve (lista de pares, tabla de tasas por moneda).
    """
    por_moneda = {}
    for clave, lista in mercados.items():
        for m in lista:
            por_moneda.setdefault(m["moneda"], {})[clave] = m

    tasas, filas = {}, []
    for moneda, por_ex in por_moneda.items():
        if len(por_ex) < 2:
            continue
        tasas[moneda] = {k: [round(m["tasa_h"], 10), m["periodo_h"], m["precio"], m["vol24h"], m["oi_usd"]]
                         for k, m in por_ex.items()}
        for a, b in combinations(sorted(por_ex), 2):
            ma, mb = por_ex[a], por_ex[b]
            corto, largo = (a, b) if ma["tasa_h"] >= mb["tasa_h"] else (b, a)
            mc, ml = por_ex[corto], por_ex[largo]
            apr = (mc["tasa_h"] - ml["tasa_h"]) * HORAS_ANIO
            hc, hl = historiales.get(corto), historiales.get(largo)
            a7 = e7 = a30 = e30 = None
            n7 = n30 = 0
            if hc and hl:
                a7, e7, n7 = _estadistica(hc, hl, moneda, hora_actual - 168, hora_actual)
                a30, e30, n30 = _estadistica(hc, hl, moneda, hora_actual - 720, hora_actual)
                # Si la tasa de este momento y el historial de 7 días apuntan a lados opuestos, manda el
                # historial: es lo que se cobra en el tiempo (antes el par desaparecía de la tabla).
                if a7 is not None and n7 >= 72 and a7 < 0:
                    corto, largo = largo, corto
                    mc, ml, hc, hl = ml, mc, hl, hc
                    apr = -apr
                    a7, e7, n7 = _estadistica(hc, hl, moneda, hora_actual - 168, hora_actual)
                    a30, e30, n30 = _estadistica(hc, hl, moneda, hora_actual - 720, hora_actual)
            if apr < config.APR_MIN_GUARDAR and (a7 is None or a7 < config.APR_MIN_GUARDAR):
                continue
            dp = None
            if mc["precio"] and ml["precio"]:
                medio = (mc["precio"] + ml["precio"]) / 2
                dp = (mc["precio"] - ml["precio"]) / medio
            vols = [x for x in (mc["vol24h"], ml["vol24h"]) if x is not None]
            ois = [x for x in (mc["oi_usd"], ml["oi_usd"]) if x is not None]
            r = lambda v, d=4: None if v is None else round(v, d)  # noqa: E731
            filas.append({
                "m": moneda, "c": corto, "l": largo,
                "apr": r(apr), "a7": r(a7), "e7": r(e7, 3), "n7": n7,
                "a30": r(a30), "e30": r(e30, 3), "n30": n30,
                "dp": r(dp, 5),
                "v": round(min(vols)) if len(vols) == 2 else None,
                "oi": round(min(ois)) if len(ois) == 2 else None,
            })
    filas.sort(key=lambda f: -(f["apr"] or 0))
    return filas[:config.MAX_PARES_GUARDAR], tasas
