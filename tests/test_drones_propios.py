"""Una autoridad que dice que los drones eran suyos o estaban autorizados no confirma un suceso.

EODI-2026-01062 (Lillehammer, 3/12/2026) salió con el dron confirmado por lo que dijo la policía
de Innlandet a gd.no: «Ja, politiet holder på med dronetrening på Lillehammer, med utgangspunkt i
området ved Håkons Hall.» Los drones que vieron los vecinos eran los del entrenamiento de la
policía. Desde el 12 de diciembre de 2026 los drones propios o autorizados (un entrenamiento, unas
maniobras, unas pruebas, un permiso) descartan la presencia, en todas las lenguas, con la misma
regla en la presencia, la validación, el cerrojo, la auditoría y el titular. El dron extranjero
que confirma una autoridad sigue confirmando (EODI-2026-01068, el Estado Mayor griego sobre los
drones turcos del Egeo).

Las frases son las publicadas en droneobservatory.eu/datos (12/12/2026), comprobadas en sus
páginas.
"""

import copy

import pytest

from almacen.base import Almacen, traducciones_revisadas
from esquema import Documento
from proceso import auditoria_fichas, decidir, declaraciones, protegido, titulares
from recogida import control_fichas
from tests import ejemplos
from tests.test_calidad_datos_3 import inc

LILLEHAMMER = (
    "Ja, politiet holder på med dronetrening på Lillehammer, med utgangspunkt i området ved "
    "Håkons Hall."
)
LILLEHAMMER_EN = (
    "Yes, the police are conducting drone training in Lillehammer, starting from the area near "
    "Håkons Hall."
)
EGEO = (
    "Σύμφωνα με το ΓΕΕΘΑ, τα τουρκικά drones πέταξαν πάνω από το βορειοανατολικό και το κεντρικό "
    "Αιγαίο."
)
EGEO_EN = (
    "According to the Hellenic National Defence General Staff, the Turkish drones flew over the "
    "north-eastern and central Aegean."
)

PROPIOS = [
    LILLEHAMMER,
    LILLEHAMMER_EN,
    # EODI-2026-00556 (Norrköping), el servicio de rescate.
    "Enligt räddningstjänsten var det ett företag som genomförde en provflygning när den "
    "kraschade.",
    # EODI-2026-00648 (Józefów), la policía de Varsovia.
    "pracownicy Wojskowego Instytutu Technicznego Uzbrojenia z Zielonki utracili łączność z "
    "maszyną ćwiczebną, co doprowadziło do jej upadku na działkę w Józefowie.",
    # EODI-2026-00690 (Ustka), la gendarmería militar polaca en una noticia rumana.
    "Jandarmeria militară poloneză a anunţat pierderea unei drone în timpul unor zboruri de "
    "testare la poligonul din Ustka.",
    "The Polish Military Gendarmerie announced the loss of a drone during test flights at the "
    "Ustka firing range.",
    # EODI-2026-01080 (Hel) y EODI-2026-01084 (Lędowo), la Żandarmeria Wojskowa.
    "Jak poinformowała Żandarmeria Wojskowa, był to polski dron wykorzystywany podczas ćwiczeń.",
    "To fragment skrzydła bezzałogowego statku powietrznego pochodzenia polskiego, który był "
    "używany do ćwiczeń wojskowych.",
    "Potwierdziliśmy, że znalezione elementy metalowe to fragment skrzydła cywilnego drona, który "
    "był testowany na początku grudnia",
    "The drone had a permit from the civil aviation authority.",
]
NO_PROPIOS = [
    EGEO,
    EGEO_EN,
    # El dron sin permiso es el suceso, en cualquier lengua.
    "Dronă de tip Shahed a survolat neautorizat spațiul aerian al Republicii Moldova",
    "The drone flew without permission over the base.",
    "Operator drona nie miał zgody na lot nad lotniskiem.",
    "Der Drohnenpilot hatte keine Genehmigung für den Flug.",
    # Drones extranjeros durante unas maniobras (EODI-2026-00649, Toulon).
    "The incidents took place during the joint Typhon exercise for the defence and protection of "
    "the military port of Toulon (Var)",
    "unauthorised drones flew over the base during the exercise",
    # «provoca» no es «prov» (un ensayo sueco), ni probar sistemas contra drones es un dron propio.
    "Un avistamiento de drones provoca por segundo día consecutivo el cierre del aeropuerto",
    "The Ministry of Internal Affairs is now testing drones in the Black Sea that can intercept "
    "hostile devices",
    # El dron de otro: «belonged to the Ukrainian army» (EODI-2026-00593).
    "According to the Lithuanian authorities, the drone that crashed near the border belonged to "
    "the Ukrainian army",
    "Romanian F-16 fighter pilots were authorized to shoot down the Russian drone",
]


