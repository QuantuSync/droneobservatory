"""Quién puede desmentir un suceso o descartar un dron, y con qué frase.

Una sola regla, la misma para la extracción (proceso/declaraciones.py), el sitio que decide
(proceso/decidir.py, y con él el cerrojo de proceso/protegido.py), la validación
(proceso/validaciones.py) y la auditoría de las fichas (proceso/auditoria_fichas.py, AN):

- una frase provisional («hasta ahora», «por el momento», «până în acest moment», «so far»,
  «bisher», «na razie», «à ce stade»…) nunca desmiente un suceso ni descarta un dron: dice lo que
  se sabe en ese momento, no lo que pasó;
- desmentir o descartar exige que lo diga la autoridad competente: Defensa, las Fuerzas Armadas,
  la Policía (y quien dirige su investigación), Protección Civil o la autoridad de aviación y de
  navegación aérea; en Rumanía, el MApN o el IGSU. O quien gestiona la instalación afectada,
  aunque sea de otro país: la Marina de EE. UU. en Sigonella (EODI-2026-00937), la USAF en
  Lakenheath (EODI-2026-00821), la fuerza de la OTAN en Geilenkirchen (EODI-2025-00225). Un
  alcalde, un concejal o un político no basta.

Caso: EODI-2026-01089 (Baia Mare, 15 de diciembre de 2026). El alcalde, Ioan Doru Dăncuș, dijo
«Până în acest moment, nicio dronă nu a intrat pe teritoriul țării noastre» y la ficha salió
desmentida con esa frase; quien dijo después qué era el objeto (un globo meteorológico) fue el
Ministerio de Defensa.

Las listas están en configuracion/negacion.json.
"""

import json
import re
from collections.abc import Mapping
from functools import cache
from pathlib import Path
from typing import Any

from esquema import Documento
from proceso import competencia
from proceso.noticias import normalizar

RUTA = Path(__file__).resolve().parent.parent / "configuracion" / "negacion.json"
# Por qué no vale una negación.
PROVISIONAL = "provisional"
NO_COMPETENTE = "no_competente"
MOTIVOS = {
    PROVISIONAL: {
        "es": "la frase es provisional (dice lo que se sabía en ese momento)",
        "en": "the wording is provisional (it says what was known at that moment)",
    },
    NO_COMPETENTE: {
        "es": "quien lo dice no es la autoridad competente ni gestiona la instalación afectada",
        "en": "the speaker is neither the competent authority nor the operator of the "
        "affected facility",
    },
}
# Las categorías del extractor (modelo/ficha.py) que son competentes por sí solas. «ministerio»
# y «gobierno» lo son solo si el nombre es de un organismo competente (el Ministerio de Defensa,
# el del Interior): un alcalde es «gobierno».
CATEGORIAS_COMPETENTES = frozenset({"fuerzas_armadas", "policia", "navegacion_aerea",
                                    "aviacion_civil", "fiscalia"})  # fmt: skip
# El objetivo que gestionan unas fuerzas armadas, del país que sean.
CATEGORIAS_MILITARES = frozenset({"base_militar"})
_CITADA = re.compile(r"^(?P<autoridad>.+) \(declaración oficial citada en .+\)$")
MIN_LETRAS_NOMBRE = 4
_POLISH = re.compile(r"(?<!\w)polish(?!\w)", re.IGNORECASE)
# El nombre de una instalación militar aunque su categoría sea «aeropuerto» (una base aérea con
# código OACI: RAF Lakenheath, Kleine-Brogel).
_BASE_MILITAR = re.compile(
    r"(?<!\w)(?:RAF|NAS|air ?base|air station|airfield|naval (?:air )?(?:base|station)|"
    r"base (?:a[ée]rea|a[ée]rienne|naval\w*|militar\w*)|fliegerhorst|vliegbasis|flyvestation|"
    r"flystasjon|flygflottilj|baz[aăe] (?:aerian[ăa]|lotnicz[ae]j?|militar[ăa])|"
    r"milit[aä]r\w*|military|wojskow\w*|kaserne|caserne|cuartel|barracks|garrison)(?!\w)",
    re.IGNORECASE,
)


@cache
def _configuracion() -> dict[str, Any]:
    datos: dict[str, Any] = json.loads(RUTA.read_text(encoding="utf-8"))
    return datos


def _sigla(nombre: str) -> bool:
    return nombre.isalpha() and nombre.isupper() and len(nombre) <= 6


