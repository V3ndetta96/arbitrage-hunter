"""Adaptadores: una "fuente" por exchange.

Cada fuente ofrece tres cosas:
- mercados(): lista de perpetuos con su funding actual, en un formato común
- libro(simbolo): libro de órdenes {'bids': [[precio, cantidad], ...], 'asks': [...]}
- historial(simbolo, desde_ms, periodo_h): lista de (tiempo_ms, tasa, periodo_h)

Formato común de un mercado:
    moneda      nombre normalizado (BTC, PEPE...)
    mult        unidades de la moneda por contrato (1000 en 1000PEPE)
    simbolo     cómo lo llama la fuente (para pedir libro e historial)
    tasa        tasa tal como la da la API
    periodo_h   horas que representa esa tasa
    tasa_h      tasa por hora (tasa / periodo_h)
    precio      precio de marca por unidad de moneda (ya dividido por mult)
    vol24h      volumen de 24 h en USD (o None)
    oi_usd      interés abierto en USD (o None)
"""
from concurrent.futures import ThreadPoolExecutor

from . import config
from .util import HORA_MS, ahora_ms, http_json, moneda_normalizada, num, periodo_desde_intervalo


def _mercado(moneda, mult, simbolo, tasa, periodo_h, precio, vol24h=None, oi_usd=None):
    tasa = num(tasa)
    if moneda is None or tasa is None or not periodo_h:
        return None
    precio = num(precio)
    return dict(moneda=moneda, mult=mult, simbolo=simbolo, tasa=tasa, periodo_h=periodo_h,
                tasa_h=tasa / periodo_h,
                precio=(precio / mult) if precio else None,
                vol24h=num(vol24h), oi_usd=num(oi_usd))


def _quedarse_con_el_mayor(lista):
    """Si un exchange tiene la misma moneda contra USDT y USDC, queda el de más volumen."""
    mejor = {}
    for m in lista:
        if m is None:
            continue
        actual = mejor.get(m["moneda"])
        if actual is None or (m["vol24h"] or 0) > (actual["vol24h"] or 0):
            mejor[m["moneda"]] = m
    return list(mejor.values())


class FuenteCcxt:
    """Exchanges que ccxt soporta con fetch_funding_rates."""

    def __init__(self, clave, cfg):
        import ccxt
        self.clave, self.cfg = clave, cfg
        self.ex = getattr(ccxt, cfg["ccxt_id"])({"timeout": config.TIMEOUT_MS, "enableRateLimit": True})

    # -- utilidades --
    def _base(self, m):
        base = m.get("base")
        if self.clave == "hyperliquid":
            base = (m.get("info") or {}).get("name") or base
        return base

    def _perpetuos(self, recargar=False):
        mk = self.ex.load_markets(recargar)
        sel = {}
        for s, m in mk.items():
            if not m.get("swap") or m.get("linear") is False or m.get("active") is False:
                continue
            if (m.get("quote") or "").upper() not in config.COTIZACIONES:
                continue
            moneda, mult = moneda_normalizada(self._base(m))
            if moneda:
                sel[s] = (moneda, mult, m)
        return sel

    def _tickers(self):
        for params in ({"type": "swap"}, {}):
            try:
                return self.ex.fetch_tickers(None, params) or {}
            except Exception:
                continue
        return {}

    @staticmethod
    def _vol(t):
        if not t:
            return None
        qv = num(t.get("quoteVolume"))
        if qv:
            return qv
        bv, last = num(t.get("baseVolume")), num(t.get("last"))
        return bv * last if bv and last else None

    def _intervalos(self):
        """Intervalos de funding que el exchange informa aparte (Binance y Aster: solo los distintos de 8 h)."""
        if not self.ex.has.get("fetchFundingIntervals"):
            return {}
        try:
            return {s: d.get("interval") for s, d in (self.ex.fetch_funding_intervals() or {}).items()}
        except Exception:
            return {}

    def _periodo(self, fr, intervalos, s, m):
        if fr.get("interval"):
            return periodo_desde_intervalo(fr["interval"], self.cfg["periodo_tasa_h"])
        if intervalos.get(s):
            return periodo_desde_intervalo(intervalos[s], self.cfg["periodo_tasa_h"])
        info = m.get("info") or {}
        for campo in ("fundingIntervalHours", "funding_interval_hours", "funding_period_hours"):
            v = num(info.get(campo))
            if v and v > 0:
                return v
        v = num(info.get("fundingInterval"))  # Bybit: minutos; Backpack: milisegundos
        if v and v > 0:
            return v / HORA_MS if v >= 60_000 else (v / 60 if v >= 30 else v)
        return float(self.cfg["periodo_tasa_h"])

    # -- interfaz --
    def mercados(self):
        sel = self._perpetuos()
        frs = self.ex.fetch_funding_rates()
        tick = self._tickers()
        intervalos = self._intervalos()
        res = []
        for s, (moneda, mult, m) in sel.items():
            fr = frs.get(s)
            if not fr:
                continue
            periodo = self._periodo(fr, intervalos, s, m)
            t = tick.get(s)
            info = fr.get("info") or {}
            precio = fr.get("markPrice") or (t or {}).get("last")
            vol = self._vol(t)
            oi = None
            if self.clave == "hyperliquid":
                vol = vol or num(info.get("dayNtlVlm"))
                oi_base = num(info.get("openInterest"))
                oi = oi_base * num(precio) if oi_base and num(precio) else None
            res.append(_mercado(moneda, mult, s, fr.get("fundingRate"), periodo, precio, vol, oi))
        return _quedarse_con_el_mayor(res)

    def libro(self, simbolo):
        try:
            ob = self.ex.fetch_order_book(simbolo, 100)
        except Exception:
            ob = self.ex.fetch_order_book(simbolo)
        return {"bids": ob.get("bids") or [], "asks": ob.get("asks") or []}

    def historial(self, simbolo, desde_ms, periodo_h):
        res, desde, fin = [], desde_ms, ahora_ms()
        for _ in range(6):  # paginación acotada
            filas = self.ex.fetch_funding_rate_history(simbolo, desde)
            nuevos = [(int(f["timestamp"]), num(f.get("fundingRate"))) for f in filas
                      if f.get("timestamp") and num(f.get("fundingRate")) is not None
                      and int(f["timestamp"]) >= desde]
            if not nuevos:
                break
            res.extend(nuevos)
            ultimo = max(t for t, _ in nuevos)
            if ultimo <= desde or ultimo >= fin - HORA_MS:
                break
            desde = ultimo + 1
        vistos = {}
        for t, r in res:
            vistos[t] = r
        return [(t, r, periodo_h) for t, r in sorted(vistos.items())]


