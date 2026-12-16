"""Visitas de la web y resumen diario privado por ntfy (interno: visitas).

La web cuenta sus visitas en un GoatCounter propio (https://stats.droneobservatory.eu, en este
servidor: servidor/visitas.sh). Esta unidad (eodi-visitas.timer, cada 5 minutos) hace tres cosas,
cada una por su cuenta (un fallo de una no para las otras):

1. **Muestra de los suscriptores de ntfy.** ntfy no da suscriptores por canal: sus métricas
   internas (solo en local, configuracion/ntfy/server.yml) dan los suscriptores conectados en ese
   momento en total (`ntfy_subscribers_total`). Por canal solo se sabe cuántos navegadores tienen
   activadas las notificaciones (tabla `subscription_topic` de webpush.db, que lee como root
   servidor/ntfy_suscriptores.py antes de esta unidad y deja en `ntfy_navegador.json`). Cada
   muestra va a `muestras_ntfy.jsonl` (40 días).
2. **Copia de la base de visitas**, una vez por hora: copia coherente de la base de GoatCounter
   (API de copia de SQLite, solo lectura), comprimida, al bucket privado del archivo
   (`visitas/ultima.sqlite.gz`, sustituida cuando cambia, y la primera de cada día en
   `visitas/diaria/AAAA-MM-DD.sqlite.gz`, que no se sobrescribe). La segunda copia de Helsinki
   (almacen/replica.py) la lleva cifrada como el resto del archivo.
3. **Resumen diario**, a partir de las 08:00 de Madrid: el del día anterior (00:00 a 24:00 de
   Madrid) al tema privado `lucas-resumen`, una sola vez. Si el envío falla, la pasada siguiente
   (5 minutos después) lo repite; si a las 08:30 de Madrid no ha salido, la vigilancia lo da como
   problema (`resumen`): incidencia y un aviso al mismo tema privado.

Qué cuenta GoatCounter: cada página vista con su sesión, un número aleatorio que dura 8 horas y no
lleva la dirección IP (servidor/goatcounter_ajustes.py). Visitas = páginas vistas; visitantes
únicos = sesiones distintas del día (una persona que vuelve pasadas 8 horas cuenta dos veces).

Tráfico automático (desde el 21 de noviembre de 2026): un navegador sin pantalla que recorre las
fichas deja sesiones de una sola página, sin referente, con la misma huella (país, sistema,
navegador con su versión mayor y ancho de pantalla). El 20 de noviembre fueron unas 590 de 606
sesiones: Alemania, Linux, Chrome 156, 1920 px, en ráfagas. Una huella de sesiones así que se
repite `UMBRAL_AUTOMATICO` veces o más en un día no es de personas: esas sesiones se apartan de
todas las cifras (también de las del día anterior y de la media) y el resumen las cuenta aparte.
Solo con lo que GoatCounter ya guarda; una persona de verdad con esa huella, en un día así, se
aparta con ellas.

Ancho que cambia en cada visita (desde el 25 de noviembre de 2026): desde las 16:00 UTC del 24/11
otro robot visita una ficha distinta cada pocos minutos con Chrome 148, 149 o 150 en macOS 10.15
o Windows 10 y un ancho de pantalla distinto cada vez (139 anchos en 245 sesiones el 24/11, entre
1.049 y 1.400 px), siempre de primera visita, una página y sin referente, desde China, Singapur,
Hong Kong, EE. UU., México… La huella entera no se repite, así que la regla anterior no lo veía.
Se aparta por su comportamiento, nunca por país: las sesiones de ordenador de una página, sin
referente y de primera visita cuyo ancho no tiene ninguna otra sesión del día («ancho suelto»);
si un mismo navegador junta `UMBRAL_ANCHOS_SUELTOS` o más en un día, todas esas son automáticas.
Para no apartar a una persona sola con un ancho raro, solo cuentan el sistema y la versión del
navegador que se repiten así ese día, y un ancho que tiene cualquier sesión de otra combinación es
corriente. Medido del 15 al 25/11 (días de Madrid): las personas no pasan de 3 al día por
navegador; el robot aparta 8 el 15/11 y 14 el 16/11 (ya pasaba despacio), 231 el 24/11 y 266 el
25/11 hasta las 09:00, todas de Chrome 148–150 en Windows o macOS. Una persona con Chrome 148–150
que llega de un enlace, ve dos páginas, vuelve o tiene un ancho corriente (1920, 1536…) sigue
contando.

El mismo robot, despacio (desde el 2 de diciembre de 2026): hay días en que deja solo 6 o 7
sesiones (26 y 29/11: Chrome 148–150 desde China, Hong Kong y Singapur), por debajo del umbral del
día, y contaban como personas. Ahora también se mira la semana: una combinación de sistema y
versión del navegador que junta `UMBRAL_SEMANA` sesiones de ancho suelto o más en los
`DIAS_VENTANA` días que acaban en el del resumen es automática, y sus sesiones de ancho suelto de
ese día se apartan (con la misma excepción del ancho que tiene una sesión de otra combinación).
Medido del 12/11 al 2/12: las combinaciones del robot juntan de 48 a 164 en la semana; las de
personas, como mucho 7 (Chrome 145 en macOS a 1.366 px, desde varios países, se queda como
personas). Del 19/11 al 2/12 aparta 18 sesiones más, todas de Chrome 148–150 a anchos de 1.214 a
1.386 px.

Ráfagas de páginas (desde el 12 de diciembre de 2026): el 11/12 a las 16:11 UTC un navegador
desde EE. UU. (Windows, Chrome 155, 2560 px) abrió 70 páginas en un minuto en tres sesiones (32, 28
y 10), con una pausa mediana de 0 a 1 s entre una y otra; contaban como personas porque cada sesión
tenía varias páginas. Una sesión con `UMBRAL_RAFAGA` páginas o más en 60 s y una pausa mediana de
`PAUSA_RAFAGA_S` s o menos no es de una persona: se aparta como las demás. Medido del 27/11 al
12/12 (1.721 sesiones): fuera de esas tres, la sesión con más páginas en un minuto tiene 14, con 4 s
de pausa mediana (y 12, 10 y 10 páginas con 6, 12,5 y 3 s); quien lee de verdad, como la persona de
España (Windows, Chrome 156, 1280 px) que vio 91 páginas el 9/12, deja como mucho 6 en un minuto y
36,5 s de pausa mediana, y sigue contando.

El robot que se hace pasar por un móvil (desde el 16 de diciembre de 2026): las reglas anteriores
solo miraban las sesiones de ordenador, porque quien llega desde un móvil por un enlace de
mensajería deja también una sola página sin referente, y el robot empezó el 30 de noviembre a
presentarse como un iPhone o una tableta Android. Del 2 al 15/12 contaron como personas 92
sesiones así desde China, Singapur y Hong Kong (120 con las de ordenador que quedaban bajo los
umbrales), todas de una página, sin referente y de primera visita. Dos comportamientos lo delatan,
ninguno el país:

- **El navegador no puede ser el de ese sistema.** Safari lleva el número de su iOS, y el robot
  dice Safari 27 en iOS 10.3, 11.0, 12.2, 14.4, 15.0, 16.0 o 17.5 (un iPhone con iOS 11 no pasa de
  Safari 11; desde iOS 26 el agente deja el sistema en 18.x, que sí vale con Safari 26 o 27). Y un
  Chrome de hace años (89 y 91 en Android a 800 px, 57, 116, 117…) cuando el de las personas va
  por el 158: `VERSIONES_DE_RETRASO` versiones o más por detrás del Chrome más nuevo de la semana.
  Una sesión de una página, sin referente y de primera visita con un navegador así es automática
  (`navegador_imposible`): del 1/11 al 16/12, 133 sesiones, 112 desde China, Singapur y Hong Kong
  y el resto desde EE. UU., México y Francia, las otras salidas del mismo robot.
- **La misma página, a las pocas horas, con otra identidad.** El robot visita cada ficha tres o
  cuatro veces en una o dos horas, cada vez con otro navegador, otro ancho y otro país
  (/en/EODI-2025-00453 el 2/12: China a las 13:54, Singapur a las 14:15, China a las 14:39 y a las
  15:03, Singapur a las 15:27). Una sesión de una página, sin referente y de primera visita que
  abre la misma página que una sesión automática a menos de `HORAS_MISMA_PAGINA` horas va con
  ellas (`acompanantes`), también de móvil y con un navegador corriente (Safari 27 en iOS 18.7),
  y las que la abren a menos de ese tiempo de una de estas, también. Las portadas («/», «/en») no
  cuentan: las abre directamente mucha gente. Ni una página que ese día abren más de
  `MAX_DE_PASO_PAGINA` sesiones de paso: esa la está leyendo la gente (un enlace que corre por
  mensajería llega sin referente), y una visita del robot no las aparta.

Lo que se anota queda en `$SECRETOS/visitas.json`, que lee la vigilancia.

Uso: python -m recogida.visitas pasada
     python -m recogida.visitas comprobar
     python -m recogida.visitas resumen --dia AAAA-MM-DD [--tema <tema de pruebas>] [--ensayo]
     python -m recogida.visitas restaurar --destino <fichero> [--objeto <clave>]
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import itertools
import json
import logging
import os
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from datetime import time as hora
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from almacen.casa import casa, envio_desactivado
from proceso import autoridades
from recogida import avisos as avisos_ntfy

registro = logging.getLogger("visitas")

Documento = dict[str, Any]
Enviar = Callable[[Documento], None]
Ejecutar = Callable[[Sequence[str]], str]

RAIZ = Path(__file__).resolve().parent.parent
MADRID = ZoneInfo("Europe/Madrid")
HORA_RESUMEN = hora(8, 0)
# Pasada esta hora de Madrid sin el resumen del día anterior, la vigilancia lo da como problema.
HORA_LIMITE_RESUMEN = hora(8, 30)
TEMA_RESUMEN = "lucas-resumen"
TITULO = "EODI · Resumen diario"
PANEL = "https://stats.droneobservatory.eu/"
URL_ESTADO_GOATCOUNTER = "https://stats.droneobservatory.eu/status"
URL_METRICAS = "http://127.0.0.1:9095/metrics"
URL_SALUD = "https://droneobservatory-almacen.nbg1.your-objectstorage.com/salud.json"
UNIDAD_RECOGIDA = "eodi-recogida.service"
# Registro de la vigilancia (recogida/vigilancia.py): lo que se arregló solo.
VIGILANCIA = "vigilancia.json"
CONTROL = "control.json"
# Registro del guardián del sistema (recogida/guardian.py), de lectura para todos.
GUARDIAN = Path(os.environ.get("EODI_GUARDIAN_ESTADO", "/var/lib/eodi-guardian/estado.json"))
ESTADO = "visitas.json"
MUESTRAS = "muestras_ntfy.jsonl"
NAVEGADOR = "ntfy_navegador.json"
PUBLICADOS = "publicados.json"
DIAS_MUESTRAS = 40
CADA_COPIA = timedelta(minutes=55)
COPIA_ULTIMA = "visitas/ultima.sqlite.gz"
COPIA_DIARIA = "visitas/diaria/{dia}.sqlite.gz"
# Lo que dejó la limpieza diaria de robots de la base de GoatCounter (servidor privado:
# goatcounter_ajustes.py purgar-bots), junto a la base. Más de 26 horas sin ella es un problema.
PURGA = "purga_bots.json"
MAX_SIN_PURGA = timedelta(hours=26)
# La copia se comprime por bloques de 1 MB (instantanea).
BLOQUE_COPIA = 1 << 20
INTENTOS_ENVIO = 3
TIEMPO_ESPERA_S = 15
LIMITE = 5

# Procedencias por dominio del referente (sin «www.»): el nombre que sale en el resumen.
PROCEDENCIAS = (
    (r"(^|\.)(linkedin\.com|lnkd\.in)$", "LinkedIn"),
    (r"(^|\.)google\.[a-z.]+$", "Google"),
    (r"(^|\.)bing\.com$", "Bing"),
    (r"(^|\.)duckduckgo\.com$", "DuckDuckGo"),
    (r"(^|\.)(yahoo\.com|search\.yahoo\.com)$", "Yahoo"),
    (r"(^|\.)(ecosia\.org)$", "Ecosia"),
    (r"(^|\.)(t\.co|x\.com|twitter\.com)$", "X"),
    (r"(^|\.)(facebook\.com|fb\.com|m\.facebook\.com|l\.facebook\.com)$", "Facebook"),
    (r"(^|\.)(instagram\.com)$", "Instagram"),
    (r"(^|\.)(reddit\.com)$", "Reddit"),
    (r"(^|\.)(bsky\.app)$", "Bluesky"),
    (r"(^|\.)(t\.me|telegram\.org)$", "Telegram"),
    (r"(^|\.)(whatsapp\.com|wa\.me)$", "WhatsApp"),
    (r"(^|\.)(github\.com)$", "GitHub"),
    (r"(^|\.)droneobservatory\.eu$", "La propia web"),
)
# Países que no son de configuracion/avisos.json (que trae los de Europa en español).
PAISES_FUERA = {
    "US": "Estados Unidos",
    "CA": "Canadá",
    "MX": "México",
    "AR": "Argentina",
    "BR": "Brasil",
    "CL": "Chile",
    "CO": "Colombia",
    "PE": "Perú",
    "VE": "Venezuela",
    "UY": "Uruguay",
    "CN": "China",
    "JP": "Japón",
    "KR": "Corea del Sur",
    "IN": "India",
    "PK": "Pakistán",
    "ID": "Indonesia",
    "SG": "Singapur",
    "TH": "Tailandia",
    "VN": "Vietnam",
    "PH": "Filipinas",
    "AU": "Australia",
    "NZ": "Nueva Zelanda",
    "IL": "Israel",
    "SA": "Arabia Saudí",
    "AE": "Emiratos Árabes Unidos",
    "QA": "Catar",
    "IR": "Irán",
    "IQ": "Irak",
    "EG": "Egipto",
    "MA": "Marruecos",
    "DZ": "Argelia",
    "TN": "Túnez",
    "ZA": "Sudáfrica",
    "NG": "Nigeria",
    "KE": "Kenia",
    "KZ": "Kazajistán",
    "RU": "Rusia",
    "BY": "Bielorrusia",
    "TW": "Taiwán",
    "HK": "Hong Kong",
}
MOVILES = frozenset({"Android", "iOS", "iPadOS"})
ANCHO_MOVIL = 768
# Sesiones de una página, sin referente y con la misma huella en un día a partir de las que son
# tráfico automático (docstring). El 20 de noviembre de 2026 la huella del robot tuvo unas 590 y
# la mayor de personas, 5.
UMBRAL_AUTOMATICO = 20
# Sesiones con ancho suelto (docstring) del mismo navegador en un día a partir de las que son
# tráfico automático. Del 15 al 23 de noviembre de 2026, las personas tuvieron como mucho 3.
UMBRAL_ANCHOS_SUELTOS = 8
# Sesiones de ancho suelto con el mismo sistema y la misma versión del navegador para contar.
MIN_COMBINACION = 2
# El robot que va despacio (docstring): sesiones de ancho suelto de una misma combinación de
# sistema y versión en una semana a partir de las que son automáticas. Personas: como mucho 7.
UMBRAL_SEMANA = 20
DIAS_VENTANA = 7
# Lo que el resumen escribe en vez de la huella para las sesiones de ancho suelto.
ANCHO_CAMBIANTE = "ancho distinto en cada visita"
# Ráfaga de páginas (docstring): las páginas de una sesión en 60 s y la pausa mediana entre dos
# seguidas a partir de las que no es una persona. Personas, del 27/11 al 12/12: como mucho 14 en
# un minuto, con 4 s de mediana; el robot del 11/12, de 10 a 32 con 0 a 1 s.
UMBRAL_RAFAGA = 10
PAUSA_RAFAGA_S = 2.0
VENTANA_RAFAGA_S = 60
# Lo que el resumen escribe en vez de la huella para las ráfagas.
RAFAGA = "páginas a segundos unas de otras"
# El robot que se hace pasar por un móvil (docstring). Versiones mayores que un Chrome tiene que
# ir por detrás del más nuevo de la semana para ser de hace años (unos tres años y medio): del
# 1/11 al 16/12 las personas van de Chrome 140 a 159; el robot dice 57, 89, 91, 116 y 117.
VERSIONES_DE_RETRASO = 40
# Sesiones de personas (con más de una página, con referente o de vuelta) que hacen falta con una
# versión de Chrome para tomarla como la más nueva: un robot no la fija diciendo Chrome 999.
MIN_SESIONES_VERSION = 3
# Safari lleva el número de su iOS hasta iOS 18; desde iOS 26 el agente deja el sistema en 18.
IOS_CONGELADO = 18
SISTEMAS_DE_APPLE = frozenset({"iOS", "iPadOS"})
# Horas alrededor de una sesión automática en las que otra visita suelta a la misma página va con
# ella (el robot vuelve a los 20 minutos, a la hora o a las 3 horas), las páginas que no cuentan
# para eso (las portadas) y las sesiones de paso que una página puede tener en el día para que
# cuente: el robot deja de 3 a 5 por página; con más, la página la está leyendo la gente.
HORAS_MISMA_PAGINA = 4
PORTADAS = frozenset({"/", "/en", ""})
MAX_DE_PASO_PAGINA = 6
# Lo que el resumen escribe en vez de la huella para esas dos.
IMPOSIBLE = "navegador que no puede ser el de ese sistema"
MISMA_PAGINA = "la misma página a las pocas horas con otra identidad"


# --- Utilidades -------------------------------------------------------------------------------
def _iso(momento: datetime) -> str:
    return momento.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instante(texto: Any) -> datetime | None:
    if not isinstance(texto, str) or not texto:
        return None
    try:
        momento = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None
    return momento if momento.tzinfo else momento.replace(tzinfo=UTC)


def _leer_json(ruta: Path) -> Documento:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _escribir_json(ruta: Path, datos: Any) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporal, ruta)


def limites_del_dia(dia: date) -> tuple[datetime, datetime]:
    """Inicio y fin (UTC) del día de Madrid, con el cambio de hora incluido."""
    inicio = datetime.combine(dia, hora(0), MADRID)
    fin = datetime.combine(dia + timedelta(days=1), hora(0), MADRID)
    return inicio.astimezone(UTC), fin.astimezone(UTC)


def _sql_utc(momento: datetime) -> str:
    return momento.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")


def numero(n: float) -> str:
    """Número con el punto de los miles, como se escribe en español."""
    return f"{n:,.0f}".replace(",", ".")


def comparacion(nombre: str, actual: float, referencia: float | None) -> str:
    """«día anterior 100, +20 %»: la cifra de referencia y el cambio (sin cambio si era 0)."""
    if referencia is None:
        return f"{nombre} sin datos"
    cifra = (
        numero(referencia)
        if referencia == int(referencia)
        else f"{referencia:.1f}".replace(".", ",")
    )
    texto = f"{nombre} {cifra}"
    if referencia == 0:
        return texto
    pct = round(100 * (actual - referencia) / referencia)
    return f"{texto}, {'+' if pct > 0 else ''}{pct} %"


# --- Visitas (base de GoatCounter, solo lectura) ----------------------------------------------
@dataclass
class Visitas:
    visitas: int = 0
    visitantes: int = 0
    paginas: list[tuple[str, int]] = field(default_factory=list)
    procedencias: list[tuple[str, int]] = field(default_factory=list)
    paises: list[tuple[str, int]] = field(default_factory=list)
    movil: int = 0
    ordenador: int = 0
    # Tráfico automático apartado: sesiones y, por huella, cuántas.
    automaticas: int = 0
    huellas: list[tuple[str, int]] = field(default_factory=list)


@dataclass(frozen=True)
class Sesion:
    """Una sesión de GoatCounter en un día: sus páginas vistas y los datos de su primera."""

    clave: Any
    paginas: int
    ref: str
    esquema: str
    lugar: str
    sistema: str
    navegador: str
    ancho: int | None
    # Primera visita del navegador al sitio (GoatCounter: first_visit).
    primera: bool = True
    # Las páginas vistas en 60 s, como mucho, y la pausa mediana entre dos seguidas (en s).
    en_un_minuto: int = 1
    pausa_mediana: float | None = None
    # La versión del sistema («18.7»), y la primera página de la sesión con su momento.
    version_sistema: str = ""
    ruta: str = ""
    momento: datetime | None = None

    @property
    def movil(self) -> bool:
        return self.sistema in MOVILES or (self.ancho is not None and 0 < self.ancho < ANCHO_MOVIL)

    @property
    def huella(self) -> tuple[str, str, str, str]:
        return (self.lugar.split("-", 1)[0], self.sistema, self.navegador, str(self.ancho or ""))

    @property
    def rafaga(self) -> bool:
        """Muchas páginas a segundos unas de otras: no las lee una persona (docstring)."""
        return (
            self.en_un_minuto >= UMBRAL_RAFAGA
            and self.pausa_mediana is not None
            and self.pausa_mediana <= PAUSA_RAFAGA_S
        )

    @property
    def suelta(self) -> bool:
        """De ordenador, de primera visita, una sola página y sin referente: lo que deja un robot
        que entra a una página y se va."""
        return self.de_paso and not self.movil

    @property
    def de_paso(self) -> bool:
        """De primera visita, una sola página y sin referente, desde un ordenador o un móvil."""
        return self.paginas == 1 and not self.ref and self.primera


def abrir_goatcounter(ruta: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{ruta.resolve().as_uri()}?mode=ro", uri=True)


def _navegadores(conexion: sqlite3.Connection) -> dict[int, str]:
    """{browser_id: «Chrome 156»} (nombre y versión mayor), si la base tiene la tabla."""
    try:
        filas = conexion.execute("select browser_id, name, version from browsers").fetchall()
    except sqlite3.Error:
        return {}
    return {int(i): f"{n or ''} {str(v or '').split('.')[0]}".strip() for i, n, v in filas}


def sesiones_del_dia(conexion: sqlite3.Connection, dia: date) -> list[Sesion]:
    """Las sesiones del día de Madrid, con los datos de su primera página."""
    inicio, fin = limites_del_dia(dia)
    rango = (_sql_utc(inicio), _sql_utc(fin))
    paginas = dict(
        conexion.execute(
            "select session, count(*) from hits where created_at >= ? and created_at < ?"
            " group by session",
            rango,
        ).fetchall()
    )
    navegadores = _navegadores(conexion)
    ritmos = _ritmos(conexion, rango)
    sesiones = []
    for (
        clave, ref, esquema, lugar, sistema, ancho, navegador, primera, version, ruta, creado
    ) in conexion.execute(
        "select h.session, r.ref, r.ref_scheme, h.location, coalesce(s.name, ''), h.width,"
        " h.browser_id, h.first_visit, coalesce(s.version, ''), coalesce(p.path, ''),"
        " h.created_at from hits h join refs r using (ref_id)"
        " left join systems s using (system_id) left join paths p using (path_id)"
        " where h.hit_id in (select min(hit_id) from hits"
        "   where created_at >= ? and created_at < ? group by session)",
        rango,
    ):  # fmt: skip
        en_un_minuto, pausa_mediana = ritmos.get(clave, (1, None))
        sesiones.append(
            Sesion(
                clave,
                int(paginas.get(clave, 1)),
                str(ref or ""),
                str(esquema or ""),
                str(lugar or ""),
                str(sistema or ""),
                navegadores.get(int(navegador or 0), ""),
                None if ancho is None else int(ancho),
                primera is None or bool(primera),
                en_un_minuto,
                pausa_mediana,
                str(version or ""),
                str(ruta or ""),
                _instante(str(creado).replace(" ", "T")),
            )
        )
    return sesiones


def _ritmos(
    conexion: sqlite3.Connection, rango: tuple[str, str]
) -> dict[Any, tuple[int, float | None]]:
    """{sesión: (páginas en 60 s como mucho, pausa mediana entre dos seguidas en s)} del día."""
    momentos: dict[Any, list[datetime]] = {}
    for clave, creado in conexion.execute(
        "select session, created_at from hits where created_at >= ? and created_at < ?"
        " order by created_at, hit_id",
        rango,
    ):
        instante = _instante(str(creado).replace(" ", "T"))
        if instante is not None:
            momentos.setdefault(clave, []).append(instante)
    ritmos: dict[Any, tuple[int, float | None]] = {}
    for clave, lista in momentos.items():
        pausas = [(b - a).total_seconds() for a, b in itertools.pairwise(lista)]
        inicio, maximo = 0, 1
        for n, momento in enumerate(lista):
            while (momento - lista[inicio]).total_seconds() > VENTANA_RAFAGA_S:
                inicio += 1
            maximo = max(maximo, n - inicio + 1)
        ritmos[clave] = (maximo, statistics.median(pausas) if pausas else None)
    return ritmos


def huellas_automaticas(sesiones: Iterable[Sesion]) -> dict[tuple[str, str, str, str], int]:
    """Cuántas sesiones tiene cada huella de tráfico automático en el día (docstring del módulo)."""
    huellas = Counter(s.huella for s in sesiones if s.paginas == 1 and not s.ref and not s.movil)
    return {h: n for h, n in huellas.items() if n >= UMBRAL_AUTOMATICO}


def _nombre_navegador(navegador: str) -> str:
    """«Chrome» de «Chrome 148»: el robot cambia de versión entre visitas."""
    return navegador.rsplit(" ", 1)[0] if navegador[-1:].isdigit() else navegador


def _de_ancho_suelto(sesiones: list[Sesion]) -> list[Sesion]:
    """Las sesiones sueltas cuyo ancho no tiene ninguna sesión del día que no sea suelta."""
    corrientes = {s.ancho for s in sesiones if not s.suelta}
    return [s for s in sesiones if s.suelta and s.ancho and s.ancho not in corrientes]


def de_la_semana(sesiones: list[Sesion], anteriores: Sequence[list[Sesion]]) -> list[Sesion]:
    """Las sesiones de ancho suelto del día de las combinaciones de sistema y versión que juntan
    `UMBRAL_SEMANA` o más con las de los días `anteriores` (el robot despacio, docstring)."""
    hoy = _de_ancho_suelto(sesiones)
    semana = Counter((s.sistema, s.navegador) for s in hoy)
    for dia in anteriores:
        semana.update((s.sistema, s.navegador) for s in _de_ancho_suelto(dia))
    robot = {c for c, n in semana.items() if n >= UMBRAL_SEMANA}
    de_otras = {s.ancho for s in sesiones if (s.sistema, s.navegador) not in robot}
    return [s for s in hoy if (s.sistema, s.navegador) in robot and s.ancho not in de_otras]


def anchos_sueltos(
    sesiones: list[Sesion], anteriores: Sequence[list[Sesion]] = ()
) -> dict[str, list[Sesion]]:
    """{navegador: sesiones} del tráfico automático de ancho cambiante (docstring del módulo): las
    sesiones sueltas cuyo ancho no tiene ninguna sesión del día que no sea suelta, por nombre del
    navegador, de los que juntan `UMBRAL_ANCHOS_SUELTOS` o más; y, con los días `anteriores` de la
    semana, las de las combinaciones que la juntan en la semana."""
    sueltas = _de_ancho_suelto(sesiones)
    # Una persona sola con un ancho que nadie más tiene ese día no se aparta: solo las de un sistema
    # y una versión del navegador que se repiten (el robot va cambiando entre seis; una persona con
    # Chrome 155 en Windows a 2560 px, el 25 de noviembre de 2026, salía con ellas).
    combinaciones = Counter((s.sistema, s.navegador) for s in sueltas)
    repetidas = {c for c, n in combinaciones.items() if n >= MIN_COMBINACION}
    # Un ancho que tiene alguna sesión de otro sistema o de otra versión es corriente (1920 px de
    # una persona con Chrome 150 en Windows, aunque ese día el robot use Chrome 150 en Windows).
    de_otras = {s.ancho for s in sesiones if (s.sistema, s.navegador) not in repetidas}
    grupos: dict[str, list[Sesion]] = {}
    for s in sueltas:
        if (s.sistema, s.navegador) in repetidas and s.ancho not in de_otras:
            grupos.setdefault(_nombre_navegador(s.navegador), []).append(s)
    resultado = {n: lista for n, lista in grupos.items() if len(lista) >= UMBRAL_ANCHOS_SUELTOS}
    ya = {id(s) for lista in resultado.values() for s in lista}
    for s in de_la_semana(sesiones, anteriores):
        if id(s) not in ya:
            resultado.setdefault(_nombre_navegador(s.navegador), []).append(s)
    return resultado


def _version_mayor(texto: str) -> int | None:
    """La versión mayor de «Chrome 148» o de «18.7»; None si no la lleva."""
    ultima = texto.rsplit(" ", 1)[-1].split(".", 1)[0]
    return int(ultima) if ultima.isdigit() else None


def chrome_mas_nuevo(sesiones: Iterable[Sesion]) -> int | None:
    """La versión de Chrome más nueva de las personas: la mayor que tienen `MIN_SESIONES_VERSION`
    sesiones o más que no son de paso (varias páginas, con referente o de vuelta). Sin ninguna
    así, la mayor que se repite ese número de veces entre todas; si tampoco, None."""
    versiones: Counter[int] = Counter()
    todas: Counter[int] = Counter()
    for s in sesiones:
        if _nombre_navegador(s.navegador) != "Chrome":
            continue
        version = _version_mayor(s.navegador)
        if version is None:
            continue
        todas[version] += 1
        if not s.de_paso:
            versiones[version] += 1
    for recuento in (versiones, todas):
        vistas = [v for v, n in recuento.items() if n >= MIN_SESIONES_VERSION]
        if vistas:
            return max(vistas)
    return None


def navegador_imposible(sesion: Sesion, chrome_nuevo: int | None) -> bool:
    """El navegador de la sesión no puede ser el de ese sistema, o es de hace años (docstring):
    Safari con un número dos o más por encima del de su iOS (salvo el iOS 18.x que deja el agente
    desde iOS 26), o un Chrome `VERSIONES_DE_RETRASO` versiones por detrás del más nuevo."""
    nombre, version = _nombre_navegador(sesion.navegador), _version_mayor(sesion.navegador)
    if version is None:
        return False
    if nombre == "Safari" and sesion.sistema in SISTEMAS_DE_APPLE:
        sistema = _version_mayor(sesion.version_sistema)
        return sistema is not None and sistema < IOS_CONGELADO and version - sistema >= 2
    if nombre == "Chrome" and chrome_nuevo is not None:
        return chrome_nuevo - version >= VERSIONES_DE_RETRASO
    return False


def acompanantes(sesiones: Iterable[Sesion], automaticas: Iterable[Sesion]) -> list[Sesion]:
    """Las sesiones de paso (una página, sin referente, de primera visita; de ordenador o de
    móvil) que abren la misma página que una sesión automática a menos de `HORAS_MISMA_PAGINA`
    horas, o que otra de estas: el robot vuelve a cada ficha con otra identidad (docstring). No
    cuentan las portadas ni las páginas con más de `MAX_DE_PASO_PAGINA` sesiones de paso."""
    visitas_del_robot: dict[str, list[datetime]] = {}
    ya = set()
    for s in automaticas:
        ya.add(id(s))
        if s.ruta not in PORTADAS and s.momento is not None:
            visitas_del_robot.setdefault(s.ruta, []).append(s.momento)
    de_paso: dict[str, list[Sesion]] = {}
    for s in sesiones:
        if id(s) not in ya and s.de_paso and s.momento is not None and s.ruta in visitas_del_robot:
            de_paso.setdefault(s.ruta, []).append(s)
    margen = timedelta(hours=HORAS_MISMA_PAGINA)
    resultado: list[Sesion] = []
    for ruta, candidatas in de_paso.items():
        del_robot = visitas_del_robot[ruta]
        if len(candidatas) + len(del_robot) > MAX_DE_PASO_PAGINA:
            continue
        pendientes = sorted(candidatas, key=lambda s: s.momento or datetime.min)
        while True:
            cerca = [
                s for s in pendientes
                if s.momento is not None and any(abs(s.momento - m) <= margen for m in del_robot)
            ]  # fmt: skip
            if not cerca:
                break
            resultado += cerca
            del_robot = [*del_robot, *(s.momento for s in cerca if s.momento is not None)]
            vistas = {id(s) for s in cerca}
            pendientes = [s for s in pendientes if id(s) not in vistas]
    return resultado


def de_personas(
    sesiones: list[Sesion], anteriores: Sequence[list[Sesion]] = ()
) -> tuple[list[Sesion], dict[tuple[str, str, str, str], int]]:
    """Las sesiones sin las del tráfico automático, y lo apartado: por huella repetida y, con la
    huella («», «», navegador, ANCHO_CAMBIANTE), las de ancho cambiante (con los días
    `anteriores` de la semana, también las del robot despacio); con RAFAGA, las ráfagas; con
    IMPOSIBLE, las de un navegador que no puede ser el de su sistema; y con MISMA_PAGINA, las que
    abren la misma página que una de las anteriores a las pocas horas."""
    huellas = huellas_automaticas(sesiones)
    cambiantes = anchos_sueltos(sesiones, anteriores)
    fuera = {id(s) for lista in cambiantes.values() for s in lista}
    chrome_nuevo = chrome_mas_nuevo([*sesiones, *(s for dia in anteriores for s in dia)])
    quedan = []
    automaticas = []
    rafagas: Counter[str] = Counter()
    imposibles: Counter[str] = Counter()
    for s in sesiones:
        de_huella = s.huella in huellas and s.paginas == 1 and not s.ref and not s.movil
        if de_huella or id(s) in fuera:
            automaticas.append(s)
        elif s.rafaga:
            rafagas[_nombre_navegador(s.navegador)] += 1
            automaticas.append(s)
        elif s.de_paso and navegador_imposible(s, chrome_nuevo):
            imposibles[_nombre_navegador(s.navegador)] += 1
            automaticas.append(s)
        else:
            quedan.append(s)
    con_ellas = acompanantes(quedan, automaticas)
    de_la_misma = {id(s) for s in con_ellas}
    quedan = [s for s in quedan if id(s) not in de_la_misma]
    apartadas = dict(huellas)
    for navegador, lista in cambiantes.items():
        solo_aqui = sum(1 for s in lista if s.huella not in huellas)
        if solo_aqui:
            apartadas[("", "", navegador, ANCHO_CAMBIANTE)] = solo_aqui
    for navegador, n in rafagas.items():
        apartadas[("", "", navegador, RAFAGA)] = n
    for navegador, n in imposibles.items():
        apartadas[("", "", navegador, IMPOSIBLE)] = n
    for navegador, n in Counter(_nombre_navegador(s.navegador) for s in con_ellas).items():
        apartadas[("", "", navegador, MISMA_PAGINA)] = n
    return quedan, apartadas


def semana_anterior(conexion: sqlite3.Connection, dia: date) -> list[list[Sesion]]:
    """Las sesiones de los `DIAS_VENTANA` - 1 días anteriores a `dia`, para el robot despacio."""
    return [sesiones_del_dia(conexion, dia - timedelta(days=n)) for n in range(1, DIAS_VENTANA)]


def totales(conexion: sqlite3.Connection, dia: date) -> tuple[int, int]:
    """Páginas vistas y visitantes del día, sin el tráfico automático."""
    personas, _ = de_personas(sesiones_del_dia(conexion, dia), semana_anterior(conexion, dia))
    return sum(s.paginas for s in personas), len(personas)


def procedencia(ref: str, esquema: str) -> str:
    """El nombre de la procedencia de un referente de GoatCounter (`ref` sin esquema; esquema «g» =
    agrupado por GoatCounter, «c» = campaña)."""
    if not ref:
        return "Directo"
    if esquema == "c":
        return f"Campaña {ref}"
    if esquema == "g":
        # GoatCounter ya agrupa los conocidos con su nombre («Google», «LinkedIn»…).
        return ref
    servidor = ref.split("/", 1)[0].lower().removeprefix("www.")
    for patron, nombre in PROCEDENCIAS:
        if re.search(patron, servidor):
            return nombre
    return servidor


def nombre_pais(codigo: str, nombres: dict[str, str], ingles: str) -> str:
    if not codigo:
        return "Desconocido"
    return nombres.get(codigo) or PAISES_FUERA.get(codigo) or ingles or codigo


def nombres_paises() -> dict[str, str]:
    config = avisos_ntfy.configuracion()
    return {codigo: datos["es"] for codigo, datos in config["paises"].items()}


def visitas_del_dia(conexion: sqlite3.Connection, dia: date) -> Visitas:
    inicio, fin = limites_del_dia(dia)
    rango = (_sql_utc(inicio), _sql_utc(fin))
    resultado = Visitas()
    todas = sesiones_del_dia(conexion, dia)
    personas, huellas = de_personas(todas, semana_anterior(conexion, dia))
    claves = {s.clave for s in personas}
    resultado.visitas = sum(s.paginas for s in personas)
    resultado.visitantes = len(personas)
    resultado.automaticas = len(todas) - len(personas)
    ingles = dict(conexion.execute("select country, country_name from locations where region = ''"))
    nombres = nombres_paises()
    resultado.huellas = sorted(
        (
            (
                f"{h[2] or 'navegador desconocido'}, {h[3]}"
                if h[3] in (ANCHO_CAMBIANTE, RAFAGA, IMPOSIBLE, MISMA_PAGINA)
                else ", ".join(
                    (
                        nombre_pais(h[0], nombres, str(ingles.get(h[0], ""))),
                        h[1] or "sistema desconocido",
                        h[2] or "navegador desconocido",
                        f"{h[3]} px" if h[3] else "ancho desconocido",
                    )
                ),
                n,
            )
            for h, n in huellas.items()
        ),
        key=lambda x: (-x[1], x[0]),
    )
    vistas: Counter[str] = Counter()
    for sesion, camino in conexion.execute(
        "select h.session, p.path from hits h join paths p using (path_id)"
        " where h.created_at >= ? and h.created_at < ? and p.event = 0",
        rango,
    ):
        if sesion in claves:
            vistas[str(camino)] += 1
    resultado.paginas = sorted(vistas.items(), key=lambda x: (-x[1], x[0]))[:LIMITE]
    # Procedencia y país de cada visitante: los de su primera página del día.
    origenes: Counter[str] = Counter()
    paises: Counter[str] = Counter()
    for s in personas:
        origenes[procedencia(s.ref, s.esquema)] += 1
        codigo = s.lugar.split("-", 1)[0]
        paises[nombre_pais(codigo, nombres, str(ingles.get(codigo, "")))] += 1
        if s.movil:
            resultado.movil += 1
        else:
            resultado.ordenador += 1
    resultado.procedencias = origenes.most_common(LIMITE)
    resultado.paises = paises.most_common(LIMITE)
    return resultado


# --- Suscriptores de ntfy ---------------------------------------------------------------------
def leer_metricas(url: str = URL_METRICAS) -> dict[str, float]:
    with urllib.request.urlopen(url, timeout=10) as respuesta:
        texto = respuesta.read().decode("utf-8")
    valores: dict[str, float] = {}
    for linea in texto.splitlines():
        if linea.startswith("#") or " " not in linea:
            continue
        nombre, _, valor = linea.rpartition(" ")
        try:
            valores[nombre] = float(valor)
        except ValueError:
            continue
    return valores


def muestrear(datos: Path, ahora: datetime, metricas: Callable[[], dict[str, float]]) -> Documento:
    """Una muestra: suscriptores conectados y navegadores por canal; poda lo de más de 40 días."""
    valores = metricas()
    navegador = _leer_json(datos / NAVEGADOR).get("temas", {})
    muestra: Documento = {
        "momento": _iso(ahora),
        "suscriptores": int(valores.get("ntfy_subscribers_total", 0)),
        "temas": int(valores.get("ntfy_topics_total", 0)),
        "navegador": navegador if isinstance(navegador, dict) else {},
    }
    ruta = datos / MUESTRAS
    limite = ahora - timedelta(days=DIAS_MUESTRAS)
    lineas = []
    if ruta.exists():
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            try:
                anterior = json.loads(linea)
            except ValueError:
                continue
            momento = _instante(anterior.get("momento"))
            if momento is not None and momento >= limite:
                lineas.append(json.dumps(anterior, ensure_ascii=False))
    lineas.append(json.dumps(muestra, ensure_ascii=False))
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    os.replace(temporal, ruta)
    return muestra


def muestras(datos: Path) -> list[Documento]:
    ruta = datos / MUESTRAS
    if not ruta.exists():
        return []
    lista = []
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        try:
            lista.append(json.loads(linea))
        except ValueError:
            continue
    return lista


@dataclass
class Suscriptores:
    conectados: int | None = None
    maximo: int | None = None
    anterior: int | None = None
    navegador_total: int = 0
    navegador_temas: list[tuple[str, int]] = field(default_factory=list)


def suscriptores_del_dia(lista: Iterable[Documento], dia: date) -> Suscriptores:
    """Al cierre del día (última muestra), el máximo del día y el cierre del día anterior."""
    inicio, fin = limites_del_dia(dia)
    inicio_antes, _ = limites_del_dia(dia - timedelta(days=1))
    del_dia, del_anterior = [], []
    for m in lista:
        momento = _instante(m.get("momento"))
        if momento is None:
            continue
        if inicio <= momento < fin:
            del_dia.append(m)
        elif inicio_antes <= momento < inicio:
            del_anterior.append(m)
    resultado = Suscriptores()
    if del_dia:
        ultima = max(del_dia, key=lambda m: str(m["momento"]))
        resultado.conectados = int(ultima.get("suscriptores", 0))
        resultado.maximo = max(int(m.get("suscriptores", 0)) for m in del_dia)
        temas = {str(k): int(v) for k, v in (ultima.get("navegador") or {}).items()}
        resultado.navegador_total = sum(temas.values())
        resultado.navegador_temas = sorted(temas.items(), key=lambda t: (-t[1], t[0]))[:LIMITE]
    if del_anterior:
        ultima = max(del_anterior, key=lambda m: str(m["momento"]))
        resultado.anterior = int(ultima.get("suscriptores", 0))
    return resultado


# --- Incidentes nuevos y avisos enviados ------------------------------------------------------
def _titulo_es(datos: Documento, id_: str) -> str:
    """El titular en español con las autoridades escritas como en la web y en los avisos (la
    tabla, la traducción que viaja con la ficha o «una autoridad»: proceso/autoridades.py)."""
    titulo = str((datos.get("titulo") or {}).get("es") or id_)
    return autoridades.en_texto(titulo, "es", datos.get("autoridades"))


def titulos_publicados(carpeta: Path) -> dict[str, str]:
    """Los incidentes en la web con su titular en español."""
    titulos: dict[str, str] = {}
    mapa = carpeta / avisos_ntfy.FICHEROS_PUBLICADOS[0]
    if mapa.exists():
        for rasgo in json.loads(mapa.read_text(encoding="utf-8")).get("features", []):
            props = rasgo.get("properties") or {}
            id_ = str(rasgo.get("id") or props.get("id"))
            titulos[id_] = _titulo_es(props, id_)
    sin_punto = carpeta / avisos_ntfy.FICHEROS_PUBLICADOS[1]
    if sin_punto.exists():
        for inc in json.loads(sin_punto.read_text(encoding="utf-8")).get("incidentes", []):
            titulos[str(inc["id"])] = _titulo_es(inc, str(inc["id"]))
    return titulos


def anotar_publicados(
    datos: Path,
    titulos: dict[str, str],
    ahora: datetime,
    altas: Callable[[set[str]], dict[str, str]],
) -> Documento:
    """Cuándo apareció cada incidente en la web por primera vez. La primera vez, los que ya están
    toman la hora de su alta en la base (lo más parecido que hay)."""
    ruta = datos / PUBLICADOS
    anotados: Documento = _leer_json(ruta)
    nuevos = set(titulos) - set(anotados)
    if not anotados and nuevos:
        iniciales = altas(nuevos)
        for id_ in nuevos:
            anotados[id_] = {"desde": iniciales.get(id_), "titulo": titulos[id_]}
    else:
        for id_ in nuevos:
            anotados[id_] = {"desde": _iso(ahora), "titulo": titulos[id_]}
    for id_, titulo in titulos.items():
        anotados[id_]["titulo"] = titulo
    if nuevos or not ruta.exists():
        _escribir_json(ruta, anotados)
    return anotados


def altas_en_la_base(base: Path) -> Callable[[set[str]], dict[str, str]]:
    def altas(ids: set[str]) -> dict[str, str]:
        if not base.exists():
            return {}
        documentos = avisos_ntfy.documentos(base, ids)
        return {
            id_: str(((doc.get("control") or {}).get("alta") or {}).get("valor") or "")
            for id_, doc in documentos.items()
        }

    return altas


def rectificaciones_del_dia(base: Path, dia: date) -> list[tuple[str, str]]:
    """Las rectificaciones oficiales de la presencia del dron que decidió ese día el experto
    (recogida/rectificaciones.py), con su tipo: (incidente, no_acreditada | descartada |
    parcial). Leídas sin escribir en la base; vacío si no se puede leer."""
    if not base.exists():
        return []
    inicio, fin = limites_del_dia(dia)
    try:
        conexion = sqlite3.connect(f"{base.resolve().as_uri()}?mode=ro", uri=True)
        try:
            filas = conexion.execute(
                "SELECT documento FROM control_fichas WHERE clave LIKE 'rectificacion:%' "
                "AND fecha >= ? AND fecha < ? ORDER BY id",
                (_iso(inicio), _iso(fin)),
            ).fetchall()
        finally:
            conexion.close()
    except sqlite3.Error as error:
        registro.warning("rectificaciones sin leer: %s", error)
        return []
    resultado = []
    for (documento,) in filas:
        decision = json.loads(documento)
        if decision.get("tipo"):
            resultado.append((str(decision.get("incidente")), str(decision["tipo"])))
    return resultado


def nuevos_del_dia(anotados: Documento, dia: date) -> list[tuple[str, str]]:
    inicio, fin = limites_del_dia(dia)
    lista = []
    for id_, dato in anotados.items():
        momento = _instante((dato or {}).get("desde"))
        if momento is not None and inicio <= momento < fin:
            lista.append((momento, id_, str(dato.get("titulo"))))
    return [(id_, titulo) for _, id_, titulo in sorted(lista)]


def avisos_del_dia(ruta: Path, dia: date) -> tuple[int, int]:
    """Mensajes de aviso enviados ese día (uno por canal) y a cuántos incidentes."""
    if not ruta.exists():
        return 0, 0
    inicio, fin = limites_del_dia(dia)
    conexion = sqlite3.connect(f"{ruta.resolve().as_uri()}?mode=ro", uri=True)
    try:
        fila = conexion.execute(
            "select count(*), count(distinct id) from avisos"
            " where inicial = 0 and momento >= ? and momento < ?",
            (_iso(inicio), _iso(fin)),
        ).fetchone()
    finally:
        conexion.close()
    return int(fila[0]), int(fila[1])


# --- Estado del sistema -----------------------------------------------------------------------
def _ejecutar(orden: Sequence[str]) -> str:
    """La salida de la orden; si no se puede ejecutar (o tarda), vacía: el resumen sale igual."""
    try:
        salida = subprocess.run(
            list(orden), capture_output=True, text=True, timeout=60, check=False
        )
    except (OSError, subprocess.SubprocessError) as error:
        registro.warning("%s sin ejecutar: %s", orden[0], error)
        return ""
    return salida.stdout


def recogidas_del_dia(dia: date, ejecutar: Ejecutar = _ejecutar) -> tuple[int, int, int]:
    """Recogidas del día: correctas (código 0), con avisos (2, publican igual) y fallidas."""
    inicio, fin = limites_del_dia(dia)
    texto = ejecutar(
        [
            "journalctl", "-u", UNIDAD_RECOGIDA, "--since", f"@{int(inicio.timestamp())}",
            "--until", f"@{int(fin.timestamp())}", "-o", "cat", "--no-pager",
        ]
    )  # fmt: skip
    return contar_recogidas(texto.splitlines())


def diario_del_dia(dia: date, ejecutar: Ejecutar = _ejecutar) -> list[str]:
    inicio, fin = limites_del_dia(dia)
    return ejecutar(
        [
            "journalctl", "-u", UNIDAD_RECOGIDA, "--since", f"@{int(inicio.timestamp())}",
            "--until", f"@{int(fin.timestamp())}", "-o", "cat", "--no-pager",
        ]
    ).splitlines()  # fmt: skip


def contar_recogidas(lineas: Iterable[str]) -> tuple[int, int, int]:
    correctas = con_avisos = fallidas = 0
    for linea in lineas:
        if f"{UNIDAD_RECOGIDA}: Deactivated successfully" in linea:
            correctas += 1
        elif m := re.search(
            rf"{re.escape(UNIDAD_RECOGIDA)}: Main process exited, .*status=(\d+)", linea
        ):
            if m[1] == "2":
                con_avisos += 1
            elif m[1] != "0":
                fallidas += 1
        elif f"{UNIDAD_RECOGIDA}: Failed with result 'timeout'" in linea:
            fallidas += 1
    return correctas, con_avisos, fallidas


def reintentos_del_dia(dia: date, ejecutar: Ejecutar = _ejecutar) -> dict[str, int]:
    """Reintentos que systemd hizo solo ese día, por unidad (servidor/reintentos.sh)."""
    inicio, fin = limites_del_dia(dia)
    texto = ejecutar(
        [
            "journalctl", "-u", "eodi-*", "-u", "goatcounter.service", "-u", "ntfy.service",
            "-u", "caddy.service", "--since", f"@{int(inicio.timestamp())}",
            "--until", f"@{int(fin.timestamp())}", "-o", "cat", "--no-pager",
        ]
    )  # fmt: skip
    return contar_reintentos(texto.splitlines())


def contar_reintentos(lineas: Iterable[str]) -> dict[str, int]:
    cuenta: dict[str, int] = {}
    for linea in lineas:
        if m := re.search(r"([\w.@-]+)\.service: Scheduled restart job", linea):
            cuenta[m[1]] = cuenta.get(m[1], 0) + 1
    return dict(sorted(cuenta.items()))


def candidatos_del_dia(lineas: Iterable[str]) -> tuple[int, int]:
    """Candidatos que el extractor apartó por un fallo propio y los que retiró, en el diario."""
    apartados = retirados = 0
    for linea in lineas:
        if re.search(r"candidato \S+ apartado en esta recogida", linea):
            apartados += 1
        elif re.search(r"candidato \S+ retirado:", linea):
            retirados += 1
    return apartados, retirados


FALLO_OFICIAL = re.compile(r"oficiales: fuente (\S+) (?:en pausa hasta|falló: )")
SEGUIDAS_OFICIAL = re.compile(r"(?:falló |\()(\d+) recogidas seguidas")
# Desde cuántas recogidas seguidas fallando sale una fuente oficial en el resumen.
FALLOS_RESUMEN = 2


def oficiales_en_pausa_del_dia(lineas: Iterable[str]) -> dict[str, int]:
    """Las fuentes oficiales que ese día fallaron en recogidas seguidas o estuvieron en pausa
    (recogida/oficiales.py), con el mayor número de recogidas seguidas fallidas que dice el diario
    de la recogida (0 si la línea no lo dice, las de antes del 26 de octubre de 2026)."""
    fuentes: dict[str, int] = {}
    for linea in lineas:
        if not (fuente := FALLO_OFICIAL.search(linea)):
            continue
        seguidas = SEGUIDAS_OFICIAL.search(linea)
        numero = int(seguidas[1]) if seguidas else 0
        if numero >= FALLOS_RESUMEN or "en pausa" in linea:
            fuentes[fuente[1]] = max(fuentes.get(fuente[1], 0), numero)
    return dict(sorted(fuentes.items()))


def resueltos_del_dia(vigilancia_json: Path, dia: date) -> list[tuple[str, bool]]:
    """Lo que la vigilancia vio y se fue ese día (recogida/vigilancia.py, `resueltos`): la frase y
    si llegó a abrir incidencia."""
    inicio, fin = limites_del_dia(dia)
    resueltos = []
    for r in _leer_json(vigilancia_json).get("resueltos", []):
        hasta = _instante(r.get("hasta")) if isinstance(r, dict) else None
        if hasta is not None and inicio <= hasta < fin:
            resueltos.append((str(r.get("frase") or r.get("id")), bool(r.get("incidencia"))))
    return resueltos


# Clase de cada corrección del control de las fichas, por cómo empieza su motivo.
CLASES_CONTROL = (
    ("lugar", "lugar"), ("drones", "drones"), ("presencia", "presencia"),
    ("cierre", "cierre"), ("duración", "duración del cierre"), ("hora", "hora"),
    ("día", "día"), ("estado", "estado"),
)  # fmt: skip


def control_del_dia(control_json: Path, dia: date) -> Documento | None:
    """Lo que hizo ese día el control de las fichas (recogida/control_fichas.py): las fichas que
    corrigió y por qué, los duplicados que unió, las que retuvo y lo que gastó. None si no hay
    registro."""
    datos = _leer_json(control_json)
    if not datos:
        return None
    inicio, fin = limites_del_dia(dia)
    corregidas: dict[str, list[str]] = {}
    unidos: list[str] = []
    retenidas: set[str] = set()
    liberadas: set[str] = set()
    gasto = 0.0
    pasadas = errores = 0
    for pasada in datos.get("pasadas", []):
        momento = _instante(pasada.get("fecha"))
        if momento is None or not inicio <= momento < fin:
            continue
        pasadas += 1
        for id_, motivos in (pasada.get("corregidos") or {}).items():
            corregidas.setdefault(id_, []).extend(str(m) for m in motivos)
        unidos += [str(u) for u in pasada.get("unidos") or []]
        retenidas |= set(pasada.get("retenidos") or {})
        liberadas |= set(pasada.get("liberados") or {})
        gasto += float(pasada.get("gasto") or 0)
        errores += 1 if pasada.get("parada") == "error" else 0
    clases: dict[str, int] = {}
    for motivos in corregidas.values():
        partes = {p.strip() for m in motivos for p in m.split(";")}
        for nombre, prefijo in CLASES_CONTROL:
            if any(p.startswith(prefijo) for p in partes):
                clases[nombre] = clases.get(nombre, 0) + 1
    return {
        "pasadas": pasadas, "corregidas": corregidas, "clases": clases, "unidos": unidos,
        "retenidas": sorted(retenidas), "liberadas": sorted(liberadas), "gasto": gasto,
        "errores": errores, "fallos_seguidos": int(datos.get("fallos_seguidos") or 0),
        "modelos": (datos.get("modelos") or {}).get(dia.isoformat()),
        "experto": (datos.get("experto") or {}).get(dia.isoformat()),
        "api": (datos.get("api") or {}).get(dia.isoformat()),
        "criticos_esperando": list(datos.get("criticos_esperando") or []),
        "auditoria": (datos.get("auditoria") or {}).get("dias") or {},
        "cerrojo": {
            "modo": (datos.get("cerrojo") or {}).get("modo"),
            "retenidos": ((datos.get("cerrojo") or {}).get("dias") or {}).get(dia.isoformat(), []),
            "guardados_fallidos": ((datos.get("cerrojo") or {}).get("guardados_fallidos")
                                   or {}).get(dia.isoformat(), []),
            "version_anterior": ((datos.get("cerrojo") or {}).get("version_anterior_dias")
                                 or {}).get(dia.isoformat(), []),
        },
        "entrada": (datos.get("entrada") or {}).get(dia.isoformat()),
        "atascadas": atascadas(datos),
    }  # fmt: skip


# Horas de retención a partir de las que una ficha va en una línea propia del resumen: después de
# la salida automática (recogida/control_fichas.SALIDA_RETROSPECTIVA), nada debería llegar aquí.
HORAS_ATASCADA = 24


def atascadas(datos: Documento) -> list[tuple[str, int, str]]:
    """Las fichas que el control retiene desde hace más de HORAS_ATASCADA en el último registro
    (`retenidos` de control.json: desde cuándo y por qué): (id, horas, motivo), la más antigua
    primero (EODI-2026-00765, retenida del 6 al 9 de noviembre de 2026 sin que el resumen lo
    dijera más que con su identificador)."""
    generado = _instante(datos.get("generado"))
    if generado is None:
        return []
    filas = []
    for id_, retenido in (datos.get("retenidos") or {}).items():
        desde = _instante((retenido or {}).get("desde")) if isinstance(retenido, dict) else None
        if desde is None:
            continue
        horas = int((generado - desde).total_seconds() // 3600)
        if horas >= HORAS_ATASCADA:
            filas.append((str(id_), horas, str(retenido.get("motivo") or "sin motivo")))
    return sorted(filas, key=lambda f: (-f[1], f[0]))


def lineas_control(control: Documento | None) -> list[str]:
    """Las líneas del control de las fichas en la sección SISTEMA."""
    if control is None:
        return ["  Control de fichas: sin registro"]
    if not control["pasadas"]:
        return ["  Control de fichas: no pasó ese día"]
    clases = ", ".join(f"{k} {v}" for k, v in control["clases"].items())
    lineas = [
        f"  Control de fichas: {len(control['corregidas'])} fichas corregidas"
        + (f" ({clases})" if clases else "")
        + f", {len(control['unidos'])} duplicados unidos, {len(control['retenidas'])} retenidas"
        + f", gasto {control['gasto']:.4f} USD".replace(".", ",")
    ]
    lineas += [f"  - unido {u}" for u in control["unidos"][:LIMITE]]
    for id_, motivos in list(control["corregidas"].items())[:LIMITE]:
        lineas.append(f"  - {id_}: {'; '.join(dict.fromkeys(motivos))[:160]}")
    if control["retenidas"]:
        lineas.append(f"  Retenidas por el control: {', '.join(control['retenidas'][:LIMITE])}")
    for id_, horas, motivo in control.get("atascadas") or []:
        lineas.append(f"  Retenida más de {HORAS_ATASCADA} h: {id_}, {horas} h ({motivo[:160]})")
    if control["errores"]:
        lineas.append(f"  El control falló en {control['errores']} pasadas")
    lineas += lineas_auditoria(control.get("auditoria") or {})
    lineas += lineas_cerrojo(control.get("cerrojo"))
    lineas += lineas_entrada(control.get("entrada"))
    return (
        lineas
        + lineas_api(control.get("api"))
        + lineas_modelos(control.get("modelos"))
        + lineas_experto(control)
    )


def lineas_entrada(dia: Documento | None) -> list[str]:
    """La medida de las fichas nuevas a las 24 horas (recogida/entrada.py): las publicadas ese día
    tras el filtro de entrada y las que tenían un error al medirlas. Si aún no están todas medidas
    (se miden 24 horas después de publicarse), cuántas sí."""
    dia = dia or {}
    nuevas, medidas = list(dia.get("nuevas") or []), list(dia.get("medidas") or [])
    con_error = list(dia.get("con_error") or [])
    linea = f"  Fichas nuevas de ayer: {len(nuevas)}; con error a las 24 h: {len(con_error)}"
    if con_error:
        linea += f" ({', '.join(con_error[:LIMITE])})"
    if len(medidas) < len(nuevas):
        linea += f"; medidas {len(medidas)} de {len(nuevas)}"
    return [linea]


def lineas_auditoria(dias: Documento) -> list[str]:
    """La auditoría de las fichas (proceso/auditoria_fichas.py): los recuentos del último día
    con lo que cambian respecto al anterior."""
    if not dias:
        return []
    orden = sorted(dias)
    hoy = dias[orden[-1]]
    ayer = dias[orden[-2]] if len(orden) > 1 else {}

    def cambio(clave: str) -> str:
        if clave not in ayer:
            return ""
        diferencia = int(hoy[clave]) - int(ayer[clave])
        return f" ({diferencia:+d})" if diferencia else ""

    return ["  Auditoría de fichas: " + ", ".join(f"{c} {hoy[c]}{cambio(c)}" for c in sorted(hoy))]


def lineas_cerrojo(cerrojo: Documento | None) -> list[str]:
    """Lo que el cerrojo de lo decidido retuvo ese día, o habría retenido (proceso/protegido.py)."""
    if not cerrojo or not cerrojo.get("modo"):
        return []
    retenidos = list(cerrojo.get("retenidos") or [])
    nota = " (en observación)" if cerrojo["modo"] == "observar" else ""
    lineas = [f"  Cambios retenidos: {len(retenidos)}{nota}"]
    lineas += [f"  - {r}" for r in retenidos[:LIMITE]]
    fallidos = list(cerrojo.get("guardados_fallidos") or [])
    lineas.append(f"  Guardados fallidos de fichas publicadas: {len(fallidos)}")
    lineas += [f"  - {f}" for f in fallidos[:LIMITE]]
    # La red de la publicación (exportacion/puerta.py).
    anteriores = list(cerrojo.get("version_anterior") or [])
    lineas.append(f"  Fichas publicadas en su versión anterior: {len(anteriores)}")
    lineas += [f"  - {f}" for f in anteriores[:LIMITE]]
    return lineas


def lineas_api(api: Documento | None) -> list[str]:
    """Lo gastado en la API ese día (UTC, todas las llamadas) y en el mes hasta entonces, frente al
    tope mensual (modelo/coste.py)."""
    if not api:
        return ["  Gasto de la API: sin registro"]
    tope = float(api["tope"])
    parte = f" ({float(api['mes']) / tope:.0%})" if tope else ""
    return [
        f"  Gasto de la API: {float(api['dia']):.2f} USD ese día; en el mes, "
        f"{float(api['mes']):.2f} de {tope:.2f} USD{parte}".replace(".", ",")
    ]


def lineas_experto(control: Documento) -> list[str]:
    """El gasto del experto ese día (UTC) en su tope normal y en la reserva crítica, y los casos
    críticos que esperan ahora al experto (se reintentan en cada recogida)."""
    lineas = []
    experto = control.get("experto")
    if experto:
        lineas.append(
            "  Experto: tope normal "
            + f"{float(experto['normal']):.4f} de {float(experto['limite']):.2f} USD; reserva "
            f"crítica {float(experto['reserva']):.4f} de {float(experto['reserva_limite']):.2f} "
            "USD".replace(".", ",")
        )
    esperando = control.get("criticos_esperando") or []
    if esperando:
        lineas.append(
            f"  Casos críticos esperando al experto: {len(esperando)} (se reintentan en cada "
            "recogida)"
        )
        lineas += [f"  - {c['clave'][:120]} desde {c['desde']}" for c in esperando[:LIMITE]]
    return lineas


# Los papeles de los modelos (docs/modelos.md), en el orden en que se cuentan.
PAPELES = (("base", "modelo base"), ("experto", "modelo experto"), ("anterior", "modelo anterior"))


def lineas_modelos(modelos: Documento | None) -> list[str]:
    """Las llamadas de cada modelo ese día, cuántas se escalaron al experto y lo que costó cada
    uno (todas las llamadas del observatorio, no solo las del control)."""
    if modelos is None:
        return ["  Modelos: sin registro"]
    if not modelos:
        return ["  Modelos: ninguna llamada"]
    partes = []
    for clave, nombre in PAPELES:
        cuenta = modelos.get(clave)
        if not cuenta:
            continue
        texto = f"{nombre} {numero(int(cuenta['llamadas']))} llamadas"
        if clave == "experto":
            texto += f" ({numero(int(cuenta['escaladas']))} escaladas)"
        texto += f", {cuenta['coste']:.4f} USD".replace(".", ",")
        partes.append(texto)
    total = sum(float(c.get("coste") or 0) for c in modelos.values())
    return [f"  Modelos: {'; '.join(partes)}; total " + f"{total:.4f} USD".replace(".", ",")]


def guardian_del_dia(ruta: Path, dia: date) -> Documento:
    """Lo que hizo ese día el guardián del sistema: reparaciones (hora, frase, si salió bien) y
    arranques del servidor (los suyos de último recurso, los de fuera y los manuales)."""
    estado = _leer_json(ruta)
    if not estado:
        return {"sin_registro": True, "reparaciones": [], "arranques": []}
    inicio, fin = limites_del_dia(dia)

    def del_dia(texto: Any) -> datetime | None:
        momento = _instante(texto)
        return momento if momento is not None and inicio <= momento < fin else None

    reparaciones = [
        (m, str(r.get("frase")), bool(r.get("correcto")))
        for r in estado.get("reparaciones", [])
        if isinstance(r, dict) and (m := del_dia(r.get("hora")))
    ]
    arranques = [m for a in estado.get("arranques", []) if (m := del_dia(a))]
    return {"sin_registro": False, "reparaciones": reparaciones, "arranques": arranques}


def lineas_guardian(guardian: Documento | None) -> list[str]:
    """Las líneas del guardián del sistema en la sección SISTEMA (horas de Madrid)."""
    if guardian is None:
        return []
    if guardian["sin_registro"]:
        return ["  Guardián del sistema: sin registro"]
    reparaciones, arranques = guardian["reparaciones"], guardian["arranques"]
    malas = sum(1 for _, _, correcto in reparaciones if not correcto)
    lineas = [
        f"  Guardián del sistema: {len(reparaciones)} reparaciones"
        + (f" ({malas} sin conseguirlo)" if malas else "")
    ]
    for momento, frase, correcto in reparaciones[:LIMITE]:
        hora = momento.astimezone(MADRID).strftime("%H:%M")
        lineas.append(f"  - {hora} {'' if correcto else 'SIN ARREGLAR: '}{frase[:160]}")
    if arranques:
        horas = ", ".join(m.astimezone(MADRID).strftime("%H:%M") for m in arranques)
        lineas.append(f"  Arranques del servidor: {len(arranques)} ({horas})")
    return lineas


def problemas_abiertos(url: str = URL_SALUD) -> list[str] | None:
    """Los problemas abiertos de la vigilancia (salud.json), o None si no se puede leer."""
    try:
        with urllib.request.urlopen(url, timeout=15) as respuesta:
            salud = json.loads(respuesta.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    return [str(p.get("frase") or p.get("id")) for p in salud.get("problemas", [])]


# --- El resumen -------------------------------------------------------------------------------
@dataclass
class Datos:
    dia: date
    visitas: Visitas | None
    anterior: tuple[int, int] | None
    media7: tuple[float, float] | None
    suscriptores: Suscriptores
    nuevos: list[tuple[str, str]]
    avisos: tuple[int, int]
    recogidas: tuple[int, int, int]
    problemas: list[str] | None
    # Lo que se arregló solo ese día: reintentos de systemd por unidad, lo que la vigilancia vio y
    # se fue (frase, si abrió incidencia) y los candidatos apartados y retirados por el extractor.
    reintentos: dict[str, int] = field(default_factory=dict)
    resueltos: list[tuple[str, bool]] = field(default_factory=list)
    candidatos: tuple[int, int] = (0, 0)
    # Lo que hizo el control de las fichas ese día (control_del_dia).
    control: Documento | None = None
    # Lo que hizo ese día el guardián del sistema (guardian_del_dia).
    guardian: Documento | None = None
    # Las rectificaciones oficiales de la presencia decididas ese día (rectificaciones_del_dia).
    rectificaciones: list[tuple[str, str]] = field(default_factory=list)
    # Las fuentes oficiales que fallaron en recogidas seguidas o estuvieron en pausa ese día, con
    # cuántas seguidas (oficiales_en_pausa_del_dia).
    oficiales_en_pausa: dict[str, int] = field(default_factory=dict)
    # La espera media de la web antes de avisar, en minutos (avisos_ntfy.espera_del_dia).
    espera_web: float | None = None
    # Lo que ocupa en disco la base de GoatCounter (con su diario WAL), en bytes.
    base_visitas: int | None = None


DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
    "octubre", "noviembre", "diciembre",
)  # fmt: skip


def fecha_larga(dia: date) -> str:
    return f"{DIAS_SEMANA[dia.weekday()]} {dia.day} de {MESES[dia.month - 1]} de {dia.year}"


def _lista(elementos: Sequence[tuple[str, int]], vacia: str) -> list[str]:
    if not elementos:
        return [f"  {vacia}"]
    return [f"  {i}. {nombre}: {numero(n)}" for i, (nombre, n) in enumerate(elementos, 1)]


def texto_resumen(d: Datos) -> str:
    """El cuerpo del aviso, en texto plano (sin emoticonos ni Markdown)."""
    lineas = [f"Datos del {fecha_larga(d.dia)} (hora de Madrid).", ""]
    v = d.visitas
    if v is None:
        lineas += ["VISITAS", "  No se pudo leer el contador de visitas.", ""]
    else:
        antes, media = d.anterior, d.media7
        lineas += [
            "VISITAS",
            f"  Visitas: {numero(v.visitas)} ("
            + comparacion("día anterior", v.visitas, antes[0] if antes else None)
            + "; "
            + comparacion("media de 7 días", v.visitas, media[0] if media else None)
            + ")",
            f"  Visitantes únicos: {numero(v.visitantes)} ("
            + comparacion("día anterior", v.visitantes, antes[1] if antes else None)
            + "; "
            + comparacion("media de 7 días", v.visitantes, media[1] if media else None)
            + ")",
            *(
                [
                    f"  Tráfico automático apartado: {numero(v.automaticas)} sesiones de una"
                    " página, sin referente y con la misma huella o con un ancho distinto en cada"
                    " visita, o con muchas páginas a segundos unas de otras (no cuentan en"
                    " ninguna cifra)",
                    *(f"    {huella}: {numero(n)}" for huella, n in v.huellas),
                ]
                if v.automaticas
                else []
            ),
            "",
            "Páginas más vistas",
            *_lista(v.paginas, "ninguna"),
            "",
            "Procedencias",
            *_lista(v.procedencias, "ninguna"),
            "",
            "Países",
            *_lista(v.paises, "ninguno"),
            "",
        ]
        total = v.movil + v.ordenador
        if total:
            pct = round(100 * v.movil / total)
            lineas += [
                f"Dispositivos: móvil {pct} % ({numero(v.movil)}), ordenador {100 - pct} % "
                f"({numero(v.ordenador)})",
                "",
            ]
        else:
            lineas += ["Dispositivos: sin visitantes", ""]
    if d.base_visitas is not None:
        lineas += [f"Base de visitas: {numero(round(d.base_visitas / 1_000_000))} MB", ""]
    s = d.suscriptores
    lineas.append("AVISOS (ntfy)")
    if s.conectados is None:
        lineas.append("  Suscriptores: sin muestras ese día")
    else:
        diferencia = "sin dato del día anterior"
        if s.anterior is not None:
            delta = s.conectados - s.anterior
            diferencia = f"{'+' if delta > 0 else ''}{delta} respecto al día anterior"
        lineas.append(
            f"  Suscriptores conectados al cierre: {numero(s.conectados)} ({diferencia}; "
            f"máximo del día {numero(s.maximo or 0)})"
        )
        if s.navegador_temas:
            canales = ", ".join(f"{t} {n}" for t, n in s.navegador_temas)
            lineas.append(f"  Con notificaciones en el navegador: {s.navegador_total} ({canales})")
        else:
            lineas.append("  Con notificaciones en el navegador: ninguno")
    mensajes, incidentes = d.avisos
    espera_web = (
        "sin medidas" if d.espera_web is None else f"{d.espera_web:.1f} min".replace(".", ",")
    )
    lineas += [
        f"  Avisos enviados: {numero(mensajes)} mensajes de {numero(incidentes)} incidentes",
        f"  Avisos: {numero(incidentes)} enviados; espera media de la web {espera_web}",
        "",
        f"INCIDENTES NUEVOS PUBLICADOS: {len(d.nuevos)}",
    ]
    lineas += [f"  {id_}: {titulo}" for id_, titulo in d.nuevos[:LIMITE]]
    if len(d.nuevos) > LIMITE:
        lineas.append(f"  y {len(d.nuevos) - LIMITE} más")
    if d.rectificaciones:
        nombres = {"no_acreditada": "no acreditada", "descartada": "descartada",
                   "parcial": "corrección parcial"}  # fmt: skip
        lineas += ["", f"RECTIFICACIONES OFICIALES DE LA PRESENCIA: {len(d.rectificaciones)}"]
        lineas += [f"  {id_}: {nombres.get(t, t)}" for id_, t in d.rectificaciones[:LIMITE]]
    correctas, con_avisos, fallidas = d.recogidas
    lineas += [
        "",
        "SISTEMA",
        f"  Recogidas: {correctas + con_avisos} correctas ({con_avisos} con avisos), "
        f"{fallidas} fallidas",
    ]
    if d.reintentos:
        total = sum(d.reintentos.values())
        detalle = ", ".join(f"{u.removeprefix('eodi-')} {n}" for u, n in d.reintentos.items())
        lineas.append(f"  Reintentos automáticos: {total} ({detalle})")
    else:
        lineas.append("  Reintentos automáticos: ninguno")
    apartados, retirados = d.candidatos
    if apartados or retirados:
        lineas.append(
            f"  Candidatos apartados por un fallo propio: {apartados}; retirados tras 3 fallos: "
            f"{retirados}"
        )
    if d.oficiales_en_pausa:
        fuentes = [
            f"{id_} ({n} seguidas)" if n else id_
            for id_, n in sorted(d.oficiales_en_pausa.items(), key=lambda par: -par[1])
        ]
        lineas.append(
            "  Fuentes oficiales que fallan en recogidas seguidas (un intento breve desde 3): "
            f"{', '.join(fuentes[:LIMITE])}"
        )
    if d.resueltos:
        solos = [f for f, incidencia in d.resueltos if not incidencia]
        cerradas = [f for f, incidencia in d.resueltos if incidencia]
        lineas.append(f"  Se arreglaron solos, sin incidencia: {len(solos)}")
        lineas += [f"  - {f[:160]}" for f in solos[:LIMITE]]
        if cerradas:
            lineas.append(f"  Con incidencia, ya cerrada: {len(cerradas)}")
            lineas += [f"  - {f[:160]}" for f in cerradas[:LIMITE]]
    lineas += lineas_control(d.control)
    lineas += lineas_guardian(d.guardian)
    if d.problemas is None:
        lineas.append("  Vigilancia: no se pudo leer salud.json")
    elif d.problemas:
        lineas.append(f"  Vigilancia: {len(d.problemas)} problemas abiertos")
        lineas += [f"  - {p[:160]}" for p in d.problemas[:LIMITE]]
    else:
        lineas.append("  Vigilancia: ningún problema abierto")
    return "\n".join(lineas)


def mensaje(d: Datos, tema: str) -> Documento:
    return {
        "topic": tema,
        "title": TITULO,
        "message": texto_resumen(d),
        "priority": 3,
        "click": PANEL,
        "icon": avisos_ntfy.configuracion()["icono"],
    }


def reunir(
    dia: date,
    goatcounter: Path,
    datos: Path,
    publicacion: Path,
    base: Path,
    avisos: Path,
    ahora: datetime,
    ejecutar: Ejecutar = _ejecutar,
    salud: Callable[[], list[str] | None] = problemas_abiertos,
    secretos: Path | None = None,
    guardian: Path | None = None,
) -> Datos:
    """Todo lo que lleva el resumen del día; lo que no se puede leer sale como «no se pudo»."""
    visitas = anterior = media7 = None
    try:
        conexion = abrir_goatcounter(goatcounter)
        try:
            visitas = visitas_del_dia(conexion, dia)
            anterior = totales(conexion, dia - timedelta(days=1))
            semana = [totales(conexion, dia - timedelta(days=n)) for n in range(1, 8)]
            media7 = (
                sum(s[0] for s in semana) / 7,
                sum(s[1] for s in semana) / 7,
            )
        finally:
            conexion.close()
    except sqlite3.Error as error:
        registro.warning("visitas sin leer: %s", error)
    try:
        anotados = anotar_publicados(
            datos, titulos_publicados(publicacion), ahora, altas_en_la_base(base)
        )
    except (OSError, ValueError, sqlite3.Error) as error:
        registro.warning("incidentes publicados sin leer: %s", error)
        anotados = _leer_json(datos / PUBLICADOS)
    try:
        enviados = avisos_del_dia(avisos, dia)
    except sqlite3.Error as error:
        registro.warning("avisos enviados sin leer: %s", error)
        enviados = (0, 0)
    espera_web = avisos_ntfy.espera_del_dia(avisos, *limites_del_dia(dia))
    diario = diario_del_dia(dia, ejecutar)
    return Datos(
        dia=dia,
        visitas=visitas,
        anterior=anterior,
        media7=media7,
        suscriptores=suscriptores_del_dia(muestras(datos), dia),
        nuevos=nuevos_del_dia(anotados, dia),
        avisos=enviados,
        espera_web=espera_web,
        recogidas=recogidas_del_dia(dia, ejecutar),
        problemas=salud(),
        reintentos=reintentos_del_dia(dia, ejecutar),
        resueltos=resueltos_del_dia(secretos / VIGILANCIA, dia) if secretos else [],
        candidatos=candidatos_del_dia(diario),
        oficiales_en_pausa=oficiales_en_pausa_del_dia(diario),
        control=control_del_dia(secretos / CONTROL, dia) if secretos else None,
        guardian=guardian_del_dia(guardian, dia) if guardian else None,
        rectificaciones=rectificaciones_del_dia(base, dia),
        base_visitas=tamano_base(goatcounter),
    )


def tamano_base(goatcounter: Path) -> int | None:
    """Lo que ocupa la base de GoatCounter en disco, con su diario WAL; None si no se puede ver."""
    try:
        total = goatcounter.stat().st_size
    except OSError:
        return None
    wal = goatcounter.with_name(goatcounter.name + "-wal")
    return total + (wal.stat().st_size if wal.exists() else 0)


def enviar_con_reintentos(
    enviar: Enviar, cuerpo: Documento, dormir: Callable[[float], None] | None = None
) -> None:
    dormir = dormir or time.sleep
    espera = 2.0
    for intento in range(1, INTENTOS_ENVIO + 1):
        try:
            enviar(cuerpo)
            return
        except (urllib.error.URLError, OSError, ValueError):
            if intento == INTENTOS_ENVIO:
                raise
            dormir(espera)
            espera *= 2


# --- Copia de la base de visitas --------------------------------------------------------------
def instantanea(goatcounter: Path) -> bytes:
    """Copia coherente de la base de GoatCounter (API de copia de SQLite), comprimida.

    La base sin comprimir no pasa nunca entera por la memoria: se copia a un fichero temporal y
    se comprime de ese fichero a otro por bloques; solo vuelve, para subirla, la copia comprimida.
    Leerla entera de golpe llevó la unidad a su tope de memoria en cuanto la base pasó de unos
    130 MB (casi todo la tabla `bots` de GoatCounter), y el núcleo la mataba en cada pasada.
    """
    with tempfile.TemporaryDirectory() as carpeta:
        destino = Path(carpeta) / "copia.sqlite3"
        comprimida = Path(carpeta) / "copia.sqlite3.gz"
        origen = abrir_goatcounter(goatcounter)
        copia = sqlite3.connect(destino)
        try:
            origen.backup(copia)
        finally:
            copia.close()
            origen.close()
        with (
            destino.open("rb") as entrada,
            comprimida.open("wb") as bruto,
            gzip.GzipFile(
                filename="", mode="wb", fileobj=bruto, compresslevel=9, mtime=0
            ) as salida,
        ):
            shutil.copyfileobj(entrada, salida, BLOQUE_COPIA)
        return comprimida.read_bytes()


def destino_copia() -> Any:
    from almacen import copias, replica

    destino = replica.destino_archivo()
    return copias.Copias(destino, copias.Credenciales.cargar())


def copiar(goatcounter: Path, estado: Documento, ahora: datetime, cliente: Any) -> str:
    """Sube la copia si ha cambiado, y la primera de cada día; anota en `estado['copia']`."""
    anotado: Documento = estado.setdefault("copia", {})
    cuerpo = instantanea(goatcounter)
    huella = hashlib.sha256(cuerpo).hexdigest()
    hechos = []
    if anotado.get("sha256") != huella:
        cliente.subir(COPIA_ULTIMA, cuerpo)
        anotado["sha256"] = huella
        hechos.append("ultima")
    dia = ahora.date().isoformat()
    if anotado.get("diaria") != dia:
        clave = COPIA_DIARIA.format(dia=dia)
        if not cliente.existe(clave):
            cliente.subir(clave, cuerpo)
            hechos.append(f"diaria {dia}")
        anotado["diaria"] = dia
    anotado["ultima"] = _iso(ahora)
    anotado["tamano"] = len(cuerpo)
    return ", ".join(hechos) or "sin cambios"


def restaurar(cliente: Any, destino: Path, objeto: str = COPIA_ULTIMA) -> Documento:
    """Baja una copia (comprueba su huella), la descomprime en `destino` y comprueba la base."""
    cuerpo = cliente.bajar(objeto)
    destino.write_bytes(gzip.decompress(cuerpo))
    conexion = sqlite3.connect(destino)
    try:
        integra = conexion.execute("pragma integrity_check").fetchone()[0] == "ok"
        paginas = int(conexion.execute("select count(*) from hits").fetchone()[0])
    finally:
        conexion.close()
    if not integra:
        raise OSError(f"{objeto}: la base restaurada no pasa la comprobación de integridad")
    return {"objeto": objeto, "bytes": destino.stat().st_size, "paginas_vistas": paginas}


# --- La pasada de cada 5 minutos -------------------------------------------------------------
@dataclass
class Rutas:
    secretos: Path
    datos: Path
    goatcounter: Path
    publicacion: Path
    base: Path
    avisos: Path


def dia_pendiente(estado: Documento, ahora: datetime) -> date | None:
    """El día cuyo resumen toca enviar ahora (el anterior en Madrid), o None."""
    local = ahora.astimezone(MADRID)
    if local.time() < HORA_RESUMEN:
        return None
    dia = local.date() - timedelta(days=1)
    if (estado.get("resumen") or {}).get("dia") == dia.isoformat():
        return None
    return dia


def pasada(
    rutas: Rutas,
    ahora: datetime,
    enviar: Enviar | None,
    metricas: Callable[[], dict[str, float]] = leer_metricas,
    cliente_copia: Callable[[], Any] = destino_copia,
    ejecutar: Ejecutar = _ejecutar,
    salud: Callable[[], list[str] | None] = problemas_abiertos,
) -> Documento:
    ruta_estado = rutas.secretos / ESTADO
    estado = _leer_json(ruta_estado)
    rutas.datos.mkdir(parents=True, exist_ok=True)

    try:
        m = muestrear(rutas.datos, ahora, metricas)
        estado["muestra"] = {"momento": m["momento"], "suscriptores": m["suscriptores"]}
    except (OSError, ValueError) as error:
        registro.warning("suscriptores de ntfy sin muestra: %s", error)

    # El resumen va antes que la copia, y el estado se guarda entre los dos: si la copia muere
    # (el 5 de noviembre de 2026 el núcleo la mataba por memoria), el resumen ya ha salido y
    # consta como enviado.
    dia = dia_pendiente(estado, ahora)
    if dia is not None and enviar is not None:
        resumen: Documento = dict(estado.get("resumen") or {})
        try:
            datos = reunir(
                dia, rutas.goatcounter, rutas.datos, rutas.publicacion, rutas.base,
                rutas.avisos, ahora, ejecutar, salud, rutas.secretos, GUARDIAN,
            )  # fmt: skip
            enviar_con_reintentos(enviar, mensaje(datos, TEMA_RESUMEN))
        except (urllib.error.URLError, OSError, ValueError, sqlite3.Error) as error:
            resumen["fallos_seguidos"] = int(resumen.get("fallos_seguidos", 0)) + 1
            resumen["error"] = f"{type(error).__name__}: {error}"[:200]
            resumen["ultimo_intento"] = _iso(ahora)
            registro.warning("resumen del %s sin enviar: %s", dia, resumen["error"])
        else:
            resumen = {"dia": dia.isoformat(), "enviado": _iso(ahora), "fallos_seguidos": 0}
            registro.info("resumen del %s enviado a %s", dia, TEMA_RESUMEN)
        estado["resumen"] = resumen
    elif rutas.publicacion.exists():
        # Sin resumen que enviar, se anota igual lo publicado para saber qué es nuevo cada día.
        try:
            anotar_publicados(
                rutas.datos, titulos_publicados(rutas.publicacion), ahora,
                altas_en_la_base(rutas.base),
            )  # fmt: skip
        except (OSError, ValueError, sqlite3.Error) as error:
            registro.warning("incidentes publicados sin anotar: %s", error)
    _escribir_json(ruta_estado, estado)

    copia = estado.get("copia") or {}
    ultima = _instante(copia.get("ultima"))
    if ultima is None or ahora - ultima >= CADA_COPIA:
        try:
            registro.info(
                "copia de las visitas: %s",
                copiar(rutas.goatcounter, estado, ahora, cliente_copia()),
            )
            estado["copia"].pop("error", None)
        except (OSError, ValueError, sqlite3.Error) as error:
            estado.setdefault("copia", {})["error"] = f"{type(error).__name__}: {error}"[:200]
            registro.warning("copia de las visitas sin hacer: %s", error)
        _escribir_json(ruta_estado, estado)
    return estado


# --- Vigilancia -------------------------------------------------------------------------------
def problemas_para_vigilancia(
    estado: Documento, ahora: datetime, purga: Documento | None = None
) -> list[dict[str, str]]:
    """El resumen del día anterior no ha salido a las 08:30 de Madrid, la copia de la base de
    visitas tiene más de 3 horas o (con `purga`, lo que dejó la limpieza diaria de robots) esa
    limpieza falló o lleva más de 26 horas sin pasar."""
    problemas: list[dict[str, str]] = []
    if purga is not None:
        frase = problema_de_la_purga(purga, ahora)
        if frase is not None:
            problemas.append({"id": "purga_bots", "frase": frase})
    local = ahora.astimezone(MADRID)
    resumen = estado.get("resumen") or {}
    esperado = (local.date() - timedelta(days=1)).isoformat()
    if local.time() >= HORA_LIMITE_RESUMEN and resumen.get("dia") != esperado:
        problemas.append({
            "id": "resumen",
            "frase": f"El resumen diario del {esperado} no se ha enviado a las "
            f"{HORA_LIMITE_RESUMEN:%H:%M} de Madrid"
            + (f" ({resumen['error']})" if resumen.get("error") else "")
            + ": se reintenta cada 5 minutos.",
        })  # fmt: skip
    copia = _instante((estado.get("copia") or {}).get("ultima"))
    if copia is None or ahora - copia > timedelta(hours=3):
        problemas.append({
            "id": "copia_visitas",
            "frase": "La última copia de la base de visitas es "
            + (f"del {copia:%Y-%m-%d %H:%M} UTC" if copia else "desconocida")
            + ": más de 3 horas sin copia.",
        })  # fmt: skip
    return problemas


def ruta_purga() -> Path:
    return rutas_del_entorno().goatcounter.with_name(PURGA)


def leer_purga(ruta: Path | None = None) -> Documento:
    """Lo que dejó la limpieza de robots; {} si no está o no se puede leer."""
    return _leer_json(ruta or ruta_purga())


def problema_de_la_purga(purga: Documento, ahora: datetime) -> str | None:
    momento = _instante(purga.get("momento"))
    if purga.get("correcto") is False:
        return (
            "La limpieza diaria de robots de la base de visitas falló"
            + (f" ({purga['error']})" if purga.get("error") else "")
            + (f" el {momento:%Y-%m-%d %H:%M} UTC" if momento else "")
            + ": la base de GoatCounter vuelve a crecer."
        )
    if momento is None or ahora - momento > MAX_SIN_PURGA:
        return (
            "La limpieza diaria de robots de la base de visitas no ha pasado desde "
            + (f"el {momento:%Y-%m-%d %H:%M} UTC" if momento else "hace un tiempo desconocido")
            + " (más de 26 horas)."
        )
    return None


def goatcounter_responde(intentos: int = 2, espera_s: float = 5) -> bool:
    """Si el contador de visitas responde a /status por su dirección pública."""
    for intento in range(intentos):
        try:
            with urllib.request.urlopen(URL_ESTADO_GOATCOUNTER, timeout=10) as respuesta:
                if "version" in json.loads(respuesta.read().decode("utf-8")):
                    return True
        except (OSError, ValueError):
            pass
        if intento + 1 < intentos:
            time.sleep(espera_s)
    return False


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _codigo(url: str) -> int:
    """El código HTTP de una petición anónima, sin seguir redirecciones (0 si no responde)."""
    abridor = urllib.request.build_opener(_SinRedirecciones())
    try:
        with abridor.open(url, timeout=10) as respuesta:
            return int(respuesta.status)
    except urllib.error.HTTPError as error:
        return int(error.code)
    except OSError:
        return 0


PRIVADOS = (
    # (dirección, códigos que valen, qué quiere decir si no)
    (PANEL, {302, 303}, "el panel de visitas se abre sin usuario"),
    (
        PANEL.rstrip("/") + "/api/v0/stats/total",
        {401, 403},
        "la API de visitas responde sin usuario",
    ),
    (
        f"https://ntfy.droneobservatory.eu/{TEMA_RESUMEN}/json?poll=1",
        {401, 403},
        f"el tema {TEMA_RESUMEN} se lee sin el usuario «lucas»",
    ),
)


def fallos_de_privacidad(codigo: Callable[[str], int] = _codigo) -> list[str]:
    """Lo que debería ser privado y no lo es; una dirección que no responde no cuenta aquí (eso
    lo dicen los problemas «goatcounter» y «ntfy»)."""
    fallos = []
    for url, validos, frase in PRIVADOS:
        obtenido = codigo(url)
        if obtenido and obtenido not in validos:
            fallos.append(f"{frase} (HTTP {obtenido})")
    return fallos


# --- Órdenes ----------------------------------------------------------------------------------
def rutas_del_entorno() -> Rutas:
    secretos = Path(os.environ.get("EODI_SECRETOS") or casa() / ".eodi")
    return Rutas(
        secretos=secretos,
        datos=Path(os.environ.get("EODI_VISITAS_DATOS") or casa() / "datos" / "visitas"),
        goatcounter=Path(
            os.environ.get("EODI_GOATCOUNTER_BASE") or "/var/lib/goatcounter/goatcounter.sqlite3"
        ),
        publicacion=Path(
            os.environ.get("EODI_PUBLICACION_DIRECTORIO") or casa() / "datos" / "publicacion"
        ),
        base=Path(os.environ.get("EODI_BASE") or casa() / "base" / "eodi.sqlite"),
        avisos=Path(os.environ.get("EODI_AVISOS_DATOS") or casa() / "datos" / "avisos")
        / avisos_ntfy.BASE_AVISOS,
    )


def _enviador(secretos: Path) -> Enviar:
    token = (secretos / "ntfy_observatorio").read_text(encoding="utf-8").strip()
    return avisos_ntfy.enviador(avisos_ntfy.configuracion()["servidor"], token)


def avisador_privado(titulo: str, secretos: Path | None = None) -> Callable[[str], None] | None:
    """Un aviso al responsable por su tema privado (el del resumen diario). None si este equipo
    no tiene el token de ntfy (fuera del servidor) o la ejecución está aislada."""
    if envio_desactivado():
        return None
    secretos = secretos or rutas_del_entorno().secretos
    if not (secretos / "ntfy_observatorio").exists():
        return None
    enviar = _enviador(secretos)

    def avisar(texto: str) -> None:
        enviar({"topic": TEMA_RESUMEN, "title": titulo, "message": texto, "priority": 4})

    return avisar


def principal(argumentos: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    analizador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = analizador.add_subparsers(dest="orden", required=True)
    sub.add_parser("pasada")
    sub.add_parser("comprobar", help="panel y tema privado cerrados sin usuario")
    r = sub.add_parser("resumen")
    r.add_argument("--dia", type=date.fromisoformat, required=True)
    r.add_argument("--tema", help="tema de pruebas (nunca el privado ni uno público)")
    r.add_argument("--ensayo", action="store_true", help="solo escribe el texto")
    rs = sub.add_parser("restaurar")
    rs.add_argument("--destino", type=Path, required=True)
    rs.add_argument("--objeto", default=COPIA_ULTIMA)
    args = analizador.parse_args(argumentos)
    rutas = rutas_del_entorno()
    ahora = datetime.now(UTC)

    if args.orden == "comprobar":
        fallos = fallos_de_privacidad()
        for url, validos, _frase in PRIVADOS:
            sys.stdout.write(f"{_codigo(url)} {url} (vale: {sorted(validos)})\n")
        sys.stdout.write("privado: " + ("; ".join(fallos) if fallos else "sí") + "\n")
        return 1 if fallos else 0
    if args.orden == "pasada":
        pasada(rutas, ahora, _enviador(rutas.secretos))
        return 0
    if args.orden == "restaurar":
        if args.destino.exists():
            registro.error("%s ya existe: no se sobrescribe", args.destino)
            return 1
        resultado = restaurar(destino_copia(), args.destino, args.objeto)
        sys.stdout.write(json.dumps(resultado, ensure_ascii=False) + "\n")
        return 0
    datos = reunir(
        args.dia, rutas.goatcounter, rutas.datos, rutas.publicacion, rutas.base, rutas.avisos,
        ahora, secretos=rutas.secretos, guardian=GUARDIAN,
    )  # fmt: skip
    if args.ensayo:
        sys.stdout.write(f"{TITULO}\n\n{texto_resumen(datos)}\n")
        return 0
    publicos = set(avisos_ntfy.temas_publicos(avisos_ntfy.configuracion()))
    if not args.tema or args.tema == TEMA_RESUMEN or args.tema in publicos:
        registro.error("el resumen de prueba solo va a un tema de pruebas")
        return 1
    enviar_con_reintentos(_enviador(rutas.secretos), mensaje(datos, args.tema))
    registro.info("resumen del %s enviado a %s", args.dia, args.tema)
    return 0


if __name__ == "__main__":
    sys.exit(principal())
