"""Una unión nunca junta un ataque o impacto con una incursión en el espacio aéreo
(proceso/hecho.py) ni pierde lo que decía la ficha unida (proceso/incidentes.heredadas), y ningún
titular sale con algo repetido. Casos publicados en diciembre de 2026: el petrolero atacado frente
a Sulina (EODI-2026-01095), unido a los drones sobre Tulcea (EODI-2026-01093), y el dron del
aeropuerto Chopin de Varsovia (EODI-2026-01114)."""

import copy
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from almacen.base import Almacen
from proceso import (
    atribucion,
    auditoria_fichas,
    decidir,
    hecho,
    incidentes,
    invariantes,
    nombres_lugar,
    protegido,
    relevancia,
    suceso,
)
from recogida import control_fichas, revisados
from tests.ejemplos import VOCABULARIO_MODELOS

CASO = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "tipos_distintos.json").read_text(
        encoding="utf-8"
    )
)
AHORA = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
CITA_DEL_PRESIDENTE = "aggressione russa contro navi commerciali"


def ficha(numero: str, otro_id: str | None = None) -> dict[str, Any]:
    """La ficha real sin su unión; con `otro_id`, sin las revisiones a mano, que van por número."""
    documento = copy.deepcopy(CASO["fichas"][f"EODI-2026-{numero}"])
    documento.pop("fusionado_en", None)
    if otro_id is not None:
        documento["id"] = otro_id
        documento.pop("relacionados", None)
    return dict(documento)


def con_titular(titulo: str, *frases: str, id_: str = "EODI-2026-09901") -> dict[str, Any]:
    return {
        "id": id_,
        "titulo": {"es": titulo},
        "fuentes": [{"id": f"{id_}-{n}", "frase_origen": t} for n, t in enumerate(frases)],
    }


# --- Un ataque y una incursión son dos sucesos ------------------------------------------------
def test_01095_el_petrolero_y_los_drones_de_tulcea_son_dos_sucesos() -> None:
    petrolero, tulcea = ficha("01095", "EODI-2026-09095"), ficha("01093", "EODI-2026-09093")
    assert hecho.clase(petrolero) == hecho.IMPACTO
    assert hecho.clase(tulcea) == hecho.INCURSION
    dicho = suceso.veredicto(petrolero, tulcea)
    assert (dicho.relacion, dicho.regla) == (suceso.DISTINTOS, suceso.REGLA_TIPOS)
    # Unida ya, la que queda lleva las fuentes de la otra: se sigue viendo.
    dicho = suceso.veredicto(petrolero, tulcea, vigente=True)
    assert dicho.regla == suceso.REGLA_TIPOS


def test_la_union_que_ya_se_hizo_se_deshace_tambien_si_la_hizo_el_control() -> None:
    petrolero, tulcea = ficha("01095", "EODI-2026-09095"), ficha("01093", "EODI-2026-09093")
    (fusion,) = CASO["fusiones"]
    fusion = {**fusion, "absorbido": petrolero["id"], "destino": tulcea["id"]}
    dicho = incidentes.union_que_se_deshace(fusion, petrolero, tulcea, {})
    assert dicho is not None and dicho.regla == suceso.REGLA_TIPOS
    assert suceso.REGLA_TIPOS in auditoria_fichas.REGLAS_DE_V


def test_el_cerrojo_no_deja_unirlas_y_el_control_no_las_une() -> None:
    petrolero, tulcea = ficha("01095", "EODI-2026-09095"), ficha("01093", "EODI-2026-09093")
    almacen = Almacen(sqlite3.connect(":memory:"))
    for documento in (petrolero, tulcea):
        almacen.guardar_incidente(documento, AHORA, VOCABULARIO_MODELOS)
    prohibida = protegido.union_prohibida(almacen, petrolero, str(tulcea["id"]))
    assert prohibida is not None and prohibida["motivo"] == suceso.REGLA_TIPOS
    assert not control_fichas.unir(
        almacen, tulcea, petrolero, "la misma oleada", AHORA, VOCABULARIO_MODELOS
    )
    suelto = almacen.incidente(str(petrolero["id"]))
    assert suelto is not None and "fusionado_en" not in suelto


@pytest.mark.parametrize(
    ("ataque", "incursion"),
    [
        # El dron que entra y cae sobre un edificio de Galați (EODI-2026-00121): un solo suceso.
        (
            con_titular(
                "Un dron cae sobre un edificio e impacta en Galați",
                "O dronă a pătruns în spațiul aerian și a lovit un bloc din Galați",
            ),
            con_titular(
                "Drones entran en el espacio aéreo de Rumanía",
                "Două drone au intrat în spațiul aerian",
                id_="EODI-2026-09902",
            ),
        ),
        # Las fuentes de la incursión cuentan el impacto: el mismo.
        (
            con_titular("Un dron alcanza un buque frente a Sulina", "O dronă a lovit o navă"),
            con_titular(
                "Drones entran en el espacio aéreo de Rumanía",
                "Una dintre drone a lovit o navă comercială",
                id_="EODI-2026-09902",
            ),
        ),
        # Sin fuentes propias, nada las distingue.
        (
            con_titular("Un dron alcanza un buque frente a Sulina", "O dronă a lovit o navă"),
            con_titular("Drones entran en el espacio aéreo", id_="EODI-2026-09902"),
        ),
        # Un «dron de ataque» es un tipo de dron, no un ataque (EODI-2026-00981).
        (
            con_titular(
                "Dron de ataque entra en Moldavia cerca de la central de Cuciurgan", "dronă"
            ),
            con_titular(
                "Drones entran en el espacio aéreo", "au intrat drone", id_="EODI-2026-09902"
            ),
        ),
    ],
)
def test_no_separa_lo_que_sus_fuentes_juntan(
    ataque: dict[str, Any], incursion: dict[str, Any]
) -> None:
    assert hecho.distintos(ataque, incursion) is None
    assert hecho.distintos(incursion, ataque) is None


