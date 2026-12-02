"""Los duplicados que vio un lector el 2 de diciembre de 2026 y su causa.

- EODI-2025-00005 y 00335: el catálogo daba «Bruxelles» como ciudad del aeropuerto de
  Charleroi-Bruxelles-Sud, así que «L'aéroport de Bruxelles» era Charleroi. Lo mismo pasaba con
  «Warsaw airport», que era Modlin.
- EODI-2026-00311 y 00111 (Grindu y Tulcea, 52 km) y EODI-2026-00168 y 00263 (Hîrboveț y Hîrbovăț,
  97 km): el mismo dron de la misma noche en dos sitios del país; el par no llegaba al experto.
  La distancia, entre los puntos y sin instalación por objetivo (el cierre de Rzeszów no).
"""

import copy
from typing import Any

from proceso import noticias, suceso
from recogida import revisados
from tests import ejemplos


def test_el_aeropuerto_de_bruselas_no_es_charleroi_ni_el_de_varsovia_modlin() -> None:
    nom = noticias.nomenclator()
    casos = {
        "Bruxelles Lufthavn i Belgien lukker midlertidigt flytrafikken": ("EBBR",),
        "L'aéroport de Bruxelles suspend ses opérations en raison de drones": ("EBBR",),
        "Drone boven luchthaven van Brussel": ("EBBR",),
        "Aéroport de Charleroi: un drone perturbe le trafic": ("EBCI",),
        "Brussels South Charleroi Airport closed": ("EBCI",),
        "Drone sighting at Warsaw airport": ("EPWA",),
        "Dron nad lotniskiem w Warszawie": ("EPWA",),
        "Port Lotniczy Warszawa-Modlin zamknięty": ("EPMO",),
        "Lotnisko Warszawa-Radom": ("EPRA",),
    }
    assert {t: noticias.lugares_en(t, nom) for t in casos} == casos


def _incursion(id_: str, lat: float, lon: float, entra: bool = True) -> dict[str, Any]:
    ficha = copy.deepcopy(ejemplos.incidente_minimo())
    ficha["id"] = id_
    ficha["tipo"] = "incursion"
    ficha["tiempo"] = {"inicio": ejemplos.instante("2026-08-20T00:00Z", "dia")}
    ficha["lugar"] = {"punto": {"lat": lat, "lon": lon}, "radio_km": 3.0, "pais": "RO"}
    if entra:
        ficha["pruebas"] = {"entrada_exterior": True}
    return ficha


def test_dos_incursiones_de_la_misma_noche_lejos_se_preguntan() -> None:
    tulcea = _incursion("EODI-2026-09111", 45.1787, 28.80501)
    grindu = _incursion("EODI-2026-09311", 45.4, 28.21667)
    assert suceso.candidatos(tulcea, grindu)
    # No se unen sin preguntar: lo decide quien lee las fuentes.
    assert suceso.veredicto(tulcea, grindu).relacion == suceso.EXPERTO
    # Dos sobrevuelos sin entrada desde fuera, a 52 km, siguen sin preguntarse.
    assert not suceso.candidatos(
        _incursion("EODI-2026-09111", 45.1787, 28.80501, entra=False),
        _incursion("EODI-2026-09311", 45.4, 28.21667, entra=False),
    )
    # Ni dos incursiones en las dos puntas del país.
    assert not suceso.candidatos(tulcea, _incursion("EODI-2026-09999", 47.75, 22.9))


