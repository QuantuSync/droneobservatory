"""Quién puede desmentir un suceso o descartar un dron, y con qué frase (proceso/negacion.py).

EODI-2026-01089 (Baia Mare, 15 de diciembre de 2026) salió «desmentida» por lo que dijo el alcalde,
Ioan Doru Dăncuș: «Până în acest moment, nicio dronă nu a intrat pe teritoriul țării noastre». La
frase es provisional y un alcalde no es la autoridad competente. Quien dijo qué era el objeto fue
el Ministerio de Defensa: «A fost identificat un balon meteorologic». La ficha salió además sin
una sola traducción ni copia archivada, y con la ciudad como objetivo de categoría «energía».

Desde el 16 de diciembre de 2026 la regla es una sola para la extracción, `decidir` (y con él el
cerrojo), la validación y la auditoría:

- una frase provisional nunca desmiente ni descarta;
- desmentir o descartar exige la autoridad competente (Defensa, Fuerzas Armadas, Policía,
  Protección Civil, aviación) o quien gestiona la instalación afectada, aunque sea de otro país;
- ninguna versión se publica sin la traducción de sus fuentes y citas ni la copia archivada de
  sus fuentes (exportacion/puerta.py);
- una localidad no es un objetivo.

Las frases son las publicadas en droneobservatory.eu/datos el 16 de diciembre de 2026 y las de
ziare.com y mediafax.ro sobre Baia Mare, leídas en sus páginas.
"""

# Las frases de las fuentes van enteras, cada caso en su línea.
# ruff: noqa: E501

import copy
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from almacen.base import Almacen
from esquema import Documento
from exportacion import puerta
from proceso import (
    auditoria_fichas,
    competencia,
    decidir,
    declaraciones,
    incidentes,
    negacion,
    protegido,
    validaciones,
)
from recogida import archivo_web
from tests.ejemplos import VOCABULARIO_MODELOS

AHORA = datetime(2026, 12, 16, 9, 17, tzinfo=UTC)
CASO = json.loads(
    (Path(__file__).parent / "negacion" / "baia_mare.json").read_text(encoding="utf-8")
)
ID = "EODI-2026-01089"
ALCALDE = "Până în acest moment, nicio dronă nu a intrat pe teritoriul țării noastre"
DEFENSA = "A fost identificat un balon meteorologic"


def _desmentida() -> Documento:
    return copy.deepcopy(CASO["desmentida"])


# --- La frase provisional ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "frase",
    [
        ALCALDE,
        "Hasta ahora no se ha encontrado ningún dron",
        "Por el momento no hay constancia de ningún dron",
        "So far no drone has been found",
        "At this stage there is no evidence of a drone",
        "Bisher wurde keine Drohne gefunden",
        "Na razie nie potwierdzono obecności drona",
        "À ce stade, aucun drone n'a été retrouvé",
        "Per ora non risulta alcun drone",
        "Até ao momento não foi detetado nenhum drone",
        "Tot nu toe is er geen drone gevonden",
        "Indtil videre er der ikke fundet nogen drone",
        "Foreløpig er det ikke funnet noen drone",
        "Än så länge har ingen drönare hittats",
        "Toistaiseksi lennokkia ei ole löydetty",
        "Esialgu drooni ei leitud",
        "Pagaidām drons nav atrasts",
        "Kol kas dronas nerastas",
        "Zatím nebyl nalezen žádný dron",
        "Zatiaľ sa nenašiel žiadny dron",
        "Zaenkrat drona niso našli",
        "Zasad nije pronađen nikakav dron",
        "Засега няма открит дрон",
        "За сада није пронађен дрон",
        "На данный момент беспилотник не обнаружен",
        "Наразі безпілотник не виявлено",
        "Μέχρι στιγμής δεν έχει εντοπιστεί drone",
        "Egyelőre nem találtak drónt",
        "Şu ana kadar herhangi bir dron tespit edilmedi",
        "Deri tani nuk është gjetur asnjë dron",
    ],
)
def test_una_frase_provisional_no_desmiente_ni_descarta(frase: str) -> None:
    assert negacion.provisional(frase)
    # Ni dicha por la autoridad competente.
    assert negacion.por_que_no_vale(frase, "Ministerul Apărării Naționale") == negacion.PROVISIONAL


@pytest.mark.parametrize(
    ("autoridad", "frase"),
    [
        # Las descartadas publicadas el 16/12/2026, cada una con la frase de su autoridad.
        ("Ministerul Apărării Naționale (MApN)", DEFENSA),
        ("Nacionalinis krizių valdymo centras", "Jie nustatė, kad radarų fiksuotos atžymos buvo paukščių būrys"),
        ("UK Airprox Board", "the track of the F15 had correlated with the perceived position of the ‘drone’"),
        ("Royal Netherlands Marechaussee", "an investigation showed no drone was detected on radar and that the object was likely a balloon."),
        ("МВР", "Дрон няма, не сме установили в този сигнал дрон"),
        ("Räddningstjänsten", "Enligt räddningstjänsten var det ett företag som genomförde en provflygning när den kraschade."),
        ("Komenda Stołeczna Policji", "pracownicy Wojskowego Instytutu Technicznego Uzbrojenia z Zielonki utracili łączność z maszyną ćwiczebną"),
        ("AAC", "AAC explică ce au observat, de fapt, oamenii pe cerul Capitalei"),
        ("Politiet i Innlandet", "Ja, politiet holder på med dronetrening på Lillehammer"),
        ("Żandarmeria Wojskowa", "znaleziony fragment należy do skrzydła bezzałogowego statku powietrznego pochodzenia polskiego"),
        ("Jandarmeria militară poloneză", "a anunţat pierderea unei drone în timpul unor zboruri de testare la poligonul din Ustka."),
        ("IGSU", "Nu a fost o dronă, ci un balon meteorologic"),
        ("Poliția Română", "Nu a fost o dronă"),
        ("Protección Civil", "No era un dron, era un globo"),
    ],
)  # fmt: skip
def test_la_autoridad_competente_desmiente_y_descarta(autoridad: str, frase: str) -> None:
    assert negacion.provisional(frase) is None
    assert negacion.competente(autoridad)
    assert negacion.por_que_no_vale(frase, autoridad) is None