@pytest.mark.parametrize("frase", PROPIOS)
def test_los_drones_propios_o_autorizados(frase: str) -> None:
    assert declaraciones.drones_propios(frase), frase
    assert not declaraciones.atribuye_dron(frase), frase


@pytest.mark.parametrize("frase", NO_PROPIOS)
def test_lo_que_no_son_drones_propios(frase: str) -> None:
    assert not declaraciones.drones_propios(frase), frase


def _autoridad(id_: str, autoridad: str, frase: str, idioma: str, en: str) -> Documento:
    return {
        **ejemplos.fuente(id_, "B"),
        "medio": f"{autoridad} (declaración oficial citada en gd.no)",
        "es_autoridad": True,
        "idioma": idioma,
        "frase_origen": frase,
        "traduccion": {"en": en, "es": en},
    }


def _ficha(id_: str, autoridad: str, frase: str, idioma: str, en: str) -> Documento:
    documento = inc(id_, "2026-12-03T19:00Z", "hora", "Lillehammer", (61.115, 10.466), "NO",
                    fuentes=1)  # fmt: skip
    declaracion = f"{documento['fuentes'][0]['id']}-declaracion-1"
    documento["fuentes"].append(_autoridad(declaracion, autoridad, frase, idioma, en))
    documento["estado"] = {
        "actual": "confirmado",
        "historial": [
            {"estado": "notificado", "fecha": documento["fuentes"][0]["fecha"],
             "fuente_id": documento["fuentes"][0]["id"]},
            {"estado": "confirmado", "fecha": documento["fuentes"][1]["fecha"],
             "fuente_id": declaracion},
        ],
    }  # fmt: skip
    documento["presencia_dron"] = "confirmada"
    documento["afirmaciones"] = [declaraciones.afirmacion_presencia(declaracion)]
    documento["titulo"] = {
        "es": "Drones sobre Lillehammer generan avisos de vecinos",
        "en": "Drones over Lillehammer prompt reports from residents",
    }
    return documento


def lillehammer() -> Documento:
    """EODI-2026-01062 como se publicó el 4/12/2026: confirmada por la frase de la policía."""
    return _ficha("EODI-2026-91062", "Politiet i Innlandet", LILLEHAMMER, "no", LILLEHAMMER_EN)


def egeo() -> Documento:
    """EODI-2026-01068: el Estado Mayor griego confirma los drones turcos."""
    return _ficha("EODI-2026-91068", "ΓΕΕΘΑ", EGEO, "el", EGEO_EN)


def test_lillehammer_la_presencia_queda_descartada(traducciones_reales: None) -> None:
    documento = lillehammer()
    decision = decidir.decidir_presencia(documento, confirmada=True)
    assert (decision.valor, decision.regla) == ("descartada", decidir.DRONES_PROPIOS)
    assert decision.fuente_id == documento["fuentes"][1]["id"]
    # La validación ya no la exige confirmada: la misma regla.
    assert decidir.autoridad_que_atribuye(documento) is None
    # El control de las fichas la baja con el motivo de la regla.
    nuevo, motivos = control_fichas.con_titulo_y_presencia_decididos(documento)
    assert nuevo["presencia_dron"] == "descartada"
    assert decidir.DRONES_PROPIOS in motivos[0]
    # La puerta la publica: la declaración de la policía dice quién la rebaja y cuándo (P).
    assert not auditoria_fichas.presencia_rebajada_sin_cierre(nuevo)
    sin_declaracion = {**nuevo, "fuentes": nuevo["fuentes"][:1]}
    assert auditoria_fichas.presencia_rebajada_sin_cierre(sin_declaracion)
    # Eran drones (los de la policía): su número no se pierde, a diferencia de un «no era un dron».
    documento["drones"] = {"numero": {"min": 2, "max": 2}}
    documento["presencia_dron"] = "descartada"
    assert decidir.decidir_drones(documento) == {"min": 2, "max": 2}
    # Y el titular ya no afirma unos drones que no fueron un suceso.
    assert titulares.coherente(nuevo["titulo"]["es"], "descartada", "es")
    assert titulares.coherente(nuevo["titulo"]["en"], "descartada", "en")


def test_lillehammer_por_su_traduccion_inglesa(traducciones_reales: None) -> None:
    """Aunque la frase original no la cazara, la traducción inglesa dice el entrenamiento."""
    documento = lillehammer()
    documento["fuentes"][1]["frase_origen"] = "Politiet har aktivitet med droner over byen."
    assert declaraciones.propios_de(documento["fuentes"][1])
    assert decidir.decidir_presencia(documento).regla == decidir.DRONES_PROPIOS


