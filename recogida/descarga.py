"""Descarga educada y robusta.

Pausa mínima entre peticiones al mismo sitio, identificación de un navegador
real, reintentos con espera creciente y comprobación de que la respuesta es
contenido real y no una página de bloqueo servida con código 200.

Los reintentos de cada sitio tienen además un tope diario que dura entre ejecuciones
(recogida/reintentos.py): pasado el tope, ese día se pide una sola vez.

Con un plazo, el descargador no empieza una petición ni una espera que no quepa
en él: lanza TiempoAgotado, que no es un fallo de descarga, y quien lo usa
decide qué deja para la siguiente ejecución.

Con un límite propio de la descarga (`tope_s`, desde el 28 de noviembre de 2026), una sola
dirección no puede gastar más de ese tiempo entre peticiones, reintentos y esperas: la espera
que no cabe (un Retry-After de 300 s) no se duerme y la descarga falla en el acto, como fallo
transitorio (`DescargaFallida.transitoria`) que se puede intentar en la ejecución siguiente.
El 28/11, de 01:17 a 07:17 UTC, una página de newsmonkey.be pidió esperar con un 429 y el
extractor horario durmió 300 s de su tope de 420 s cada hora, sin dejar rastro y sin llamar al
modelo.
"""

import re
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable
from urllib.parse import urlsplit

from recogida.plazo import Plazo
from recogida.reintentos import TopeDiario

# Navegador de escritorio real y reciente: algunos sitios sirven otra página a
# clientes que no se identifican como navegador.
NAVEGADOR = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
)
# Identificación del observatorio para los servicios y sitios que la piden.
AGENTE_EODI = "EODI-bot/1.0 (+https://droneobservatory.eu)"
CABECERAS = {
    "User-Agent": NAVEGADOR,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "uk,en;q=0.8",
}

# 3 s entre peticiones al mismo sitio: unas 20 por minuto, el ritmo de una
# persona que pasa páginas deprisa. El histórico (unas 4000 páginas) cabe en
# pocas horas y una ejecución horaria pide dos o tres páginas.
PAUSA_MINIMA_S = 3.0
# 4 reintentos con espera doble cada vez (5, 10, 20 y 40 s): 75 s en total,
# suficiente para superar un corte breve sin alargar una ejecución fallida.
REINTENTOS = 4
ESPERA_INICIAL_S = 5.0
# Tope a lo que pida el servidor en Retry-After, para no quedar colgados.
ESPERA_MAXIMA_S = 300.0
TIEMPO_LIMITE_S = 30.0
CODIGOS_REINTENTABLES = frozenset({429, 500, 502, 503, 504})
HTTP_NO_ENCONTRADO = 404

Respuesta = tuple[int, dict[str, str], bytes]
Transporte = Callable[[str, dict[str, str], float], Respuesta]
Validador = Callable[[str], bool]


class DescargaFallida(RuntimeError):
    """La descarga no salió. `transitoria`: un fallo que puede arreglarse solo (red, tiempo de
    espera, 429 o 5xx, el límite de la descarga agotado); un 404, un 403 o una página de bloqueo
    no lo son."""

    transitoria = False


class PaginaBloqueada(DescargaFallida):
    """El servidor respondió, pero no con el contenido esperado."""


class NoEncontrado(DescargaFallida):
    """Código 404: el recurso no existe (aún)."""


def transporte_urllib(url: str, cabeceras: dict[str, str], limite_s: float) -> Respuesta:
    peticion = urllib.request.Request(url, headers=cabeceras)
    try:
        with urllib.request.urlopen(peticion, timeout=limite_s) as respuesta:
            return respuesta.status, dict(respuesta.headers), respuesta.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers or {}), b""


def transporte_con_tope_total(url: str, cabeceras: dict[str, str], limite_s: float) -> Respuesta:
    """Como transporte_urllib, pero la respuesta entera tiene que llegar en `limite_s` (más lo que
    tarde la última lectura, que también tiene `limite_s`). El tiempo de espera de urllib es de
    cada operación del socket: un servidor que manda la página a goteo no lo agota nunca. Para las
    páginas de noticias, que son pequeñas; no para ficheros grandes (GDELT, FIRMS)."""
    fin = time.monotonic() + limite_s
    peticion = urllib.request.Request(url, headers=cabeceras)
    try:
        with urllib.request.urlopen(peticion, timeout=limite_s) as respuesta:
            trozos = []
            while trozo := respuesta.read1(1 << 16):
                trozos.append(trozo)
                if time.monotonic() > fin:
                    raise TimeoutError(f"la respuesta no terminó en {limite_s:.0f} s (timed out)")
            return respuesta.status, dict(respuesta.headers), b"".join(trozos)
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers or {}), b""


