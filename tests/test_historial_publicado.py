"""El historial del estado que ya salió en la web nunca pierde un paso
(proceso/historial_publicado.py). Caso real: EODI-2026-01089 (Baia Mare), publicada «desmentido» el
15 de diciembre de 2026 y «confirmado» desde el 16, sin rastro del desmentido."""

import copy
from datetime import UTC, datetime
from typing import Any

import pytest

from almacen.base import Almacen
from proceso import historial_publicado
from proceso.historial_publicado import contiene, unir

ID = "EODI-2026-01089"
AHORA = datetime(2026, 12, 16, 12, 39, tzinfo=UTC)
A = "gdelt-0674fd9a714a124a"


def paso(estado: str, fuente: str, fecha: str = "2026-12-15T19:30Z") -> dict[str, Any]:
    return {"estado": estado, "fecha": {"valor": fecha, "precision": "aproximada"},
            "fuente_id": fuente}  # fmt: skip


NOTIFICADO, CONFIRMADO = paso("notificado", A), paso("confirmado", f"{A}-declaracion-1")
DESMENTIDO = paso("desmentido", f"{A}-declaracion-2")
ATRIBUIDO = paso("atribuido", f"{A}-declaracion-4", "2026-12-17T10:00Z")


def estado(*pasos: dict[str, Any]) -> dict[str, Any]:
    return {"actual": pasos[-1]["estado"], "historial": list(pasos)}


def nombres(pasos: list[dict[str, Any]]) -> list[str]:
    return [p["estado"] for p in pasos]


def test_01089_el_desmentido_publicado_se_queda_y_el_paso_siguiente_lo_corrige() -> None:
    publicado = [NOTIFICADO, CONFIRMADO, DESMENTIDO]
    pasos = unir(publicado, estado(NOTIFICADO, CONFIRMADO), AHORA)
    assert nombres(pasos) == ["notificado", "confirmado", "desmentido", "confirmado"]
    assert pasos[2] == DESMENTIDO
    assert pasos[3]["fecha"] == {"valor": "2026-12-16T12:39Z", "precision": "minuto"}
    assert pasos[3]["fuente_id"] == CONFIRMADO["fuente_id"]
    assert pasos[3]["motivo"] == historial_publicado.MOTIVO
    # La recogida siguiente, sobre lo publicado, no añade nada ni mueve la fecha.
    despues = datetime(2026, 12, 16, 13, 39, tzinfo=UTC)
    assert unir(pasos, estado(NOTIFICADO, CONFIRMADO), despues) == pasos
    # Un paso nuevo va detrás de todos.
    con_nuevo = unir(pasos, estado(NOTIFICADO, CONFIRMADO, ATRIBUIDO), despues)
    assert con_nuevo == [*pasos, ATRIBUIDO]


def test_sin_nada_perdido_sale_el_historial_de_la_base() -> None:
    actual = estado(NOTIFICADO, paso("confirmado", "otra-fuente"), ATRIBUIDO)
    for publicado in ([], [NOTIFICADO], [NOTIFICADO, CONFIRMADO]):
        assert unir(publicado, actual, AHORA) is actual["historial"]


def test_lo_que_la_base_corrige_con_su_motivo_no_se_repite() -> None:
    retirada = {**paso("confirmado", A), "motivo": {"es": "se retira", "en": "withdrawn"}}
    actual = estado(NOTIFICADO, CONFIRMADO, ATRIBUIDO, retirada)
    assert unir([NOTIFICADO, CONFIRMADO, ATRIBUIDO], actual, AHORA) is actual["historial"]


@pytest.mark.parametrize("id_", ["EODI-2026-01089", "EODI-2026-00316", "EODI-2026-00898"])
def test_los_pasos_que_se_perdieron_antes_de_la_regla_estan_repuestos(id_: str) -> None:
    pasos = historial_publicado.revisados()[id_]
    assert all(set(p["motivo"]) == {"es", "en"} for p in pasos if "motivo" in p)
    # El último corrige al erróneo con su motivo y su fuente.
    assert pasos[-1]["motivo"] and pasos[-1]["fuente_id"]
    assert contiene(pasos, pasos[:-1]) and pasos[-1]["estado"] != pasos[-2]["estado"]


def test_al_publicar_01089_recupera_el_desmentido_y_lo_conserva() -> None:
    fuentes = [{"id": A}, {"id": f"{A}-declaracion-1"}, {"id": f"{A}-declaracion-2"}]
    publico: dict[str, Any] = {
        "id": ID, "estado": estado(NOTIFICADO, CONFIRMADO), "fuentes": fuentes
    }  # fmt: skip
    almacen = Almacen.abrir()
    almacen.guardar_publicado(
        ID, "publicada", "incidentes.geojson", {"properties": copy.deepcopy(publico)}, {}, {}, "x"
    )
    historial_publicado.con_historial([publico], almacen, AHORA)
    pasos = publico["estado"]["historial"]
    assert nombres(pasos) == ["notificado", "confirmado", "desmentido", "confirmado"]
    assert "alcalde" in pasos[-1]["motivo"]["es"]
    almacen.guardar_publicado(
        ID, "publicada", "incidentes.geojson", {"properties": copy.deepcopy(publico)}, {}, {}, "y"
    )
    otra = {"id": ID, "estado": estado(NOTIFICADO, CONFIRMADO), "fuentes": fuentes}
    historial_publicado.con_historial([otra], almacen, AHORA)
    assert otra == publico


def test_un_paso_no_cita_una_fuente_que_la_ficha_ya_no_tiene() -> None:
    publico: dict[str, Any] = {
        "id": "EODI-2026-09089", "estado": estado(NOTIFICADO), "fuentes": [{"id": A}]
    }  # fmt: skip
    salio = {"id": publico["id"], "estado": estado(NOTIFICADO, CONFIRMADO)}
    almacen = Almacen.abrir()
    almacen.guardar_publicado(
        publico["id"], "publicada", "incidentes_sin_ubicacion.json", salio, {}, {}, "x"
    )
    historial_publicado.con_historial([publico], almacen, AHORA)
    pasos = publico["estado"]["historial"]
    assert nombres(pasos) == ["notificado", "confirmado", "notificado"]
    assert "fuente_id" not in pasos[1] and pasos[2]["fuente_id"] == A
