"""Qué cuenta una ficha: un ataque o impacto, o una incursión en el espacio aéreo.

Un dron que alcanza un barco, un edificio o una instalación y unos drones que entran en el espacio
aéreo son dos sucesos de distinto tipo, aunque sean del mismo día y de la misma zona. El 21 de
diciembre de 2026 el control unió el petrolero atacado a seis millas de Sulina
(EODI-2026-01095, un marino desaparecido) a los drones sobre Tulcea por los que despegaron F-16
(EODI-2026-01093), y el ataque desapareció de la web.

La clase sale del titular de la ficha, que siempre está en español y en inglés:

- **impacto**: el titular dice que un dron atacó, alcanzó o golpeó un barco, un edificio o una
  instalación;
- **incursión**: el titular habla del espacio aéreo, de una alerta, de cazas o de un sobrevuelo, y
  no de un impacto.

Dos fichas son de distinto tipo (`distintos`) solo si nada de lo que dicen las junta: ni las
frases de la incursión cuentan el impacto, ni las del impacto cuentan la entrada en el espacio
aéreo. El dron que entra en Rumanía y cae sobre un edificio de Galați (EODI-2026-00121) es un solo
suceso, y sus fuentes lo cuentan entero. Los artículos que ya comparten las dos fichas no cuentan:
al juzgar una unión hecha, la que queda lleva también los de la otra.

La regla se pregunta en un solo sitio, `proceso/suceso.veredicto` (regla `tipos_distintos`).
"""

import re
from collections.abc import Iterable

from esquema import Documento
from proceso.noticias import normalizar

IMPACTO, INCURSION = "impacto", "incursion"

# Atacar, alcanzar, golpear, en las lenguas de las fuentes (texto normalizado).
_GOLPE = re.compile(
    r"\b(?:ataques?|atacad\w*|atacan?|ataco|atacaron|alcanzad\w*|alcanzan?|alcanzo|alcanzaron|"
    r"impact\w*|golpea\w*|dana|danan|danad\w*|struck|strikes?|hit|hits|attack\w*|damag\w*|"
    r"getroffen|trifft|treffen|angegriffen|angriff\w*|lovit\w*|loves\w*|atac\w*|colpit\w*|"
    r"colpisc\w*|attacc\w*|attaqu\w*|frapp\w*|touches?|touchee?s?|zaatakowan\w*|atak\w*|"
    r"trafion\w*|trafil\w*|uderz\w*|geraakt|aangevallen|aanval\w*|angreb\w*|angrep\w*|"
    r"tabas\w*|trieci\w*|smog\w*|pataik\w*|удар\w*|атак\w*|пораз\w*|уцел\w*|влуч\w*)\b"
)
# Lo que se alcanza: un barco, un edificio o una instalación.
_OBJETO = re.compile(
    r"\b(?:buques?|barcos?|cargueros?|petroleros?|graneleros?|mercantes?|navios?|vessels?|"
    r"ships?|tankers?|freighters?|schiffe?n?|frachter\w*|tanker\w*|navires?|petroliers?|navi|"
    r"nave|nava|navei|navel\w*|petrolier\w*|statk\w*|statek|tankow\w*|schip|schepen|laev\w*|"
    r"kugi\w*|laiv\w*|кораб\w*|танкер\w*|судн\w*|суден|"
    r"edificios?|buildings?|apartment\w*|bloques?|bloc|blocul\w*|blok\w*|casas?|houses?|"
    r"viviendas?|cladir\w*|locuint\w*|gebaude\w*|wohnhaus\w*|wohnblock\w*|budyn\w*|palazz\w*|"
    r"immeubles?|refiner\w*|raffiner\w*|rafinar\w*|centrale?s?|power plants?|chimenea|chimney|"
    r"elektrijaam\w*|instalacion\w*|facility|facilities|depositos?|depots?|terminal\w*|"
    r"hospital\w*|colegios?|schools?|fabricas?|factory|будин\w*|будівл\w*|здани\w*)\b"
)
# La entrada en el espacio aéreo y lo que la acompaña (cazas, alertas, sobrevuelos).
_ESPACIO = re.compile(
    r"\b(?:espacio aereo|airspace|spati\w* aerian\w*|przestrzen\w* powietrzn\w*|luftraum\w*|"
    r"luchtruim|espace aerien|spazio aereo|legter\w*|ohuruum\w*|ilmatila\w*|gaisa telp\w*|"
    r"oro erdv\w*|luftrum\w*|въздушн\w* пространств\w*|воздушн\w* пространств\w*|"
    r"повітрян\w* прост\w*)"
)
_AVISO = re.compile(
    r"\b(?:cazas?|fighters?|fighter jets?|jets?|f ?16s?|f ?18s?|eurofighters?|ro alert|alertas?|"
    r"alerts?|incursion\w*|sobrevuel\w*|sobrevolar\w*|overfl\w*|fly over|flies over|flew over)\b"
)


