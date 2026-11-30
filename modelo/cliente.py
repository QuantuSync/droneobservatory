"""Cliente HTTP del servicio del extractor, con la biblioteca estándar.

Todo lo que identifica al proveedor (direcciones, modelo, cabeceras y su
versión) llega en variables de entorno, que en GitHub Actions son secretos:

- EODI_EXTRACTOR_CLAVE: la clave.
- EODI_EXTRACTOR_URL: el servicio de mensajes.
- EODI_EXTRACTOR_URL_LOTES: el servicio de lotes.
- EODI_EXTRACTOR_MODELO: el modelo de antes; desde el 14 de octubre de 2026 mandan
  EODI_MODELO_BASE y EODI_MODELO_EXPERTO (modelo/modelos.py, docs/modelos.md).
- EODI_EXTRACTOR_CABECERAS: JSON con las cabeceras propias del servicio; el
  texto «{clave}» en un valor se sustituye por la clave.

En local se cargan de un fichero fuera de cualquier repositorio. Los errores
llevan el código y el mensaje del servicio tal como los da, nunca la clave.

Un error temporal (el servicio no responde, está saturado o falla por dentro) se
reintenta según la insistencia del cliente y, si sigue, sale como ErrorTemporal.
Los demás errores (petición inválida, clave inválida, saldo agotado) no se
arreglan reintentando y salen enseguida como ErrorDefinitivo. El de saldo agotado
o facturación (ErrorSaldo) es además un límite de gasto: quien llama para como con
su tope, sin otro código de salida, y queda anotado en ~/.eodi/saldo_api.json
para que la recogida avise una vez al responsable (recogida/gasto_api.py). La clave
que el servicio no acepta (401 o 403, authentication_error o permission_error) queda
anotada igual en ~/.eodi/clave_api.json: sin ella no se extrae nada y solo el
responsable puede crear otra (30 de noviembre de 2026: «invalid x-api-key» desde
las 19:20 UTC, sin otro aviso que el del silencio).
"""

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from almacen.casa import casa
from modelo import coste, modelos

VARIABLES = (
    "EODI_EXTRACTOR_CLAVE",
    "EODI_EXTRACTOR_URL",
    "EODI_EXTRACTOR_URL_LOTES",
    "EODI_EXTRACTOR_MODELO",
    "EODI_EXTRACTOR_CABECERAS",
    "EODI_MODELO_BASE",
    "EODI_MODELO_EXPERTO",
)
# Las que tienen que estar; el modelo, en EODI_MODELO_BASE o en EODI_EXTRACTOR_MODELO.
OBLIGATORIAS = (
    "EODI_EXTRACTOR_CLAVE",
    "EODI_EXTRACTOR_URL",
    "EODI_EXTRACTOR_URL_LOTES",
    "EODI_EXTRACTOR_CABECERAS",
)
RUTA_LOCAL = casa() / ".eodi" / "extractor.env"
# Dónde queda anotado el saldo agotado; EODI_SALDO_ESTADO la cambia (pruebas).
VARIABLE_SALDO = "EODI_SALDO_ESTADO"
RUTA_SALDO = casa() / ".eodi" / "saldo_api.json"
# Dónde queda anotada la clave que el servicio no acepta; EODI_CLAVE_ESTADO la cambia (pruebas).
VARIABLE_CLAVE = "EODI_CLAVE_ESTADO"
RUTA_CLAVE = casa() / ".eodi" / "clave_api.json"
CODIGOS_CLAVE = frozenset({401, 403})
TIPOS_CLAVE = ("authentication_error", "permission_error")
# El servicio contesta 402 con el saldo agotado; algunos, 400 con el tipo billing_error o un
# mensaje sobre el saldo.
HTTP_PAGO = 402
TIPO_FACTURACION = "billing_error"
TEXTOS_SALDO = ("credit balance", "billing")
MARCA_CLAVE = "{clave}"
HTTP_OK = 200
# Errores temporales: tiempo agotado (408), demasiadas peticiones (429) y cualquier fallo
# del lado del servidor (500, 502, 503, 504, 529...). Los cortes de conexión también lo son.
CODIGOS_TEMPORALES = frozenset({408, 429})
HTTP_ERROR_SERVIDOR = 500
TIPO_DESCONOCIDO = "desconocido"
# El mensaje de error va al registro en una línea y con este tope: cabe una frase larga
# y no una página de error entera.
MAX_LETRAS_MENSAJE = 300
CLAVE_OCULTA = "***"

Respuesta = tuple[int, dict[str, str], bytes]
Transporte = Callable[[str, str, dict[str, str], bytes | None, float], Respuesta]


class ClienteNoConfigurado(RuntimeError):
    pass


class LlamadaFallida(RuntimeError):
    pass


class ErrorTemporal(LlamadaFallida):
    """El servicio no responde o falla por dentro, también tras reintentar."""


class ErrorDefinitivo(LlamadaFallida):
    """Error que no se arregla reintentando: petición o clave inválidas, saldo agotado."""


class ErrorSaldo(coste.LimiteGasto, ErrorDefinitivo):
    """Saldo de la API agotado o error de facturación: un límite de gasto que no depende del
    observatorio. Se para como con el tope y se avisa una vez para recargar."""


