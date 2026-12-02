"""Los dos criterios de presencia aprobados el 2 de diciembre de 2026, iguales en todas las lenguas
(interno: informe de lenguas del 28 de noviembre): el aviso recibido de que se vio un dron no lo
confirma; el dron sin identificar dicho por una autoridad sí. Los aplica la regla de
proceso/declaraciones.py, la misma de la presencia, el cerrojo, la validación y la auditoría AB.
Medido sobre las 435 fichas publicadas ese día: no cambia la presencia de ninguna."""

import pytest

from proceso import declaraciones


@pytest.mark.parametrize(
    "frase",
    [
        # EODI-2025-00073 (Vilna): lo que revisó una persona a mano, ahora lo ve la regla.
        "Priartėjus prie Vilniaus oro uosto, buvo gauta informacija, kad yra pastebėtas dronas.",
        "21.12 val. buvo gautas pranešimas, kad Liepkalnio gatvėje pastebėtas dronas.",
        "Se recibió información de que se vio un dron cerca del aeropuerto",
        "We received reports that a drone was seen near the base",
        "Wir erhielten Hinweise, dass eine Drohne gesichtet wurde",
        "Tirsdag mottok politiet melding om at en person fløy drone i nærheten av stadion.",
    ],
)
def test_el_aviso_recibido_de_que_se_vio_un_dron_no_lo_confirma(frase: str) -> None:
    assert not declaraciones.atribuye_dron(frase)


@pytest.mark.parametrize(
    "frase",
    [
        # Lo que cuenta la autoridad misma con «que» sigue afirmando el dron.
        "Hun opplyser at politiet tok beslag i dronen og en mobiltelefon.",  # EODI-2025-00071
        "Polonia denuncia que drones violaron su espacio aéreo durante un ataque ruso",
        "Centrul Operații Aeriene al Armatei Naționale informează că, astăzi, o dronă a traversat",
        "MApN a informat că o dronă a pătruns în spațiul aerian",
        # La información sin «que» da el dron por existente (EODI-2025-00034).
        "naujos informacijos apie droną neturima. Vis dar nepavyksta nustatyti, kam jis priklausė",
    ],
)
def test_lo_que_cuenta_la_autoridad_con_que_sigue_afirmando(frase: str) -> None:
    assert declaraciones.atribuye_dron(frase)


def test_la_traduccion_inglesa_del_verbo_no_es_un_aviso() -> None:
    assert not declaraciones.reserva_en_ingles(
        "It reports that the police seized the drone and a mobile phone."
    )
    assert not declaraciones.reserva_en_ingles(
        "Poland reports that drones 'repeatedly' violated its airspace"
    )
    assert declaraciones.reserva_en_ingles("information was received that a drone had been spotted")


@pytest.mark.parametrize(
    "frase",
    [
        "An unidentified drone briefly violated Latvian airspace",  # EODI-2026-01008
        "Un dron no identificado sobrevoló la base",
        "Niezidentyfikowany dron wleciał w przestrzeń powietrzną",
        "Eine nicht identifizierte Drohne wurde über dem Flughafen gesichtet",
        "O dronă neidentificată a traversat spațiul aerian",  # como hasta ahora en rumano
        "Un drone non identifié a survolé la centrale",
        "Al trafik blev lukket, da to til tre uidentificerede droner blev opdaget",
    ],
)
def test_el_dron_sin_identificar_confirma_en_todas_las_lenguas(frase: str) -> None:
    assert declaraciones.atribuye_dron(frase)
    assert not declaraciones.reserva_en_ingles("An unidentified drone crossed the airspace")


@pytest.mark.parametrize(
    "frase",
    [
        "Unidentified objects were seen near the base; a drone may be involved",
        "Possibly an unidentified drone was seen",
        "Objetos no identificados sobre la base, posiblemente drones",
        "Nordjyllands Politi modtog en anmeldelse om flere uidentificerede droner",  # 00228
    ],
)
def test_el_objeto_sin_identificar_y_el_aviso_siguen_sin_confirmar(frase: str) -> None:
    assert not declaraciones.atribuye_dron(frase)
