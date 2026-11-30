"""Una noticia que cuenta tarde un suceso anterior no crea una ficha nueva con la fecha de su
publicación. El caso es EODI-2026-01052 (aquí 09952): el teletipo de PA Media/dpa del 29 y el 30
de noviembre de 2026 («U.S. forces repelled half a dozen drones when they swarmed a U.K. military
base earlier this month», columbian.com y hawaiitribune-herald.com) sobre los drones del 13 de
noviembre en RAF Lakenheath, que ya eran EODI-2026-00821 (aquí 09821). Salió el 30 con fecha del
30 porque:

- la frase con «earlier this month» era la del inicio, que no pasó por poca confianza (0,4), y
  se perdía con él;
- la ficha tomó como día del suceso el 15 de junio de 2020 de un pie de foto («An entrance gate
  for RAF (Royal Air Force) Lakenheath … on June 15, 2020»): ni la retención de las noticias
  retrospectivas ni la regla del relato la miraban, y el filtro de entrada no pudo unirla a
  00821 por sus «fechas firmes distintas»;
- la salida tras una recogida la sacó con lo que tenía;
- una fuente nueva la volvió a extraer con la fecha de la noticia cuando ya había salido, y nada
  volvía a preguntar por las fichas ya vistas."""

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from almacen.base import Almacen
from modelo import coste
from proceso import auditoria_fichas, fechas, suceso
from proceso import control_fichas as reglas
from recogida import control_fichas, entrada
from tests.ejemplos import VOCABULARIO_MODELOS

FIJAS = json.loads(
    (Path(__file__).parent / "fixtures" / "tardias_01052.json").read_text(encoding="utf-8")
)
NOTA, SUCESO = "EODI-2026-09952", "EODI-2026-09821"
AHORA = datetime(2026, 11, 30, 18, 17, 3, tzinfo=UTC)
EARLIER = (
    "U.S. forces repelled half a dozen drones when they swarmed a U.K. military base earlier "
    "this month in a suspected attack by Iran, it has been reported."
)
PIE_DE_FOTO = (
    "An entrance gate for RAF (Royal Air Force) Lakenheath, home of the U.S. Air Force's 48th "
    "Fighter Wing, near the village of Lakenheath, England, on June 15, 2020"
)
ARTICULOS = [
    {"url": "https://columbian.com/news/2026/nov/29/u-s-forces-repelled-suspected-iranian-drones-"
            "at-u-k-air-base", "fecha": "2026-11-30T00:00:00Z", "pais": "US", "idioma": "en",
     "titular": "U.S. forces repelled suspected Iranian drones at U.K. air base"},
    {"url": "https://hawaiitribune-herald.com/2026/11/30/nation-world-news/us-forces-repelled-"
            "suspected-iranian-drone-attack-at-uk-air-base", "fecha": "2026-11-30T11:30:00Z",
     "pais": "US", "idioma": "en",
     "titular": "US forces repelled suspected 'Iranian drone attack' at UK air base"},
]  # fmt: skip
ENVIADAS = [a["url"] for a in ARTICULOS]


def _nota() -> dict[str, Any]:
    return copy.deepcopy(FIJAS["nota"])


def _suceso() -> dict[str, Any]:
    return copy.deepcopy(FIJAS["suceso"])


def _con_inicio(documento: dict[str, Any], resolucion: fechas.Resolucion) -> dict[str, Any]:
    nuevo = copy.deepcopy(documento)
    nuevo["tiempo"] = {
        "inicio": {"valor": resolucion.valor.strftime("%Y-%m-%dT%H:%MZ"),
                   "precision": resolucion.precision},
        "origen_inicio": {"tipo": resolucion.origen, "motivo": resolucion.motivo},
    }  # fmt: skip
    return nuevo


def _resolucion(descartadas: list[str] | None) -> fechas.Resolucion:
    campos = {"lugar_suceso": {"valor": {"nivel": "instalacion", "nombre": "RAF Lakenheath"},
                               "fuente": 2, "frase": PIE_DE_FOTO}}  # fmt: skip
    return fechas.inicio_de_ficha(
        campos, ENVIADAS, ARTICULOS, "2026-11-30T00:00:00Z", "GB", 52.4047, 0.55783, descartadas
    )


def test_el_dia_de_un_pie_de_foto_no_es_el_del_suceso() -> None:
    # Antes: «la ficha no da el inicio; una frase escribe el día 2020-06-15».
    hecho = _resolucion(None)
    assert hecho.origen == fechas.PUBLICACION
    assert hecho.valor.date().isoformat() == "2026-11-30"
    assert fechas.MARCA_ANTERIOR not in hecho.motivo


