"""Historial horario de funding por exchange y moneda.

Se guarda un archivo comprimido por exchange: hist/<exchange>.json.gz
    {"v": 1, "monedas": {"BTC": {"h0": 493000, "r": [123, null, ...], "relleno": 493100}}}
- h0: primera hora (horas desde 1970, UTC)
- r:  tasa por hora de cada hora, multiplicada por 1e9 y redondeada (null = sin dato)
- relleno: última hora cubierta con datos de pagos ya liquidados (más confiables
  que lo que graba el recolector, que es la tasa prevista)
"""
import gzip
import json
import os

from . import config
from .util import HORA_MS

ESCALA = 1e9


def hora_de(ms):
    return int(ms // HORA_MS)


class Historial:
    def __init__(self, clave):
        self.clave = clave
        self.datos = {}      # moneda -> {hora: tasa_h}
        self.relleno = {}    # moneda -> última hora liquidada
        self.cambiado = False

    # ---------- disco ----------
    @classmethod
    def cargar(cls, carpeta, clave):
        h = cls(clave)
        ruta = os.path.join(carpeta, f"{clave}.json.gz")
        if not os.path.exists(ruta):
            return h
        try:
            with gzip.open(ruta, "rt") as f:
                crudo = json.load(f)
        except Exception:
            return h
        for moneda, d in (crudo.get("monedas") or {}).items():
            h0 = d.get("h0", 0)
            h.datos[moneda] = {h0 + i: v / ESCALA for i, v in enumerate(d.get("r") or []) if v is not None}
            if d.get("relleno") is not None:
                h.relleno[moneda] = d["relleno"]
        return h

    def guardar(self, carpeta, hora_actual):
        os.makedirs(carpeta, exist_ok=True)
        minimo = hora_actual - config.DIAS_HISTORIAL * 24
        salida = {}
        for moneda, serie in self.datos.items():
            horas = [x for x in serie if x >= minimo]
            if not horas:
                continue
            h0, h1 = min(horas), max(horas)
            r = [None] * (h1 - h0 + 1)
            for x in horas:
                r[x - h0] = int(round(serie[x] * ESCALA))
            d = {"h0": h0, "r": r}
            if moneda in self.relleno:
                d["relleno"] = self.relleno[moneda]
            salida[moneda] = d
        ruta = os.path.join(carpeta, f"{self.clave}.json.gz")
        tmp = ruta + ".tmp"
        with gzip.open(tmp, "wt") as f:
            json.dump({"v": 1, "monedas": salida}, f, separators=(",", ":"))
        os.replace(tmp, ruta)

    # ---------- escritura ----------
    def registrar_actual(self, moneda, hora, tasa_h):
        """Graba la tasa vigente (prevista) para la hora en curso."""
        if hora <= self.relleno.get(moneda, -1):
            return
        self.datos.setdefault(moneda, {})[hora] = tasa_h
        self.cambiado = True

    def aplicar_relleno(self, moneda, filas, tipo):
        """filas: lista de (tiempo_ms, tasa, periodo_h) tal como las da el exchange.

        tipo "liquidacion": cada pago cubre las horas [t - periodo, t).
        tipo "continuo": la tasa rige desde t hasta el dato siguiente (como mucho un periodo).
        """
        if not filas:
            return
        serie = self.datos.setdefault(moneda, {})
        ultima = self.relleno.get(moneda, -1)
        filas = sorted(filas)
        for i, (t, tasa, periodo) in enumerate(filas):
            if periodo <= 0:
                continue
            tasa_h = tasa / periodo
            if tipo == "continuo":
                ini = hora_de(t)
                sig = hora_de(filas[i + 1][0]) if i + 1 < len(filas) else ini + 1
                fin = min(sig, ini + max(1, int(round(periodo))))
            else:
                fin = hora_de(t)
                ini = fin - max(1, int(round(periodo)))
            for x in range(ini, fin):
                serie[x] = tasa_h
                ultima = max(ultima, x)
        self.relleno[moneda] = ultima
        self.cambiado = True

    # ---------- lectura ----------
    def horas_con_dato(self, moneda, desde, hasta):
        serie = self.datos.get(moneda) or {}
        return sum(1 for x in range(desde, hasta) if x in serie)

    def valor(self, moneda, hora):
        return (self.datos.get(moneda) or {}).get(hora)

    def cobertura_desde(self, moneda):
        serie = self.datos.get(moneda)
        return min(serie) if serie else None
