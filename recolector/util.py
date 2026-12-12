import json
import math
import re
import time
import urllib.request

HORA_MS = 3_600_000


def ahora_ms():
    return int(time.time() * 1000)


def num(x):
    """Convierte a float; devuelve None si no se puede o no es finito."""
    if x is None or x == "":
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


_PREFIJOS = re.compile(r"^(1000000|100000|10000|1000|100|1M)(?=[A-Z])")


_MULT = {"1000000": 1e6, "100000": 1e5, "10000": 1e4, "1000": 1e3, "100": 1e2, "1M": 1e6}


def moneda_normalizada(base):
    """Lleva el nombre de la moneda a una forma común entre exchanges.

    Devuelve (moneda, multiplicador):
    - '1000PEPE' -> ('PEPE', 1000); '1MBABYDOGE' -> ('BABYDOGE', 1e6)
    - 'kPEPE' (Hyperliquid usa k minúscula = 1000 unidades) -> ('PEPE', 1000)
    No toca monedas que empiezan con K mayúscula (KAITO, KAVA, KSM).
    Devuelve (None, 1) si el nombre tiene caracteres raros (mercados de acciones,
    sub-exchanges como 'xyz:TSLA', etc.).
    """
    if not base:
        return None, 1.0
    b = str(base).strip()
    mult = 1.0
    if len(b) > 1 and b[0] == "k" and b[1].isupper():
        b = b[1:]
        mult = 1000.0
    b = b.upper()
    m = _PREFIJOS.match(b)
    if m:
        mult *= _MULT[m.group(1)]
        b = b[m.end():]
    if not re.fullmatch(r"[A-Z0-9]{1,15}", b):
        return None, 1.0
    return b, mult


def periodo_desde_intervalo(intervalo, respaldo):
    """'8h' -> 8, '1h' -> 1, '30m' -> 0.5; si no se entiende, usa el respaldo."""
    if isinstance(intervalo, (int, float)) and intervalo > 0:
        return float(intervalo)
    if isinstance(intervalo, str):
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([hm])\s*", intervalo)
        if m:
            v = float(m.group(1))
            return v if m.group(2) == "h" else v / 60
    return float(respaldo)


def http_json(url, metodo="GET", cuerpo=None, timeout=20):
    datos = None
    cabeceras = {"User-Agent": "arbitrage-hunter/1.0", "Accept": "application/json"}
    if cuerpo is not None:
        datos = json.dumps(cuerpo).encode()
        cabeceras["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=datos, headers=cabeceras, method=metodo)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())
