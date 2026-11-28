"""El cerrojo, la regla y la validación juzgan igual la misma ficha (28/11/2026).

En la recogida de las 18:17 UTC del 28/11/2026, EODI-2026-01043 se unía a EODI-2026-01037 (Crocmaz,
Moldavia) con la declaración del Ministerio de Defensa de Moldavia. El cerrojo retuvo la presencia
«no confirmada», la versión que quedaba no validaba (la autoridad atribuía el suceso a un dron) y la
escritura entera se rechazó. Causa: lo guardado era lo provisional de una frase rumana que esperaba
su traducción inglesa (`decidir.ESPERA_TRADUCCION`), y el cerrojo lo tomaba por decidido por la
autoridad. Al llegar la traducción, la misma autoridad confirmaba el dron.

Ahora la regla es una sola (`decidir.autoridad_que_atribuye`) para la validación, la regla y el
cerrojo, y el cerrojo nunca deja una combinación que no valida (`protegido.coherente`): si retiene
un dato de un grupo que la validación juzga junto, retiene el grupo; si la guardada ya no cumple la
regla de hoy, el grupo pasa con la regla.
"""

import copy
import itertools
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from almacen.base import Almacen
from esquema import Documento
from proceso import decidir, declaraciones, protegido
from proceso.validaciones import errores_presencia, errores_tipo, validar_incidente
from tests.ejemplos import VOCABULARIO_MODELOS
from tests.test_cerrojo import ficha

CROCMAZ = json.loads(
    (Path(__file__).parent / "cerrojo" / "crocmaz.json").read_text(encoding="utf-8")
)
ID = "EODI-2026-01037"
AHORA = datetime(2026, 11, 28, 21, 0, tzinfo=UTC)
# Las traducciones como en producción: la frase rumana espera la suya (tests/conftest.py).
pytestmark = pytest.mark.usefixtures("traducciones_reales")


