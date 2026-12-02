"""Una noticia entra en una ficha, y puede cambiar sus datos, solo si habla de ese suceso
(proceso/relevancia.py). Una prueba por cada caso publicado del 2 de diciembre de 2026."""

import copy
from datetime import UTC, datetime
from typing import Any

import pytest

from almacen.base import Almacen
from proceso import auditoria_fichas, declaraciones, incidentes, relevancia
from proceso.validacion_ficha import Validada
from recogida import oficiales
from tests import ejemplos
from tests.test_extraccion import MODELOS, extraer_ejemplo
from tests.test_oficiales import AHORA as AHORA_NOTA

# --- EODI-2026-00952: el artículo sobre Bengasi en la ficha del golfo de Finlandia ----------------
DAILYMAIL = "https://dailymail.com/news/article-16311227/Russian-ship-military-supplies-drones-Gulf-Finland-Nato.html"
GUARDIAN = "https://theguardian.com/world/2026/nov/22/blast-russian-ship-suspected-drone-attack-benghazi-libya"
FRASE_GOLFO = (
    "A Russian cargo ship was hit by drones in the Gulf of Finland, Finnish authorities said."
)


def _ficha_golfo() -> Validada:
    campos: dict[str, dict[str, Any]] = {
        "es_incidente": {"valor": True, "fuente": 1, "frase": FRASE_GOLFO, "confianza": 0.95},
        "pais": {"valor": "FI", "fuente": 1, "frase": FRASE_GOLFO, "confianza": 0.95},
        "lugar_suceso": {
            "valor": {"nombre": "Gulf of Finland", "nivel": "region", "pais": "FI",
                      "region": "Gulf of Finland"},
            "fuente": 1, "frase": FRASE_GOLFO, "confianza": 0.85,
        },
    }  # fmt: skip
    return Validada(campos=campos)


def _articulo(url: str, medio: str, fecha: str, titular: str) -> dict[str, Any]:
    return {"url": url, "medio": medio, "fecha": fecha, "idioma": "en", "titular": titular,
            "replicas": 0}  # fmt: skip


ARTICULOS_GOLFO = [
    _articulo(DAILYMAIL, "dailymail.com", "2026-11-21T14:30:00+00:00",
              "Russian ship carrying military supplies hit by drones in the Gulf of Finland"),
    _articulo(GUARDIAN, "theguardian.com", "2026-11-22T17:30:00+00:00",
              "Blast on Russian ship in Benghazi a suspected drone attack, say Libyan authorities"),
]  # fmt: skip


def test_00952_el_articulo_de_bengasi_no_entra_en_la_ficha_del_golfo_de_finlandia() -> None:
    fuentes = incidentes.fuentes_incidente(ARTICULOS_GOLFO, [DAILYMAIL], _ficha_golfo())
    assert [f["enlace"] for f in fuentes] == [DAILYMAIL]
    # La credibilidad cuenta solo las fuentes que hablan del suceso.
    assert fuentes[0]["credibilidad"] == incidentes.credibilidad_noticias(1)


def test_entra_la_que_nombra_el_pais_o_el_sitio_en_su_pagina_o_la_comprobada() -> None:
    griego = _articulo("https://ejemplo.gr/a", "ejemplo.gr", "2026-11-21T16:00:00+00:00",
                       "Φινλανδία: ρωσικό πλοίο χτυπήθηκε από drones")  # fmt: skip
    sin_nombre = _articulo("https://ejemplo.it/b", "ejemplo.it", "2026-11-21T17:00:00+00:00",
                           "Nave russa colpita da droni")  # fmt: skip
    articulos = [*ARTICULOS_GOLFO, griego, sin_nombre]
    fuentes = incidentes.fuentes_incidente(articulos, [DAILYMAIL], _ficha_golfo())
    assert {f["enlace"] for f in fuentes} == {DAILYMAIL, griego["url"]}
    # Con su página leída, que nombra el golfo, o comprobada contra ella, también.
    leida = {sin_nombre["url"]: "La nave è stata colpita nel Golfo di Finlandia."}
    fuentes = incidentes.fuentes_incidente(articulos, [DAILYMAIL], _ficha_golfo(), leida)
    assert sin_nombre["url"] in {f["enlace"] for f in fuentes}
    comprobada = frozenset({incidentes.id_fuente(sin_nombre["url"])})
    fuentes = incidentes.fuentes_incidente(articulos, [DAILYMAIL], _ficha_golfo(), None, comprobada)
    assert sin_nombre["url"] in {f["enlace"] for f in fuentes}
    assert GUARDIAN not in {f["enlace"] for f in fuentes}


