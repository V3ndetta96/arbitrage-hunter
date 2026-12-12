"""Genera datos simulados (NO reales) para ver la página sin conexión.

    python tests/datos_demo.py demo_datos/
    luego abrir docs/index.html?datos=../demo_datos con un servidor local
"""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from recolector import __main__ as principal  # noqa: E402
from recolector import config, fuentes  # noqa: E402
from recolector.util import HORA_MS  # noqa: E402

random.seed(7)
MONEDAS = ["BTC", "ETH", "SOL", "HYPE", "DOGE", "XRP", "SUI", "PEPE", "WIF", "ENA", "TIA", "ARB",
           "OP", "LINK", "AVAX", "BERA", "TRUMP", "FARTCOIN", "PENGU", "AI16Z", "VIRTUAL", "KAITO"]
PRECIOS = {m: random.uniform(0.01, 100) for m in MONEDAS}
PRECIOS.update(BTC=97000, ETH=3600, SOL=190, PEPE=0.000012)
PERIODO = {"hyperliquid": 1, "lighter": 8, "aster": 8, "paradex": 8, "dydx": 1, "pacifica": 1, "grvt": 8,
           "extended": 1, "edgex": 4, "backpack": 1, "binance": 8, "bybit": 8, "okx": 8}
SESGO = {m: random.gauss(0, 0.00002) for m in MONEDAS}          # funding base por moneda (por hora)
SESGO_EX = {(e, m): random.gauss(0, 0.000015) for e in PERIODO for m in MONEDAS}


def tasa_h(ex, moneda, t_ms):
    h = t_ms // HORA_MS
    ruido = 0.000006 * ((h * 7919 + hash((ex, moneda)) % 1000) % 13 - 6) / 6
    return 0.0000125 + SESGO[moneda] + SESGO_EX[(ex, moneda)] + ruido


class FuenteDemo:
    def __init__(self, clave, cfg):
        self.clave = clave

    def mercados(self):
        if self.clave in ("binance", "bybit"):
            raise RuntimeError("binanceusdm GET https://fapi.binance.com/... 451 Service unavailable from a restricted location")
        res = []
        rnd = random.Random(self.clave)
        for m in MONEDAS:
            if rnd.random() < 0.25 and m not in ("BTC", "ETH"):
                continue
            p = PERIODO[self.clave]
            precio = PRECIOS[m] * (1 + rnd.gauss(0, 0.0008))
            res.append(fuentes._mercado(m, 1, f"{m}/USDC:USDC", tasa_h(self.clave, m, principal.ahora_ms()) * p, p,
                                        precio, rnd.choice([3e5, 2e6, 2e7, 4e8]), rnd.choice([1e5, 5e6, 9e7])))
        return res

    def libro(self, simbolo):
        m = simbolo.split("/")[0]
        mid = PRECIOS[m]
        prof = random.uniform(2e3, 6e4)
        return {"bids": [[mid * (1 - 0.0002 * (i + 1)), prof / mid] for i in range(30)],
                "asks": [[mid * (1 + 0.0002 * (i + 1)), prof / mid] for i in range(30)]}

    def historial(self, simbolo, desde_ms, periodo_h):
        m = simbolo.split("/")[0]
        res, t = [], desde_ms - desde_ms % (periodo_h * HORA_MS) + periodo_h * HORA_MS
        while t <= principal.ahora_ms():
            res.append((t, tasa_h(self.clave, m, t) * periodo_h, periodo_h))
            t += periodo_h * HORA_MS
        return res


if __name__ == "__main__":
    destino = sys.argv[1] if len(sys.argv) > 1 else "demo_datos"
    principal.crear_fuente = lambda c: FuenteDemo(c, config.EXCHANGES[c])
    config.RELLENOS_POR_CORRIDA = 100
    principal.main(["--datos", destino])
