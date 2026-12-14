"""Pruebas sin conexión: exchanges simulados.

Correr con:  python -m pytest -q tests   (o  python tests/test_logica.py)
"""
import gzip
import json
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from recolector import __main__ as principal  # noqa: E402
from recolector import calculos, config, fuentes, historial, util  # noqa: E402
from recolector.util import HORA_MS  # noqa: E402

T0 = 1_780_000_000_000 - (1_780_000_000_000 % HORA_MS)  # una hora exacta


class FuenteFalsa:
    """Mercados con tasas fijas conocidas, libro simple e historial sintético."""
    TASAS = {  # exchange -> {moneda: (tasa API, periodo_h, precio)}
        "hyperliquid": {"BTC": (0.0000125, 1, 100_000), "PEPE": (0.0005, 1, 0.00001), "SOLO": (0.001, 1, 5)},
        "binance": {"BTC": (0.0001, 8, 100_050), "PEPE": (-0.0004, 4, 0.0100)},  # 1000PEPE
        "lighter": {"BTC": (0.0001, 8, 99_990), "PEPE": (0.0001, 8, 0.00001)},
    }
    fallar = set()

    def __init__(self, clave, cfg):
        self.clave = clave

    def mercados(self):
        if self.clave in self.fallar:
            raise RuntimeError("HTTP 451 restringido")
        res = []
        for moneda, (tasa, periodo, precio) in self.TASAS.get(self.clave, {}).items():
            base = "1000PEPE" if (self.clave == "binance" and moneda == "PEPE") else moneda
            mon, mult = util.moneda_normalizada(base)
            res.append(fuentes._mercado(mon, mult, f"{base}/USDT:USDT", tasa, periodo, precio, 5e6, 1e6))
        return res

    def libro(self, simbolo):
        mid = 100.0
        return {"bids": [[mid - 0.05 * (i + 1), 50] for i in range(20)],
                "asks": [[mid + 0.05 * (i + 1), 50] for i in range(20)]}

    def historial(self, simbolo, desde_ms, periodo_h):
        # pagos cada `periodo_h` horas con la misma tasa actual
        moneda = "BTC" if "BTC" in simbolo else ("PEPE" if "PEPE" in simbolo else "SOLO")
        tasa, periodo, _ = self.TASAS[self.clave][moneda]
        fin = principal.ahora_ms()
        t = desde_ms - desde_ms % (periodo * HORA_MS) + periodo * HORA_MS
        res = []
        while t <= fin:
            res.append((t, tasa, periodo))
            t += periodo * HORA_MS
        return res


def preparar(monkeypatch_ahora):
    fuentes.MOTORES_ORIG = getattr(fuentes, "MOTORES_ORIG", dict(fuentes.MOTORES))
    principal.crear_fuente = lambda clave: FuenteFalsa(clave, config.EXCHANGES[clave])
    principal.ahora_ms = monkeypatch_ahora
    principal.SIN_RELLENO = {"lighter"}


def leer(ruta):
    with gzip.open(ruta, "rt") as f:
        return json.load(f)


def test_normalizacion():
    assert util.moneda_normalizada("1000PEPE") == ("PEPE", 1000.0)
    assert util.moneda_normalizada("kPEPE") == ("PEPE", 1000.0)
    assert util.moneda_normalizada("KAITO") == ("KAITO", 1.0)
    assert util.moneda_normalizada("1MBABYDOGE") == ("BABYDOGE", 1e6)
    assert util.moneda_normalizada("xyz:TSLA") == (None, 1.0)
    assert util.periodo_desde_intervalo("8h", 1) == 8
    assert util.periodo_desde_intervalo(None, 4) == 4
    assert util.periodo_desde_intervalo("30m", 1) == 0.5


def test_deslizamiento():
    asks = [[101, 10], [102, 10]]  # 1010 USD + 1020 USD
    assert calculos.deslizamiento(asks, 1010, 100) == 0.01
    s = calculos.deslizamiento(asks, 2030, 100)
    vwap = 2030 / (10 + 10)
    assert math.isclose(s, (vwap - 100) / 100)
    assert calculos.deslizamiento(asks, 5000, 100) is None  # no alcanza