def test_egeo_el_dron_extranjero_sigue_confirmado(traducciones_reales: None) -> None:
    documento = egeo()
    decision = decidir.decidir_presencia(documento, confirmada=True)
    assert (decision.valor, decision.regla) == ("confirmada", "autoridad_atribuye")
    assert decidir.autoridad_que_atribuye(documento) is not None
    nuevo, _ = control_fichas.con_titulo_y_presencia_decididos(documento)
    assert nuevo["presencia_dron"] == "confirmada"
    assert not auditoria_fichas.propios_sin_descartar(documento)


def test_la_autoridad_de_los_drones_propios_manda_sobre_la_que_los_cuenta(
    traducciones_reales: None,
) -> None:
    """EODI-2026-01080 (Hel): la frase del hallazgo y la del dron polaco de maniobras."""
    documento = lillehammer()
    hallazgo = "Na plaży między Juratą a Helem znaleziono fragment skrzydła drona."
    documento["fuentes"].insert(1, {
        **_autoridad("gdelt-hel-declaracion-2", "Żandarmeria Wojskowa", hallazgo, "pl",
                     "A fragment of a drone wing was found on the beach between Jurata and Hel."),
    })  # fmt: skip
    assert decidir.decidir_presencia(documento).valor == "descartada"
    assert decidir.autoridad_que_atribuye(documento) is None


def test_auditoria_am(traducciones_reales: None) -> None:
    documento = lillehammer()
    assert auditoria_fichas.auditar([documento])["AM"] == [documento["id"]]
    documento["presencia_dron"] = "descartada"
    assert auditoria_fichas.auditar([documento])["AM"] == []


def test_el_cerrojo_deja_bajar_la_presencia_por_drones_propios(traducciones_reales: None) -> None:
    guardado = lillehammer()
    nuevo = copy.deepcopy(guardado)
    nuevo["presencia_dron"] = "descartada"
    assert protegido.drones_propios(nuevo)
    veredicto = protegido.juzgar(guardado, nuevo, [], lambda _: "")
    assert all(c.dato != "presencia_dron" for c in veredicto.retenidos)
    # La de un dron extranjero no baja por esta razón.
    otro = egeo()
    otro["presencia_dron"] = "descartada"
    assert not protegido.drones_propios(otro)


@pytest.mark.parametrize(
    ("titulo", "idioma"),
    [
        ("Los drones vistos sobre Lillehammer eran de la policía, en un entrenamiento", "es"),
        ("Drones seen over Lillehammer were police drones on a training exercise", "en"),
        (
            "Un dron de pruebas de una empresa civil cae al mar Báltico cerca del polígono de "
            "Ustka",
            "es",
        ),
        ("A civilian company's test drone falls into the Baltic Sea near the Ustka range", "en"),
        ("Hallan en una playa de Hel restos de un dron usado en maniobras militares polacas", "es"),
        ("Remains of a drone used in Polish military exercises found on a beach in Hel", "en"),
        ("Hallan en una playa de Lędowo un fragmento de un dron civil de pruebas", "es"),
    ],
)
def test_el_titular_de_los_drones_propios_los_niega(titulo: str, idioma: str) -> None:
    assert titulares.postura(titulo, idioma) == titulares.NIEGA
    assert titulares.coherente(titulo, "descartada", idioma)
    assert not titulares.coherente(titulo, "confirmada", idioma)


def test_los_titulares_de_siempre_no_cambian() -> None:
    for titulo, idioma in (
        ("Drones sobre el aeropuerto de Lieja interrumpen el tráfico aéreo", "es"),
        ("Drone sighting halts flights at Vilnius Airport", "en"),
        ("Un dron militar ruso cae en un campo de Galați", "es"),
    ):
        assert titulares.postura(titulo, idioma) == titulares.AFIRMA


def test_la_traduccion_revisada_manda_sobre_la_de_la_tabla(traducciones_reales: None) -> None:
    """«GD» es el periódico (Gudbrandsdølen Dagningen), no la «Dirección General de Aviación
    Civil» que puso la traducción del 4/12/2026."""
    original = (
        "GD har fått flere forespørsler om aktivitet i luftrommet over Lillehammer og opp mot "
        "Nordseter torsdag kveld."
    )
    clave = declaraciones.huella_texto(original)
    revisada = traducciones_revisadas()[clave]
    assert revisada["es"].startswith("GD ha recibido")
    assert "Aviación" not in revisada["es"] and "Aviation" not in revisada["en"]
    almacen = Almacen.abrir()
    almacen.guardar_traducciones(
        {clave: {"idioma": "no", "es": "La Dirección General de Aviación Civil (GD) ha recibido "
                 "varias solicitudes.", "en": "The Civil Aviation Authority (GD) has received "
                 "several requests."}},
        "2026-12-04T01:00Z",
    )  # fmt: skip
    assert almacen.traducciones()[clave]["es"] == revisada["es"]