@pytest.mark.parametrize(
    "autoridad",
    [
        "Ioan Doru Dăncuș",
        "Primăria Municipiului Baia Mare",
        "Primarul municipiului Baia Mare",
        "Alcalde de Rota",
        "Ayuntamiento de Getafe",
        "Bürgermeister von Geilenkirchen",
        "Maire de Brest",
        "Sindaco di Catania",
        "Burmistrz Hajnówki",
        "Mayor of Lakenheath",
        "Concejal de Seguridad",
        "Councillor John Smith",
        "Diputado del Congreso",
        "MP for West Suffolk",
        "Polish government spokesman",
        "Guvernul României",
    ],
)
def test_un_alcalde_un_concejal_o_un_politico_no_basta(autoridad: str) -> None:
    assert not negacion.competente(autoridad)
    assert negacion.por_que_no_vale("No hubo ningún dron", autoridad) == negacion.NO_COMPETENTE
    # Ni aunque el extractor lo llame gobierno o ministerio.
    assert negacion.por_que_no_vale("No hubo ningún dron", autoridad, None, "gobierno")
    assert negacion.por_que_no_vale("No hubo ningún dron", autoridad, None, "ministerio")


def test_el_estado_mayor_no_es_un_alcalde() -> None:
    # «Mayor» es también el Estado Mayor: no cuenta como político.
    assert negacion.competente("Estado Mayor de la Defensa")
    assert negacion.competente("Statul Major al Apărării")


# --- Quien gestiona la instalación afectada ---------------------------------------------------


def _con_objetivo(categoria: str, nombre: str, pais: str, **mas: Any) -> Documento:
    return {"objetivo": {"categoria": categoria, "nombre": nombre, **mas}, "lugar": {"pais": pais}}


@pytest.mark.parametrize(
    ("autoridad", "ficha"),
    [
        # EODI-2026-00937: la Marina de EE. UU. en Sigonella (Italia).
        ("US Navy", _con_objetivo("base_militar", "Naval Air Station Sigonella", "IT")),
        ("Naval Air Station Sigonella", _con_objetivo("aeropuerto", "Sigonella", "IT", oaci="LICZ")),
        # EODI-2026-00821: la USAF en RAF Lakenheath (Reino Unido), una base con código OACI.
        ("U.S. Air Force 48th Fighter Wing", _con_objetivo("aeropuerto", "RAF Lakenheath", "GB", oaci="EGUL")),
        ("United States Air Forces in Europe", _con_objetivo("aeropuerto", "RAF Lakenheath", "GB", oaci="EGUL")),
        # EODI-2025-00225: la fuerza de la OTAN en su base de Geilenkirchen (Alemania).
        ("NATO Airborne Early Warning & Control Force Geilenkirchen", _con_objetivo("base_militar", "NATO Air Base Geilenkirchen", "DE")),
        # El gestor de un aeropuerto, en el suyo.
        ("Fraport", _con_objetivo("aeropuerto", "Flughafen Frankfurt", "DE", oaci="EDDF")),
        ("Brussels Airport", _con_objetivo("aeropuerto", "Brussels Airport", "BE", oaci="EBBR")),
    ],
)  # fmt: skip
def test_quien_gestiona_la_instalacion_afectada_puede_negar(
    autoridad: str, ficha: Documento
) -> None:
    assert negacion.gestiona(autoridad, ficha)
    assert negacion.puede_negar(autoridad, ficha)
    assert negacion.por_que_no_vale("There was no drone", autoridad, ficha) is None


SIGONELLA = "The UAS [unmanned aircraft systems] were actively monitored and did not impact base residents or critical infrastructure"


def _sigonella(con_base: bool = True) -> tuple[Documento, list[str]]:
    """EODI-2026-00937 como estaba: notificada, con la noticia de Stars and Stripes y, si se pide,
    la base de Sigonella como instalación afectada."""
    ficha = _recien_extraida(CASO["desmentida"]["fuentes"][0])
    noticia = ficha["fuentes"][0]
    noticia.update(
        medio="stripes.com", idioma="en",
        enlace="https://stripes.com/branches/navy/2026-11-23/drones-sigonella-iran-sicily-navy-23552110.html",
        frase_origen="near Naval Air Station Sigonella on the Italian island of Sicily",
    )  # fmt: skip
    ficha["lugar"] = {"pais": "IT", "nivel": "instalacion", "suceso": "Base aerea di Sigonella"}
    if con_base:
        ficha["objetivo"] = {
            "categoria": "aeropuerto",
            "nombre": "Base aerea di Sigonella",
            "oaci": "LICZ",
        }
    return ficha, [noticia["enlace"]]


