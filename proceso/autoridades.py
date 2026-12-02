"""Las autoridades y fuentes oficiales escritas en español y en inglés, con la misma regla que la
web (web/src/i18n/autoridades.ts): primero la tabla revisada (configuracion/autoridades.json:
«el Gobierno federal alemán (Bundesregierung)»); después la traducción que viaja con la ficha
publicada (`autoridades`, exportacion/citas.con_autoridades); si no hay, «una autoridad» / «an
authority». Nunca un nombre en otra lengua. La usan los avisos de ntfy y el resumen diario."""

import json
import re
import unicodedata
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

TABLA = Path(__file__).resolve().parent.parent / "configuracion" / "autoridades.json"
SIN_NOMBRE = {"es": "una autoridad", "en": "an authority"}
DECLARACION = re.compile(r"^(.+) \(declaración oficial citada en .+\)$")
# En un texto solo se buscan nombres de autoridad con al menos estas letras: uno más corto
# («MoD», «ISW») se confunde con otras palabras.
MIN_LETRAS_EN_TEXTO = 6


FUENTES_OFICIALES = TABLA.parent / "fuentes_oficiales.json"
DECLARACION_CITADA = re.compile(r"^(.+) \(declaración oficial citada en (.+)\)$")


@cache
def _datos() -> dict[str, Any]:
    return dict(json.loads(TABLA.read_text(encoding="utf-8")))


@cache
def tabla() -> dict[str, Any]:
    """La tabla con los nombres de varios países escritos con el suyo: «Ministerul Apărării
    (MD)», con el nombre sin país (`nombre`) para el paréntesis."""
    salida = dict(_datos()["autoridades"])
    for nombre, paises in por_pais().items():
        for pais, entrada in paises.items():
            salida[f"{nombre} ({pais})"] = {**entrada, "nombre": nombre, "pais": pais}
    return salida


@cache
def por_pais() -> dict[str, dict[str, Any]]:
    """Los nombres que se escriben igual en más de un país, con la entrada de cada uno."""
    return {unicodedata.normalize("NFC", n): dict(p) for n, p in
            (_datos().get("por_pais") or {}).items()}  # fmt: skip


@cache
def _paises_oficiales() -> dict[str, str]:
    """El país de cada medio oficial (configuracion/fuentes_oficiales.json): «Forsvaret» es el
    danés. Solo los nombres que no tienen dos fuentes oficiales de países distintos: esos se
    distinguen por el dominio (_pais_del_dominio)."""
    fuentes = json.loads(FUENTES_OFICIALES.read_text(encoding="utf-8"))["fuentes"]
    paises: dict[str, set[str]] = {}
    for f in fuentes:
        if f.get("medio") and f.get("pais"):
            paises.setdefault(unicodedata.normalize("NFC", str(f["medio"])), set()).add(f["pais"])
    return {medio: next(iter(p)) for medio, p in paises.items() if len(p) == 1}


def _dominio(enlace: str) -> str:
    servidor = urlsplit(enlace if "//" in enlace else f"//{enlace}").hostname or ""
    return servidor.removeprefix("www.")


@cache
def _dominios_oficiales() -> dict[str, str]:
    """El país de cada dominio de una fuente oficial: forsvaret.dk es el danés."""
    fuentes = json.loads(FUENTES_OFICIALES.read_text(encoding="utf-8"))["fuentes"]
    return {_dominio(str(f["url"])): str(f["pais"]) for f in fuentes
            if f.get("url") and f.get("pais")}  # fmt: skip


def _pais_del_dominio(enlace: str) -> str | None:
    """El país del enlace de una fuente oficial por su dominio (o el de un dominio padre)."""
    dominio = _dominio(enlace)
    oficiales = _dominios_oficiales()
    while dominio:
        if dominio in oficiales:
            return oficiales[dominio]
        dominio = dominio.partition(".")[2] if "." in dominio.partition(".")[2] else ""
    return None


def pais_del_organismo(medio: str) -> str | None:
    """El país de una autoridad por el medio de su fuente: el de la fuente oficial que la publica
    o, en una declaración citada («X (declaración oficial citada en Y)»), el de X en la tabla.
    None si no se sabe."""
    nombre = unicodedata.normalize("NFC", medio)
    oficial = _paises_oficiales().get(nombre)
    if oficial:
        return oficial
    citada = DECLARACION.match(nombre)
    entrada = tabla().get(citada.group(1).strip() if citada else nombre)
    pais = entrada.get("pais") if isinstance(entrada, dict) else None
    return str(pais) if pais else None


