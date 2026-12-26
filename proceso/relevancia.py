"""Una noticia entra en una ficha, y puede cambiar sus datos, solo si habla de ese suceso.

Desde el 2 de diciembre de 2026. Antes entraba en la ficha cada artículo del candidato con idioma
conocido, aunque hablara de otra cosa, y una ficha unida se llevaba todas las fuentes de la otra.
Tres casos publicados:
- EODI-2026-01057 (Roskilde): una nota de forsvaret.dk sobre la cooperación europea contra
  drones, que no nombra ningún sitio, se enlazó por ser del mismo día y confirmó la presencia;
- EODI-2026-00821 (Lakenheath): un artículo de military.com sobre la dimisión de empleados de
  Google DeepMind llegó al unir EODI-2026-01052, una ficha de Londres;
- EODI-2026-00952 (golfo de Finlandia): un artículo de theguardian.com sobre una explosión en
  Bengasi.

Una fuente habla del suceso si su titular, su cita o el texto que se leyó de su página nombran
el sitio de la ficha: el suceso, la localidad, la región o el objetivo, en cualquiera de sus
formas (proceso/cita_titular.nombra), sin las palabras genéricas («Airport», «Base»). Una ficha
que solo se sitúa en su país se conforma con el país o una de sus regiones. La misma regla vale
en la extracción (proceso/incidentes.fuentes_incidente), al unir dos fichas
(proceso/incidentes.absorber, también las uniones del control), al enlazar una nota oficial
(recogida/oficiales.posibles) y en la auditoría (letra AL, proceso/auditoria_fichas.py).
"""

import json
import re
from functools import cache
from pathlib import Path

from esquema import Documento
from proceso import cita_titular, noticias

# Las fuentes publicadas antes del 2 de diciembre de 2026 que no nombran el sitio ni el país en su
# titular ni en su cita, comprobadas una a una contra su página: hablan del suceso y se quedan
# aunque la regla no lo vea (la página lo nombra en otra lengua o más abajo). Las que no hablan
# de él se quitaron (configuracion/revisados.json, «quitar_fuentes»).
COMPROBADAS = Path(__file__).resolve().parent.parent / "configuracion" / "fuentes_del_suceso.json"

# Palabras de los nombres de un sitio que no lo distinguen de otro («Gulf of Finland», «RAF
# Akrotiri», «Aeropuerto de Copenhague»).
GENERICAS = cita_titular.GENERICAS | frozenset({
    "gulf", "golfo", "sea", "mar", "region", "región", "county", "district", "distrito",
    "raionul", "județul", "judetul", "powiat", "województwo", "province", "provincia", "royal",
    "lufthavn", "flughafen", "lotnisko", "aeroportul", "luchthaven", "flygplats", "lentoasema",
    "lidosta", "oro", "uostas", "harbour", "port", "puerto", "naval", "station", "airfield",
    "aerodrome", "aeródromo", "international", "internacional", "north", "south", "east",
    "west", "norte", "sur", "este", "oeste", "nord", "sud", "vest", "upper", "lower",
})  # fmt: skip


def del_catalogo(incidente: Documento) -> noticias.Lugar | None:
    """La instalación del catálogo que es el objetivo de la ficha: por su código OACI o por su
    nombre."""
    objetivo = incidente.get("objetivo") or {}
    nom = noticias.nomenclator()
    codigo = objetivo.get("oaci")
    if isinstance(codigo, str) and codigo in nom.lugares:
        return nom.lugares[codigo]
    nombre = objetivo.get("nombre")
    if not isinstance(nombre, str) or not nombre.strip():
        return None
    return _por_nombre().get(noticias.normalizar(nombre))


@cache
def _por_nombre() -> dict[str, noticias.Lugar]:
    por_nombre: dict[str, noticias.Lugar] = {}
    for lugar in noticias.nomenclator().lugares.values():
        for nombre in (lugar.nombre, *lugar.alias):
            por_nombre.setdefault(noticias.normalizar(nombre), lugar)
    return por_nombre


def nombres_del_sitio(incidente: Documento) -> list[str]:
    """Las palabras que nombran el sitio de la ficha (sin el país): su suceso, su localidad, su
    región y su objetivo, sin las genéricas; y, si el objetivo está en el catálogo, sus nombres,
    sus alias y sus ciudades enteros («Aeropuerto Internacional de Múnich-Franz Josef Strauss»,
    «Munich»). Sin ellos, de las 1.411 fuentes publicadas que no nombraban el sitio en su cita,
    la regla solo lo veía en el titular de 14 (2 de diciembre de 2026)."""
    objetivo = incidente.get("objetivo") or {}
    palabras = [
        *cita_titular.nombres_del_lugar(incidente),
        *cita_titular.nombres_del_lugar({"lugar": {"suceso": objetivo.get("nombre")}}),
    ]
    lugar = del_catalogo(incidente)
    if lugar is not None:
        enteros = (lugar.nombre, *lugar.alias, *lugar.ciudades)
        palabras += [n for n in enteros if len(n) >= cita_titular.MIN_LETRAS]
    return [p for p in dict.fromkeys(palabras) if p.casefold() not in GENERICAS]