# --- EODI-2026-00821: el artículo de Google DeepMind llegó al unir una ficha de Londres -----------
DEEPMIND = "https://military.com/google-deepmind-staffers-quit-over-military-work"


def _ficha_sitio(id_: str, suceso: str, localidad: str) -> dict[str, Any]:
    ficha = copy.deepcopy(ejemplos.incidente_minimo())
    ficha["id"] = id_
    ficha["lugar"] = {"punto": {"lat": 52.4, "lon": 0.56}, "radio_km": 3, "pais": "GB",
                      "suceso": suceso, "localidad": localidad}  # fmt: skip
    return ficha


def test_00821_al_unir_la_ficha_de_londres_no_pasa_el_articulo_de_deepmind() -> None:
    destino = _ficha_sitio("EODI-2026-00821", "RAF Lakenheath", "Lakenheath")
    destino["fuentes"][0]["frase_origen"] = "Drones were spotted over RAF Lakenheath in Suffolk"
    absorbido = _ficha_sitio("EODI-2026-01052", "London", "London")
    deepmind = {
        **ejemplos.fuente("gdelt-deepmind", "C"),
        "enlace": DEEPMIND,
        "medio": "military.com",
        "frase_origen": "Google DeepMind staffers quit over military work as drone CEO warns",
    }
    del_sitio = {
        **ejemplos.fuente("gdelt-lakenheath", "C"),
        "frase_origen": "US base at Lakenheath locked down after drone sightings",
    }
    absorbido["fuentes"] = [deepmind, del_sitio]  # fmt: skip
    assert not relevancia.mismo_sitio(destino, absorbido)
    unida, aportadas = incidentes.absorber(destino, absorbido, ejemplos.AHORA)
    assert aportadas == ["gdelt-lakenheath"]
    assert "gdelt-deepmind" not in {f["id"] for f in unida["fuentes"]}
    # La fuente que habla del suceso del absorbido en su propio sitio sí pasa: el mismo dron
    # visto en dos sitios (EODI-2026-00311 en Grindu y EODI-2026-00111 en Tulcea).
    grindu = _ficha_sitio("EODI-2026-09311", "Grindu", "Grindu")
    grindu["lugar"]["pais"] = "RO"
    tulcea = _ficha_sitio("EODI-2026-09111", "Tulcea", "Tulcea")
    tulcea["lugar"]["pais"] = "RO"
    grindu["fuentes"] = [
        {**ejemplos.fuente("gdelt-grindu", "C"), "frase_origen": "O dronă a căzut lângă Grindu"}
    ]
    assert incidentes.absorber(tulcea, grindu, ejemplos.AHORA)[1] == ["gdelt-grindu"]
    # Dos fichas del mismo sitio se llevan todas sus fuentes, como antes.
    otra = _ficha_sitio("EODI-2026-01053", "RAF Lakenheath", "Lakenheath")
    otra["fuentes"] = [deepmind]
    assert incidentes.absorber(destino, otra, ejemplos.AHORA)[1] == ["gdelt-deepmind"]