MAX_LO_QUE_LLEGO = 80
_TITULO = re.compile(rb"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def lo_que_llego(cuerpo: bytes) -> str:
    """Lo que devolvió la página que no era lo esperado, para el registro: su título y su tamaño
    («Just a moment...», una página de mantenimiento). El 11/12/2026 el RSS de Defensie
    (mil.be) respondió 13 horas con «contenido inesperado con código 200» y no se pudo saber
    qué era."""
    titulo = _TITULO.search(cuerpo[:65536])
    texto = titulo.group(1).decode("utf-8", "replace") if titulo else ""
    texto = " ".join(texto.split())[:MAX_LO_QUE_LLEGO]
    return f" ({len(cuerpo)} bytes" + (f", título «{texto}»" if texto else "") + ")"


def motivo_de_red(error: BaseException, limite_s: float) -> str:
    """Lo que pasó en una petición que no llegó a responder: la clase del error y su razón.
    `URLError` solo envuelve la razón (conexión rechazada o cortada, nombre sin resolver, tiempo
    de espera al conectar): sin ella, el 12 de noviembre de 2026 el corte de lgs decía «error de
    red: URLError» y nada más."""
    razon = getattr(error, "reason", None)
    detalle = " ".join(str(razon if razon is not None else error).split())[:80]
    motivo = f"error de red: {type(error).__name__}"
    if detalle:
        motivo += f" ({detalle})"
    if (
        isinstance(error, TimeoutError)
        or isinstance(razon, TimeoutError)
        or ("timed out" in detalle.lower())
    ):
        motivo += f", sin respuesta en {limite_s:.0f} s"
    return motivo


def _retry_after(cabeceras: dict[str, str]) -> float | None:
    valor = {k.lower(): v for k, v in cabeceras.items()}.get("retry-after")
    if valor is None or not valor.strip().isdigit():
        return None
    return min(float(valor), ESPERA_MAXIMA_S)


class Descargador:
    def __init__(
        self,
        transporte: Transporte = transporte_urllib,
        dormir: Callable[[float], None] = time.sleep,
        reloj: Callable[[], float] = time.monotonic,
        pausa_minima_s: float = PAUSA_MINIMA_S,
        pausas_por_sitio: dict[str, float] | None = None,
        reintentos: int = REINTENTOS,
        espera_inicial_s: float = ESPERA_INICIAL_S,
        agente: str | None = None,
        limite_s: float = TIEMPO_LIMITE_S,
        plazo: Plazo | None = None,
        tope_diario: TopeDiario | None = None,
    ) -> None:
        self._limite_s = limite_s
        # Tope diario de reintentos por sitio: por defecto, el del servidor si está configurado.
        self.tope_diario = tope_diario if tope_diario is not None else TopeDiario.desde_entorno()
        # Tope de tiempo del paso que usa el descargador; se puede cambiar entre pasos.
        self.plazo = plazo
        # Por defecto, un navegador; los servicios que piden identificarse reciben el
        # nombre del observatorio («EODI-bot/1.0 (+https://droneobservatory.eu)»).
        self._cabeceras = {**CABECERAS, "User-Agent": agente} if agente else CABECERAS
        self._reintentos = reintentos
        self._espera_inicial_s = espera_inicial_s
        self._transporte = transporte
        self._dormir = dormir
        self._reloj = reloj
        self._pausa_minima_s = pausa_minima_s
        # Sitios que piden otra pausa (la API de GDELT, una petición cada 5 s).
        self._pausas = pausas_por_sitio or {}
        self._ultima: dict[str, float] = {}
        self.recuentos: Counter[str] = Counter()
        # El último intento que no salió («dirección: motivo»), para que quien corta un paso por
        # su tope pueda decir por qué no llegó (un tiempo de espera, un 503, otro contenido).
        self.ultimo_fallo = ""

    def con_limites(self, reintentos: int, limite_s: float) -> "Descargador":
        """Otro descargador con el mismo transporte, la misma identificación y el mismo plazo,
        pero con otros reintentos y otro tiempo límite (para sitios que suelen no responder). La
        pausa entre peticiones al mismo sitio y los recuentos son los mismos: es el mismo
        visitante."""
        otro = Descargador(
            self._transporte, self._dormir, self._reloj, self._pausa_minima_s, self._pausas,
            reintentos, self._espera_inicial_s, None, limite_s, self.plazo, self.tope_diario,
        )  # fmt: skip
        otro._cabeceras = self._cabeceras
        otro._ultima = self._ultima
        otro.recuentos = self.recuentos
        return otro

    def con_transporte(self, transporte: Transporte) -> "Descargador":
        """Otro descargador igual, con otro transporte (el lector delegado, recogida/
        lector_delegado.py): la misma pausa, los mismos reintentos y la misma comprobación."""
        otro = self.con_limites(self._reintentos, self._limite_s)
        otro._transporte = transporte
        return otro

    @property
    def transporte(self) -> Transporte:
        return self._transporte

    @property
    def limite_s(self) -> float:
        return self._limite_s

    @property
    def reintentos(self) -> int:
        return self._reintentos

    def _dentro_del_plazo(self, espera_s: float = 0.0) -> None:
        if self.plazo is not None:
            self.plazo.comprobar(espera_s)

    def _esperar_turno(self, sitio: str) -> None:
        ultima = self._ultima.get(sitio)
        if ultima is not None:
            pausa = self._pausas.get(sitio, self._pausa_minima_s)
            falta = pausa - (self._reloj() - ultima)
            if falta > 0:
                self._dentro_del_plazo(falta)
                self._dormir(falta)
        self._ultima[sitio] = self._reloj()

    def texto(self, url: str, valido: Validador, tope_s: float | None = None) -> str:
        """Descarga una página y comprueba con `valido` que es el contenido esperado."""
        cuerpo = self.contenido(url, lambda c: valido(c.decode("utf-8", errors="replace")), tope_s)
        return cuerpo.decode("utf-8", errors="replace")

    def contenido(
        self, url: str, valido: Callable[[bytes], bool], tope_s: float | None = None
    ) -> bytes:
        """Descarga en bruto y comprueba con `valido` que es el contenido esperado.

        Con `tope_s`, la descarga entera (peticiones, reintentos y esperas) no pasa de ese tiempo:
        lo que no cabe no se empieza y la descarga falla como transitoria."""
        sitio = urlsplit(url).netloc
        fin = None if tope_s is None else self._reloj() + tope_s

        def no_cabe(espera_s: float = 0.0) -> bool:
            return fin is not None and self._reloj() + espera_s >= fin

        motivo = ""
        hechos = 0
        transitoria = False
        for intento in range(self._reintentos + 1):
            if intento:
                self.recuentos["reintentos"] += 1
                if self.tope_diario is not None:
                    self.tope_diario.anotar(sitio)
            hechos = intento
            self._dentro_del_plazo()
            self._esperar_turno(sitio)
            if no_cabe():
                motivo += f" (agotó su límite de {tope_s:.0f} s)"
                transitoria = True
                break
            self.recuentos["peticiones"] += 1
            espera = self._espera_inicial_s * 2**intento
            # Una petición no pasa del plazo ni del límite de la descarga (le queda al menos un
            # segundo).
            limite = self._limite_s
            if self.plazo is not None:
                limite = min(limite, self.plazo.restante())
            if fin is not None:
                limite = min(limite, fin - self._reloj())
            limite = max(1.0, limite)
            try:
                codigo, cabeceras, cuerpo = self._transporte(url, self._cabeceras, limite)
            except (OSError, TimeoutError) as error:
                motivo = motivo_de_red(error, limite)
                transitoria = True
            else:
                if codigo == 200:
                    if valido(cuerpo):
                        return cuerpo
                    self.recuentos["bloqueos"] += 1
                    motivo = "contenido inesperado con código 200" + lo_que_llego(cuerpo)
                    transitoria = False
                elif codigo in CODIGOS_REINTENTABLES:
                    motivo = f"código {codigo}"
                    transitoria = True
                    pedida = _retry_after(cabeceras)
                    if pedida is not None:
                        motivo += f", pide esperar {pedida:.0f} s"
                    espera = max(espera, pedida or 0)
                elif codigo == HTTP_NO_ENCONTRADO:
                    raise NoEncontrado(f"{url}: código {codigo}")
                else:
                    raise DescargaFallida(f"{url}: código {codigo}")
            self.ultimo_fallo = f"{url}: {motivo}"
            sin_tope = self.tope_diario is not None and not self.tope_diario.permite(sitio)
            if intento < self._reintentos and sin_tope:
                self.recuentos["tope_diario"] += 1
                motivo += " (tope diario de reintentos del sitio)"
                break
            if intento < self._reintentos:
                if no_cabe(espera):
                    # La espera no se duerme: la descarga acaba aquí y lo demás sigue.
                    motivo += f" (la espera de {espera:.0f} s no cabe en el límite de la página)"
                    break
                self._dentro_del_plazo(espera)
                self._dormir(espera)
        self.recuentos["fallos"] += 1
        if motivo.startswith("contenido"):
            raise PaginaBloqueada(f"{url}: {motivo} tras {hechos} reintentos")
        fallo = DescargaFallida(f"{url}: {motivo} tras {hechos} reintentos")
        fallo.transitoria = transitoria
        raise fallo
