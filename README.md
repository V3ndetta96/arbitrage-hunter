# Arbitrage Hunter

Herramienta gratuita y de código abierto para encontrar **diferencias de funding entre exchanges de perpetuos** y ver si de verdad convienen después de pagar comisiones y deslizamiento.

**No es consejo financiero.** Los datos salen de las API públicas de cada exchange y pueden tener errores o atrasos.

## Qué muestra

- La diferencia de funding de cada moneda entre cada par de exchanges, llevada a un año.
- El promedio de esa diferencia en los últimos 7 y 30 días, y su **estabilidad** (en qué porcentaje de las horas estuvo a favor).
- El **costo real de entrar y salir**: comisiones de las cuatro operaciones y deslizamiento medido en el libro de órdenes para el monto que elijas.
- El **neto anual** según cuántos días pensás mantener la posición, y cuántas horas de funding hacen falta para cubrir el costo.
- El historial de 30 días de cada par en un gráfico.
- El estado de cada exchange y las comisiones supuestas, que cada usuario puede cambiar.

## Exchanges

DEX: Hyperliquid, Lighter, Aster, Paradex, dYdX, Pacifica, GRVT, Extended, edgeX, Backpack.
CEX: Binance, Bybit, OKX (puede que rechacen la conexión desde los servidores de GitHub; en ese caso aparecen como "sin datos").

Variational no está incluido porque no tiene una API pública de datos.

## Cómo funciona

1. **Recolector** (`recolector/`, Python): cada 10 minutos, una tarea automática de GitHub lee el funding de todos los exchanges, guarda el historial horario, calcula las diferencias y lee los libros de órdenes de las mejores oportunidades. Usa la librería [ccxt](https://github.com/ccxt/ccxt) para casi todos los exchanges, y un adaptador propio para edgeX.
2. **Datos**: el resultado se guarda en la rama `datos` del repositorio (un solo commit que se reemplaza en cada corrida, para que el repositorio no crezca).
3. **Página** (`docs/`): HTML y JavaScript sin servidor, publicada con GitHub Pages. Lee los datos de la rama `datos`.

No hay claves ni cuentas de exchange: todo es información pública.

## Puesta en marcha (una sola vez)

1. **Settings → Pages**: en *Build and deployment*, elegir *Deploy from a branch*, rama `main`, carpeta `/docs`. Guardar.
2. **Actions**: entrar a la pestaña *Actions*, habilitar las tareas si GitHub lo pide, abrir *Recolectar funding* y apretar *Run workflow* para la primera corrida.
3. A los pocos minutos la página queda en `https://<usuario>.github.io/arbitrage-hunter/`.

El historial se completa solo: cada corrida graba la hora actual y rellena hacia atrás unas pocas monedas por exchange. En uno o dos días ya hay promedios de 7 días para la mayoría de los pares. Lighter y Paradex no permiten rellenar hacia atrás de forma práctica, así que su historial empieza el día que arranca el recolector.

**Importante:** GitHub desactiva las tareas programadas de un repositorio público si pasan 60 días sin actividad en el repositorio. Si la página avisa que los datos son viejos, entrar a *Actions* y volver a habilitar la tarea.

## Probar en una computadora

```bash
pip install -r requirements.txt
python -m recolector --prueba                      # lee todo y muestra un resumen, sin guardar
python -m recolector --prueba --solo hyperliquid   # un solo exchange
python -m recolector --datos datos                 # corrida completa, guarda en ./datos
python -m http.server                              # y abrir http://localhost:8000/docs/?datos=../datos
```

`--prueba` muestra la tasa de BTC y ETH en cada exchange tal como se interpretó (cada cuántas horas paga, por hora y anual), para compararla con lo que muestra la web de cada exchange.

Pruebas sin conexión (exchanges simulados):

```bash
python tests/test_logica.py
python tests/datos_demo.py demo_datos   # datos inventados para ver la página
```

## Cómo se calculan los números

- **Tasa por hora** = tasa que da la API ÷ horas que representa (1, 4 u 8 según el exchange y la moneda).
- **Diferencia anual** = (tasa por hora donde vas corto − tasa por hora donde vas largo) × 8760.
- **Promedio 7 d / 30 d**: promedio de la diferencia horaria en la misma dirección, solo en horas con dato en los dos exchanges.
- **Estabilidad 7 d**: porcentaje de esas horas en que la diferencia fue positiva.
- **Costo ida y vuelta** = 2 × (comisión exchange A + comisión exchange B) + deslizamiento al vender y comprar en cada exchange con tu monto, medido en el libro.
- **Neto anual** = diferencia (promedio 7 d si hay al menos 72 horas de datos, si no la actual) − costo × 365 ÷ días que pensás mantenerla.
- Las monedas se emparejan por nombre normalizado (`1000PEPE` y `kPEPE` cuentan como `PEPE`). Dos monedas distintas con el mismo ticker en dos exchanges se emparejarían mal: la columna de diferencia de precio ayuda a detectarlo.

## Licencia

MIT. Usala, copiala y mejorala.