def _prefijos(nombres: list[str]) -> re.Pattern[str]:
    """Los nombres como trozos del nombre de la autoridad: las siglas en mayúsculas, enteras y
    tal cual («MAI», no «maire»); lo demás, desde el principio de una palabra y sin distinguir
    mayúsculas («Polic» vale para «Policía», «Policja» y «Policie»)."""
    trozos = [
        rf"(?-i:(?<!\w){n}(?!\w))" if _sigla(n) else rf"(?<!\w)(?:{n})" for n in nombres
    ]  # fmt: skip
    return re.compile("|".join(trozos), re.IGNORECASE)


def _enteras(expresiones: list[str]) -> re.Pattern[str]:
    trozos = [rf"(?-i:{e})" if _sigla(e) else e for e in expresiones]
    return re.compile(r"(?<!\w)(?:" + "|".join(trozos) + r")(?!\w)", re.IGNORECASE)


@cache
def _provisionales() -> re.Pattern[str]:
    return _enteras([e for lista in _configuracion()["provisionales"].values() for e in lista])


@cache
def _competentes() -> re.Pattern[str]:
    return _prefijos([n for lista in _configuracion()["competentes"].values() for n in lista])


@cache
def _militares() -> re.Pattern[str]:
    grupos = _configuracion()["competentes"]
    return _prefijos([*grupos["defensa"], *grupos["fuerzas_armadas"]])


@cache
def _politicos() -> re.Pattern[str]:
    return _enteras(list(_configuracion()["politicos"]))


@cache
def _palabras_de_instalacion() -> frozenset[str]:
    return frozenset(normalizar(p) for p in _configuracion()["palabras_de_instalacion"])


def provisional(frase: str) -> str | None:
    """La expresión de la frase que la hace provisional («până în acest moment»), o None."""
    hallada = _provisionales().search(" ".join(str(frase or "").split()))
    return hallada.group(0) if hallada else None


def politico(nombre: str) -> bool:
    """Un alcalde, un concejal, un ayuntamiento, un diputado o un partido."""
    return bool(_politicos().search(str(nombre or "")))


def competente(nombre: str, categoria: str | None = None) -> bool:
    """La autoridad es competente para desmentir un suceso o descartar un dron: Defensa, las
    Fuerzas Armadas, la Policía y quien dirige su investigación, Protección Civil o la autoridad
    de aviación y de navegación aérea. Nunca un alcalde, un concejal ni un político, lo llame
    como lo llame el extractor."""
    nombre = str(nombre or "")
    if politico(nombre):
        return False
    if categoria in CATEGORIAS_COMPETENTES:
        return True
    # «Polish» no es la policía (la lista de proceso/competencia.py reconoce «Polis…»).
    return bool(_competentes().search(nombre)) or competencia.es_competente(
        _POLISH.sub(" ", nombre)
    )


def _escritos_del_objetivo(incidente: Mapping[str, Any]) -> list[str]:
    """El nombre de la instalación afectada como lo escribe la ficha en cada idioma."""
    return [str(v) for v in ((incidente.get("nombres") or {}).get("objetivo") or {}).values()]


def _nombres_del_objetivo(incidente: Mapping[str, Any]) -> set[str]:
    """Las palabras propias del nombre de la instalación afectada, en lo que la ficha lo escribe
    (sin «airport», «base», «naval»…)."""
    objetivo = incidente.get("objetivo") or {}
    escritos = [str(objetivo.get("nombre") or ""), *_escritos_del_objetivo(incidente)]
    palabras = {p for texto in escritos for p in normalizar(texto).split()}
    return {
        p for p in palabras
        if len(p) >= MIN_LETRAS_NOMBRE and not p.isdigit() and p not in _palabras_de_instalacion()
    }  # fmt: skip


def gestiona(
    nombre: str, incidente: Mapping[str, Any] | None, categoria: str | None = None
) -> bool:
    """Quien declara gestiona la instalación afectada, sea del país que sea: su nombre lleva el
    de la instalación («NATO Airborne Early Warning & Control Force Geilenkirchen», «NAS
    Sigonella»), son unas fuerzas armadas y el objetivo es una base militar (la Marina de EE. UU.
    en Sigonella, la USAF en Lakenheath), o es el gestor de un aeropuerto y el objetivo es un
    aeropuerto. Sin instalación afectada, nadie la gestiona. La policía, un ministerio o la
    aviación civil no gestionan la instalación por llevar el nombre de su ciudad."""
    objetivo = (incidente or {}).get("objetivo") or {}
    if not objetivo.get("nombre") or politico(nombre):
        return False
    # El nombre de la instalación en el de quien declara, si no es un organismo público de los
    # competentes: la policía de Copenhague lleva el nombre de la ciudad, como su aeropuerto, y no
    # lo gestiona.
    propias = _nombres_del_objetivo(incidente or {})
    es_organismo = _competentes().search(str(nombre or "")) is not None
    militar = categoria == "fuerzas_armadas" or _militares().search(str(nombre or "")) is not None
    if (militar or not es_organismo) and propias & set(normalizar(str(nombre or "")).split()):
        # También la unidad militar que lleva el nombre de la instalación («Naval Air Station
        # Sigonella», «NATO Airborne Early Warning & Control Force Geilenkirchen»).
        return True
    escrito = " ".join([str(objetivo.get("nombre")), *_escritos_del_objetivo(incidente or {})])
    de_militares = objetivo.get("categoria") in CATEGORIAS_MILITARES or _BASE_MILITAR.search(
        escrito
    )
    if de_militares and militar:
        return True
    if objetivo.get("categoria") == "aeropuerto":
        return competencia.cede(str(nombre or ""), categoria)
    return False


