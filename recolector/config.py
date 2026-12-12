"""Configuración del recolector de Arbitrage Hunter.

Cada exchange tiene:
- tipo: "DEX" o "CEX"
- motor: "ccxt" (usa la librería ccxt) o el nombre de un adaptador propio
- ccxt_id: identificador en ccxt (si motor == "ccxt" o si se usa ccxt para el libro)
- periodo_tasa_h: cuántas horas representa la tasa que devuelve la API cuando la
  API no lo dice (ccxt suele traer el intervalo; esto es el valor de respaldo)
- comision_taker: comisión estimada por operación a mercado (fracción). Es una
  suposición pública: cada usuario puede cambiarla en la página.
- historial: "liquidacion" si cada dato histórico es un pago que cubre las horas
  anteriores, "continuo" si es la tasa vigente desde ese momento.

Las comisiones son las tarifas base publicadas para cuentas sin descuento a la
fecha de escribir esto; pueden cambiar. Por eso la página permite editarlas.
"""

EXCHANGES = {
    # ---------------- DEX ----------------
    "hyperliquid": dict(nombre="Hyperliquid", tipo="DEX", motor="ccxt", ccxt_id="hyperliquid",
                        periodo_tasa_h=1, comision_taker=0.00045, historial="liquidacion"),
    "lighter": dict(nombre="Lighter", tipo="DEX", motor="ccxt", ccxt_id="lighter",
                    # El endpoint funding-rates devuelve la tasa equivalente a 8 h
                    # (el valor base típico es 0,01 % = 0.0001), aunque se paga cada hora.
                    periodo_tasa_h=8, comision_taker=0.0, historial="liquidacion"),
    "aster": dict(nombre="Aster", tipo="DEX", motor="ccxt", ccxt_id="aster",
                  periodo_tasa_h=8, comision_taker=0.00035, historial="liquidacion"),
    "paradex": dict(nombre="Paradex", tipo="DEX", motor="ccxt", ccxt_id="paradex",
                    periodo_tasa_h=8, comision_taker=0.0002, historial="continuo"),
    "dydx": dict(nombre="dYdX", tipo="DEX", motor="dydx", ccxt_id="dydx",
                 periodo_tasa_h=1, comision_taker=0.0005, historial="liquidacion"),
    "pacifica": dict(nombre="Pacifica", tipo="DEX", motor="ccxt", ccxt_id="pacifica",
                     periodo_tasa_h=1, comision_taker=0.0004, historial="liquidacion"),
    "grvt": dict(nombre="GRVT", tipo="DEX", motor="grvt", ccxt_id="grvt",
                 periodo_tasa_h=8, comision_taker=0.00045, historial="liquidacion"),
    "extended": dict(nombre="Extended", tipo="DEX", motor="extended", ccxt_id="extended",
                     periodo_tasa_h=1, comision_taker=0.00025, historial="liquidacion"),
    "edgex": dict(nombre="edgeX", tipo="DEX", motor="edgex", ccxt_id=None,
                  periodo_tasa_h=4, comision_taker=0.00038, historial="liquidacion"),
    "backpack": dict(nombre="Backpack", tipo="DEX", motor="backpack", ccxt_id="backpack",
                     periodo_tasa_h=8, comision_taker=0.0004, historial="liquidacion"),
    # ---------------- CEX ----------------
    "binance": dict(nombre="Binance", tipo="CEX", motor="ccxt", ccxt_id="binanceusdm",
                    periodo_tasa_h=8, comision_taker=0.0005, historial="liquidacion"),
    "bybit": dict(nombre="Bybit", tipo="CEX", motor="ccxt", ccxt_id="bybit",
                  periodo_tasa_h=8, comision_taker=0.00055, historial="liquidacion"),
    "okx": dict(nombre="OKX", tipo="CEX", motor="ccxt", ccxt_id="okx",
                periodo_tasa_h=8, comision_taker=0.0005, historial="liquidacion"),
}

# Exchanges que quedaron afuera y por qué (se muestran en la página).
PENDIENTES = {
    "variational": "Variational no tiene una API pública de datos: pide claves que hoy no entrega.",
}

# Monedas de cotización aceptadas (solo perpetuos lineales en dólares).
COTIZACIONES = {"USDT", "USDC", "USD", "USDE", "USD1"}

# Montos (USD por pata) para los que se calcula el deslizamiento en el libro.
MONTOS_LIBRO = [1_000, 5_000, 10_000, 25_000, 50_000, 100_000]

# Cuántos pares (las mejores oportunidades) reciben lectura de libro en cada corrida.
PARES_CON_LIBRO = 40
# Cuánto tiempo sigue valiendo un libro leído en una corrida anterior (minutos).
VIGENCIA_LIBRO_MIN = 90

# Historial
DIAS_HISTORIAL = 35
# Pedidos de historial (relleno hacia atrás) por exchange y por corrida.
RELLENOS_POR_CORRIDA = 6

# Tiempo máximo de espera por pedido (ms) y trabajadores en paralelo por exchange.
TIMEOUT_MS = 20_000
HILOS_POR_EXCHANGE = 4

# Filtro mínimo para guardar un par en latest.json (diferencia anual, fracción).
APR_MIN_GUARDAR = 0.03
MAX_PARES_GUARDAR = 4000
