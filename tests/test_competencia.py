"""Dos autoridades oficiales que se contradicen (proceso/competencia.py): prevalece la competente
sobre el espacio aéreo o la investigación, y la otra queda en el historial. Caso: Bruselas,
12/09/2026 (EODI-2026-00293), skeyes frente a Brussels Airport; su corrección revisada a mano
(recogida/revisados.con_titular) y que una recogida posterior no la deshace."""

import copy
from datetime import UTC, datetime
from typing import Any

from almacen.base import Almacen
from proceso import competencia, declaraciones, presencia
from proceso.estados import errores_historial
from recogida import revisados
from tests import ejemplos
from tests.ejemplos import VOCABULARIO_MODELOS

SKEYES = (
    "Skeyes hatte die Drohne eigenen Angaben zufolge sowohl mit bloßem Auge als auch über "
    "Detektionsgeräte erfasst."
)
AEROPUERTO = "Brussels Airport erklärte hingegen, keine Meldung erhalten zu haben."
ID = "EODI-2026-00293"
# Después del suceso: las fechas de septiembre de 2026 no son futuras.
AHORA = datetime(2026, 10, 16, 9, tzinfo=UTC)


def _noticia(
    enlace: str = "https://brf.be/national/2108502", id_: str = "gdelt-33e66272912bbe6a"
) -> dict[str, Any]:
    return {
        **ejemplos.fuente(id_, "C"),
        "enlace": enlace,
        "medio": enlace.split("/")[2],
        "fecha": ejemplos.instante("2026-09-13T09:30Z", "aproximada"),
        "frase_origen": "Über dem Flughafen Zaventem ist eine Drohne gesichtet worden.",
    }


def _bruselas() -> dict[str, Any]:
    documento = ejemplos.incidente_minimo()
    documento["id"] = ID
    noticia = _noticia()
    documento["fuentes"] = [noticia]
    documento["estado"]["historial"][0]["fuente_id"] = noticia["id"]
    return documento


