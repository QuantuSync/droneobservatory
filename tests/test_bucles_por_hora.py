"""Fichas que se reescribían cada hora sin cambiar nada (revisión del 12 de diciembre de 2026)."""

import copy
from pathlib import Path

from proceso import incidentes
from tests.test_calidad_datos_3 import AHORA, inc


def test_unir_no_cambia_la_credibilidad_de_un_documento_oficial() -> None:
    """EODI-2026-00821: el documento oficial (fiabilidad A, credibilidad 1) pasaba a 3 cada vez
    que se reaplicaba la unión de EODI-2026-01052, y las fuentes de detalle lo devolvían a 1."""
    destino = inc("EODI-2025-00001", "2025-10-02T20:18Z", "minuto", fuentes=2)
    oficial = copy.deepcopy(destino["fuentes"][0])
    oficial.update(id="detalle-0001", enlace="https://example.gov/informe", fiabilidad="A",
                   credibilidad=1, es_autoridad=True)  # fmt: skip
    destino["fuentes"].append(oficial)
    absorbido = inc("EODI-2025-00002", "2025-10-02T21:00Z", "hora", fuentes=2)
    nuevo, _ = incidentes.absorber(destino, absorbido, AHORA)
    por_id = {f["id"]: f for f in nuevo["fuentes"]}
    assert por_id["detalle-0001"]["credibilidad"] == 1
    noticias = [
        f for f in nuevo["fuentes"] if f.get("fiabilidad") == incidentes.FIABILIDAD_NOTICIAS
    ]
    assert noticias
    assert {f["credibilidad"] for f in noticias} == {
        incidentes.credibilidad_noticias(len(nuevo["fuentes"]))
    }


def test_un_relato_con_otro_objetivo_no_es_el_mismo_suceso() -> None:
    """EODI-2026-01058 (dos rusos detenidos con un dron sobre los Inválidos, nota del 2/12/2026)
    se unió a EODI-2026-00898 (dron en Charles de Gaulle, 19/11) porque las dos dicen «París»."""
    from proceso import suceso

    aeropuerto = inc("EODI-2026-90898", "2026-11-19T00:00Z", "dia",
                     objetivo="Aéroport de Paris-Charles-de-Gaulle", punto=(49.0069, 2.56256),
                     pais="FR")  # fmt: skip
    aeropuerto["fuentes"][0]["frase_origen"] = (
        "Paris Charles de Gaulle briefly held incoming flights Thursday evening after a suspected "
        "drone sighting."
    )
    invalides = inc("EODI-2026-91058", "2026-12-02T15:30Z", "aproximada",
                    objetivo="Hôtel des Invalides", punto=(48.8567, 2.3126), pais="FR")  # fmt: skip
    invalides["lugar"] = {**invalides["lugar"], "nivel": "localidad", "localidad": "Paris"}
    invalides["fuentes"][0]["frase_origen"] = (
        "Deux Russes ont été interpellés et expulsés après avoir fait voler un drone au-dessus des "
        "Invalides à Paris, qui abrite des sites sensibles"
    )
    invalides["objetivo"]["categoria"] = "gubernamental"
    assert suceso._objetivos_distintos(invalides, aeropuerto)
    assert suceso._contradicen(invalides, aeropuerto)
    # El mismo sitio con otro nombre o en otra categoría que puede ser él, no.
    munich = inc("EODI-2025-90297", "2025-10-02T00:00Z", "dia", objetivo="Munich")
    munich["objetivo"]["categoria"] = "otra"
    flughafen = inc("EODI-2025-90340", "2025-10-02T00:00Z", "dia")
    assert not suceso._objetivos_distintos(munich, flughafen)
    sigonella = copy.deepcopy(flughafen)
    sigonella["objetivo"] = {"categoria": "base_militar", "nombre": "Naval Air Station Sigonella"}
    flughafen["objetivo"]["nombre"] = "Base aerea di Sigonella"
    assert not suceso._objetivos_distintos(sigonella, flughafen)


def test_una_ficha_anotada_deja_de_salir_en_su_letra(tmp_path: Path) -> None:
    """EODI-2026-00937 (L): comprobada contra sus fuentes y anotada con su motivo. Las letras que
    protegen la publicación no se callan."""
    import json

    from proceso import auditoria_fichas

    ruta = tmp_path / "anotada.json"
    ruta.write_text(json.dumps({"letras": {
        "L": {"EODI-2026-00937": {"motivo": {"es": "bien", "en": "fine"}}},
        "X": {"EODI-2026-00001": {"motivo": {"es": "bien", "en": "fine"}}},
        "K": {"EODI-2026-00002": {"motivo": {}}},
    }}), encoding="utf-8")  # fmt: skip
    anotadas = auditoria_fichas.fichas_anotadas(ruta)
    assert anotadas["L"] == {"EODI-2026-00937"}
    assert "K" not in anotadas
    assert "X" in auditoria_fichas.PROTEGIDAS
    reales = auditoria_fichas.fichas_anotadas()
    assert "EODI-2026-00937" in reales["L"]


def test_los_motivos_de_separar_y_distintos_caben_en_la_nota() -> None:
    """La nota de «relacionados» admite 600 caracteres (esquema 1.21.0): el motivo de
    EODI-2026-00898/01058 tenía 735 y la revisión no se guardaba (ensayo del 12/12/2026)."""
    import json

    from recogida import revisados

    datos = json.loads(revisados.RUTA.read_text(encoding="utf-8"))
    largos = [
        (entrada.get("incidente") or entrada.get("incidentes"), idioma, len(texto))
        for seccion in ("separar", "distintos")
        for entrada in datos[seccion]
        for idioma, texto in (entrada.get("motivo") or {}).items()
        if len(texto) > 600
    ]
    assert largos == []