# Un «dron de ataque» es un tipo de dron, no un ataque: «Dron de ataque entra en el espacio aéreo
# de Moldavia y desaparece cerca de la central de Cuciurgan» (EODI-2026-00981) no es un impacto.
_TIPO_DE_DRON = re.compile(
    r"\b(?:dron|drones?|aeronaves?) (?:de ataque|de atac)\b|\battack (?:drones?|uavs?)\b|"
    r"\b(?:drona|dronei|drone|dronele) de atac\b"
)


def _golpe(texto: str) -> bool:
    limpio = _TIPO_DE_DRON.sub("dron", texto)
    return bool(_GOLPE.search(limpio) and _OBJETO.search(limpio))


def _titulares(ficha: Documento) -> list[str]:
    return [normalizar(str(t)) for t in (ficha.get("titulo") or {}).values()]


def _frases(ficha: Documento, sin: frozenset[str] = frozenset()) -> list[str]:
    """Las frases y los titulares de sus fuentes, sin los artículos `sin`."""
    return [
        normalizar(str(fuente[campo]))
        for fuente in ficha.get("fuentes", [])
        if articulo(fuente) not in sin
        for campo in ("frase_origen", "titular")
        if fuente.get(campo)
    ]


def articulo(fuente: Documento) -> str:
    """El artículo de una fuente: una declaración citada en él es del mismo."""
    return str(fuente.get("id", "")).partition("-declaracion-")[0]


def cuenta_un_impacto(textos: Iterable[str]) -> bool:
    """Algún texto dice que un dron alcanzó un barco, un edificio o una instalación."""
    return any(_golpe(normalizar(t)) for t in textos)


def clase(ficha: Documento) -> str | None:
    """Lo que cuenta el titular de la ficha: un impacto, una incursión o ninguna de las dos."""
    titulares = _titulares(ficha)
    if any(_golpe(t) for t in titulares):
        return IMPACTO
    if any(_ESPACIO.search(t) or _AVISO.search(t) for t in titulares):
        return INCURSION
    return None


def distintos(a: Documento, b: Documento) -> str | None:
    """Por qué las dos fichas son de distinto tipo y por eso sucesos distintos, o None."""
    clases = {clase(a): a, clase(b): b}
    if set(clases) != {IMPACTO, INCURSION}:
        return None
    impacto, incursion = clases[IMPACTO], clases[INCURSION]
    comunes = frozenset(articulo(f) for f in impacto.get("fuentes", [])) & frozenset(
        articulo(f) for f in incursion.get("fuentes", [])
    )
    de_la_incursion = _frases(incursion, comunes)
    if not de_la_incursion or any(_golpe(t) for t in de_la_incursion):
        # Sin fuentes propias no hay nada que las distinga; si cuentan el impacto, son el mismo.
        return None
    if any(_ESPACIO.search(t) for t in [*_titulares(impacto), *_frases(impacto, comunes)]):
        return None
    return (
        f"distinto tipo: {impacto['id']} cuenta un ataque o impacto y {incursion['id']}, una "
        "incursión en el espacio aéreo, y ninguna cuenta lo de la otra"
    )


_ES_AVISO = re.compile(
    r"^(?:posible |nueva |possible |new )?(?:alertas?|alerts?|ro alert|avisos?|warnings?)\b"
)


def es_aviso(ficha: Documento) -> bool:
    """El suceso de la ficha es un aviso a la población: su titular empieza por la alerta («Alerta
    RO-Alert en Tulcea por una posible incursión de drones»)."""
    return bool(_ES_AVISO.search(normalizar(str((ficha.get("titulo") or {}).get("es", "")))))