def test_la_frase_del_inicio_descartado_marca_la_nota_como_tardia() -> None:
    hecho = _resolucion([EARLIER])
    assert (hecho.origen, hecho.precision) == (fechas.PUBLICACION, "aproximada")
    assert "«earlier this month»" in hecho.motivo and fechas.MARCA_ANTERIOR in hecho.motivo
    nota = _con_inicio(_nota(), hecho)
    # La ficha queda como noticia retrospectiva: la auditoría N la ve, la retención la retiene y
    # el control pregunta al experto si es el suceso de la ficha anterior del sitio.
    assert fechas.retrospectiva(nota) == "earlier this month"
    assert auditoria_fichas.auditar([nota])["N"] == [NOTA]
    motivo = reglas.pide_fecha(nota, [nota, _suceso()])
    assert motivo is not None and "earlier this month" in motivo
    # La fecha de la noticia no es firme frente a la de la ficha del suceso: no impide la unión.
    assert suceso.fechas_distintas(nota, _suceso()) is None
    # Si el control ya lo preguntó, la marca deja de contar.
    revisada = copy.deepcopy(nota)
    revisada["tiempo"]["origen_inicio"]["motivo"] += f"; {fechas.MARCA_RETROSPECTIVA}: no lo es"
    assert fechas.retrospectiva(revisada) is None


def test_la_auditoria_ak_ve_la_ficha_nueva_en_el_sitio_de_otra() -> None:
    nota, previa = _nota(), _suceso()
    assert auditoria_fichas.auditar([nota, previa])["AK"] == [f"{NOTA}→{SUCESO}"]
    # Con lo que decidió el experto (no es retrospectiva, o son sucesos distintos) no cuenta.
    revisada = copy.deepcopy(nota)
    revisada["tiempo"]["origen_inicio"]["motivo"] += f"; {fechas.MARCA_RETROSPECTIVA}: no lo es"
    assert auditoria_fichas.auditar([revisada, previa])["AK"] == []
    distintos = frozenset({frozenset({NOTA, SUCESO})})
    assert auditoria_fichas.sitio_de_una_ficha_reciente([nota, previa], distintos) == []
    # Una ficha con su día escrito por una fuente tampoco.
    fechada = copy.deepcopy(nota)
    fechada["tiempo"] = copy.deepcopy(previa["tiempo"])
    fechada["tiempo"]["inicio"]["valor"] = "2026-11-29T00:00Z"
    assert auditoria_fichas.auditar([fechada, previa])["AK"] == []
    # Ni la anterior de más de 30 días.
    lejana = copy.deepcopy(previa)
    lejana["tiempo"]["inicio"]["valor"] = "2026-10-20T00:00Z"
    assert auditoria_fichas.auditar([nota, lejana])["AK"] == []


def _contexto(almacen: Almacen, cliente: Any | None, ahora: datetime = AHORA) -> Any:
    resultado = control_fichas.Resultado()
    fabrica = (lambda: _Servicio(cliente)) if cliente is not None else None
    llamador = control_fichas.Llamador(almacen, fabrica, coste.Modo.CONTROL, ahora, None,
                                       resultado)  # type: ignore[arg-type]  # fmt: skip
    return control_fichas.Contexto(almacen, ahora, VOCABULARIO_MODELOS, llamador, resultado,
                                   None, None, almacen.controles())  # fmt: skip


class _Cliente:
    """El experto falso: da las respuestas en orden y apunta lo que se le pide."""

    modelo = "proveedor-sonnet-5-5"

    def __init__(self, respuestas: list[dict[str, Any]]) -> None:
        self.respuestas = list(respuestas)
        self.pedidas: list[str] = []

    def mensaje(self, cuerpo: dict[str, Any]) -> dict[str, Any]:
        self.pedidas.append(str(cuerpo["messages"][0]["content"]))
        return {
            "stop_reason": "end_turn", "model": self.modelo,
            "content": [{"type": "text", "text": json.dumps(self.respuestas.pop(0))}],
            "usage": {"input_tokens": 4000, "output_tokens": 300},
        }  # fmt: skip


class _Servicio:
    """El modelo base y el experto contestan lo mismo (la retrospectiva siempre escala)."""

    def __init__(self, cliente: _Cliente) -> None:
        self.cliente = cliente

    def mensaje(self, cuerpo: dict[str, Any]) -> dict[str, Any]:
        return self.cliente.mensaje(cuerpo)

    def experto(self) -> _Cliente:
        return self.cliente