def test_la_marina_de_eeuu_habla_de_su_base_de_sigonella() -> None:
    # EODI-2026-00937 (20/11/2026): la frase es de la Marina de EE. UU., autoridad de otro país
    # que el del lugar (Italia), y la extracción la descartaba. Gestiona la base: vale.
    de_la_marina = [{
        "afirma": "drones", "autoridad": "U.S. Naval Forces Europe-Africa", "pais": "US",
        "categoria": "fuerzas_armadas", "frase": SIGONELLA, "fuente": 1,
    }]  # fmt: skip
    ficha, enviadas = _sigonella()
    assert declaraciones.habla_de_lo_suyo(de_la_marina[0], ficha)
    resultado = decidir.aplicar(declaraciones.aplicar(ficha, de_la_marina, enviadas))
    assert resultado["estado"]["actual"] == "confirmado"
    assert resultado["presencia_dron"] == "confirmada"
    # La auditoría Y (autoridad de otro país sin frase que lo nombre) tampoco la señala.
    assert auditoria_fichas.autoridades_de_otro_pais(resultado) == []
    # Sin la base como instalación afectada, la autoridad de otro país sigue sin cambiar nada: ni
    # la Marina de EE. UU. sobre un pueblo de Sicilia, ni otro gobierno sobre la base.
    sin_base, enviadas = _sigonella(con_base=False)
    assert not declaraciones.habla_de_lo_suyo(de_la_marina[0], sin_base)
    igual = declaraciones.aplicar(sin_base, de_la_marina, enviadas)
    assert igual["estado"]["actual"] == "notificado" and igual["presencia_dron"] == "no_confirmada"
    de_otro_gobierno = [{**de_la_marina[0], "autoridad": "Gobierno de Letonia", "pais": "LV",
                         "categoria": "gobierno"}]  # fmt: skip
    ficha, enviadas = _sigonella()
    assert not declaraciones.habla_de_lo_suyo(de_otro_gobierno[0], ficha)
    assert (
        declaraciones.aplicar(ficha, de_otro_gobierno, enviadas)["estado"]["actual"] == "notificado"
    )


def test_la_usaf_en_lakenheath_habla_pero_no_afirma_el_dron() -> None:
    # EODI-2026-00821 (13/11/2026): la USAF gestiona RAF Lakenheath y su declaración vale, pero
    # solo dice que respondió a una sospecha: el suceso queda confirmado y el dron, sin confirmar.
    ficha, enviadas = _sigonella()
    ficha["lugar"] = {"pais": "GB", "nivel": "instalacion", "suceso": "RAF Lakenheath"}
    ficha["objetivo"] = {"categoria": "aeropuerto", "nombre": "RAF Lakenheath", "oaci": "EGUL"}
    de_la_usaf = [{
        "afirma": "incidente", "autoridad": "US Air Force", "pais": "US",
        "categoria": "fuerzas_armadas", "fuente": 1,
        "frase": "US Air Force personnel at the RAF Lakenheath base in Britain responded to \"suspected unauthorised drone activity\" on Friday evening",
    }]  # fmt: skip
    assert declaraciones.habla_de_lo_suyo(de_la_usaf[0], ficha)
    resultado = decidir.aplicar(declaraciones.aplicar(ficha, de_la_usaf, enviadas))
    assert resultado["estado"]["actual"] == "confirmado"
    assert resultado["presencia_dron"] == "no_confirmada"


def test_sin_instalacion_afectada_el_gestor_no_basta() -> None:
    # El gestor de un aeropuerto no puede negar lo que pasa fuera de él, ni un alcalde gestiona
    # la base de su pueblo.
    assert not negacion.puede_negar("Fraport", {"lugar": {"pais": "DE"}})
    assert not negacion.puede_negar(
        "Fraport", _con_objetivo("energia", "Kernkraftwerk Biblis", "DE")
    )
    base = _con_objetivo("base_militar", "NATO Air Base Geilenkirchen", "DE")
    assert not negacion.puede_negar("Bürgermeister von Geilenkirchen", base)
    # La policía de una ciudad lleva su nombre, como el aeropuerto, y no lo gestiona: la de otro
    # país sigue sin cambiar el incidente.
    kastrup = _con_objetivo("aeropuerto", "Københavns Lufthavn", "DK", oaci="EKCH")
    assert not negacion.gestiona("Københavns Politi", kastrup)
    assert negacion.gestiona("Københavns Lufthavne", kastrup)
    sueca = {"autoridad": "Københavns Politi", "pais": "SE", "categoria": "policia"}
    assert not declaraciones.habla_de_lo_suyo(sueca, kastrup)


# --- La extracción ----------------------------------------------------------------------------

# Las declaraciones que sacó el extractor de las dos noticias, tal cual (base, 15/12/2026).
DEL_ALCALDE = [
    {"afirma": "incidente", "autoridad": "Primăria Municipiului Baia Mare", "categoria": "gobierno",
     "frase": "Primarul municipiului, Ioan Doru Dăncuș, a precizat că alerta a fost declanșată preventiv",
     "fuente": 1, "pais": "RO"},
    {"afirma": "niega_incidente", "autoridad": "Ioan Doru Dăncuș", "categoria": "gobierno",
     "frase": ALCALDE, "fuente": 1, "pais": "RO"},
]  # fmt: skip
DE_DEFENSA = [
    {"afirma": "sin_drones", "autoridad": "Ministerul Apărării Naționale", "categoria": "ministerio",
     "frase": "„A fost identificat un balon meteorologic”, a declarat colonelul Daniel Nistor.",
     "fuente": 1, "pais": "RO"},
]  # fmt: skip


def _recien_extraida(noticia: Documento) -> Documento:
    ficha = _desmentida()
    ficha["fuentes"] = [copy.deepcopy(noticia)]
    ficha["estado"] = {
        "actual": "notificado",
        "historial": [
            {"estado": "notificado", "fecha": noticia["fecha"], "fuente_id": noticia["id"]}
        ],
    }
    ficha["presencia_dron"] = "no_confirmada"
    ficha["afirmaciones"] = []
    ficha["control"].pop("motivo_desmentido", None)
    ficha.pop("objetivo", None)
    return ficha


