"""La autoridad que afirma el dron con otras palabras confirma la presencia, en todas las lenguas.

El 12 de diciembre de 2026 tres fichas decían «posible dron» aunque la autoridad lo afirmaba:

- EODI-2026-00917 (Ștefan Vodă): el Centro de Operaciones Aéreas de Moldavia dice «aparatul de
  zbor fără pilot a intrat în spațiul aerian național»; la regla no conocía «aparat/obiect de zbor
  fără pilot» (aeronave sin piloto) y no veía un dron;
- EODI-2026-00889 (Gdynia): la policía «namierzyli operatora» (localizó al operador);
- EODI-2026-01057 (Roskilde): la policía retuvo a dos personas que «var i besiddelse af drone».

La regla (proceso/declaraciones.py) reconoce la aeronave u objeto sin piloto o no tripulado (UAV,
UAS, RPAS…), el operador o el dueño del dron detenido, identificado o localizado, y el dron
incautado o encontrado. Es la misma en la presencia, el cerrojo, la validación y la auditoría AB.
Un aviso, una denuncia o una sospecha siguen sin confirmar, y los drones propios o autorizados
siguen descartando (PR 524, Lillehammer)."""

import pytest

from esquema import Documento
from proceso import auditoria_fichas, decidir, declaraciones
from tests.test_drones_propios import _ficha, lillehammer

ESTEFAN_VODA = (
    "Potrivit Centrului Operații Aeriene al Armatei Naționale, aparatul de zbor fără pilot a "
    "intrat în spațiul aerian național la ora 14:48, din direcția localității Iaski, regiunea "
    "Odesa."
)
ESTEFAN_VODA_EN = (
    "According to the Air Operations Centre of the National Army, the unmanned aircraft entered "
    "national airspace at 14:48 from the direction of Iaski, Odesa region."
)
GDYNIA = (
    "Jak poinformował rzecznik gdyńskiej policji aspirant Marek Kobiałko, wysłani na miejsce "
    "funkcjonariusze bez trudu namierzyli operatora, którym okazał się 40-latek."
)
GDYNIA_EN = (
    "As the Gdynia police spokesman, Aspirant Marek Kobiałko, said, the officers sent to the scene "
    "easily tracked down the operator, who turned out to be a 40-year-old man."
)
ROSKILDE = (
    "På stedet traf patruljen en 38-årig kvinde fra Lejre Kommune og en 16-årig dreng. De to var i "
    "besiddelse af drone."
)
ROSKILDE_EN = (
    "At the scene the patrol found a 38-year-old woman from Lejre Municipality and a 16-year-old "
    "boy. The two were in possession of a drone."
)

AFIRMAN = [
    ESTEFAN_VODA,
    GDYNIA,
    ROSKILDE,
    "Ministerul Afacerilor Externe condamnă ferm încălcarea spațiului aerian al Republicii "
    "Moldova, în această dimineață, de către două aparate de zbor fără pilot.",
    "Potrivit ministerului Apărării, obiectul de zbor fără pilot a fost detectat la ora 14:48.",
    "Una aeronave no tripulada sobrevoló la base, según el Ministerio de Defensa.",
    "Nad portem przeleciał bezzałogowy statek powietrzny, poinformowała policja.",
    "Et ubemandet luftfartøj fløj ind over lufthavnen, oplyser politiet.",
    "An unmanned aerial vehicle entered the airspace, the ministry said.",
    "The UAS were actively monitored and did not impact base residents.",
    "La policía detuvo al operador del dron.",
    "Operatorul a fost reținut de polițiști.",
    "Politiet har anholdt operatøren.",
    "The operator was arrested by officers.",
    "el aparato fue detectado este sábado mientras sobrevolaba el escenario, y su dueño fue "
    "localizado",
    "Police seized the drone and its controller.",
    "Drona a fost găsită pe un câmp.",
]

NO_AFIRMAN = [
    # Un aviso, una denuncia, una sospecha.
    "Kl. 12.18 modtog politiet en anmeldelse om, at en drone generede flytrafikken.",
    "Possible unmanned aircraft reported near the airport.",
    "Obiectul aerian nu a fost identificat.",
    # El operador sin identificar, o el de otra cosa.
    "The operator has not been identified.",
    "Operatorul nu a fost identificat.",
    "The airport operator identified a problem with the lights.",
    "The owner of the house identified the damage.",
    "La policía detuvo al operador de la grúa.",
    # Un sistema contra drones no es un dron.
    "The base has deployed a counter-UAS system.",
    # Detienen a alguien sin decir que llevara un dron.
    "Policjanci zatrzymali na miejscu 40-letniego mężczyznę.",
]


@pytest.mark.parametrize("frase", AFIRMAN)
def test_la_autoridad_lo_afirma(frase: str) -> None:
    assert declaraciones.atribuye_dron(frase)


@pytest.mark.parametrize("frase", NO_AFIRMAN)
def test_no_lo_afirma(frase: str) -> None:
    assert not declaraciones.atribuye_dron(frase)


def _no_confirmada(id_: str, autoridad: str, frase: str, idioma: str, en: str) -> Documento:
    documento = _ficha(id_, autoridad, frase, idioma, en)
    documento["presencia_dron"] = "no_confirmada"
    return documento


@pytest.mark.parametrize(
    ("id_", "autoridad", "frase", "idioma", "en"),
    [
        ("EODI-2026-90917", "Centrul Operații Aeriene al Armatei Naționale", ESTEFAN_VODA, "ro",
         ESTEFAN_VODA_EN),
        ("EODI-2026-90889", "Policja", GDYNIA, "pl", GDYNIA_EN),
        ("EODI-2026-91057", "Midt- og Vestsjællands Politi", ROSKILDE, "da", ROSKILDE_EN),
    ],
)  # fmt: skip
def test_las_tres_fichas_quedan_confirmadas(
    traducciones_reales: None, id_: str, autoridad: str, frase: str, idioma: str, en: str
) -> None:
    documento = _no_confirmada(id_, autoridad, frase, idioma, en)
    decision = decidir.decidir_presencia(documento)
    assert decision.valor == "confirmada"
    assert decision.fuente_id == documento["fuentes"][1]["id"]
    # La validación pide la misma autoridad, y la auditoría AB (confirmada sin frase que afirme
    # el dron) da por buena la ficha confirmada.
    assert decidir.autoridad_que_atribuye(documento)["id"] == documento["fuentes"][1]["id"]  # type: ignore[index]
    documento["presencia_dron"] = "confirmada"
    assert documento["id"] not in auditoria_fichas.auditar([documento])["AB"]


def test_el_aviso_sigue_sin_confirmar(traducciones_reales: None) -> None:
    aviso = NO_AFIRMAN[0]
    documento = _no_confirmada(
        "EODI-2026-91058", "Midt- og Vestsjællands Politi", aviso, "da",
        "At 12.18 the police received a report that a drone was disturbing air traffic.",
    )  # fmt: skip
    assert decidir.decidir_presencia(documento).valor == "no_confirmada"
    assert decidir.autoridad_que_atribuye(documento) is None
    documento["presencia_dron"] = "confirmada"
    assert documento["id"] in auditoria_fichas.auditar([documento])["AB"]


def test_los_drones_propios_siguen_descartando(traducciones_reales: None) -> None:
    documento = lillehammer()
    decision = decidir.decidir_presencia(documento, confirmada=True)
    assert (decision.valor, decision.regla) == ("descartada", decidir.DRONES_PROPIOS)