def test_la_auditoria_al_cuenta_la_fuente_que_no_habla_del_suceso(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ficha = _ficha_sitio("EODI-2026-00821", "RAF Lakenheath", "Lakenheath")
    ajena = {**ejemplos.fuente("gdelt-deepmind", "C"), "enlace": DEEPMIND,
             "frase_origen": "Google DeepMind staffers quit over military work"}  # fmt: skip
    ajena.pop("campos_respaldados")
    ficha["fuentes"] = [*ficha["fuentes"], ajena]
    assert "EODI-2026-00821" in auditoria_fichas.auditar([ficha])["AL"]
    # Comprobada contra su página (habla del suceso aunque la cita no lo diga), ya no.
    monkeypatch.setattr(relevancia, "_comprobadas", lambda: {
        "EODI-2026-00821": frozenset({"gdelt-deepmind"})
    })  # fmt: skip
    assert auditoria_fichas.auditar([ficha])["AL"] == []


# --- EODI-2026-01057: la nota general de forsvaret.dk confirmó la presencia en Roskilde -----------
FORSVARET = {"id": "forsvaret_dk", "medio": "Forsvaret", "pais": "DK", "idioma": "da",
             "tipo": "html", "url": "https://www.forsvaret.dk/da/nyheder/"}  # fmt: skip
NOTA_GENERAL = "Danmark var vært, da Europa tog endnu et skridt i det fælles samarbejde om droner"


def _nota(titulo: str, texto: str) -> oficiales.Nota:
    return oficiales.Nota(
        FORSVARET, "forsvaret_dk-1", titulo,
        "https://www.forsvaret.dk/da/nyheder/2026/danmark-var-vart",
        datetime(2025, 9, 23, 6, tzinfo=UTC), texto,
    )  # fmt: skip


def test_01057_la_nota_general_no_confirma_nada() -> None:
    assert declaraciones.general(NOTA_GENERAL)
    assert declaraciones.no_reconoce(NOTA_GENERAL, "Forsvaret") == "general"
    assert not declaraciones.atribuye_dron(NOTA_GENERAL)
    # Una que cuenta un hecho, aunque nombre un ejercicio, sí (EODI-2026-00649).
    toulon = (
        "According to the Marine Nationale, several unauthorized drone flights were "
        "detected in restricted airspace during a series of exercises near Toulon."
    )
    assert not declaraciones.general(toulon)
    assert declaraciones.atribuye_dron(toulon)


def test_01057_la_nota_que_no_nombra_el_sitio_no_va_a_la_ficha_con_punto() -> None:
    almacen = Almacen.abrir()
    id_ = str(extraer_ejemplo(almacen))
    incidente = almacen.incidente(id_)
    assert incidente is not None
    # La nota general del mismo día no va a la ficha de Kastrup (ni cuenta un suceso).
    assert oficiales.posibles(almacen, _nota(NOTA_GENERAL, NOTA_GENERAL)) == []
    assert (
        oficiales.enlazar(almacen, _nota(NOTA_GENERAL, NOTA_GENERAL), AHORA_NOTA, MODELOS) is None
    )
    # Una que cuenta un suceso sin decir dónde, tampoco: la ficha tiene su punto.
    otro_sitio = _nota("Droner observeret", "Droner blev observeret mandag aften.")
    assert oficiales.posibles(almacen, otro_sitio) == []
    # La que nombra el sitio de la ficha, sí.
    sitio = incidente["lugar"].get("localidad") or incidente["lugar"].get("suceso")
    nombrada = _nota("Droner observeret", f"Droner blev observeret ved {sitio} mandag aften.")
    assert [i["id"] for i in oficiales.posibles(almacen, nombrada)] == [id_]


def test_el_sitio_se_reconoce_por_sus_nombres_del_catalogo_y_en_forma_descompuesta() -> None:
    """De las 1.411 fuentes publicadas que la letra AL marcaba el 2 de diciembre de 2026, la regla
    solo veía el sitio en el titular de 14: no usaba los nombres del catálogo («Mallorca» para el
    aeropuerto de Palma) y «München» con la diéresis aparte se partía en «nchen»."""
    objetivo = {"nombre": "Aeroport de Palma - Son Sant Joan", "oaci": "LEPA"}
    palma = {"lugar": {"pais": "ES"}, "objetivo": objetivo}
    assert relevancia.habla_del_suceso(
        ["Flughafen auf Mallorca stellte Betrieb wegen möglicher Drohnensichtung ein"], palma
    )
    munich = {"lugar": {"pais": "DE"}, "objetivo": {"nombre": "Flughafen München"}}
    assert "München" in relevancia.nombres_del_sitio(munich)
    assert relevancia.habla_del_suceso(["Drohnen legen Münchner Flughafen lahm"], munich) or (
        relevancia.habla_del_suceso(["Drones close Munich airport again"], munich)
    )
    # Lo que habla de otro sitio sigue fuera.
    assert not relevancia.habla_del_suceso(["Drones over Copenhagen airport"], munich)


def test_las_fuentes_quitadas_el_2_de_diciembre_no_estan_comprobadas() -> None:
    from recogida import revisados

    quitadas = {(e["incidente"], e["fuente"]) for e in revisados.cargar()["quitar_fuentes"]}
    assert ("EODI-2026-00952", "gdelt-0b4bc835f7bf2ead") in quitadas
    comprobadas = {
        (ficha, fuente)
        for ficha in relevancia._comprobadas()
        for fuente in relevancia.comprobadas(ficha)
    }
    assert not quitadas & comprobadas
