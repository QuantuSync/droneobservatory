"""El nombre de una autoridad nunca sale en la otra lengua de la web.

EODI-2026-00002 (Pafos): la página inglesa decía «According to Autoridades de Chipre (statement
quoted by chroniclelive.co.uk)». El extractor escribe en español los nombres que no da la noticia
y se mandaban a traducir con la lengua de la noticia (inglés): el traductor copia el original en
su lengua y dejó «Autoridades de Chipre» como inglés. Lo mismo al revés: «Ministry of Defence»
como español (EODI-2025-00088, Gibraltar)."""

import json
from pathlib import Path
from typing import Any

from exportacion import citas
from proceso import autoridades

RAIZ = Path(__file__).resolve().parent.parent


def _incidente(nombre: str, idioma: str) -> dict[str, Any]:
    return {
        "fuentes": [
            {"id": "a", "medio": "medio.example", "idioma": idioma, "frase_origen": "Drones."},
            {
                "id": "a-declaracion-1",
                "medio": f"{nombre} (declaración oficial citada en medio.example)",
                "idioma": idioma,
                "frase_origen": "Drones.",
            },
        ],
    }


def test_la_traduccion_que_deja_el_nombre_en_la_otra_lengua_no_vale() -> None:
    assert not citas.autoridad_bien_escrita(
        {"es": "las autoridades de Chipre", "en": "Autoridades de Chipre"}
    )
    assert not citas.autoridad_bien_escrita(
        {"es": "Ministry of Defence", "en": "the Ministry of Defence"}
    )
    assert not citas.autoridad_bien_escrita(
        {"es": "el Gobierno de Letonia", "en": "Gobierno de Letonia"}
    )
    assert citas.autoridad_bien_escrita(
        {"es": "el Gobierno de Letonia", "en": "the Latvian Government"}
    )
    assert citas.autoridad_bien_escrita({"es": "la Guardia Civil", "en": "the Guardia Civil"})


def test_se_pide_con_la_lengua_del_nombre() -> None:
    assert citas.idioma_del_nombre("Autoridades de Chipre", "en") == "es"
    assert citas.idioma_del_nombre("Ministry of Defence", "es") == "en"
    # «de» también es rumano: sin palabra de institución, la lengua de la noticia.
    assert citas.idioma_del_nombre("Centrul Național Militar de Comandă", "ro") == "ro"
    assert citas.idioma_del_nombre("Fiscalía de Constanța", "ro") == "ro"


def test_la_ficha_no_publica_el_nombre_sin_traducir_y_lo_pide_bien() -> None:
    nombre = "Gobierno de Letonia"
    publico = _incidente(nombre, "en")
    faltan: dict[str, tuple[str, str]] = {}
    traducciones = {citas.huella_texto(nombre): {"es": "el Gobierno de Letonia", "en": nombre}}
    citas.con_autoridades(publico, traducciones, faltan)
    assert nombre not in (publico.get("autoridades") or {})
    otro = "Autoridades de Estonia"
    publico = _incidente(otro, "en")
    citas.con_autoridades(publico, {}, faltan)
    assert faltan[citas.huella_texto(otro)] == ("es", autoridades.MARCA + otro)


def test_los_nombres_publicados_sin_traducir_estan_en_la_tabla() -> None:
    """Los que salían sin traducir el 12 de diciembre de 2026, revisados a mano en la tabla."""
    tabla = json.loads((RAIZ / "configuracion" / "autoridades.json").read_text("utf-8"))
    for nombre, ingles in (
        ("Autoridades de Chipre", "the Cypriot authorities"),
        ("Gobierno de Polonia", "the Polish Government"),
        ("Ministerio de Defensa de Lituania", "the Lithuanian Ministry of Defence"),
        ("Ministry of Defence", "the Ministry of Defence"),
    ):
        assert tabla["autoridades"][nombre]["en"] == ingles
    for nombre, escrita in tabla["autoridades"].items():
        if nombre.startswith(("Autoridades de", "Gobierno de", "Ministerio de")):
            assert citas.autoridad_bien_escrita(escrita), nombre