@pytest.fixture
def aplicar(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(protegido, "modo", lambda: protegido.APLICAR)


def _valida(documento: Documento) -> list[str]:
    return [e.mensaje for e in validar_incidente(documento, AHORA, VOCABULARIO_MODELOS)]


def _crocmaz(con_traducciones: bool) -> Almacen:
    """La base con EODI-2026-01037 como estaba guardada a las 16:33 UTC (presencia «no
    confirmada» porque la frase del Ministerio esperaba su traducción) y, si se pide, las
    traducciones que llegaron después."""
    almacen = Almacen.abrir()
    almacen._escribir_incidente(copy.deepcopy(CROCMAZ["guardado"]))
    if con_traducciones:
        almacen.guardar_traducciones(CROCMAZ["traducciones"], "2026-11-28T17:17:02Z")
    return almacen


def _la_union() -> Documento:
    """Lo que proponía la unión de las 18:17: la ficha con la fuente de EODI-2026-01043, y la
    presencia y el titular de antes (los decide el guardado)."""
    union: Documento = copy.deepcopy(CROCMAZ["union"])
    union["presencia_dron"] = CROCMAZ["guardado"]["presencia_dron"]
    union["titulo"] = copy.deepcopy(CROCMAZ["guardado"]["titulo"])
    return union


# --- Crocmaz ---------------------------------------------------------------------------------


def test_crocmaz_la_union_con_la_declaracion_pasa_con_la_presencia_confirmada(
    aplicar: None,
) -> None:
    almacen = _crocmaz(con_traducciones=True)
    # La guardada ya no cumple la regla de hoy: con la traducción, el Ministerio confirma el dron.
    assert _valida(CROCMAZ["guardado"])
    assert almacen.guardar_incidente(_la_union(), AHORA, VOCABULARIO_MODELOS)
    actual = almacen.incidente(ID)
    assert actual is not None
    assert actual["presencia_dron"] == "confirmada"
    assert "posible" not in actual["titulo"]["es"].casefold()
    assert not _valida(actual)
    assert not almacen.controles(protegido.PREFIJO_FALLO)
    # «No confirmada» ya no está protegida: era lo provisional, no lo que dice la autoridad.
    assert not almacen.controles(protegido.PREFIJO_RETENIDO)


def test_crocmaz_aunque_la_presencia_estuviera_protegida_pasa_con_la_frase(
    aplicar: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Como la protegía el cerrojo el 28/11 (o como la protegiera otra cosa): la autoridad que
    # atribuye el dron con su frase la deja pasar, y queda apuntado con qué motivo.
    monkeypatch.setattr(protegido, "_decidido_por_autoridad", lambda *_: True)
    almacen = _crocmaz(con_traducciones=True)
    almacen.guardar_incidente(_la_union(), AHORA, VOCABULARIO_MODELOS)
    actual = almacen.incidente(ID)
    assert actual is not None and actual["presencia_dron"] == "confirmada" and not _valida(actual)
    assert not almacen.controles(protegido.PREFIJO_FALLO)
    permitidos = {
        clave: doc for clave, doc in almacen.controles(protegido.PREFIJO_PERMITIDO).items()
        if clave.startswith(f"{protegido.PREFIJO_PERMITIDO}{ID}:presencia_dron:")
    }  # fmt: skip
    assert [d["motivo"] for d in permitidos.values()] == [protegido.AUTORIDAD_ATRIBUYE]


def test_crocmaz_la_revision_de_las_17_tambien_pasa(aplicar: None) -> None:
    # A las 17:17 la regla ya confirmaba el dron (proceso.presencia.revisar) y el cerrojo lo
    # retuvo con el titular «Un posible dron…»: la misma ficha, sin la unión.
    almacen = _crocmaz(con_traducciones=True)
    assert almacen.guardar_incidente(copy.deepcopy(CROCMAZ["guardado"]), AHORA, VOCABULARIO_MODELOS)
    actual = almacen.incidente(ID)
    assert actual is not None and actual["presencia_dron"] == "confirmada"
    assert not almacen.controles(protegido.PREFIJO_RETENIDO)


def test_crocmaz_sin_traduccion_espera_y_valida(aplicar: None) -> None:
    almacen = _crocmaz(con_traducciones=False)
    assert not _valida(CROCMAZ["guardado"])
    almacen.guardar_incidente(_la_union(), AHORA, VOCABULARIO_MODELOS)
    actual = almacen.incidente(ID)
    assert actual is not None and actual["presencia_dron"] == "no_confirmada"
    assert not almacen.controles(protegido.PREFIJO_FALLO)


def test_lo_que_espera_la_traduccion_no_lo_decide_una_autoridad() -> None:
    guardado = CROCMAZ["guardado"]
    almacen = _crocmaz(con_traducciones=False)
    # Sin traducción, «no confirmada» es provisional: no la protege ninguna autoridad.
    assert decidir.decidir_presencia(guardado).regla == decidir.ESPERA_TRADUCCION
    assert not protegido._decidido_por_autoridad(guardado, "presencia_dron")
    # Con ella, la autoridad confirma: lo guardado no es lo que dice.
    almacen.guardar_traducciones(CROCMAZ["traducciones"], "2026-11-28T17:17:02Z")
    assert decidir.decidir_presencia(guardado).valor == "confirmada"
    assert not protegido._decidido_por_autoridad(guardado, "presencia_dron")


def test_los_tres_aplican_la_misma_regla() -> None:
    almacen = _crocmaz(con_traducciones=True)
    assert almacen is not None
    guardado = CROCMAZ["guardado"]
    fuente = decidir.autoridad_que_atribuye(guardado)
    assert fuente is not None and declaraciones.de_autoridad(fuente)
    assert errores_presencia(guardado)[0].mensaje.startswith(f"la fuente oficial {fuente['id']} ")
    regla = decidir.decidir_presencia(guardado)
    assert (regla.valor, regla.regla) == ("confirmada", "autoridad_atribuye")
    cambio = protegido.Cambio("presencia_dron", protegido.CON_CITA, "no_confirmada", "confirmada")
    assert protegido.atribuye_la_autoridad({**guardado, "presencia_dron": "confirmada"}, cambio)


def test_el_carguero_pasa_a_confirmado_con_la_frase_de_las_autoridades(aplicar: None) -> None:
    # EODI-2026-00952: revisada a mano por su zona (nivel manual) y con la presencia «no
    # confirmada» sostenida por frases de prensa («suspected drone strike»). La regla la confirma
    # con «caught fire after being hit by drones…, Finnish authorities said» y el cerrojo la
    # retenía con el titular «posibles drones». Ahora pasa con esa frase, y el titular la sigue.
    carguero = json.loads(
        (Path(__file__).parent / "cerrojo" / "carguero_00952.json").read_text(encoding="utf-8")
    )["guardado"]
    almacen = Almacen.abrir()
    almacen._escribir_incidente(copy.deepcopy(carguero))
    assert protegido._manual(carguero["id"])
    regla = decidir.decidir_presencia(carguero)
    assert (regla.valor, regla.regla) == ("confirmada", "autoridad_atribuye")
    assert almacen.guardar_incidente(copy.deepcopy(carguero), AHORA, VOCABULARIO_MODELOS)
    actual = almacen.incidente(carguero["id"])
    assert actual is not None and actual["presencia_dron"] == "confirmada"
    assert "posible" not in actual["titulo"]["es"].casefold()
    assert not almacen.controles(protegido.PREFIJO_RETENIDO)
    motivos = {
        clave.split(":")[2]: doc["motivo"]
        for clave, doc in almacen.controles(protegido.PREFIJO_PERMITIDO).items()
    }
    assert motivos["presencia_dron"] == protegido.AUTORIDAD_ATRIBUYE
    assert not _valida(actual)


# --- Las combinaciones que la validación rechaza (punto a) ---------------------------------


def _con_traduccion(documento: Documento) -> Documento:
    """La ficha de test_cerrojo con la frase alemana de la policía ya traducida: la autoridad que
    confirmó el suceso afirma el dron."""
    documento = copy.deepcopy(documento)
    for fuente in documento["fuentes"]:
        if fuente.get("es_autoridad"):
            fuente["traduccion"] = {"en": "The police confirmed the drone over the airport."}
    return documento


def _cambio(guardado: Documento, nuevo: Documento, dato: str) -> protegido.Cambio:
    return protegido.Cambio(
        dato, protegido.CON_CITA, protegido.valor(guardado, dato), protegido.valor(nuevo, dato)
    )


def _resultado(veredicto: protegido.Veredicto, guardado: Documento, nuevo: Documento) -> Documento:
    return protegido.conservar(nuevo, guardado, veredicto.retenidos)


def _sin_errores_de_grupo(documento: Documento) -> bool:
    return not any(errores(documento) for _, errores in protegido.GRUPOS)


def test_presencia_retenida_retiene_el_estado_que_la_atribuye() -> None:
    # Si el cerrojo no deja pasar la presencia, tampoco pasa el estado que la atribuye.
    nuevo = _con_traduccion(ficha())
    guardado = copy.deepcopy(nuevo)
    guardado["estado"] = {"actual": "notificado", "historial": nuevo["estado"]["historial"][:1]}
    guardado["presencia_dron"] = "no_confirmada"
    retenida = _cambio(guardado, nuevo, "presencia_dron")
    veredicto = protegido.Veredicto(retenidos=[retenida])
    assert errores_presencia(_resultado(veredicto, guardado, nuevo))
    veredicto = protegido.coherente(veredicto, guardado, nuevo)
    assert {c.dato for c in veredicto.retenidos} >= {"presencia_dron", "estado"}
    resultado = _resultado(veredicto, guardado, nuevo)
    assert resultado["estado"]["actual"] == "notificado" and _sin_errores_de_grupo(resultado)


def test_estado_retenido_retiene_la_presencia_que_lo_acompana() -> None:
    # El estado guardado lo confirmó una autoridad que atribuye el dron; la versión nueva baja el
    # estado y la presencia. Si se retiene el estado, la presencia se queda con él.
    guardado = _con_traduccion(ficha())
    nuevo = copy.deepcopy(guardado)
    nuevo["estado"] = {"actual": "notificado", "historial": guardado["estado"]["historial"][:1]}
    nuevo["presencia_dron"] = "no_confirmada"
    veredicto = protegido.Veredicto(retenidos=[_cambio(guardado, nuevo, "estado")])
    assert errores_presencia(_resultado(veredicto, guardado, nuevo))
    veredicto = protegido.coherente(veredicto, guardado, nuevo)
    resultado = _resultado(veredicto, guardado, nuevo)
    assert resultado["presencia_dron"] == "confirmada" and _sin_errores_de_grupo(resultado)


def test_presencia_confirmada_no_pasa_con_el_estado_sin_confirmar() -> None:
    # La regla solo confirma el dron con el suceso confirmado (decidir.SIN_SUCESO_CONFIRMADO).
    nuevo = _con_traduccion(ficha())
    guardado = copy.deepcopy(nuevo)
    guardado["estado"] = {"actual": "notificado", "historial": nuevo["estado"]["historial"][:1]}
    guardado["presencia_dron"] = "no_confirmada"
    veredicto = protegido.Veredicto(
        retenidos=[_cambio(guardado, nuevo, "estado")],
        permitidos=[(_cambio(guardado, nuevo, "presencia_dron"), protegido.AUTORIDAD_ATRIBUYE)],
    )
    veredicto = protegido.coherente(veredicto, guardado, nuevo)
    resultado = _resultado(veredicto, guardado, nuevo)
    assert (resultado["estado"]["actual"], resultado["presencia_dron"]) == (
        "notificado", "no_confirmada"
    )  # fmt: skip


def test_tipo_retenido_retiene_el_cierre_del_aeropuerto() -> None:
    # El tipo de antes con el cierre nuevo del aeropuerto no valida (hay interrupción).
    guardado = ficha()
    guardado["objetivo"] = {"categoria": "aeropuerto", "nombre": "Flughafen Nürnberg"}
    guardado["consecuencias"] = {"cierre": {"valor": "no"}}
    guardado["tipo"] = "sobrevuelo"
    nuevo = copy.deepcopy(guardado)
    nuevo["consecuencias"] = {"cierre": {"valor": "si", "minutos": {"min": 30, "max": 30}}}
    nuevo["tipo"] = "interrupcion_aeroportuaria"
    veredicto = protegido.Veredicto(
        retenidos=[_cambio(guardado, nuevo, "tipo")],
        permitidos=[(_cambio(guardado, nuevo, "cierre"), "fuente_nueva")],
    )
    assert errores_tipo(_resultado(veredicto, guardado, nuevo))
    veredicto = protegido.coherente(veredicto, guardado, nuevo)
    resultado = _resultado(veredicto, guardado, nuevo)
    assert (
        resultado["tipo"] == "sobrevuelo" and resultado["consecuencias"]["cierre"]["valor"] == "no"
    )
    assert _sin_errores_de_grupo(resultado)


def test_instalacion_retenida_con_cierre_y_tipo_nuevos() -> None:
    # La instalación de antes (un aeropuerto) con el cierre nuevo y un tipo que no es la
    # interrupción no valida: el grupo del tipo se queda como estaba.
    guardado = ficha()
    guardado["objetivo"] = {"categoria": "aeropuerto", "nombre": "Flughafen Nürnberg"}
    guardado["consecuencias"] = {"cierre": {"valor": "no"}}
    guardado["tipo"] = "sobrevuelo"
    nuevo = copy.deepcopy(guardado)
    nuevo["objetivo"] = {"categoria": "otra", "nombre": "Messe Nürnberg"}
    nuevo["consecuencias"] = {"cierre": {"valor": "si"}}
    veredicto = protegido.Veredicto(retenidos=[_cambio(guardado, nuevo, "objetivo")])
    assert errores_tipo(_resultado(veredicto, guardado, nuevo))
    veredicto = protegido.coherente(veredicto, guardado, nuevo)
    assert _sin_errores_de_grupo(_resultado(veredicto, guardado, nuevo))


def test_la_rectificacion_nueva_lleva_la_presencia() -> None:
    # El historial de rectificaciones acaba en la presencia: con un paso nuevo, la presencia
    # retenida no valida y pasa con la regla.
    guardado = ficha()
    nuevo = copy.deepcopy(guardado)
    oficial = nuevo["fuentes"][1]
    nuevo["presencia_historial"] = [
        {"valor": "confirmada", "fuente_id": oficial["id"], "fecha": oficial["fecha"]},
        {"valor": "no_acreditada", "fuente_id": oficial["id"], "fecha": oficial["fecha"]},
    ]
    nuevo["presencia_dron"] = "no_acreditada"
    veredicto = protegido.Veredicto(retenidos=[_cambio(guardado, nuevo, "presencia_dron")])
    veredicto = protegido.coherente(veredicto, guardado, nuevo)
    resultado = _resultado(veredicto, guardado, nuevo)
    assert resultado["presencia_dron"] == "no_acreditada" and _sin_errores_de_grupo(resultado)
    assert [m for c, m in veredicto.permitidos if c.dato == "presencia_dron"] == [
        protegido.REGLA_COMUN
    ]


def test_la_guardada_que_ya_no_cumple_la_regla_pasa_con_la_regla() -> None:
    # Crocmaz en pequeño: lo guardado no valida con la regla de hoy; retener el grupo no lo
    # arregla y la presencia pasa con la regla.
    nuevo = _con_traduccion(ficha())
    guardado = copy.deepcopy(nuevo)
    guardado["presencia_dron"] = "no_confirmada"
    assert errores_presencia(guardado)
    veredicto = protegido.Veredicto(retenidos=[_cambio(guardado, nuevo, "presencia_dron")])
    veredicto = protegido.coherente(veredicto, guardado, nuevo)
    assert _resultado(veredicto, guardado, nuevo)["presencia_dron"] == "confirmada"


@pytest.mark.parametrize(
    "pareja",
    ["crocmaz", "estado_y_presencia", "tipo_y_cierre"],
)
def test_ningun_subconjunto_retenido_deja_algo_que_no_valida(pareja: str) -> None:
    """Todas las maneras de retener los datos que cambian acaban en algo que la validación
    acepta: la propiedad que pide el encargo, sobre las combinaciones del barrido."""
    guardado, nuevo = _pareja(pareja)
    datos = [
        d for d in ("estado", "presencia_dron", "titulo", "tipo", "cierre", "lugar", "objetivo")
        if protegido._distinto(d, protegido.valor(guardado, d), protegido.valor(nuevo, d))
    ]  # fmt: skip
    assert len(datos) >= 2
    for k in range(1, len(datos) + 1):
        for retenidos in itertools.combinations(datos, k):
            veredicto = protegido.Veredicto(
                retenidos=[_cambio(guardado, nuevo, d) for d in retenidos],
                permitidos=[(_cambio(guardado, nuevo, d), "fuente_nueva")
                            for d in datos if d not in retenidos],
            )  # fmt: skip
            veredicto = protegido.coherente(veredicto, guardado, nuevo)
            resultado = _resultado(veredicto, guardado, nuevo)
            assert _sin_errores_de_grupo(resultado), (retenidos, _valida(resultado))


def _pareja(nombre: str) -> tuple[Documento, Documento]:
    if nombre == "crocmaz":
        _crocmaz(con_traducciones=True)
        nuevo = copy.deepcopy(CROCMAZ["union"])
        return copy.deepcopy(CROCMAZ["guardado"]), nuevo
    if nombre == "estado_y_presencia":
        guardado = _con_traduccion(ficha())
        nuevo = copy.deepcopy(guardado)
        nuevo["estado"] = {"actual": "notificado", "historial": guardado["estado"]["historial"][:1]}
        nuevo["presencia_dron"] = "no_confirmada"
        nuevo["titulo"] = {"es": "Un posible dron sobre Núremberg", "en": "Possible drone"}
        return guardado, nuevo
    guardado = ficha()
    guardado["objetivo"] = {"categoria": "aeropuerto", "nombre": "Flughafen Nürnberg"}
    guardado["consecuencias"] = {"cierre": {"valor": "no"}}
    guardado["tipo"] = "sobrevuelo"
    nuevo = copy.deepcopy(guardado)
    nuevo["consecuencias"] = {"cierre": {"valor": "si", "minutos": {"min": 30, "max": 30}}}
    nuevo["tipo"] = "interrupcion_aeroportuaria"
    nuevo["objetivo"] = {"categoria": "aeropuerto", "nombre": "Flughafen Nürnberg", "oaci": "EDDN"}
    return guardado, nuevo


# --- La regla y la validación con lo que el control niega ----------------------------------


def test_lo_que_el_control_niega_lo_respetan_la_regla_y_la_validacion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    almacen = _crocmaz(con_traducciones=True)
    guardado = CROCMAZ["guardado"]
    fuente = decidir.autoridad_que_atribuye(guardado)
    assert fuente is not None
    negadas: dict[str, Any] = {ID: {str(fuente["id"])}}
    monkeypatch.setattr(almacen, "_negadas_por_el_control", lambda id_: negadas.get(id_, set()))
    decidir.fijar_negadas(almacen._negadas_por_el_control)
    assert decidir.decidir_presencia(guardado, frozenset(negadas[ID])).valor == "no_confirmada"
    assert not errores_presencia(guardado)


# --- El almacén nunca devuelve algo que no valida -----------------------------------------


def test_si_el_cerrojo_falla_la_guardada_vuelve_con_la_regla_de_hoy(
    aplicar: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    almacen = _crocmaz(con_traducciones=True)

    def falla(*_: Any, **__: Any) -> protegido.Veredicto:
        raise RuntimeError("fallo del cerrojo")

    monkeypatch.setattr(protegido, "juzgar", falla)
    almacen.guardar_incidente(_la_union(), AHORA, VOCABULARIO_MODELOS)
    actual = almacen.incidente(ID)
    assert actual is not None and not _valida(actual)
    assert actual["presencia_dron"] == "confirmada"
    assert almacen.controles(protegido.PREFIJO_FALLO)