def test_la_extraccion_no_desmiente_con_la_frase_del_alcalde() -> None:
    ziare = CASO["desmentida"]["fuentes"][0]
    resultado = declaraciones.aplicar(_recien_extraida(ziare), DEL_ALCALDE, [ziare["enlace"]])
    assert resultado["estado"]["actual"] != "desmentido"
    assert "desmentido" not in [p["estado"] for p in resultado["estado"]["historial"]]
    assert "motivo_desmentido" not in resultado["control"]
    assert resultado["presencia_dron"] == "no_confirmada"
    # Sus palabras quedan en la ficha como lo que son: una fuente más.
    assert ALCALDE in [f["frase_origen"] for f in resultado["fuentes"]]


def test_la_extraccion_descarta_con_la_frase_de_defensa() -> None:
    mediafax = CASO["unida"]["fuentes"][0]
    resultado = declaraciones.aplicar(_recien_extraida(mediafax), DE_DEFENSA, [mediafax["enlace"]])
    assert resultado["presencia_dron"] == "descartada"
    # Quién lo descarta queda dicho con su fuente, y la regla lo lee de ahí.
    decision = decidir.decidir_presencia(resultado)
    assert (decision.valor, decision.regla) == ("descartada", decidir.DESCARTADA)
    fuente = next(f for f in resultado["fuentes"] if f["id"] == decision.fuente_id)
    assert fuente["medio"].startswith("Ministerul Apărării Naționale")
    assert validaciones.errores_negacion(resultado) == []


def test_la_misma_frase_de_un_alcalde_no_descarta() -> None:
    mediafax = CASO["unida"]["fuentes"][0]
    del_alcalde = [{**DE_DEFENSA[0], "autoridad": "Primarul municipiului", "categoria": "gobierno"}]
    resultado = declaraciones.aplicar(_recien_extraida(mediafax), del_alcalde, [mediafax["enlace"]])
    assert resultado["presencia_dron"] == "no_confirmada"


# --- El sitio que decide, la validación, el cerrojo y la auditoría, con la ficha real ---------


def test_baia_mare_el_desmentido_del_alcalde_no_vale() -> None:
    guardada = _desmentida()
    assert guardada["estado"]["actual"] == "desmentido"
    assert negacion.desmentido_sin_base(guardada) == negacion.PROVISIONAL
    # La validación no la admite y la auditoría la señala (AN) con el objetivo (AO).
    mensajes = [e.mensaje for e in validaciones.errores_negacion(guardada)]
    assert any(m.startswith("desmentido sin base (provisional)") for m in mensajes)
    assert [e.ruta for e in validaciones.errores_objetivo(guardada)] == ["objetivo"]
    auditoria = auditoria_fichas.auditar([guardada])
    assert auditoria["AN"] == [ID] and auditoria["AO"] == [ID]


def test_baia_mare_queda_confirmada_por_defensa_y_el_dron_descartado() -> None:
    decidida = decidir.aplicar(_desmentida())
    # El suceso lo cuenta el Ministerio de Defensa: confirmado, con el desmentido en el historial
    # y el motivo del paso que lo deja confirmado.
    assert decidida["estado"]["actual"] == "confirmado"
    pasos = decidida["estado"]["historial"]
    assert [p["estado"] for p in pasos] == ["notificado", "confirmado", "desmentido", "confirmado"]
    assert pasos[-1]["fuente_id"] == "gdelt-93b52eacbe1094b5-declaracion-3"
    assert "provisional" in pasos[-1]["motivo"]["es"] and "provisional" in pasos[-1]["motivo"]["en"]
    assert "motivo_desmentido" not in decidida["control"]
    # El dron lo descarta el Ministerio de Defensa con su frase, no el alcalde ni el periódico.
    assert decidida["presencia_dron"] == "descartada"
    decision = decidir.decidir_presencia(decidida)
    assert decision.regla == decidir.DESCARTADA
    fuente = next(f for f in decidida["fuentes"] if f["id"] == decision.fuente_id)
    assert fuente["es_autoridad"] and DEFENSA in fuente["frase_origen"]
    # Una localidad no es un objetivo.
    assert "objetivo" not in decidida
    # Y así valida, la auditoría no la señala y la P (rebajada sin cierre) la da por cerrada:
    # la declaración dice quién la rebaja y cuándo.
    assert validaciones.errores_negacion(decidida) == []
    assert validaciones.errores_objetivo(decidida) == []
    auditoria = auditoria_fichas.auditar([decidida])
    assert auditoria["AN"] == [] and auditoria["AO"] == [] and auditoria["P"] == []
    # Decidir dos veces da lo mismo.
    assert decidir.aplicar(decidida) == decidida


def test_baia_mare_con_las_citas_revisadas_de_defensa() -> None:
    # Las dos frases del Ministerio de Defensa leídas en digi24.ro (configuracion/
    # incidentes_revisados.json): la que cuenta el suceso lo confirma, la que dice qué era el
    # objeto descarta el dron, y la auditoría P la da por cerrada con esa declaración.
    from recogida import revisados

    citas = [c for c in revisados.cargar()["citas"] if c["incidente"] == ID]
    assert {(c.get("declaracion") or {}).get("afirma") for c in citas} >= {
        "incidente",
        "sin_drones",
    }
    con_citas = revisados.con_citas(_desmentida(), citas)
    decidida = decidir.aplicar(revisados.reconfirmar(con_citas, citas, revisados.instante(AHORA)))
    assert decidida["estado"]["actual"] == "confirmado"
    assert [p["estado"] for p in decidida["estado"]["historial"]][-2:] == [
        "desmentido",
        "confirmado",
    ]
    assert decidida["presencia_dron"] == "descartada"
    decision = decidir.decidir_presencia(decidida)
    fuente = next(f for f in decidida["fuentes"] if f["id"] == decision.fuente_id)
    assert fuente["medio"].startswith("Ministerul Apărării Naționale")
    assert "balon meteorologic" in fuente["frase_origen"]
    assert "globo meteorológico" in decidida["titulo"]["es"]
    assert "weather balloon" in decidida["titulo"]["en"]
    auditoria = auditoria_fichas.auditar([decidida])
    assert not any(auditoria[letra] for letra in ("P", "T", "AJ", "AN", "AO"))


