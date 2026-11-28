"""Una unión que no se puede guardar válida no para el extractor (28/11/2026, 18:23 UTC).

La recogida de las 18:17 unía una ficha nueva con la declaración oficial a EODI-2026-01037; lo que
el cerrojo retenía no validaba la presencia y `guardar_incidente` lanzaba DocumentoInvalido dentro
de `incidentes.fusionar`, que tumbaba todo el extractor («extractor fallido: los candidatos quedan
pendientes»). Como la ficha nueva ya estaba dada de alta, la misma unión fallaba cada hora. Ahora
esa unión se aparta (con un aviso en el diario) y lo demás sigue.
"""

import logging
from typing import Any

import pytest

from almacen.base import Almacen, DocumentoInvalido
from proceso import incidentes
from proceso.validaciones import Error
from tests.ejemplos import VOCABULARIO_MODELOS
from tests.test_definicion_suceso import AHORA, _completa, _nota_de_la_noche, f

DESTINO = "EODI-2026-09777"
ABSORBIDA = "EODI-2026-09784"


def _par() -> Almacen:
    """Las alertas de Letonia y la nota de la noche, que la regla une (test_definicion_suceso)."""
    almacen = Almacen.abrir()
    alertas = {**_completa(f("2026-00777")), "id": DESTINO}
    for ficha in (alertas, _completa(_nota_de_la_noche())):
        almacen.guardar_incidente(ficha, AHORA, VOCABULARIO_MODELOS)
    return almacen


def _que_falle(almacen: Almacen, monkeypatch: pytest.MonkeyPatch, cual: str) -> None:
    """Desde ahora, guardar `cual` lanza DocumentoInvalido como el de EODI-2026-01037."""
    original = almacen.guardar_incidente

    def guardar(documento: dict[str, Any], *args: Any, **kwargs: Any) -> bool:
        if documento["id"] == cual:
            raise DocumentoInvalido(
                [Error("presencia_dron", "la fuente oficial atribuye el suceso a un dron")]
            )
        return original(documento, *args, **kwargs)

    monkeypatch.setattr(almacen, "guardar_incidente", guardar)


def test_la_union_que_no_valida_se_aparta_sin_parar_nada(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    almacen = _par()
    _que_falle(almacen, monkeypatch, DESTINO)
    with caplog.at_level(logging.WARNING, logger="proceso.incidentes"):
        assert incidentes.fusionar(almacen, AHORA, VOCABULARIO_MODELOS) == 0
    absorbida = almacen.incidente(ABSORBIDA)
    assert absorbida is not None and "fusionado_en" not in absorbida
    assert f"unión de {ABSORBIDA} en {DESTINO} apartada" in caplog.text


def test_si_falla_la_absorbida_tampoco_para(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    almacen = _par()
    _que_falle(almacen, monkeypatch, ABSORBIDA)
    with caplog.at_level(logging.WARNING, logger="proceso.incidentes"):
        assert incidentes.fusionar(almacen, AHORA, VOCABULARIO_MODELOS) == 0
    assert "a medias" in caplog.text


def test_sin_fallos_la_union_se_hace_como_siempre() -> None:
    almacen = _par()
    assert incidentes.fusionar(almacen, AHORA, VOCABULARIO_MODELOS) == 1
    unida = almacen.incidente(ABSORBIDA)
    assert unida is not None and unida["fusionado_en"] == DESTINO