def test_historial_relleno():
    h = historial.Historial("x")
    hora_fin = historial.hora_de(T0)
    # liquidación de 8 h en T0 con tasa 0.0008 -> 0.0001 por hora en las 8 horas previas
    h.aplicar_relleno("BTC", [(T0, 0.0008, 8)], "liquidacion")
    assert all(math.isclose(h.valor("BTC", hora_fin - i), 0.0001) for i in range(1, 9))
    assert h.valor("BTC", hora_fin) is None
    assert h.relleno["BTC"] == hora_fin - 1
    # lo grabado como "previsto" no pisa horas ya liquidadas
    h.registrar_actual("BTC", hora_fin - 1, 0.5)
    assert math.isclose(h.valor("BTC", hora_fin - 1), 0.0001)
    # continuo: rige desde t hasta el dato siguiente
    h.aplicar_relleno("ETH", [(T0, 0.0008, 8), (T0 + 2 * HORA_MS, 0.0016, 8)], "continuo")
    assert math.isclose(h.valor("ETH", hora_fin), 0.0001)
    assert math.isclose(h.valor("ETH", hora_fin + 1), 0.0001)
    assert math.isclose(h.valor("ETH", hora_fin + 2), 0.0002)
    # guardar y volver a cargar
    with tempfile.TemporaryDirectory() as d:
        h.guardar(d, hora_fin + 3)
        h2 = historial.Historial.cargar(d, "x")
        assert math.isclose(h2.valor("BTC", hora_fin - 3), 0.0001)
        assert h2.relleno["BTC"] == h.relleno["BTC"]


def test_corrida_completa():
    reloj = {"t": T0 + 5 * 60_000}
    preparar(lambda: reloj["t"])
    with tempfile.TemporaryDirectory() as d:
        principal.main(["--datos", d])
        out = leer(os.path.join(d, "latest.json.gz"))
        ex = out["exchanges"]
        assert ex["hyperliquid"]["ok"] and ex["binance"]["ok"] and ex["lighter"]["ok"]
        assert not ex["okx"]["ok"]  # la falsa no tiene mercados -> error claro
        assert out["pares"], "debería haber pares"
        # PEPE: Hyperliquid 0.0005/h vs Binance -0.0004/4h = -0.0001/h -> corto HL, largo Binance
        pepe = [p for p in out["pares"] if p["m"] == "PEPE" and {p["c"], p["l"]} == {"hyperliquid", "binance"}][0]
        assert pepe["c"] == "hyperliquid" and pepe["l"] == "binance"
        assert math.isclose(pepe["apr"], (0.0005 + 0.0001) * 8760, rel_tol=1e-3)
        # precio por unidad: 1000PEPE a 0.01 = 0.00001 por PEPE -> sin diferencia de precio
        assert abs(pepe["dp"]) < 1e-6
        # SOLO está en un solo exchange: no forma pares
        assert all(p["m"] != "SOLO" for p in out["pares"])
        # BTC: HL 0.0000125/h, Binance y Lighter 0.0001/8h = 0.0000125/h -> diferencia 0, no se guarda
        assert all(p["m"] != "BTC" for p in out["pares"])
        # el relleno llenó historial de 7 días -> promedio 7d igual a la tasa actual
        assert pepe["n7"] >= 150 and math.isclose(pepe["a7"], pepe["apr"], rel_tol=1e-3)
        assert pepe["e7"] == 1.0
        # libros leídos para la oportunidad
        assert "hyperliquid|PEPE" in out["libros"] and out["libros"]["hyperliquid|PEPE"]["c"][0] is not None
        assert os.path.exists(os.path.join(d, "hist", "hyperliquid.json.gz"))

        # Segunda corrida una hora después, con Binance caído: no se cae todo
        reloj["t"] += HORA_MS
        FuenteFalsa.fallar = {"binance"}
        principal.main(["--datos", d])
        out2 = leer(os.path.join(d, "latest.json.gz"))
        assert not out2["exchanges"]["binance"]["ok"]
        assert "451" in out2["exchanges"]["binance"]["error"]
        assert out2["exchanges"]["binance"]["ultimo_ok"] == T0 + 5 * 60_000
        assert all("binance" not in (p["c"], p["l"]) for p in out2["pares"])
        FuenteFalsa.fallar = set()

def test_orientacion_por_historial():
    """Si ahora las tasas son iguales pero en 7 días un lado pagó mucho más, el par sale orientado por el historial."""
    from recolector import calculos

    class Hist:
        def __init__(self, datos):
            self.datos = datos

    h = 500_000
    m = {"tasa_h": 1.25e-5, "periodo_h": 1.0, "precio": 1.0, "vol24h": 1e6, "oi_usd": None}
    actual = {"hyperliquid": [dict(m, moneda="CC")], "aster": [dict(m, moneda="CC")]}
    hist = {"hyperliquid": Hist({"CC": {x: -1e-6 for x in range(h - 200, h)}}),
            "aster": Hist({"CC": {x: -8e-5 for x in range(h - 200, h)}})}
    filas, _ = calculos.pares(actual, hist, h)
    cc = [f for f in filas if f["m"] == "CC"]
    assert len(cc) == 1 and cc[0]["c"] == "hyperliquid" and cc[0]["l"] == "aster", cc
    assert cc[0]["a7"] > 0.5 and cc[0]["apr"] == 0, cc


if __name__ == "__main__":
    for nombre, f in list(globals().items()):
        if nombre.startswith("test_"):
            f()
            print("OK", nombre)