class FuenteDydx(FuenteCcxt):
    """dYdX v4: el funding viene en los datos de cada mercado (nextFundingRate, por hora)."""

    def mercados(self):
        sel = self._perpetuos(recargar=True)
        res = []
        for s, (moneda, mult, m) in sel.items():
            info = m.get("info") or {}
            precio = num(info.get("oraclePrice"))
            oi = num(info.get("openInterest"))
            res.append(_mercado(moneda, mult, s, info.get("nextFundingRate"), 1, precio,
                                info.get("volume24H"), oi * precio if oi and precio else None))
        return _quedarse_con_el_mayor(res)


class FuenteExtended(FuenteCcxt):
    """Extended: el funding (por hora) viene en marketStats de cada mercado."""

    def mercados(self):
        sel = self._perpetuos(recargar=True)
        res = []
        for s, (moneda, mult, m) in sel.items():
            st = (m.get("info") or {}).get("marketStats") or {}
            res.append(_mercado(moneda, mult, s, st.get("fundingRate"), 1, st.get("markPrice"),
                                st.get("dailyVolume"), st.get("openInterest")))
        return _quedarse_con_el_mayor(res)


class FuenteBackpack(FuenteCcxt):
    """Backpack: un pedido trae el funding de todos los mercados (markPrices)."""

    def mercados(self):
        sel = self._perpetuos()
        por_id = {m["id"]: (s, moneda, mult, m) for s, (moneda, mult, m) in sel.items()}
        filas = self.ex.publicGetApiV1MarkPrices()
        tick = self._tickers()
        res = []
        for f in filas or []:
            item = por_id.get(f.get("symbol"))
            if not item:
                continue
            s, moneda, mult, m = item
            periodo = self._periodo({}, {}, s, m)
            res.append(_mercado(moneda, mult, s, f.get("fundingRate"), periodo, f.get("markPrice"),
                                self._vol(tick.get(s))))
        return _quedarse_con_el_mayor(res)


class FuenteGrvt(FuenteCcxt):
    """GRVT: hay que pedir el ticker de cada mercado; la tasa viene en puntos porcentuales."""

    def mercados(self):
        sel = self._perpetuos()

        def uno(item):
            s, (moneda, mult, m) = item
            try:
                t = self.ex.fetch_ticker(s)
            except Exception:
                return None
            info = t.get("info") or {}
            tasa8 = num(info.get("funding_rate_8h_curr"))
            if tasa8 is None:
                return None
            precio = num(info.get("mark_price")) or num(t.get("last"))
            oi = num(info.get("open_interest"))
            return _mercado(moneda, mult, s, tasa8 / 100, 8, precio, self._vol(t),
                            oi * precio if oi and precio else None)

        with ThreadPoolExecutor(config.HILOS_POR_EXCHANGE) as pool:
            res = list(pool.map(uno, sel.items()))
        return _quedarse_con_el_mayor(res)

    def historial(self, simbolo, desde_ms, periodo_h):
        # ccxt ya divide por 100; GRVT informa la tasa de cada liquidación de 8 h
        return super().historial(simbolo, desde_ms, 8)