def _pares(
    noticia: dict[str, Any], categoria_niega: str = "aeropuerto"
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    confirma = {
        "autoridad": "Skeyes",
        "pais": "BE",
        "categoria": "navegacion_aerea",
        "afirma": "incidente",
        "frase": SKEYES,
    }
    niega = {
        "autoridad": "Brussels Airport",
        "pais": "BE",
        "categoria": categoria_niega,
        "afirma": "niega_incidente",
        "frase": AEROPUERTO,
    }
    return [
        (confirma, declaraciones.fuente(confirma, noticia, 1)),
        (niega, declaraciones.fuente(niega, noticia, 2)),
    ]


def test_quien_es_competente_y_quien_cede() -> None:
    assert competencia.es_competente("Skeyes")
    assert competencia.es_competente("Københavns Politi")
    assert competencia.es_competente("Polisen i Stockholm")
    assert competencia.es_competente("UK Airprox Board")
    assert competencia.cede("Brussels Airport")
    assert competencia.cede("Københavns Lufthavn")
    # La policía del aeropuerto es policía: no cede.
    assert not competencia.cede("Airport Police")
    # Las siglas, palabra entera y en mayúsculas: «Bearn» no es la BEA.
    assert not competencia.es_competente("Bearn")
    assert competencia.es_competente("BEA")
    # La categoría de una declaración nueva manda sobre el nombre.
    assert competencia.cede("Lo que sea", "aeropuerto")
    assert not competencia.cede("Brussels Airport", "gobierno")
    assert (
        competencia.autoridad({"medio": "Skeyes (declaración oficial citada en brf.be)"})
        == "Skeyes"
    )


def test_el_aeropuerto_no_desmiente_lo_que_confirma_el_control_aereo() -> None:
    resultado = declaraciones.aplicar_fuentes(_bruselas(), _pares(_noticia()))
    assert resultado["estado"]["actual"] == "confirmado"
    pasos = resultado["estado"]["historial"]
    assert [p["estado"] for p in pasos] == ["notificado", "confirmado", "desmentido", "confirmado"]
    # La negación queda con su fecha y su fuente; el paso que la sigue, con el motivo.
    assert pasos[2]["fuente_id"].endswith("-declaracion-2")
    assert pasos[3]["fuente_id"].endswith("-declaracion-1")
    assert "competente" in pasos[3]["motivo"]["es"] and "airport" in pasos[3]["motivo"]["en"]
    # Sin nombres sin traducir en español.
    assert "Brussels Airport" not in pasos[3]["motivo"]["es"]
    assert "motivo_desmentido" not in resultado["control"]
    fuentes = {f["id"]: f for f in resultado["fuentes"]}
    assert errores_historial(resultado["estado"], fuentes) == []

    # Otra noticia que repite lo del aeropuerto no añade pasos.
    otra = _noticia("https://vrt.be/vrtnws/nl/2026/09/12/drone", "gdelt-0ceea3108039ea74")
    resultado["fuentes"].append(otra)
    _, niega = _pares(otra)[1]
    despues = declaraciones.aplicar_fuentes(resultado, [_pares(otra)[1]])
    assert niega["id"] in {f["id"] for f in despues["fuentes"]}
    assert despues["estado"] == resultado["estado"]


def test_si_lo_niega_la_competente_el_desmentido_vale() -> None:
    noticia = _noticia()
    confirma = {
        "autoridad": "Brussels Airport",
        "pais": "BE",
        "categoria": "aeropuerto",
        "afirma": "incidente",
        "frase": AEROPUERTO,
    }
    niega = {
        "autoridad": "Skeyes",
        "pais": "BE",
        "categoria": "navegacion_aerea",
        "afirma": "niega_incidente",
        # Una negación de verdad (declaraciones.niega).
        "frase": "Skeyes erklärte, es habe keinen Vorfall gegeben.",
    }
    pares = [
        (confirma, declaraciones.fuente(confirma, noticia, 1)),
        (niega, declaraciones.fuente(niega, noticia, 2)),
    ]
    resultado = declaraciones.aplicar_fuentes(_bruselas(), pares)
    assert resultado["estado"]["actual"] == "desmentido"
    # Y si lo niega el Ministerio de Defensa, que no es un aeropuerto: el desmentido de siempre.
    pares = _pares(_noticia(), categoria_niega="ministerio")
    pares[1][0]["autoridad"] = "Ministerie van Defensie"
    pares[1] = (pares[1][0], declaraciones.fuente(pares[1][0], _noticia(), 2))
    defensa = declaraciones.aplicar_fuentes(_bruselas(), pares)
    assert defensa["estado"]["actual"] == "desmentido"
    # Un político no desmiente (proceso/negacion.py): ni entra el paso.
    pares = _pares(_noticia(), categoria_niega="gobierno")
    pares[1][0]["autoridad"] = "Burgemeester van Zaventem"
    pares[1] = (pares[1][0], declaraciones.fuente(pares[1][0], _noticia(), 2))
    alcalde = declaraciones.aplicar_fuentes(_bruselas(), pares)
    assert alcalde["estado"]["actual"] == "confirmado"
    assert [p["estado"] for p in alcalde["estado"]["historial"]] == ["notificado", "confirmado"]


def _bruselas_desmentido() -> dict[str, Any]:
    """Como quedó EODI-2026-00293 antes de la regla: confirmado por skeyes y desmentido después
    por el aeropuerto, en la misma noticia."""
    documento = _bruselas()
    noticia = documento["fuentes"][0]
    for declaracion, fuente in _pares(noticia):
        documento["fuentes"].append(fuente)
        estado = "confirmado" if declaracion["afirma"] == "incidente" else "desmentido"
        documento["estado"]["historial"].append(
            {"estado": estado, "fecha": noticia["fecha"], "fuente_id": fuente["id"]}
        )
    documento["estado"]["actual"] = "desmentido"
    documento["control"]["motivo_desmentido"] = f"Brussels Airport: «{AEROPUERTO}»"
    documento["presencia_dron"] = "confirmada"
    return documento


def test_la_correccion_revisada_lo_deja_confirmado_con_el_desmentido_en_el_historial() -> None:
    revision = next(t for t in revisados.cargar()["titulares"] if t["incidente"] == ID)
    assert revision["estado"]["valor"] == "confirmado"
    assert revision["estado"]["cita"] == SKEYES
    instante = ejemplos.instante("2026-10-16T09:00Z")
    nuevo = revisados.con_titular(_bruselas_desmentido(), revision, instante)
    pasos = nuevo["estado"]["historial"]
    assert nuevo["estado"]["actual"] == "confirmado"
    assert [p["estado"] for p in pasos] == ["notificado", "confirmado", "desmentido", "confirmado"]
    assert pasos[-1]["motivo"] == revision["estado"]["motivo"]
    assert "skeyes" in pasos[-1]["motivo"]["es"]
    assert "motivo_desmentido" not in nuevo["control"]
    assert errores_historial(nuevo["estado"], {f["id"]: f for f in nuevo["fuentes"]}) == []
    # Ya aplicada, no cambia nada.
    assert revisados.con_titular(nuevo, revision, instante)["estado"] == nuevo["estado"]


def test_una_recogida_posterior_no_lo_deshace() -> None:
    almacen = Almacen.abrir()
    documento = _bruselas_desmentido()
    documento["titulo"] = {
        "es": "Dron sobre el aeropuerto de Bruselas, en Bélgica",
        "en": "Drone over Brussels Airport, Belgium",
    }
    almacen.guardar_incidente(documento, AHORA, VOCABULARIO_MODELOS)
    revisados.corregir(almacen, AHORA, VOCABULARIO_MODELOS)
    guardado = almacen.incidente(ID)
    assert guardado is not None and guardado["estado"]["actual"] == "confirmado"
    # La pasada siguiente no cambia nada.
    revisados.corregir(almacen, AHORA, VOCABULARIO_MODELOS)
    assert almacen.incidente(ID)["estado"] == guardado["estado"]  # type: ignore[index]
    # Y una noticia nueva que vuelve a citar al aeropuerto tampoco lo desmiente.
    otra = _noticia("https://lavenir.net/actu/belgique/2026/09/13/drone", "gdelt-c6edf408dea4408a")
    con_otra = copy.deepcopy(guardado)
    con_otra["fuentes"].append(otra)
    despues = declaraciones.aplicar_fuentes(con_otra, [_pares(otra)[1]])
    assert despues["estado"] == guardado["estado"]


def test_el_motivo_corregido_cambia_solo_el_texto_del_paso_ya_aplicado() -> None:
    revisiones = revisados.cargar()["titulares"]
    revision = copy.deepcopy(next(t for t in revisiones if t["incidente"] == ID))
    instante = ejemplos.instante("2026-10-16T09:00Z")
    antigua = copy.deepcopy(revision)
    antigua["estado"]["motivo"] = {"es": "Texto de antes.", "en": "Old text."}
    aplicada = revisados.con_titular(_bruselas_desmentido(), antigua, instante)
    nuevo = revisados.con_titular(aplicada, revision, ejemplos.instante("2026-10-16T10:00Z"))
    assert len(nuevo["estado"]["historial"]) == len(aplicada["estado"]["historial"])
    assert nuevo["estado"]["historial"][-1]["motivo"] == revision["estado"]["motivo"]
    assert nuevo["estado"]["historial"][-1]["fecha"] == aplicada["estado"]["historial"][-1]["fecha"]
    assert "Brussels Airport" not in revision["estado"]["motivo"]["es"]


AVIACION = (
    "Дронът, който преди дни влезе на територията на летището и затрудни кацането и излитането "
    "на шест самолета"
)
DIRECTOR = "няма инцидент и няма проблем"
PREFECTURA = "La prefettura ha precisato che è prematuro correlare l'episodio a una azione di Mosca"


def _desmentida(
    id_: str, confirma: dict[str, Any], niega: dict[str, Any], enlace: str
) -> dict[str, Any]:
    """Una ficha guardada antes de la regla: confirmada por una autoridad y desmentida después
    por otra, con el desmentido como último paso."""
    documento = _bruselas()
    documento["id"] = id_
    noticia = _noticia(enlace, "gdelt-3384c43bdd9b2564")
    documento["fuentes"] = [noticia]
    documento["estado"]["historial"][0]["fuente_id"] = noticia["id"]
    a, b = declaraciones.fuente(confirma, noticia, 1), declaraciones.fuente(niega, noticia, 2)
    documento["fuentes"] += [a, b]
    documento["estado"] = {
        "actual": "desmentido",
        "historial": [
            documento["estado"]["historial"][0],
            {"estado": "confirmado", "fecha": a["fecha"], "fuente_id": a["id"]},
            {"estado": "desmentido", "fecha": b["fecha"], "fuente_id": b["id"]},
        ],
    }
    documento["control"]["motivo_desmentido"] = f"{niega['autoridad']}: «{niega['frase']}»"
    documento["presencia_dron"] = "no_confirmada"
    return documento


def _declaracion(autoridad: str, categoria: str, afirma: str, frase: str) -> dict[str, Any]:
    return {"autoridad": autoridad, "pais": "BG", "categoria": categoria, "afirma": afirma,
            "frase": frase}  # fmt: skip


def test_en_sofia_prevalece_la_aviacion_civil_sobre_el_director_del_aeropuerto() -> None:
    # EODI-2025-00124: la aviación civil dice que un dron entró en el aeropuerto y afectó a seis
    # vuelos; el director del aeropuerto, «няма инцидент и няма проблем». La ficha estaba
    # «Desmentido» por el director.
    sofia = _desmentida(
        "EODI-2025-00124",
        _declaracion("Гражданската въздухоплавателна авиация", "", "drones", AVIACION),
        _declaracion("Директор на летище София Хесус Кабайеро", "", "niega_incidente", DIRECTOR),
        "https://actualno.com/society/njama-incident-i-njama-problem",
    )
    almacen = Almacen.abrir()
    almacen.guardar_incidente(sofia, AHORA, VOCABULARIO_MODELOS)
    presencia.revisar(almacen, AHORA, VOCABULARIO_MODELOS)
    guardado = almacen.incidente("EODI-2025-00124")
    assert guardado is not None
    assert guardado["estado"]["actual"] == "confirmado"
    assert guardado["presencia_dron"] == "confirmada"
    pasos = guardado["estado"]["historial"]
    assert [p["estado"] for p in pasos] == ["notificado", "confirmado", "desmentido", "confirmado"]
    aviacion = next(f for f in guardado["fuentes"] if f["frase_origen"] == AVIACION)
    assert pasos[-1]["fuente_id"] == aviacion["id"]
    assert "competente" in pasos[-1]["motivo"]["es"]
    assert "motivo_desmentido" not in guardado["control"]
    fuentes = {f["id"]: f for f in guardado["fuentes"]}
    assert errores_historial(guardado["estado"], fuentes) == []
    # La pasada siguiente no añade nada.
    presencia.revisar(almacen, AHORA, VOCABULARIO_MODELOS)
    assert almacen.incidente("EODI-2025-00124") == guardado


def test_un_desmentido_que_no_niega_nada_no_vale() -> None:
    # EODI-2025-00206, Île Longue: la Gendarmería confirma los cinco drones; la prefectura solo
    # dice que es prematuro atribuirlo a Moscú. Ni la ficha guardada ni una declaración nueva
    # quedan desmentidas.
    gendarmeria = _declaracion(
        "Gendarmeria francese", "policia", "drones",
        "Cinque droni hanno sorvolato ieri sera la base sottomarina",
    )  # fmt: skip
    prefectura = _declaracion("Prefettura", "gobierno", "niega_incidente", PREFECTURA)
    brest = _desmentida("EODI-2025-00206", gendarmeria, prefectura,
                        "https://tg24.sky.it/mondo/2025/12/05/droni-ile-longue")  # fmt: skip
    corregido = competencia.corregir_desmentido(brest)
    assert corregido is not None
    documento, prevalece = corregido
    assert documento["estado"]["actual"] == "confirmado"
    assert prevalece["medio"].startswith("Gendarmeria francese")
    assert documento["estado"]["historial"][-1]["motivo"] == competencia.motivo_sin_negacion()
    assert not declaraciones.niega(PREFECTURA)
    assert not declaraciones.niega("няма проблем")
    assert declaraciones.niega(DIRECTOR)
    noticia = _noticia()
    gendarmeria, prefectura = {**gendarmeria, "pais": "BE"}, {**prefectura, "pais": "BE"}
    nueva = declaraciones.aplicar_fuentes(
        _bruselas(),
        [(gendarmeria, declaraciones.fuente(gendarmeria, noticia, 1)),
         (prefectura, declaraciones.fuente(prefectura, noticia, 2))],
    )  # fmt: skip
    assert nueva["estado"]["actual"] == "confirmado"
    assert "desmentido" not in [p["estado"] for p in nueva["estado"]["historial"]]