def test_baia_mare_sin_defensa_vuelve_a_lo_que_habia_antes_del_desmentido() -> None:
    # Solo con la noticia del alcalde (como se publicó): sin autoridad competente que cuente el
    # suceso, el desmentido se quita y la presencia sigue sin confirmar.
    solo_ziare = _desmentida()
    solo_ziare["fuentes"] = solo_ziare["fuentes"][:3]
    solo_ziare["afirmaciones"] = [
        a for a in solo_ziare["afirmaciones"] if a["fuente_id"] == "gdelt-0674fd9a714a124a"
    ]
    solo_ziare["presencia_dron"] = "no_confirmada"
    decidida = decidir.aplicar(solo_ziare)
    assert decidida["estado"]["actual"] != "desmentido"
    assert decidida["presencia_dron"] == "no_confirmada"
    assert "motivo_desmentido" not in decidida["control"]
    assert validaciones.errores_negacion(decidida) == []


def test_el_cerrojo_no_guarda_el_desmentido_del_alcalde(monkeypatch: pytest.MonkeyPatch) -> None:
    # Como en la base: la versión desmentida guardada (el 15/12 el cerrojo la retuvo frente a
    # «confirmado» al unirse la nota de Defensa). Con la regla, lo guardado no es lo que dice
    # ninguna autoridad competente: no se protege y pasa lo que decide la regla.
    monkeypatch.setattr(protegido, "modo", lambda: protegido.APLICAR)
    almacen = Almacen.abrir()
    with monkeypatch.context() as sin_regla:
        sin_regla.setattr(decidir, "aplicar", lambda incidente, *_: incidente)
        sin_regla.setattr(validaciones, "errores_negacion", lambda _: [])
        sin_regla.setattr(validaciones, "errores_objetivo", lambda _: [])
        almacen.guardar_incidente(_desmentida(), AHORA, VOCABULARIO_MODELOS)
    guardada = almacen.incidente(ID)
    assert guardada is not None and guardada["estado"]["actual"] == "desmentido"
    assert not protegido._decidido_por_autoridad(guardada, "estado")
    almacen.guardar_incidente(_desmentida(), AHORA + timedelta(hours=1), VOCABULARIO_MODELOS)
    actual = almacen.incidente(ID)
    assert actual is not None
    assert actual["estado"]["actual"] == "confirmado"
    assert actual["presencia_dron"] == "descartada"
    assert "objetivo" not in actual
    assert not almacen.controles(protegido.PREFIJO_FALLO)