class FuenteEdgex:
    """edgeX: API pública propia (no está en ccxt). Experimental."""

    # Dominio de producción de la API v2 según la documentación de edgeX;
    # el resto quedan como respaldo.
    BASES = [
        ("https://edgex-prod-v2.edgex.exchange", "v2"),
        ("https://edgex-prod-v2.edgex.exchange", "v1"),
        ("https://pro.edgex.exchange", "v1"),
    ]

    def __init__(self, clave, cfg):
        self.clave, self.cfg = clave, cfg
        self.contratos = {}
        self.base_ok = None

    def _get(self, ruta):
        ultimo_error = None
        opciones = [self.base_ok] if self.base_ok else self.BASES
        for base, version in opciones:
            try:
                r = http_json(f"{base}/api/{version}/public/{ruta}", timeout=config.TIMEOUT_MS / 1000)
                if str(r.get("code", "SUCCESS")).upper() == "SUCCESS":
                    self.base_ok = (base, version)
                    return r.get("data")
                ultimo_error = RuntimeError(f"edgeX respondió {r.get('code')}: {r.get('msg') or r.get('errorParam')}")
            except Exception as e:  # noqa: BLE001
                ultimo_error = RuntimeError(f"{base} {version}: {type(e).__name__}: {e}")
        raise ultimo_error

    def mercados(self):
        meta = self._get("meta/getMetaData") or {}
        monedas = {c.get("coinId"): c.get("coinName") for c in meta.get("coinList") or []}
        contratos = [c for c in meta.get("contractList") or []
                     if c.get("enableTrade") is not False and c.get("enableDisplay") is not False]

        def uno(c):
            cid = c.get("contractId")
            moneda, mult = moneda_normalizada(monedas.get(c.get("baseCoinId")) or
                                              str(c.get("contractName", "")).replace("USD", ""))
            if not moneda:
                return None
            try:
                data = self._get(f"quote/getTicker?contractId={cid}")
            except Exception:
                return None
            t = (data or [{}])[0] if isinstance(data, list) else (data or {})
            periodo = (num(c.get("fundingRateIntervalMin")) or self.cfg["periodo_tasa_h"] * 60) / 60
            precio = num(t.get("markPrice")) or num(t.get("lastPrice"))
            oi = num(t.get("openInterest"))
            self.contratos[cid] = periodo
            return _mercado(moneda, mult, cid, t.get("fundingRate"), periodo, precio,
                            t.get("value"), oi * precio if oi and precio else None)

        with ThreadPoolExecutor(config.HILOS_POR_EXCHANGE) as pool:
            res = list(pool.map(uno, contratos))
        return _quedarse_con_el_mayor(res)

    def libro(self, simbolo):
        data = self._get(f"quote/getDepth?contractId={simbolo}&level=200")
        d = (data or [{}])[0] if isinstance(data, list) else (data or {})
        conv = lambda lado: [[num(x.get("price")), num(x.get("size"))] for x in d.get(lado) or []]  # noqa: E731
        return {"bids": conv("bids"), "asks": conv("asks")}

    def historial(self, simbolo, desde_ms, periodo_h):
        data = self._get(f"funding/getFundingRatePage?contractId={simbolo}&size=100"
                         f"&filterSettlementFundingRate=true&filterBeginTimeInclusive={desde_ms}")
        filas = (data or {}).get("dataList") or (data or {}).get("list") or []
        res = []
        for f in filas:
            t = num(f.get("fundingTime")) or num(f.get("fundingTimestamp"))
            r = num(f.get("fundingRate"))
            if t and r is not None:
                res.append((int(t), r, periodo_h))
        return sorted(res)


MOTORES = {
    "ccxt": FuenteCcxt,
    "dydx": FuenteDydx,
    "extended": FuenteExtended,
    "backpack": FuenteBackpack,
    "grvt": FuenteGrvt,
    "edgex": FuenteEdgex,
}

# Exchanges cuyo historial no se puede (o no conviene) pedir hacia atrás:
# se arma solo con lo que graba el recolector.
SIN_RELLENO = {"lighter", "paradex"}


def crear_fuente(clave):
    cfg = config.EXCHANGES[clave]
    return MOTORES[cfg["motor"]](clave, cfg)