def sin_tildes(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


def _dice_su_pais(frase: str, candidatos: dict[str, Any]) -> str | None:
    """El país que dice la propia declaración («Ministerul Apărării Naționale», «… al Republicii
    Moldova»): el único de la lista cuyas señales salen en la frase."""
    texto = sin_tildes(frase)
    dichos = [pais for pais, entrada in candidatos.items()
              if any(re.search(rf"(?<!\w){re.escape(s)}(?!\w)", texto)
                     for s in entrada.get("senales") or [])]  # fmt: skip
    return dichos[0] if len(dichos) == 1 else None


def pais_de(
    nombre: str, frase: str, medio: str, pais_ficha: str | None, enlace: str = ""
) -> str | None:
    """El país de una autoridad que se escribe igual en varios, nunca solo por el nombre: el que
    dice la propia declaración; si no, el del dominio de su enlace oficial (forsvaret.dk) o el
    del medio oficial que la da o la cita; si no, el de la ficha. None si el nombre no es de
    varios países o ninguno de esos es de su lista."""
    candidatos = por_pais().get(unicodedata.normalize("NFC", nombre))
    if not candidatos:
        return None
    dicho = _dice_su_pais(frase, candidatos)
    if dicho is not None:
        return dicho
    del_dominio = _pais_del_dominio(enlace) if enlace else None
    if del_dominio in candidatos:
        return del_dominio
    oficial = _paises_oficiales().get(unicodedata.normalize("NFC", medio))
    if oficial in candidatos:
        return oficial
    return pais_ficha if pais_ficha in candidatos else None


def _con_su_pais(
    nombre: str, frase: str, medio: str, pais_ficha: str | None, enlace: str = ""
) -> str:
    pais = pais_de(nombre, frase, medio, pais_ficha, enlace)
    return nombre if pais is None else f"{nombre} ({pais})"


def _medio_con_su_pais(medio: str, frase: str, pais_ficha: str | None, enlace: str) -> str:
    """El medio de una fuente, afirmación o paso de la presencia con la autoridad escrita con su
    país: «Forsvaret (DK)», «Ministerul Apărării (MD) (declaración oficial citada en zdg.md)»."""
    citada = DECLARACION_CITADA.match(medio)
    if citada:
        da = citada.group(2)
        return (f"{_con_su_pais(citada.group(1), frase, da, pais_ficha, enlace)} "
                f"(declaración oficial citada en {da})")  # fmt: skip
    return _con_su_pais(medio, frase, medio, pais_ficha, enlace) if medio else medio


def con_pais(documento: dict[str, Any]) -> dict[str, Any]:
    """El documento (in situ) con cada autoridad que se escribe igual en varios países escrita
    con el suyo (pais_de): en el medio de las fuentes, de las afirmaciones públicas y de los
    pasos de la presencia, en quien atribuye y en quien investiga: todo lo que la web enseña.
    Lo usan la exportación (exportacion/citas.py) y los avisos, para que la web y el aviso
    escriban el ministerio de Moldavia en una ficha de Moldavia, no el de Rumanía. Hasta el 2 de
    diciembre de 2026 los pasos de la presencia y las afirmaciones no se escribían con su país, y
    el paso de EODI-2026-01057 decía «las Fuerzas Armadas de Noruega» por «Forsvaret» de
    forsvaret.dk."""
    if not por_pais():
        return documento
    pais_ficha = (documento.get("lugar") or {}).get("pais")
    pais_ficha = str(pais_ficha) if pais_ficha else None
    fuentes = [f for f in documento.get("fuentes", []) or [] if isinstance(f, dict)]
    contexto: dict[str, tuple[str, str, str]] = {}
    for fuente in fuentes:
        medio = str(fuente.get("medio") or "")
        frase = str(fuente.get("frase_origen") or "")
        enlace = str(fuente.get("enlace") or "")
        citada = DECLARACION_CITADA.match(medio)
        da = citada.group(2) if citada else medio
        fuente["medio"] = _medio_con_su_pais(medio, frase, pais_ficha, enlace)
        contexto[str(fuente.get("id"))] = (frase, da, enlace)
    for afirmacion in documento.get("afirmaciones_publicas", []) or []:
        if isinstance(afirmacion, dict) and afirmacion.get("medio"):
            frase, _, enlace = contexto.get(str(afirmacion.get("fuente_id")), ("", "", ""))
            frase = frase or str(afirmacion.get("cita") or "")
            afirmacion["medio"] = _medio_con_su_pais(str(afirmacion["medio"]), frase,
                                                     pais_ficha, enlace)  # fmt: skip
    for paso in documento.get("presencia_cambios", []) or []:
        if isinstance(paso, dict) and paso.get("medio"):
            frase, _, enlace = contexto.get(str(paso.get("fuente_id")), ("", "", ""))
            frase = str(paso.get("frase") or "") or frase
            enlace = str(paso.get("enlace") or "") or enlace
            paso["medio"] = _medio_con_su_pais(str(paso["medio"]), frase, pais_ficha, enlace)
    atribucion = documento.get("atribucion")
    if isinstance(atribucion, dict) and atribucion.get("autoridad"):
        frase, medio, enlace = contexto.get(str(atribucion.get("fuente_id")), ("", "", ""))
        atribucion["autoridad"] = _con_su_pais(str(atribucion["autoridad"]),
                                               frase, medio, pais_ficha, enlace)  # fmt: skip
    for entrada in documento.get("investigacion", []) or []:
        if isinstance(entrada, dict) and entrada.get("autoridad"):
            frase, medio, enlace = contexto.get(str(entrada.get("fuente_id")), ("", "", ""))
            frase = frase or str(entrada.get("cita") or "")
            entrada["autoridad"] = _con_su_pais(str(entrada["autoridad"]), frase, medio,
                                                pais_ficha, enlace)  # fmt: skip
    return documento


def pais_escrito(nombre: str) -> str | None:
    """El país de una autoridad de la tabla (`pais`), o None si no lo tiene."""
    nfc = unicodedata.normalize("NFC", nombre)
    entrada = next((v for k, v in tabla().items() if unicodedata.normalize("NFC", k) == nfc),
                   None)  # fmt: skip
    return None if entrada is None else entrada.get("pais")


Traducidas = dict[str, Any]


def _traducida(original: str, idioma: str, traducidas: Traducidas | None) -> str | None:
    """La traducción que viaja con la ficha publicada (nombre -> {es, en}), en forma compuesta."""
    nombre = unicodedata.normalize("NFC", original)
    for clave, traduccion in (traducidas or {}).items():
        if unicodedata.normalize("NFC", clave) != nombre or not isinstance(traduccion, dict):
            continue
        es, en = str(traduccion.get("es") or "").strip(), str(traduccion.get("en") or "").strip()
        if es and en:
            return es if idioma == "es" else en
    return None


def _de_tabla(original: str, idioma: str) -> str | None:
    nombre = unicodedata.normalize("NFC", original)
    conocida = next((v for k, v in tabla().items() if unicodedata.normalize("NFC", k) == nombre),
                    None)  # fmt: skip
    if conocida is None:
        return None
    texto = str(conocida[idioma])
    # Con su país («Ministerul Apărării (MD)»), el paréntesis lleva el nombre sin él.
    return f"{texto} ({conocida.get('nombre') or original})" if conocida.get("original") else texto


def conocida(original: str, traducidas: Traducidas | None = None) -> bool:
    """Si la autoridad se sabe escribir en el idioma del texto (tabla o traducción)."""
    de_tabla = _de_tabla(original, "es")
    return de_tabla is not None or _traducida(original, "es", traducidas) is not None


def escrita(original: str, idioma: str, traducidas: Traducidas | None = None) -> str:
    """La autoridad en el idioma del texto: la tabla, la traducción de la ficha o «una
    autoridad»."""
    if not any(c.isalpha() for c in original):
        return original
    return (
        _de_tabla(original, idioma)
        or _traducida(original, idioma, traducidas)
        or SIN_NOMBRE[idioma]
    )


def de_la_fuente(medio: str, idioma: str, traducidas: Traducidas | None = None) -> str:
    """Quién da la fuente: de una declaración citada, la autoridad; si no, el medio. Un medio
    con dominio (un periódico: «novinite.com») sale tal cual, como en la web."""
    declaracion = DECLARACION.match(medio)
    if declaracion:
        return escrita(declaracion.group(1), idioma, traducidas)
    if "." in medio and not conocida(medio, traducidas):
        return medio
    return escrita(medio, idioma, traducidas)


def en_texto(texto: str, idioma: str, traducidas: Traducidas | None = None) -> str:
    """Un texto generado (un titular) con cada autoridad de la tabla o de la ficha que aparezca
    con su nombre original escrita en el idioma del texto."""
    nombres = {**dict.fromkeys(tabla()), **dict.fromkeys(traducidas or {})}
    for nombre in sorted(nombres, key=len, reverse=True):
        if len(nombre) < MIN_LETRAS_EN_TEXTO or nombre not in texto:
            continue
        escrito = escrita(nombre, idioma, traducidas)
        if escrito != nombre and escrito not in texto:
            patron = rf"(?<!\w){re.escape(nombre)}(?!\w)"
            # El nombre escrito va literal: sus barras no son referencias del patrón.
            texto = re.sub(patron, escrito.replace("\\", r"\\"), texto)
    return texto


# Una autoridad que no está en la tabla se traduce como las citas (recogida/control_fichas.py),
# con esta marca delante para que el modelo la escriba como nombre, con su artículo; la
# traducción se guarda con la huella del nombre sin la marca.
MARCA = "[autoridad] "


def en_tabla(nombre: str) -> bool:
    return unicodedata.normalize("NFC", nombre) in tabla_nfc()


@cache
def tabla_nfc() -> frozenset[str]:
    return frozenset(unicodedata.normalize("NFC", n) for n in tabla())


def nombres(documento: dict[str, Any]) -> list[tuple[str, str]]:
    """Las autoridades que enseña la web de un incidente, un ataque o un impacto, con el idioma
    de su fuente: la de cada declaración citada, el nombre de cada fuente que no es un medio con
    dominio (un canal oficial, un ministerio), la que atribuye y las que investigan."""
    fuentes = [f for f in documento.get("fuentes", []) or [] if isinstance(f, dict)]
    idiomas = {str(f.get("id")): str(f.get("idioma") or "") for f in fuentes}
    salida: dict[str, str] = {}
    for fuente in fuentes:
        medio = str(fuente.get("medio") or "").strip()
        declaracion = DECLARACION.match(medio)
        nombre = declaracion.group(1) if declaracion else ("" if "." in medio else medio)
        if nombre:
            salida.setdefault(nombre, idiomas[str(fuente.get("id"))])
    atribuye = (documento.get("atribucion") or {}).get("autoridad")
    if atribuye:
        salida.setdefault(str(atribuye), "")
    for entrada in documento.get("investigacion", []) or []:
        if entrada.get("autoridad"):
            idioma = idiomas.get(str(entrada.get("fuente_id")), "")
            salida.setdefault(str(entrada["autoridad"]), idioma)
    return [(n, i) for n, i in salida.items() if any(c.isalpha() for c in n)]


def por_traducir(documento: dict[str, Any]) -> list[tuple[str, str]]:
    """Las autoridades del documento que no están en la tabla: (nombre, idioma)."""
    return [(n, i) for n, i in nombres(documento) if not en_tabla(n)]


# --- Las autoridades en las citas traducidas (4 de noviembre de 2026) --------------------------
# El traductor de las citas no sabe de qué país es la ficha: «Ministerul Apărării» de Moldavia
# salía como «Ministerio de Defensa Nacional», el nombre del ministerio rumano (EODI-2026-00728,
# Viișoara). Por país de la ficha, lo que la traducción no puede decir si el original no lo dice.
# (país, lo que tendría que decir el original, {idioma: [(lo que dice la traducción, cambio)]})
_NACIONAL = re.compile(r"ap[aă]r[aă]rii\s+na[tţț]ional", re.IGNORECASE)
TRADUCCION_POR_PAIS: dict[str, tuple[re.Pattern[str], dict[str, tuple[tuple[str, str], ...]]]] = {
    "MD": (
        _NACIONAL,
        {
            "es": (("Ministerio de Defensa Nacional", "Ministerio de Defensa"),),
            "en": (
                ("Ministry of National Defence", "Ministry of Defence"),
                ("Ministry of National Defense", "Ministry of Defence"),
                ("National Defence Ministry", "Defence Ministry"),
                ("National Defense Ministry", "Defence Ministry"),
            ),
        },
    ),
}


def traduccion_de_su_pais(original: str, traducida: str, idioma: str, pais: str | None) -> str:
    """La traducción de una cita con la autoridad del país de la ficha: en Moldavia, «Ministerio
    de Defensa», no «Ministerio de Defensa Nacional», si el original no dice «Naționale»."""
    regla = TRADUCCION_POR_PAIS.get(pais or "")
    if regla is None or regla[0].search(original):
        return traducida
    for mal, bien in regla[1].get(idioma, ()):
        traducida = re.sub(re.escape(mal), bien, traducida, flags=re.IGNORECASE)
    return traducida