def puede_negar(
    nombre: str, incidente: Mapping[str, Any] | None = None, categoria: str | None = None
) -> bool:
    """Quien declara puede desmentir el suceso o descartar el dron (`competente` o `gestiona`)."""
    return competente(nombre, categoria) or gestiona(nombre, incidente, categoria)


def por_que_no_vale(
    frase: str, nombre: str, incidente: Mapping[str, Any] | None = None,
    categoria: str | None = None,
) -> str | None:  # fmt: skip
    """Por qué la frase de esa autoridad no desmiente ni descarta (`PROVISIONAL`,
    `NO_COMPETENTE`), o None si vale."""
    if provisional(frase):
        return PROVISIONAL
    if not puede_negar(nombre, incidente, categoria):
        return NO_COMPETENTE
    return None


def autoridad_de(fuente: Mapping[str, Any]) -> str:
    """Quien declara: el nombre antes de «(declaración oficial citada en …)», o el medio."""
    medio = str(fuente.get("medio", ""))
    citada = _CITADA.match(medio)
    return citada["autoridad"] if citada else medio


def fuente_no_vale(fuente: Mapping[str, Any], incidente: Mapping[str, Any] | None) -> str | None:
    """`por_que_no_vale` de una fuente guardada de autoridad (sin la categoría del extractor,
    que la ficha no guarda: decide el nombre). Una revisión a mano manda: su cita está leída."""
    if str(fuente.get("id", "")).startswith("revisada-"):
        return None
    return por_que_no_vale(str(fuente.get("frase_origen") or ""), autoridad_de(fuente), incidente)


def desmentido_sin_base(incidente: Documento) -> str | None:
    """Por qué no vale el desmentido vigente de la ficha (el último paso de su historial), o None
    si vale o no está desmentida. No vale el de una fuente que no es de una autoridad."""
    estado = incidente.get("estado") or {}
    historial = estado.get("historial") or []
    if estado.get("actual") != "desmentido" or not historial:
        return None
    fuentes = {f.get("id"): f for f in incidente.get("fuentes", [])}
    fuente = fuentes.get(historial[-1].get("fuente_id"))
    if fuente is None or not fuente.get("es_autoridad"):
        return NO_COMPETENTE
    return fuente_no_vale(fuente, incidente)


def quien_descarta(incidente: Documento, fuente_id: str) -> Documento | None:
    """La fuente de la autoridad con que vale la afirmación «descartada» de `fuente_id`: ella
    misma si es la declaración de una autoridad que puede descartar con una frase que no es
    provisional; si es una noticia, la declaración de una autoridad así citada en la misma noticia
    (la noticia cuenta lo que concluyó la autoridad) o, si no, la cita revisada a mano que da la
    otra causa (EODI-2025-00112: «pažeidė 25 meteorologiniai oro balionai», leída contra su
    fuente). None si nadie que pueda lo dice: lo que concluye el periódico por su cuenta no
    descarta un dron."""
    fuentes = [f for f in incidente.get("fuentes", []) if isinstance(f, dict)]
    origen = next((f for f in fuentes if f.get("id") == fuente_id), None)
    if origen is None:
        return None
    if str(fuente_id).startswith("revisada-") or origen.get("documento_oficial"):
        return origen
    if origen.get("es_autoridad"):
        return origen if fuente_no_vale(origen, incidente) is None else None
    if provisional(str(origen.get("frase_origen") or "")):
        return None
    for fuente in fuentes:
        if (
            fuente.get("es_autoridad")
            and fuente.get("enlace") == origen.get("enlace")
            and fuente_no_vale(fuente, incidente) is None
        ):
            return fuente
    from proceso.presencia import OTRA_CAUSA

    for fuente in fuentes:
        frase = str(fuente.get("frase_origen") or "")
        if str(fuente.get("id", "")).startswith("revisada-") and OTRA_CAUSA.search(frase):
            return None if provisional(frase) else fuente
    return None