def test_01154_una_alerta_nueva_no_es_el_relato_de_un_suceso_anterior() -> None:
    alerta, tulcea = ficha("01154", "EODI-2026-09154"), ficha("01093", "EODI-2026-09093")
    assert hecho.es_aviso(alerta) and not hecho.es_aviso(tulcea)
    assert not suceso.relato_de(alerta, [tulcea])


# --- La ficha que queda lo hereda todo --------------------------------------------------------
def test_01099_la_cita_del_presidente_no_se_pierde_por_llevar_el_mismo_numero() -> None:
    queda, unida = ficha("01095", "EODI-2026-09095"), ficha("01099", "EODI-2026-09099")
    assert not any(CITA_DEL_PRESIDENTE in f["frase_origen"] for f in queda["fuentes"])
    assert any(CITA_DEL_PRESIDENTE in f["frase_origen"] for f in unida["fuentes"])
    nueva, aportadas = incidentes.absorber(queda, unida, AHORA)
    (cita,) = [f for f in nueva["fuentes"] if CITA_DEL_PRESIDENTE in f["frase_origen"]]
    assert cita["id"] in aportadas
    assert len({f["id"] for f in nueva["fuentes"]}) == len(nueva["fuentes"])
    # Con la cita pasa la atribución que sostiene.
    assert unida["estado"]["actual"] == nueva["estado"]["actual"] == "atribuido"
    assert nueva["atribucion"]["pais"] == "RU"
    assert not atribucion.errores(nueva)
    assert nueva["estado"]["historial"][-1]["fuente_id"] == cita["id"]
    # Otra vez, nada nuevo.
    assert incidentes.absorber(nueva, unida, AHORA)[1] == []


def test_volver_a_extraer_la_que_queda_no_pierde_lo_heredado() -> None:
    queda, unida = ficha("01095", "EODI-2026-09095"), ficha("01099", "EODI-2026-09099")
    almacen = Almacen(sqlite3.connect(":memory:"))
    for documento in (queda, unida):
        almacen.guardar_incidente(documento, AHORA, VOCABULARIO_MODELOS)
    revisados.unir_grupo(
        almacen, [queda["id"], unida["id"]], "el mismo", AHORA, VOCABULARIO_MODELOS, queda["id"]
    )
    entera = almacen.incidente(queda["id"])
    assert entera is not None
    # La reextracción la rehace solo con sus artículos.
    almacen.guardar_incidente(queda, AHORA, VOCABULARIO_MODELOS)
    assert control_fichas.reaplicar_uniones(almacen, {}, AHORA, VOCABULARIO_MODELOS) == 1
    otra_vez = almacen.incidente(queda["id"])
    assert otra_vez is not None
    assert {f["id"] for f in otra_vez["fuentes"]} == {f["id"] for f in entera["fuentes"]}
    assert control_fichas.reaplicar_uniones(almacen, {}, AHORA, VOCABULARIO_MODELOS) == 0


def test_00144_la_declaracion_que_quita_el_control_no_vuelve_de_la_ficha_unida() -> None:
    """EODI-2026-00144 y EODI-2026-00937, 26 de diciembre de 2026: la frase no es de la autoridad.
    El control la quitaba y la herencia la devolvía, dos versiones nuevas en cada recogida."""
    queda, unida = ficha("01095", "EODI-2026-09095"), ficha("01099", "EODI-2026-09099")
    tiene = {f["id"] for f in queda["fuentes"]}
    noticia = next(
        f for f in unida["fuentes"] if "-declaracion-" not in f["id"] and f["id"] not in tiene
    )
    ajena = {
        **noticia,
        "id": f"{noticia['id']}-declaracion-9",
        "es_autoridad": True,
        "medio": "Polizeidienststelle Euskirchen (declaración oficial citada en spiegel.de)",
        "idioma": "de",
        "frase_origen": "Die Polizeidienststelle Euskirchen habe mittlerweile die Ermittlungen "
        "aufgenommen.",
    }
    unida["fuentes"].append(ajena)
    pasan = {f["frase_origen"] for f in incidentes.heredadas(queda, unida)[1]}
    assert noticia["frase_origen"] in pasan
    assert ajena["frase_origen"] not in pasan


