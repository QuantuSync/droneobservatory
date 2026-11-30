"""Avisos del gasto de la API al responsable, por su tema privado de ntfy.

Al final de cada recogida horaria (nunca en un ensayo), con lo gastado en el mes (UTC) en la
base y el tope mensual (modelo/coste.py, 10 USD por defecto):

- al 80 % del tope, una vez al mes: el gasto va alto;
- al 100 %, una vez al mes: desde ahí solo trabaja el modelo base de la recogida horaria y
  los casos críticos con la reserva del experto;
- con el saldo agotado o un error de facturación (modelo/cliente.ErrorSaldo, anotado en
  ~/.eodi/saldo_api.json), una vez por episodio: «Saldo de la API agotado: recargar». La
  recogida sigue publicando lo que no necesita el modelo, con el mismo código de salida;
- con la clave que el servicio no acepta (401 o 403, anotada en ~/.eodi/clave_api.json), una vez
  por episodio: «Clave de la API no válida: crear una nueva», con el paso para cambiarla.

Lo ya avisado queda en ~/.eodi/gasto_api.json (EODI_GASTO_API_ESTADO la cambia en pruebas).
Sin token de ntfy (fuera del servidor) no se avisa ni se anota nada.
"""

import json
import logging
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from almacen.base import Almacen
from almacen.casa import casa
from modelo import cliente, coste

registro = logging.getLogger(__name__)

VARIABLE_ESTADO = "EODI_GASTO_API_ESTADO"
RUTA_ESTADO = casa() / ".eodi" / "gasto_api.json"
TITULO_SALDO = "Saldo de la API agotado: recargar"
TITULO_CLAVE = "Clave de la API no válida: crear una nueva"
TITULO_80 = "Gasto de la API al 80 % del tope del mes"
TITULO_100 = "Gasto de la API: tope del mes alcanzado"

Avisador = Callable[[str], Callable[[str], None] | None]


def ruta_estado() -> Path:
    return Path(os.environ.get(VARIABLE_ESTADO) or RUTA_ESTADO)


def _leer(ruta: Path) -> dict[str, Any]:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _enviar(avisador: Avisador, titulo: str, texto: str) -> bool:
    avisar = avisador(titulo)
    if avisar is None:
        return False
    try:
        avisar(texto)
    except Exception as error:
        registro.warning("aviso del gasto sin enviar: %s", str(error)[:200])
        return False
    return True


def revisar(almacen: Almacen, ahora: datetime, avisador: Avisador) -> list[str]:
    """Manda los avisos que tocan y devuelve sus títulos."""
    ruta = ruta_estado()
    estado = _leer(ruta)
    mes = coste.mes(ahora)
    tope = coste.tope_mensual()
    if estado.get("mes") != mes or estado.get("tope") != tope:
        # Un mes nuevo o un tope nuevo: los avisos del 80 % y del 100 % vuelven a valer (el 19 de
        # octubre de 2026 el del 80 % ya constaba con el tope de antes y a 48 de 60 USD no habría
        # avisado). Sin «tope» guardado (lo anterior al 25 de octubre de 2026) cuenta como nuevo.
        estado = {
            "mes": mes,
            "tope": tope,
            "saldo_avisado": estado.get("saldo_avisado"),
            "clave_avisada": estado.get("clave_avisada"),
        }
    total = coste.del_mes(almacen, ahora).total
    enviados: list[str] = []
    resumen = f"Gastado en {mes}: {total:.2f} de {tope:.2f} USD."
    if total >= tope and not estado.get("aviso_100"):
        texto = (f"{resumen} Hasta fin de mes solo trabaja el modelo base de la recogida "
                 "horaria y los casos críticos con la reserva del experto.")  # fmt: skip
        if _enviar(avisador, TITULO_100, texto):
            estado["aviso_100"] = estado["aviso_80"] = True
            enviados.append(TITULO_100)
    elif total >= coste.AVISO_MENSUAL * tope and not estado.get("aviso_80"):
        if _enviar(avisador, TITULO_80, f"{resumen} Al llegar al tope, solo lo crítico."):
            estado["aviso_80"] = True
            enviados.append(TITULO_80)
    saldo = _leer(cliente.ruta_saldo())
    desde = saldo.get("desde")
    if desde and desde != estado.get("saldo_avisado"):
        texto = (f"La API contesta sin saldo desde {desde} ({saldo.get('motivo', '')}). La "
                 "recogida sigue publicando lo que no necesita el modelo.")  # fmt: skip
        if _enviar(avisador, TITULO_SALDO, texto):
            estado["saldo_avisado"] = desde
            enviados.append(TITULO_SALDO)
    if desde and _llamada_despues(almacen, str(saldo.get("ultimo") or desde)):
        # Se recargó: el episodio termina y el siguiente vuelve a avisar.
        _escribir(cliente.ruta_saldo(), {})
    clave = _leer(cliente.ruta_clave())
    desde_clave = clave.get("desde")
    if desde_clave and desde_clave != estado.get("clave_avisada"):
        texto = (f"La API no acepta la clave desde {desde_clave} ({clave.get('motivo', '')}): no "
                 "se extrae nada nuevo. Hay que crear una clave en la consola de la API y ponerla "
                 "como EODI_EXTRACTOR_CLAVE en ~/.eodi/extractor.env del usuario eodi. La recogida "
                 "sigue publicando lo que no necesita el modelo.")  # fmt: skip
        if _enviar(avisador, TITULO_CLAVE, texto):
            estado["clave_avisada"] = desde_clave
            enviados.append(TITULO_CLAVE)
    if desde_clave and _llamada_despues(almacen, str(clave.get("ultimo") or desde_clave)):
        # Clave nueva: el episodio termina y el siguiente vuelve a avisar.
        _escribir(cliente.ruta_clave(), {})
    if enviados or estado != _leer(ruta):
        _escribir(ruta, estado)
    return enviados


def _llamada_despues(almacen: Almacen, momento: str) -> bool:
    return any(str(ll["fecha"]) > momento for ll in almacen.llamadas())


def _escribir(ruta: Path, datos: dict[str, Any]) -> None:
    if not ruta.parent.is_dir():
        return
    try:
        ruta.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    except OSError as error:
        registro.warning("estado del gasto sin guardar: %s", str(error)[:200])