def habla_del_sitio(textos: list[str], incidente: Documento) -> bool:
    """Algún texto nombra el sitio de la ficha, también como lo reconoce el catálogo al agrupar
    las noticias (proceso/noticias.lugares_en: una ciudad con el tipo de lugar); si la ficha
    solo se sitúa en su país, el país o una de sus regiones."""
    nombres = nombres_del_sitio(incidente)
    if not nombres:
        return cita_titular.nombra_el_pais(textos, str(incidente.get("lugar", {}).get("pais", "")))
    lugar = del_catalogo(incidente)
    if lugar is not None:
        nom = noticias.nomenclator()
        if any(lugar.id in noticias.lugares_en(t, nom) for t in textos if t):
            return True
    return cita_titular.nombra(textos, nombres)


# Lo que la página pone detrás del titular: «… pentru intervenții » Radio România Reșița».
_FIRMA = re.compile(r"\s+[»|–—·-]\s+([^»|–—·]{3,60})$")


def nombre_del_medio(texto: str, medio: str) -> str | None:
    """El nombre del medio al final de un titular, si es el del dominio: las palabras que forman
    «radioresita» están, en su orden, en «Radio România Reșița»."""
    final = _FIRMA.search(texto.strip())
    dominio = re.sub(r"[^a-z0-9]", "", medio.lower().removeprefix("www.").rsplit(".", 1)[0])
    if final is None or len(dominio) < 3:
        return None
    resto = dominio
    for palabra in noticias.normalizar(final[1]).split():
        resto = resto.removeprefix(palabra)
    return final[1] if not resto else None


def sin_el_medio(textos: list[str], medio: str) -> list[str]:
    """Los textos sin el nombre del medio, que no dice de qué habla la noticia: «Radio România
    Reșița» metió en EODI-2026-01102 (un dron derribado sobre el mar Negro) la entrega de un camión
    cisterna a los bomberos de Timiș, el 19 de diciembre de 2026."""
    nombres = {n for t in textos if (n := nombre_del_medio(t, medio)) is not None}
    for nombre in nombres:
        textos = [t.replace(nombre, " ") for t in textos]
    return textos


def habla_del_suceso(textos: list[str], incidente: Documento, medio: str = "") -> bool:
    """Algún texto, sin el nombre del `medio`, nombra el sitio de la ficha o su país (o una de sus
    regiones): lo que pide la extracción a una fuente que no respalda ningún dato. «Δανία: Drones
    παραλύουν … το αεροδρόμιο του Άλμποργκ» entra por «Δανία»; el artículo sobre Bengasi de
    EODI-2026-00952, no."""
    pais = str(incidente.get("lugar", {}).get("pais", ""))
    textos = sin_el_medio(textos, medio)
    return habla_del_sitio(textos, incidente) or cita_titular.nombra_el_pais(textos, pais)


@cache
def _comprobadas(ruta: Path = COMPROBADAS) -> dict[str, frozenset[str]]:
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    return {ficha: frozenset(ids) for ficha, ids in datos["fichas"].items()}


def comprobadas(id_: str) -> frozenset[str]:
    """Las fuentes de la ficha comprobadas contra su página que hablan del suceso."""
    return _comprobadas().get(id_, frozenset())


def ajena(fuente: Documento, incidente: Documento) -> bool:
    """AL: una fuente de noticia (no de autoridad ni una declaración) que no respalda ningún dato,
    no está comprobada y cuya cita no nombra el sitio ni el país de la ficha."""
    return (
        str(fuente.get("id", "")).startswith("gdelt-")
        and not fuente.get("es_autoridad")
        and not fuente.get("campos_respaldados")
        and fuente.get("publica", True) is not False
        and str(fuente["id"]) not in comprobadas(str(incidente.get("id", "")))
        and not habla_del_suceso(
            [str(fuente.get("frase_origen") or "")], incidente, str(fuente.get("medio") or "")
        )
    )


def mismo_sitio(una: Documento, otra: Documento) -> bool:
    """Las dos fichas se nombran igual: alguno de los nombres de una nombra a la otra."""
    nombres_una, nombres_otra = nombres_del_sitio(una), nombres_del_sitio(otra)
    if not nombres_una or not nombres_otra:
        return True
    return cita_titular.nombra(nombres_una, nombres_otra) or cita_titular.nombra(
        nombres_otra, nombres_una
    )