# --- Quién atribuye: el jefe del Estado, también en plural --------------------------------------
@pytest.mark.parametrize(
    "frase",
    [
        "dronele care au lovit navele comerciale ieri sunt drone rusești trimise din Peninsula "
        "Crimea către aceste nave comerciale",
        "Trei nave au fost lovite de drone ruse",
        "Sono stati droni russi",
        "Russian drones invaded our airspace",
        "руски дронове нарушиха въздушното пространство",
    ],
)
def test_01118_la_cita_que_nombra_a_rusia_en_plural_atribuye(frase: str) -> None:
    decision = atribucion.evaluar(
        "Rusia", frase, "estado", "RU", literal=True, declarantes=["Președintele României"]
    )
    assert decision.clase == {"tipo": "estado", "pais": "RU"}


def test_la_ciudad_de_ruse_no_es_rusia() -> None:
    assert not atribucion.menciona("A drone was found near Ruse, Bulgaria", "RU")


# --- Los titulares, sin nada repetido -----------------------------------------------------------
def test_01114_el_aeropuerto_chopin_no_se_repite() -> None:
    chopin = ficha("01114", "EODI-2026-09114")
    assert "Lotnisko Chopina" in chopin["titulo"]["es"]
    assert nombres_lugar.titulo_corregido(chopin) == {
        "es": "Dron obliga a detener el tráfico en el aeropuerto de Varsovia-Frédéric Chopin",
        "en": "Drone halts traffic at Warsaw Chopin Airport",
    }
    assert invariantes.titular_repetido(chopin) == []


@pytest.mark.parametrize(
    ("titulo", "repite"),
    [
        ("Dron en el aeropuerto aeropuerto de Varsovia-Frédéric Chopin", "aeropuerto"),
        ("Dron en Varsovia obliga a cerrar el aeropuerto de Varsovia", "Varsovia"),
        ("Drone at Warsaw Chopin Airport airport", "Airport"),
        ("Drone over Warsaw halts traffic at Warsaw airport", "Warsaw"),
        ("Dron detiene el tráfico en el aeropuerto de Varsovia-Frédéric Chopin", None),
    ],
)
def test_un_titular_con_algo_repetido_no_pasa(titulo: str, repite: str | None) -> None:
    chopin = ficha("01114", "EODI-2026-09114")
    assert nombres_lugar.titulo_repetido(titulo, chopin) == repite


def test_el_nombre_con_guion_no_es_una_repeticion() -> None:
    baden = {"lugar": {"pais": "DE", "localidad": "Rheinmünster"}}
    titulo = "Cierre temporal del aeropuerto de Karlsruhe/Baden-Baden por avistamiento de dron"
    assert nombres_lugar.titulo_repetido(titulo, baden) is None


def test_la_puerta_no_deja_entrar_un_titular_repetido(monkeypatch: pytest.MonkeyPatch) -> None:
    chopin = ficha("01114", "EODI-2026-09114")
    assert invariantes.I9 not in invariantes.de_ficha(chopin)
    monkeypatch.setattr(nombres_lugar, "sin_repetir", lambda texto, idioma, incidente: texto)
    assert invariantes.I9 in invariantes.de_ficha(chopin)


# --- El nombre del medio no dice de qué habla la noticia ----------------------------------------
def test_01102_radio_romania_no_nombra_a_rumania() -> None:
    mar_negro = ficha("01102", "EODI-2026-09102")
    (camion,) = [f for f in mar_negro["fuentes"] if "autocisternă" in f["frase_origen"]]
    assert relevancia.nombre_del_medio(camion["frase_origen"], camion["medio"]) == (
        "Radio România Reșița"
    )
    # La nota de la misma radio que sí cuenta el derribo se queda, y ninguna otra sobra.
    assert [f["id"] for f in mar_negro["fuentes"] if relevancia.ajena(f, mar_negro)] == [
        camion["id"]
    ]


def test_lo_que_va_tras_el_guion_y_no_es_el_medio_se_lee() -> None:
    assert relevancia.nombre_del_medio("Dronă doborâtă - România", "digi24.ro") is None
    assert relevancia.nombre_del_medio("Dronă doborâtă", "radioresita.ro") is None


# --- Lo revisado de una ficha unida por error no pasa a la que queda -----------------------------
def test_la_hora_revisada_de_una_ficha_unida_por_error_no_pasa_a_la_otra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 01154 (la alerta de las 13:26 de otro día) seguía fundida en 01093 cuando se aplicó su hora.
    monkeypatch.setattr(decidir, "_FUNDIDO_EN", {"EODI-2026-01154": "EODI-2026-01093"})
    tulcea = {"id": "EODI-2026-01093", "fuentes": [], "lugar": {"pais": "RO"}}
    assert "inicio" not in decidir.revisiones(tulcea)
    assert not decidir.inicio_revisado(tulcea)
    assert "inicio" in decidir.revisiones({**tulcea, "id": "EODI-2026-01154"})
    # Sin la revisión que las da por distintas, lo revisado sí pasa a la que queda.
    monkeypatch.setattr(suceso, "pares_distintos", lambda: frozenset())
    assert "inicio" in decidir.revisiones(tulcea)
    assert decidir.inicio_revisado(tulcea)