def ruta_saldo() -> Path:
    return Path(os.environ.get(VARIABLE_SALDO) or RUTA_SALDO)


def ruta_clave() -> Path:
    return Path(os.environ.get(VARIABLE_CLAVE) or RUTA_CLAVE)


def es_clave(codigo: int, detalle: str) -> bool:
    """La clave que el servicio no acepta (no vale reintentar ni esperar: hace falta otra)."""
    texto = detalle.lower()
    return codigo in CODIGOS_CLAVE or any(t in texto for t in TIPOS_CLAVE)


def es_saldo(codigo: int, detalle: str) -> bool:
    texto = detalle.lower()
    return codigo == HTTP_PAGO or TIPO_FACTURACION in texto or any(t in texto for t in TEXTOS_SALDO)


def anotar_saldo(motivo: str) -> None:
    """Anota el saldo agotado (la primera vez y la última) para el aviso; sin la carpeta de
    estado (fuera del servidor) no anota nada."""
    _anotar(ruta_saldo(), motivo)


def anotar_clave(motivo: str) -> None:
    """Anota la clave que el servicio no acepta, como el saldo agotado."""
    _anotar(ruta_clave(), motivo)


def _anotar(ruta: Path, motivo: str) -> None:
    if not ruta.parent.is_dir():
        return
    ahora = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        estado = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
        if not isinstance(estado, dict):
            estado = {}
        estado.setdefault("desde", ahora)
        estado.update({"ultimo": ahora, "motivo": motivo[:MAX_LETRAS_MENSAJE]})
        ruta.write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")
    except (OSError, ValueError):
        pass


@dataclass(frozen=True)
class Insistencia:
    """Cuánto se insiste ante un error temporal y cuánto se espera cada respuesta."""

    reintentos: int
    # Espera antes del primer reintento; se dobla en cada uno de los siguientes.
    espera_inicial_s: float
    # Tope a lo que pida el servicio en retry-after.
    espera_maxima_s: float
    limite_s: float


# Ejecución horaria. Una respuesta de unos cientos de tokens tarda segundos (del 28 al 30
# de septiembre de 2026, de 5 a 10 s por candidato con la descarga de sus páginas): 60 s
# cubren un servicio lento. Tras un error temporal, un único reintento a los 5 s, o a lo
# que pida el servicio con tope de 20 s; si vuelve a fallar, el servicio está caído y no
# tiene sentido insistir candidato a candidato: la siguiente ejecución lo intenta de nuevo.
HORARIA = Insistencia(reintentos=1, espera_inicial_s=5.0, espera_maxima_s=20.0, limite_s=60.0)
# Órdenes del histórico, que se lanzan a mano y pueden esperar: 4 reintentos con espera
# doble desde 10 s (150 s en total), o lo que pida el servicio con tope de 300 s, y 120 s
# por respuesta.
HISTORICO = Insistencia(reintentos=4, espera_inicial_s=10.0, espera_maxima_s=300.0, limite_s=120.0)


def es_temporal(codigo: int) -> bool:
    return codigo in CODIGOS_TEMPORALES or codigo >= HTTP_ERROR_SERVIDOR


@dataclass(frozen=True)
class Configuracion:
    clave: str
    url: str
    url_lotes: str
    modelo: str
    cabeceras: dict[str, str]
    # El modelo experto; vacío si no se escala.
    experto: str = ""

    def cabeceras_http(self) -> dict[str, str]:
        cabeceras = {k: v.replace(MARCA_CLAVE, self.clave) for k, v in self.cabeceras.items()}
        cabeceras["content-type"] = "application/json"
        return cabeceras


def cargar_local(ruta: Path = RUTA_LOCAL) -> None:
    """Para ejecuciones en local: lleva el fichero a las variables que falten."""
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        nombre, _, valor = linea.partition("=")
        if nombre in VARIABLES and not os.environ.get(nombre):
            os.environ[nombre] = valor


def configuracion() -> Configuracion:
    faltan = [v for v in OBLIGATORIAS if not os.environ.get(v)]
    if not modelos.base():
        faltan.append("EODI_MODELO_BASE")
    if faltan:
        raise ClienteNoConfigurado(f"faltan variables: {', '.join(faltan)}")
    cabeceras = json.loads(os.environ["EODI_EXTRACTOR_CABECERAS"])
    if not any(MARCA_CLAVE in str(v) for v in cabeceras.values()):
        raise ClienteNoConfigurado("las cabeceras no dicen dónde va la clave")
    return Configuracion(
        clave=os.environ["EODI_EXTRACTOR_CLAVE"],
        url=os.environ["EODI_EXTRACTOR_URL"],
        url_lotes=os.environ["EODI_EXTRACTOR_URL_LOTES"],
        modelo=modelos.base(),
        cabeceras={str(k): str(v) for k, v in cabeceras.items()},
        experto=modelos.experto(),
    )