def test_la_revision_vuelve_a_guardar_lo_que_ya_no_cumple_la_regla(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Una ficha guardada antes de la regla que nada vuelve a guardar se quedaba con lo de antes,
    # que no valida y no se publica: en el ensayo del 16/12/2026, EODI-2025-00314 («Kiel» de
    # objetivo), 2026-00489, 00677 y 00777. La revisión de cada recogida la vuelve a guardar.
    from recogida import revisados

    almacen = Almacen.abrir()
    with monkeypatch.context() as sin_regla:
        sin_regla.setattr(decidir, "aplicar", lambda incidente, *_: incidente)
        sin_regla.setattr(validaciones, "errores_negacion", lambda _: [])
        sin_regla.setattr(validaciones, "errores_objetivo", lambda _: [])
        almacen.guardar_incidente(_desmentida(), AHORA, VOCABULARIO_MODELOS)
    guardada = almacen.incidente(ID)
    assert guardada is not None and revisados.fuera_de_la_regla(guardada)
    monkeypatch.setattr(revisados, "cargar", lambda *_: {})
    hechos = revisados.corregir(almacen, AHORA + timedelta(hours=1), VOCABULARIO_MODELOS)
    assert hechos.sin_base == [ID] and hechos.sin_guardar == []
    actual = almacen.incidente(ID)
    assert actual is not None and not revisados.fuera_de_la_regla(actual)
    assert actual["estado"]["actual"] == "confirmado" and "objetivo" not in actual
    # Y la siguiente recogida ya no tiene nada que volver a guardar.
    otra = revisados.corregir(almacen, AHORA + timedelta(hours=2), VOCABULARIO_MODELOS)
    assert otra.sin_base == []


def test_el_desmentido_de_la_competente_sigue_valiendo() -> None:
    # La noticia del alcalde sola, si quien niega el suceso es el Ministerio de Defensa y sin
    # frase provisional: el desmentido vale como siempre.
    ficha = _desmentida()
    ficha["fuentes"] = ficha["fuentes"][:3]
    ficha["afirmaciones"] = [
        a for a in ficha["afirmaciones"] if a["fuente_id"] == "gdelt-0674fd9a714a124a"
    ]
    niega = next(f for f in ficha["fuentes"] if f["id"].endswith("0674fd9a714a124a-declaracion-2"))
    niega["medio"] = "Ministerul Apărării Naționale (declaración oficial citada en ziare.com)"
    niega["frase_origen"] = "Nicio dronă nu a intrat pe teritoriul țării noastre"
    assert negacion.desmentido_sin_base(ficha) is None
    assert competencia.corregir_desmentido(ficha) is None
    assert decidir.decidir_estado(ficha).valor == "desmentido"


# --- Una localidad no es un objetivo ----------------------------------------------------------


@pytest.mark.parametrize(
    ("objetivo", "lugar"),
    [
        # Los publicados el 16/12/2026 que eran un lugar.
        ({"categoria": "energia", "nombre": "Baia Mare"}, {"pais": "RO", "localidad": "Baia Mare"}),
        ({"categoria": "otra", "nombre": "Kiel"}, {"pais": "DE"}),
        ({"categoria": "otra", "nombre": "Copenhagen"}, {"pais": "DK", "localidad": "Copenaghen"}),
        ({"categoria": "otra", "nombre": "Krāslava"}, {"pais": "LV"}),
        ({"categoria": "otra", "nombre": "exclusive economic zone"}, {"pais": "BG", "region": "Dobrich"}),
    ],
)  # fmt: skip
def test_una_localidad_una_region_o_una_zona_no_es_un_objetivo(
    objetivo: Documento, lugar: Documento
) -> None:
    assert incidentes.objetivo_es_un_lugar(objetivo, lugar)


@pytest.mark.parametrize(
    ("objetivo", "lugar"),
    [
        ({"categoria": "puerto", "nombre": "Eemshaven"}, {"pais": "NL", "localidad": "Eemshaven"}),
        ({"categoria": "puerto", "nombre": "Køge Havn"}, {"pais": "DK", "localidad": "Køge"}),
        ({"categoria": "puerto", "nombre": "Portul Constanța"}, {"pais": "RO"}),
        ({"categoria": "base_militar", "nombre": "Île Longue"}, {"pais": "FR"}),
        ({"categoria": "base_militar", "nombre": "Camp Elsenborn"}, {"pais": "BE", "localidad": "Elsenborn"}),
        ({"categoria": "base_militar", "nombre": "Base navale de Toulon"}, {"pais": "FR", "localidad": "Toulon"}),
        ({"categoria": "energia", "nombre": "Kerncentrale Doel"}, {"pais": "BE"}),
        ({"categoria": "energia", "nombre": "Loviisan ydinvoimalaitos"}, {"pais": "FI"}),
        ({"categoria": "energia", "nombre": "Auvere elektrijaam"}, {"pais": "EE"}),
        ({"categoria": "energia", "nombre": "Orano La Hague"}, {"pais": "FR"}),
        ({"categoria": "otra", "nombre": "Brians 1"}, {"pais": "ES"}),
        ({"categoria": "otra", "nombre": "USA's ambassade i København"}, {"pais": "DK", "localidad": "København"}),
        ({"categoria": "aeropuerto", "nombre": "Schiphol", "oaci": "EHAM"}, {"pais": "NL", "localidad": "Schiphol"}),
        ({"categoria": "energia"}, {"pais": "BG"}),
    ],
)  # fmt: skip
def test_una_instalacion_con_nombre_si_es_un_objetivo(
    objetivo: Documento, lugar: Documento
) -> None:
    assert not incidentes.objetivo_es_un_lugar(objetivo, lugar)


# --- La puerta: ni sin traducción ni sin copia archivada --------------------------------------

ZIARE = "https://ziare.com/drona-romania/panica-telefoanele-locuitorilor-baia-mare-2053907"
COPIA = {"enlace": f"https://web.archive.org/web/20261215220000/{ZIARE}",
         "fecha": "2026-12-15T22:00:00Z"}  # fmt: skip


def _entrada(traducida: bool, archivada: bool) -> Documento:
    """La entrada pública de Baia Mare como salió (sin nada) o como debe salir."""
    fuente: Documento = {
        "id": "gdelt-0674fd9a714a124a", "enlace": ZIARE, "idioma": "ro",
        "fecha": {"valor": "2026-12-15T19:30Z", "precision": "aproximada"},
        "frase_origen": "Locuitorii din Baia Mare au primit marți seară, 15 decembrie, un mesaj RO-Alert",
    }  # fmt: skip
    afirmacion: Documento = {
        "campo": "presencia_dron", "fuente_id": fuente["id"],
        "cita": "Posibilă incursiune de drone în spațiul aerian național.",
    }  # fmt: skip
    if traducida:
        fuente["traduccion"] = {"es": "Los vecinos de Baia Mare recibieron…", "en": "Residents…"}
        afirmacion["cita_traduccion"] = {"es": "Posible incursión…", "en": "Possible incursion…"}
    if archivada:
        fuente["copia_archivada"] = COPIA
    return {"id": ID, "fuentes": [fuente], "afirmaciones_publicas": [afirmacion]}


def test_a_la_entrada_de_baia_mare_le_faltaba_todo() -> None:
    falta = puerta.faltas(_entrada(traducida=False, archivada=False))
    assert set(falta) == {puerta.SIN_TRADUCCION, puerta.SIN_COPIA}
    assert len(falta[puerta.SIN_TRADUCCION]) == 2 and falta[puerta.SIN_COPIA] == [ZIARE]
    assert puerta.faltas(_entrada(traducida=True, archivada=False)) == {puerta.SIN_COPIA: [ZIARE]}
    assert set(puerta.faltas(_entrada(traducida=False, archivada=True))) == {puerta.SIN_TRADUCCION}
    assert puerta.faltas(_entrada(traducida=True, archivada=True)) == {}
    # Dentro de un GeoJSON, igual.
    assert puerta.faltas({"type": "Feature", "properties": _entrada(False, False)})


def test_una_traduccion_a_medias_no_es_una_traduccion() -> None:
    entrada = _entrada(traducida=True, archivada=True)
    entrada["fuentes"][0]["traduccion"] = {"es": "Los vecinos de Baia Mare recibieron…"}
    assert set(puerta.faltas(entrada)) == {puerta.SIN_TRADUCCION}


def test_lo_que_ya_sale_sin_copia_no_retiene_la_version_nueva() -> None:
    # La versión publicada ya enseña esa fuente sin copia ni traducción: retener la nueva no se
    # las daría. Una fuente nueva sí espera las suyas.
    publicada = _entrada(traducida=False, archivada=False)
    assert puerta.faltas(_entrada(traducida=False, archivada=False), publicada) == {}
    nueva = _entrada(traducida=False, archivada=False)
    otra = "https://mediafax.ro/social/raed-arafat-dezminte-23860518"
    nueva["fuentes"].append({"id": "gdelt-93b52eacbe1094b5", "enlace": otra, "idioma": "ro",
                             "fecha": {"valor": "2026-12-15T21:00Z"}, "frase_origen": DEFENSA})  # fmt: skip
    assert puerta.faltas(nueva, publicada) == {
        puerta.SIN_TRADUCCION: [DEFENSA], puerta.SIN_COPIA: [otra],
    }  # fmt: skip


def test_el_enlace_caido_sin_copia_no_se_espera() -> None:
    entrada = _entrada(traducida=True, archivada=False)
    entrada["fuentes"][0]["enlace_caido"] = True
    assert puerta.faltas(entrada) == {}


def test_la_version_espera_y_sale_al_acabar_el_plazo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(archivo_web.VARIABLE_DATOS, str(tmp_path))
    almacen = Almacen.abrir()
    entrada = _entrada(traducida=True, archivada=False)
    espera = puerta.Espera(almacen, AHORA)
    assert espera.activa
    assert espera.motivos(ID, entrada, None) == [puerta.SIN_COPIA]
    espera.anotar()
    # Queda apuntado desde cuándo espera, y su enlace va al servicio de copias.
    assert (almacen.cursor(puerta.CURSOR_ESPERA) or {})["fichas"] == {ID: "2026-12-16T09:17:00Z"}
    assert archivo_web.enlaces_pendientes(tmp_path) == {ZIARE: "2026-12-15T19:30Z"}
    # Una hora antes del plazo sigue esperando; al cumplirse, sale sin copia y se sigue pidiendo.
    casi = puerta.Espera(almacen, AHORA + puerta.PLAZO_ESPERA - timedelta(hours=1))
    assert casi.motivos(ID, entrada, None) == [puerta.SIN_COPIA]
    cumplido = puerta.Espera(almacen, AHORA + puerta.PLAZO_ESPERA)
    assert cumplido.motivos(ID, entrada, None) == []
    cumplido.anotar()
    assert archivo_web.enlaces_pendientes(tmp_path) == {ZIARE: "2026-12-15T19:30Z"}
    # Con la copia ya no espera nadie, y el servicio de copias deja de tener pendientes.
    con_copia = puerta.Espera(almacen, AHORA + timedelta(hours=2))
    assert con_copia.motivos(ID, _entrada(traducida=True, archivada=True), None) == []
    con_copia.anotar()
    assert (almacen.cursor(puerta.CURSOR_ESPERA) or {})["fichas"] == {}
    assert archivo_web.enlaces_pendientes(tmp_path) == {}


def test_la_revision_de_una_ficha_que_espera_no_rompe_la_invariante(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Ensayo del 16/12/2026: EODI-2026-01089 seguía publicada en su versión anterior mientras la
    # nueva, con el titular revisado, esperaba su traducción y su copia, y la invariante I3 (dato
    # revisado distinto de su revisión) daba la recogida por fallida. Lo que espera no está roto.
    from exportacion import publicar
    from proceso import invariantes

    monkeypatch.setattr(puerta, "marcadas", lambda *_: {})
    almacen = Almacen.abrir()
    with monkeypatch.context() as sin_regla:
        sin_regla.setattr(decidir, "aplicar", lambda incidente, *_: incidente)
        sin_regla.setattr(validaciones, "errores_negacion", lambda _: [])
        sin_regla.setattr(validaciones, "errores_objetivo", lambda _: [])
        sin_regla.setattr(decidir, "distinto_de_su_revision", lambda _: [])
        almacen.guardar_incidente(_desmentida(), AHORA, VOCABULARIO_MODELOS)
        # Publicada como estaba, antes de la revisión y sin esperar a nada (aún no había
        # servicio de copias).
        puerta.dar_pase(almacen, AHORA, [ID])
        publicar.publicar(almacen, AHORA, tmp_path / "publicacion")
    assert almacen.publicado()[ID]["estado"] == puerta.PUBLICADA
    # Una hora después llega la regla y, con ella, la versión nueva con el titular revisado y las
    # citas de Defensa leídas en digi24.ro; el servicio de copias existe y la versión espera las
    # copias de esas fuentes nuevas.
    monkeypatch.setenv(archivo_web.VARIABLE_DATOS, str(tmp_path / "archivo"))
    despues = AHORA + timedelta(hours=1)
    from recogida import revisados

    citas = [c for c in revisados.cargar()["citas"] if c["incidente"] == ID]
    nueva = revisados.con_citas(_desmentida(), citas)
    almacen.guardar_incidente(nueva, despues, VOCABULARIO_MODELOS)
    puerta.dar_pase(almacen, despues)
    publicar.publicar(almacen, despues, tmp_path / "publicacion")
    assert ID in (almacen.cursor(puerta.CURSOR_ESPERA) or {})["fichas"]
    publicada = almacen.publicado_interno({ID})[ID]
    assert publicada["estado"]["actual"] == "desmentido"
    assert decidir.distinto_de_su_revision(publicada) == ["titulo"]
    assert invariantes.comprobar(almacen, despues)[invariantes.I3] == []
    # Sin la espera (pasado el plazo sale la versión nueva), la invariante vuelve a mirar.
    almacen.guardar_cursor(puerta.CURSOR_ESPERA, {"fichas": {}})
    assert invariantes.comprobar(almacen, despues)[invariantes.I3] == [f"{ID} titulo"]


def test_la_copia_no_retiene_la_correccion_de_una_publicada_que_no_cumple(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # La tarde del 16/12/2026: EODI-2026-01089 seguía «desmentido» por el alcalde en la web, con
    # la versión corregida ya traducida esperando la copia del comunicado de mapn.ro, que Internet
    # Archive no conseguía guardar. Lo publicado no cumple la regla: la corrección no espera.
    monkeypatch.setenv(archivo_web.VARIABLE_DATOS, str(tmp_path))
    almacen = Almacen.abrir()
    publicada = _entrada(traducida=True, archivada=True)
    nueva = _entrada(traducida=True, archivada=True)
    mapn = "https://www.mapn.ro/cpresa/19522_informa%C8%9Bie-de-presa"
    nueva["fuentes"].append({
        "id": "oficial-mapn", "enlace": mapn, "idioma": "ro",
        "fecha": {"valor": "2026-12-16T00:00Z"}, "frase_origen": DEFENSA,
        "traduccion": {"es": "Se identificó un globo meteorológico", "en": "A weather balloon"},
    })  # fmt: skip
    assert puerta.faltas(nueva, publicada) == {puerta.SIN_COPIA: [mapn]}
    internos = {ID: _desmentida()}
    monkeypatch.setattr(Almacen, "publicado_interno", lambda self, ids: internos)
    assert negacion.desmentido_sin_base(internos[ID]) is not None
    espera = puerta.Espera(almacen, AHORA)
    assert espera.motivos(ID, nueva, publicada) == []
    # La copia se sigue pidiendo.
    espera.anotar()
    assert list(archivo_web.enlaces_pendientes(tmp_path)) == [mapn]
    # La traducción sí se espera siempre, aunque lo publicado no cumpla.
    sin_traducir = copy.deepcopy(nueva)
    sin_traducir["fuentes"][1].pop("traduccion")
    assert puerta.Espera(almacen, AHORA).motivos(ID, sin_traducir, publicada) == [
        puerta.SIN_COPIA, puerta.SIN_TRADUCCION,
    ]  # fmt: skip
    # Y si lo publicado cumple la regla, la versión nueva espera su copia como cualquiera.
    internos[ID] = decidir.aplicar(_desmentida())
    assert not validaciones.errores_negacion(internos[ID])
    assert not validaciones.errores_objetivo(internos[ID])
    assert puerta.Espera(almacen, AHORA).motivos(ID, nueva, publicada) == [puerta.SIN_COPIA]
    # Una ficha nueva (sin versión publicada) espera siempre.
    assert puerta.Espera(almacen, AHORA).motivos(ID, nueva, None) == [puerta.SIN_COPIA]


def test_sin_servicio_de_copias_nada_espera(monkeypatch: pytest.MonkeyPatch) -> None:
    # Una base de prueba o un equipo sin el servicio: ninguna copia llegaría nunca.
    monkeypatch.delenv(archivo_web.VARIABLE_DATOS, raising=False)
    espera = puerta.Espera(Almacen.abrir(), AHORA)
    assert not espera.activa
    assert espera.motivos(ID, _entrada(traducida=False, archivada=False), None) == []
    # La espera de una traducción o de una copia no es una ficha en su versión anterior.
    assert {puerta.SIN_TRADUCCION, puerta.SIN_COPIA} <= puerta.NORMALES


def test_el_servicio_de_copias_atiende_antes_a_la_ficha_que_espera(tmp_path: Path) -> None:
    antiguo = "https://example.org/nota-antigua"
    momento = datetime(2026, 12, 16, 9, 45, tzinfo=UTC)
    vivo = [archivo_web.Comprobacion(archivo_web.VIVO, "").documento(momento)]
    estado: dict[str, dict[str, Any]] = {
        antiguo: {"fecha": "2026-12-16T08:00Z", "comprobaciones": vivo,
                  "buscada": "2026-12-16T09:00:00Z"},
        ZIARE: {"fecha": "2026-12-15T19:30Z", "comprobaciones": vivo,
                "buscada": "2026-12-16T09:00:00Z", "espera": True},
    }  # fmt: skip
    # Los dos se pueden pedir: el de la ficha que espera va primero aunque su fuente sea anterior.
    assert archivo_web.tareas(estado, momento).pedir == [ZIARE, antiguo]
    # Pedido hace una hora: el de la ficha que espera se busca ya en esta ronda; el otro, no.
    pedido = "2026-12-16T09:05:00Z"
    for entrada in estado.values():
        entrada.update(pedido=pedido, pedidos=[pedido])
    despues = momento + timedelta(minutes=55)
    assert archivo_web.tareas(estado, despues).buscar == [ZIARE]
    # Y lo que deja la puerta es lo que lee la ronda.
    assert archivo_web.guardar_pendientes({ZIARE: "2026-12-15T19:30Z"}, tmp_path)
    assert not archivo_web.guardar_pendientes({ZIARE: "2026-12-15T19:30Z"}, tmp_path)
    assert archivo_web.enlaces_pendientes(tmp_path) == {ZIARE: "2026-12-15T19:30Z"}