def test_la_ficha_ya_vista_que_se_vuelve_tardia_se_pregunta_y_se_une() -> None:
    # 15:17 del 30/11: la nota ya salió (está en «vistos») y una fuente nueva la vuelve a extraer
    # con la fecha de la noticia. Antes nadie volvía a preguntar.
    nota = _con_inicio(_nota(), _resolucion([EARLIER]))
    almacen = Almacen.abrir()
    for documento in (_suceso(), nota):
        almacen.guardar_incidente(documento, AHORA, VOCABULARIO_MODELOS)
    respuesta = {
        "retrospectiva": True, "misma_que": SUCESO, "fecha": "", "frase": "", "fuente": 1,
        "precision": "", "motivo_es": "El teletipo vuelve sobre los drones del 13 de noviembre.",
        "motivo_en": "The wire story revisits the drones of 13 November.",
    }  # fmt: skip
    cliente = _Cliente([respuesta, respuesta])
    ctx = _contexto(almacen, cliente)
    control_fichas.retrospectivas(ctx, {NOTA, SUCESO})
    assert cliente.pedidas and SUCESO in cliente.pedidas[-1]
    assert f"{NOTA}→{SUCESO}" in ctx.resultado.unidos
    unida = almacen.incidente(NOTA)
    assert unida is not None and unida.get("fusionado_en") == SUCESO
    queda = almacen.incidente(SUCESO)
    assert queda is not None
    # La ficha del suceso conserva su día, su presencia y su titular.
    assert queda["tiempo"]["inicio"]["valor"].startswith("2026-11-13")
    assert queda["presencia_dron"] == "no_confirmada"
    assert queda["titulo"]["es"] == _suceso()["titulo"]["es"]
    # Una ficha ya vista sin palabra del pasado no se pregunta (la que solo comparte sitio).
    almacen = Almacen.abrir()
    sola = _nota()
    for documento in (_suceso(), sola):
        almacen.guardar_incidente(documento, AHORA, VOCABULARIO_MODELOS)
    cliente = _Cliente([])
    ctx = _contexto(almacen, cliente)
    control_fichas.retrospectivas(ctx, {NOTA, SUCESO})
    assert cliente.pedidas == []


def test_el_mismo_suceso_con_una_fecha_lejana_no_sale_con_lo_que_tiene() -> None:
    # 13:17 del 30/11: el filtro dijo «el mismo suceso que 00821 con fechas firmes distintas
    # (2020-06-15 y 2026-11-13)» y la salida tras una recogida la publicó.
    nota = _nota()
    nota["tiempo"] = {
        "inicio": {"valor": "2020-06-15T00:00Z", "precision": "dia"},
        "origen_inicio": {"tipo": "explicita", "motivo": "la ficha no da el inicio; una frase "
                          "escribe el día 2020-06-15 (nota publicada el 2026-11-30 00:00, hora "
                          "local del medio)"},
    }  # fmt: skip
    decision = {
        "decision": entrada.RETENER, "huella": "x",
        "invalida": f"el mismo suceso que {SUCESO} con fechas firmes distintas (2020-06-15 y "
                    "2026-11-13)",
    }  # fmt: skip
    assert control_fichas.mismo_con_fecha_lejana(decision, nota) == SUCESO
    almacen = Almacen.abrir()
    for documento in (_suceso(), nota):
        almacen.guardar_incidente(documento, AHORA, VOCABULARIO_MODELOS)
    ctx = _contexto(almacen, None)
    activos = [d for d in almacen.incidentes() if not d.get("fusionado_en")]
    nota_ = almacen.incidente(NOTA)
    assert nota_ is not None
    hecho = control_fichas.salida_tras_una_recogida(
        ctx, nota_, activos, {entrada.clave(NOTA): decision}, ["filtro de entrada: x"]
    )
    assert hecho is not None and not hecho.startswith(control_fichas.NOTA_SALE)
    queda = almacen.incidente(NOTA)
    assert queda is not None and SUCESO in queda["retirado"]["motivo"]
    # Un suceso contado el día que pasa no es una nota tardía: sale como suceso propio
    # (EODI-2026-00512 frente a 00489, Bulgaria, octubre de 2026).
    fresca = copy.deepcopy(nota)
    fresca["tiempo"]["inicio"]["valor"] = "2026-11-29T00:00Z"
    assert control_fichas.mismo_con_fecha_lejana(decision, fresca) is None
