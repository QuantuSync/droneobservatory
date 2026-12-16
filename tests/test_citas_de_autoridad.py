"""Las citas de autoridad leídas contra su fuente el 16 de diciembre de 2026 para dos fichas que
seguían como «posible dron» con una autoridad que lo afirma en la misma noticia:

- EODI-2026-00622 (Melilla, 18 de septiembre de 2026): gaceta.es cuenta que «la Guardia Civil
  confirmó entonces su presencia» y que «fuentes de la Guardia Civil han confirmado los
  incidentes»; la ficha solo tenía la frase de la Delegación del Gobierno, que reconoce el suceso
  sin nombrar el dron.
- EODI-2026-00668 (Egeo, 22 de octubre de 2026): inewsgr.com atribuye las infracciones a las
  aeronaves no tripuladas «σύμφωνα με το ΓΕΕΘΑ»; la ficha solo tenía la frase «según los datos
  oficiales», sin autoridad con nombre (geetha.mil.gr responde 403).

La regla es la de siempre (proceso/declaraciones.confirma_dron, proceso/negacion.competente): aquí
se comprueba que las frases revisadas la cumplen, sin excepción para ninguna ficha."""

from typing import Any

import pytest

from proceso import declaraciones, negacion
from recogida import revisados

CASOS = [
    ("EODI-2026-00622", "Guardia Civil", "el dron podría corresponder"),
    ("EODI-2026-00668", "ΓΕΕΘΑ", "σύμφωνα με το ΓΕΕΘΑ"),
]


def _cita(ficha: str, autoridad: str) -> dict[str, Any]:
    (cita,) = [
        c
        for c in revisados.cargar()["citas"]
        if c["incidente"] == ficha and (c.get("declaracion") or {}).get("autoridad") == autoridad
    ]
    return dict(cita)


@pytest.mark.parametrize(("ficha", "autoridad", "trozo"), CASOS)
def test_la_frase_revisada_afirma_el_dron_y_la_dice_quien_puede(
    ficha: str, autoridad: str, trozo: str
) -> None:
    cita = _cita(ficha, autoridad)
    assert trozo in cita["frase"]
    declaracion = {**cita["declaracion"], "frase": cita["frase"]}
    assert declaracion["afirma"] == "drones"
    assert declaraciones.confirma_dron(declaracion)
    assert negacion.competente(autoridad, declaracion["categoria"])
    assert not negacion.provisional(cita["frase"])
    # Revisada después de la última decisión a mano de la ficha: manda sobre lo anterior.
    assert cita["revisado_el"] == "2026-12-16"
    assert cita["comprobada"]["fecha"] == "2026-12-16"


def test_la_frase_que_solo_dice_su_presencia_no_basta() -> None:
    # La otra frase de la noticia de Melilla no nombra el dron («su presencia»): por eso la cita
    # es la que lo nombra, no una excepción de la regla.
    frase = "La Guardia Civil confirmó entonces su presencia y alertó a la torre de control"
    declaracion = {"autoridad": "Guardia Civil", "categoria": "policia", "afirma": "drones",
                   "frase": frase}  # fmt: skip
    assert not declaraciones.confirma_dron(declaracion)