def test_el_cierre_de_un_aeropuerto_por_la_incursion_no_se_pregunta_a_120_km() -> None:
    # EODI-2025-00295 (Cześniki) y el cierre del aeropuerto de Rzeszów (EODI-2025-00386), a
    # 120,4 km: con los radios sumados (7 km) se preguntaban y el control los unía. La distancia
    # va entre los puntos, sin los radios.
    czesniki = _incursion("EODI-2025-09295", 50.705, 23.44111)
    czesniki["lugar"]["pais"] = "PL"
    rzeszow = _incursion("EODI-2025-09386", 50.11154, 22.0201)
    rzeszow["lugar"]["pais"] = "PL"
    assert suceso._distancia_km(czesniki, rzeszow) > suceso.KM_PAR_INCURSION
    assert not suceso.candidatos(czesniki, rzeszow)
    # El cierre de un aeropuerto por la incursión es su propio suceso (como el de Chopin,
    # EODI-2025-00233): con la instalación por objetivo no se pregunta ni a 97 km.
    aeropuerto = _incursion("EODI-2025-09387", 50.705, 22.07)
    aeropuerto["lugar"]["pais"] = "PL"
    assert suceso._distancia_km(czesniki, aeropuerto) < suceso.KM_PAR_INCURSION
    pueblo = copy.deepcopy(aeropuerto)
    assert suceso.candidatos(czesniki, pueblo)
    aeropuerto["objetivo"] = {
        "categoria": "aeropuerto",
        "nombre": "Rzeszów-Jasionka",
        "oaci": "EPRZ",
    }
    assert not suceso.candidatos(czesniki, aeropuerto)


def test_los_duplicados_revisados_el_2_de_diciembre() -> None:
    datos = revisados.cargar()
    unidos = {frozenset(u["registros"]): u.get("conserva") for u in datos["unir"]}
    for conserva, otro in (
        ("EODI-2025-00335", "EODI-2025-00005"),
        ("EODI-2026-00263", "EODI-2026-00168"),
        ("EODI-2026-00111", "EODI-2026-00311"),
        ("EODI-2026-00106", "EODI-2026-01054"),
        ("EODI-2026-00221", "EODI-2026-00360"),
        ("EODI-2026-00089", "EODI-2026-00085"),
    ):
        assert unidos[frozenset((conserva, otro))] == conserva
    # Los 28 pares de la auditoría AK de antes del 14 de noviembre de 2026, leídos contra sus
    # fuentes: sucesos distintos.
    distintos = suceso.pares_distintos()
    ak = [
        ("EODI-2025-00060", "EODI-2025-00073"), ("EODI-2025-00060", "EODI-2025-00099"),
        ("EODI-2025-00014", "EODI-2025-00178"), ("EODI-2025-00014", "EODI-2025-00472"),
        ("EODI-2025-00075", "EODI-2025-00197"), ("EODI-2025-00094", "EODI-2025-00069"),
        ("EODI-2025-00208", "EODI-2025-00042"), ("EODI-2025-00325", "EODI-2025-00071"),
        ("EODI-2025-00325", "EODI-2025-00042"), ("EODI-2025-00223", "EODI-2025-00211"),
        ("EODI-2025-00136", "EODI-2025-00248"), ("EODI-2025-00408", "EODI-2025-00163"),
        ("EODI-2025-00408", "EODI-2025-00092"), ("EODI-2025-00445", "EODI-2025-00131"),
        ("EODI-2025-00445", "EODI-2025-00344"), ("EODI-2025-00468", "EODI-2025-00365"),
        ("EODI-2025-00468", "EODI-2025-00382"), ("EODI-2026-00111", "EODI-2026-00313"),
        ("EODI-2026-00230", "EODI-2026-00313"), ("EODI-2026-00208", "EODI-2026-00327"),
        ("EODI-2026-00261", "EODI-2026-00303"), ("EODI-2026-00496", "EODI-2026-00148"),
        ("EODI-2026-00509", "EODI-2026-00263"), ("EODI-2026-00637", "EODI-2026-00557"),
        ("EODI-2026-00774", "EODI-2026-00538"), ("EODI-2026-00774", "EODI-2026-00541"),
        ("EODI-2026-00774", "EODI-2026-00582"), ("EODI-2026-00774", "EODI-2026-00698"),
    ]  # fmt: skip
    assert len(ak) == 28
    assert [p for p in ak if frozenset(p) not in distintos] == []
    # El motivo de cada par es la nota pública de sus relacionados (600 letras como mucho).
    assert all(
        len(e["motivo"][lengua]) <= 600 for e in datos["distintos"] for lengua in ("es", "en")
    )
