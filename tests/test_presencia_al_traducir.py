"""La presencia se decide de nuevo en cuanto llega la traducción de la frase de la autoridad.

EODI-2026-01062 (4/12/2026) y EODI-2026-01068 (7/12/2026) salieron de la publicación en su
versión anterior («sin_entrada», incidencias #520 y #522): el control horario aplicó sus reglas,
después guardó la traducción inglesa de la frase de la autoridad, y la validación, que lee las
traducciones al momento, exigió la presencia confirmada que el control aún no había decidido. La
ficha quedaba inválida hasta la pasada siguiente. Desde el 12 de diciembre de 2026 la ficha vuelve
a decidir la presencia al guardarse la traducción, en la misma pasada.

La vigilancia distingue la ficha que no pasa la validación de la marcada por la auditoría, y no
cierra la incidencia mientras una ficha sustituida hoy o ayer siga en la auditoría de la presencia
o del titular.
"""

from datetime import UTC, datetime

from almacen.base import Almacen
from esquema import Documento
from modelo import coste
from proceso import declaraciones
from proceso.validaciones import validar_incidente
from recogida import control_fichas, vigilancia
from tests import ejemplos
from tests.ejemplos import VOCABULARIO_MODELOS
from tests.test_calidad_datos_3 import inc

AHORA = datetime(2026, 12, 7, 20, 30, tzinfo=UTC)
EGEO = (
    "Σύμφωνα με το ΓΕΕΘΑ, τα τουρκικά drones πέταξαν πάνω από το βορειοανατολικό και το κεντρικό "
    "Αιγαίο."
)
EGEO_EN = (
    "According to the Hellenic National Defence General Staff, the Turkish drones flew over the "
    "north-eastern and central Aegean."
)
EGEO_ES = (
    "Según el Estado Mayor de la Defensa Nacional, los drones turcos sobrevolaron el noreste y el "
    "centro del Egeo."
)
ID = "EODI-2026-91068"


def egeo_sin_traducir() -> Documento:
    """01068 como salió a las 19:35 del 7/12/2026: confirmado, la presencia esperando la
    traducción inglesa de la frase del Estado Mayor griego."""
    documento = inc(ID, "2026-12-07T09:00Z", "dia", "Αιγαίο", (38.5, 25.5), "GR", fuentes=1)
    declaracion = f"{documento['fuentes'][0]['id']}-declaracion-1"
    documento["fuentes"].append({
        **ejemplos.fuente(declaracion, "B"),
        "medio": "ΓΕΕΘΑ (declaración oficial citada en newsit.gr)",
        "es_autoridad": True,
        "idioma": "el",
        "frase_origen": EGEO,
    })  # fmt: skip
    documento["estado"] = {
        "actual": "confirmado",
        "historial": [
            {"estado": "notificado", "fecha": documento["fuentes"][0]["fecha"],
             "fuente_id": documento["fuentes"][0]["id"]},
            {"estado": "confirmado", "fecha": documento["fuentes"][1]["fecha"],
             "fuente_id": declaracion},
        ],
    }  # fmt: skip
    documento["presencia_dron"] = "no_confirmada"
    documento["afirmaciones"] = []
    documento["titulo"] = {
        "es": "Tres posibles drones violan el espacio aéreo griego sobre el Egeo",
        "en": "Three possible drones violate Greek airspace over the Aegean",
    }
    return documento


def _contexto(almacen: Almacen) -> control_fichas.Contexto:
    resultado = control_fichas.Resultado()
    llamador = control_fichas.Llamador(almacen, None, coste.Modo.CONTROL, AHORA, None, resultado)
    return control_fichas.Contexto(
        almacen, AHORA, VOCABULARIO_MODELOS, llamador, resultado, None, None
    )


def test_la_traduccion_que_llega_decide_la_presencia_en_la_misma_pasada(
    traducciones_reales: None,
) -> None:
    almacen = Almacen.abrir()
    almacen.guardar_incidente(egeo_sin_traducir(), AHORA, VOCABULARIO_MODELOS)
    guardada = almacen.incidente(ID)
    assert guardada is not None and guardada["presencia_dron"] == "no_confirmada"
    assert validar_incidente(guardada, AHORA, VOCABULARIO_MODELOS) == []
    huella = declaraciones.huella_texto(EGEO)
    (peticion,) = control_fichas.peticiones_traduccion({huella: ("el", EGEO)}, set())
    ctx = _contexto(almacen)
    control_fichas.procesar_traduccion(
        ctx, peticion, {"traducciones": [{"n": 1, "es": EGEO_ES, "en": EGEO_EN}]}
    )
    ahora = almacen.incidente(ID)
    assert ahora is not None
    # Lo que fallaba: con la traducción guardada y la presencia de antes, la ficha no validaba.
    assert ahora["presencia_dron"] == "confirmada"
    assert validar_incidente(ahora, AHORA, VOCABULARIO_MODELOS) == []
    assert ID in ctx.resultado.corregidos


def test_una_traduccion_de_otra_frase_no_toca_la_ficha(traducciones_reales: None) -> None:
    almacen = Almacen.abrir()
    almacen.guardar_incidente(egeo_sin_traducir(), AHORA, VOCABULARIO_MODELOS)
    ctx = _contexto(almacen)
    assert control_fichas.redecidir_con_traducciones(ctx, {"otra"}) == []
    assert control_fichas.redecidir_con_traducciones(ctx, set()) == []


def _estado(sustituidas: list[Documento], dias: dict[str, list[str]],
            ids: dict[str, list[str]]) -> Documento:  # fmt: skip
    return {
        "dia": "2026-12-04",
        "cerrojo": {"version_anterior": sustituidas, "version_anterior_dias": dias},
        "auditoria": {"ids": ids},
    }


SIN_ENTRADA = {
    "id": "EODI-2026-01062", "comprobaciones": ["sin_entrada"], "origen": "buena",
    "diferencias": {"motivo": ["", "no valida: la fuente oficial atribuye el suceso a un dron"]},
}  # fmt: skip


def test_la_vigilancia_dice_que_no_pasa_la_validacion() -> None:
    (problema,) = vigilancia.problemas_del_cerrojo(_estado([SIN_ENTRADA], {}, {}))
    assert problema["id"] == "version_anterior"
    assert "no pasa la validación" in problema["frase"]
    assert "marcadas por la auditoría" not in problema["frase"]
    marcada = {**SIN_ENTRADA, "id": "EODI-2026-00001", "comprobaciones": ["X"]}
    (problema,) = vigilancia.problemas_del_cerrojo(_estado([SIN_ENTRADA, marcada], {}, {}))
    assert "1 fichas marcadas por la auditoría y 1 fichas cuya versión" in problema["frase"]


def test_la_incidencia_sigue_abierta_mientras_lo_publicado_siga_mal() -> None:
    """#520 se cerró a las 02:40 del 4/12/2026 con 01062 publicada con el dron confirmado."""
    dias = {"2026-12-04": ["EODI-2026-01062"]}
    estado = _estado([], dias, {"AM": ["EODI-2026-01062"]})
    (problema,) = vigilancia.problemas_del_cerrojo(estado)
    assert problema["id"] == "version_anterior" and "EODI-2026-01062" in problema["frase"]
    # Bien publicada: se cierra.
    assert vigilancia.problemas_del_cerrojo(_estado([], dias, {"AM": []})) == []
    # Lo sustituido hace más de un día ya no la tiene abierta.
    viejo = {"2026-12-01": ["EODI-2026-01062"]}
    assert vigilancia.problemas_del_cerrojo(_estado([], viejo, {"AJ": ["EODI-2026-01062"]})) == []