def transporte_urllib(
    metodo: str, url: str, cabeceras: dict[str, str], cuerpo: bytes | None, limite_s: float
) -> Respuesta:
    peticion = urllib.request.Request(url, data=cuerpo, headers=cabeceras, method=metodo)
    try:
        with urllib.request.urlopen(peticion, timeout=limite_s) as respuesta:
            return respuesta.status, dict(respuesta.headers), respuesta.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers or {}), error.read() or b""


class Cliente:
    def __init__(
        self,
        config: Configuracion,
        transporte: Transporte = transporte_urllib,
        dormir: Callable[[float], None] = time.sleep,
        insistencia: Insistencia = HORARIA,
        modelo: str | None = None,
    ) -> None:
        self.config = config
        self._transporte = transporte
        self._dormir = dormir
        self._insistencia = insistencia
        # El modelo de las llamadas de este cliente: el base salvo que se diga otro.
        self.modelo = modelo or config.modelo

    def experto(self) -> "Cliente | None":
        """El mismo cliente con el modelo experto, o None si no hay experto configurado."""
        if not self.config.experto:
            return None
        return Cliente(self.config, self._transporte, self._dormir, self._insistencia,
                       self.config.experto)  # fmt: skip

    def _limpio(self, texto: str) -> str:
        """El texto en una línea, sin la clave y con tope de letras."""
        return " ".join(texto.replace(self.config.clave, CLAVE_OCULTA).split())[:MAX_LETRAS_MENSAJE]

    def _detalle(self, cuerpo: bytes) -> str:
        """Tipo y mensaje del error tal como los da el servicio."""
        texto = cuerpo.decode("utf-8", errors="replace")
        try:
            error = json.loads(texto)["error"]
            tipo, mensaje = str(error["type"]), str(error.get("message", ""))
        except (ValueError, KeyError, TypeError, AttributeError):
            # Una pasarela caída responde con una página, no con el JSON del servicio.
            tipo, mensaje = TIPO_DESCONOCIDO, texto
        mensaje = self._limpio(mensaje)
        return f"{tipo}: {mensaje}" if mensaje else tipo

    def _pedir(self, metodo: str, url: str, cuerpo: Any = None) -> bytes:
        datos = json.dumps(cuerpo).encode("utf-8") if cuerpo is not None else None
        insistencia = self._insistencia
        # Los modelos que razonan tardan más en contestar: se les espera lo suyo.
        limite_s = max(insistencia.limite_s, modelos.de(self.modelo).espera_s)
        motivo = ""
        for intento in range(insistencia.reintentos + 1):
            pedida = ""
            try:
                codigo, cabeceras, respuesta = self._transporte(
                    metodo, url, self.config.cabeceras_http(), datos, limite_s
                )
            except (OSError, http.client.HTTPException) as error:
                detalle = self._limpio(str(error))
                motivo = f"corte de conexión ({type(error).__name__}: {detalle})"
            else:
                if codigo == HTTP_OK:
                    return respuesta
                detalle = self._detalle(respuesta)
                motivo = f"código {codigo} ({detalle})"
                if not es_temporal(codigo):
                    if es_saldo(codigo, detalle):
                        anotar_saldo(motivo)
                        raise ErrorSaldo(motivo)
                    if es_clave(codigo, detalle):
                        anotar_clave(motivo)
                    raise ErrorDefinitivo(motivo)
                pedida = {k.lower(): v for k, v in cabeceras.items()}.get("retry-after", "")
            if intento < insistencia.reintentos:
                espera = insistencia.espera_inicial_s * 2**intento
                if pedida.strip().isdigit():
                    espera = min(max(espera, float(pedida)), insistencia.espera_maxima_s)
                self._dormir(espera)
        raise ErrorTemporal(f"{motivo}; reintentos: {insistencia.reintentos}")

    def mensaje(self, cuerpo: dict[str, Any]) -> dict[str, Any]:
        """Una llamada al servicio de mensajes con el modelo de este cliente, con la petición
        adaptada a lo que admite (modelos.adaptar)."""
        respuesta: dict[str, Any] = json.loads(
            self._pedir("POST", self.config.url, modelos.adaptar(cuerpo, self.modelo))
        )
        return respuesta

    def crear_lote(self, peticiones: list[dict[str, Any]]) -> dict[str, Any]:
        """Peticiones [{"custom_id": ..., "params": {...}}]; el modelo se añade a cada una."""
        cuerpo = {
            "requests": [
                {
                    "custom_id": p["custom_id"],
                    "params": modelos.adaptar(p["params"], self.modelo),
                }
                for p in peticiones
            ]
        }
        respuesta: dict[str, Any] = json.loads(self._pedir("POST", self.config.url_lotes, cuerpo))
        return respuesta

    def lote(self, id_: str) -> dict[str, Any]:
        respuesta: dict[str, Any] = json.loads(self._pedir("GET", f"{self.config.url_lotes}/{id_}"))
        return respuesta

    def resultados_lote(self, lote: dict[str, Any]) -> list[dict[str, Any]]:
        """Resultados de un lote terminado, una línea JSON por petición."""
        texto = self._pedir("GET", lote["results_url"]).decode("utf-8")
        return [json.loads(linea) for linea in texto.splitlines() if linea.strip()]
