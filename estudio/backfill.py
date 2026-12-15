"""Descarga de una sola vez el historial LARGO de funding (y el volumen diario) para validar las reglas del bot
de arbitraje con meses que nunca se usaron para elegirlas.

Corre en GitHub Actions (rama estudio-historial). Guarda en estudio/salida/:
  funding_<exchange>.json.gz  {moneda: {"h0": hora, "r": [tasa por hora o null, ...]}}   (tasa/hora, sin escalar)
  volumen_<exchange>.json.gz  {moneda: {dia (ms): volumen en USD}}
"""
from __future__ import annotations

import gzip
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from recolector import config  # noqa: E402
from recolector.fuentes import crear_fuente  # noqa: E402
from recolector.historial import Historial, hora_de  # noqa: E402

TODOS = ["hyperliquid", "aster", "grvt", "pacifica"]                 # para saber qué monedas están en 2 o más
EXCHANGES = os.environ.get("EXCHANGES", ",".join(TODOS)).split(",")  # los que se descargan en esta corrida
DESDE = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
HORA_MS = 3_600_000
SALIDA = Path(__file__).resolve().parent / "salida"
EXCLUIR = set("""AAOI AAPL ACN ADBE AMAT AMD AMZN ARM ASML ASTS AVGO AXTI BABA BE BMNR BRKB BX COHR COIN COST CRCL CRDO
CRM CRWD CRWV CSCO DELL DIS DKNG FLNC GEV GLW GME GOOGL GS HD HIMS HOOD HPE IBM INTC IREN JPM LITE LLY META MRNA MRVL
MSFT MSTR MU NBIS NET NFLX NOK NOW NVDA NVO ONDS ORCL PAYP PLTR QCOM RIVN RKLB SMCI SNDK STRC TSLA TSM TTWO UBER USAR
V WDC WMT ZM HANMI HYUNDAI KUAISHOU LGELECTRONICS MEITUAN NAVER POPMART SAMSUNG SKHY SKHYNIX TENCENT XIAOMI ZHONGJI
KIOXIA CXMT CSOPSKHYNIX2L ANTHROPIC OPENAI SPCX CBRS OURA MINIMAX ZHIPU UNITREE SHEIN EWJ EWT EWY EWZ IWM KORU QQQ
SLX SOXL SOXS SPY SQQQ TQQQ URNM UVXY XLE DRAM MUU MVLL SNXX STXX QNTX AGPU BBX US100 US500 H100 XAU XAG XCU XPD
XPT WTI CL BZ NATGAS COPPER EURUSD USDJPY""".split())


def log(*a):
    print(datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def historial_completo(fuente, simbolo, periodo_h):
    """Igual que fuente.historial pero recorriendo todo el período (paginación sin tope chico)."""
    ex = fuente.ex
    res, desde, fin = [], DESDE, int(time.time() * 1000)
    for _ in range(400):
        filas = None
        for intento in range(8):      # si el exchange limita los pedidos, esperar cada vez más y reintentar
            try:
                filas = ex.fetch_funding_rate_history(simbolo, desde)
                break
            except Exception as e:  # noqa: BLE001
                espera = min(120, 10 * 2 ** intento)
                log("  error", simbolo, type(e).__name__, f"reintento en {espera} s")
                time.sleep(espera)
        if filas is None:
            log("  ABANDONO", simbolo, "desde", desde)
            break
        nuevos = [(int(f["timestamp"]), float(f["fundingRate"])) for f in filas
                  if f.get("timestamp") and f.get("fundingRate") is not None and int(f["timestamp"]) >= desde]
        if not nuevos:
            break
        res.extend(nuevos)
        ultimo = max(t for t, _ in nuevos)
        if ultimo <= desde or ultimo >= fin - HORA_MS:
            break
        desde = ultimo + 1
    vistos = dict(res)
    if fuente.clave == "grvt":
        periodo_h = 8
    return [(t, r, periodo_h) for t, r in sorted(vistos.items())]


def volumen_diario(fuente, simbolo, mult):
    ex = fuente.ex
    if not ex.has.get("fetchOHLCV"):
        return {}
    res, desde = {}, DESDE
    for _ in range(5):
        try:
            velas = ex.fetch_ohlcv(simbolo, "1d", desde, 400)
        except Exception:  # noqa: BLE001
            return res
        if not velas:
            break
        for v in velas:
            t, c, vol = int(v[0]), v[4], v[5]
            if c and vol:
                res[t] = float(c) * float(vol)       # volumen en USD (base x precio; el multiplicador se cancela)
        ultimo = int(velas[-1][0])
        if ultimo <= desde or len(velas) < 2:
            break
        desde = ultimo + 86_400_000
    return res


def main():
    SALIDA.mkdir(parents=True, exist_ok=True)
    fuentes, mercados = {}, {}
    for clave in TODOS:
        try:
            f = crear_fuente(clave)
            ms = f.mercados()
            fuentes[clave] = f
            mercados[clave] = {m["moneda"]: m for m in ms if m["moneda"] not in EXCLUIR}
            log(clave, len(mercados[clave]), "mercados")
        except Exception as e:  # noqa: BLE001
            log("NO PUDE LEER", clave, type(e).__name__, str(e)[:200])
    cuenta = {}
    for ms in mercados.values():
        for m in ms:
            cuenta[m] = cuenta.get(m, 0) + 1
    monedas = {m for m, n in cuenta.items() if n >= 2}
    log(len(monedas), "monedas en 2 o más exchanges")

    for clave, f in fuentes.items():
        if clave not in EXCHANGES:
            continue
        h = Historial(clave)
        vols = {}
        lista = sorted(m for m in mercados[clave] if m in monedas)

        def uno(moneda):
            m = mercados[clave][moneda]
            filas = historial_completo(f, m["simbolo"], m["periodo_h"])
            v = volumen_diario(f, m["simbolo"], m.get("mult", 1))
            return moneda, filas, v

        hilos = 1 if clave == "hyperliquid" else 4
        with ThreadPoolExecutor(hilos) as pool:
            for i, (moneda, filas, v) in enumerate(pool.map(uno, lista), 1):
                if filas:
                    h.aplicar_relleno(moneda, filas, config.EXCHANGES[clave]["historial"])
                vols[moneda] = v
                if i % 20 == 0:
                    log(clave, i, "/", len(lista))
        hora_fin = hora_de(int(time.time() * 1000))
        salida = {}
        for moneda, serie in h.datos.items():
            if not serie:
                continue
            h0 = min(serie)
            salida[moneda] = {"h0": h0, "r": [serie.get(x) for x in range(h0, hora_fin)]}
        (SALIDA / f"funding_{clave}.json.gz").write_bytes(gzip.compress(json.dumps(salida).encode()))
        (SALIDA / f"volumen_{clave}.json.gz").write_bytes(
            gzip.compress(json.dumps({m: {str(k): v for k, v in d.items()} for m, d in vols.items()}).encode()))
        horas = sum(len([x for x in d["r"] if x is not None]) for d in salida.values())
        log(clave, "LISTO:", len(salida), "monedas,", horas, "horas con dato")


if __name__ == "__main__":
    main()
