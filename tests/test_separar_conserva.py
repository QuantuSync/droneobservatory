"""La parte de una separación que se queda con el identificador (`conserva_parte`).

EODI-2026-01002 se publicó el 25 de noviembre de 2026 con el dron ruso de la noche del 23 al 24
en Polonia (su día, su titular y su aviso). La separación del 27 dejó el identificador con la parte
más temprana, una nota del 20 vuelta a publicar (odnako.org) que es el suceso de EODI-2026-00903,
y su dirección pasó a llevar a 00903 en vez de a 00984, la ficha del dron del 23 al 24. Con
`conserva_parte` la revisión dice con qué parte se queda la dirección, la ficha ya fundida pasa a
la de su parte y una separación nunca une la ficha de una parte con la de otra."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from almacen.base import Almacen
from proceso import extraccion, protegido
from recogida import revisados
from tests.test_sucesos_mezclados import MODELOS, _fuente, _incidente

# La pasada que aplicó la separación de 01002.
AHORA = datetime(2026, 11, 27, 13, 17, tzinfo=UTC)
RAIZ = Path(__file__).resolve().parent.parent
MOTIVO = {"es": "Repetía dos sucesos con ficha", "en": "It repeated two events with a record"}


def _revision(conserva: int | None) -> dict[str, Any]:
    revision: dict[str, Any] = {
        "revisado_el": "2026-11-27",
        "incidente": "EODI-2026-01002",
        "motivo": MOTIVO,
        "partes": [
            {"es_suceso": True, "fecha": "2026-11-20", "pais": "PL",
             "descripcion": "misiles y dron del 20", "coincide_con": "EODI-2026-00903",
             "fuentes": ["o1"]},
            {"es_suceso": True, "fecha": "2026-11-23", "pais": "PL",
             "descripcion": "dron del 23 al 24", "coincide_con": "EODI-2026-00984",
             "fuentes": ["d1", "d2"]},
        ],
    }  # fmt: skip
    if conserva is not None:
        revision["conserva_parte"] = conserva
    return revision


def _polonia(almacen: Almacen) -> None:
    """Como quedó en producción el 27 de noviembre: 01002, con la nota de odnako.org, fundida en
    00903; 00984, la ficha del dron del 23 al 24, aparte; la separación ya aplicada."""
    for id_, fuentes, inicio in (
        ("EODI-2026-00903", [_fuente("m1", "https://a.pl/rakiety", "2026-11-20T10:00:00Z",
                                     "dwie rakiety i dron")], "2026-11-20T00:00Z"),
        ("EODI-2026-00984", [_fuente("c1", "https://b.pl/chelm", "2026-11-24T06:00:00Z",
                                     "dron nad Chełmem")], "2026-11-24T00:00Z"),
        ("EODI-2026-01002", [_fuente("o1", "https://odnako.org/rain", "2026-11-25T06:00:00Z",
                                     "a drone fall in Poland")], "2026-11-24T00:00Z"),
    ):  # fmt: skip
        almacen.guardar_incidente(_incidente(id_, fuentes, inicio), AHORA, MODELOS)
    assert revisados.unir_grupo(
        almacen, ["EODI-2026-01002", "EODI-2026-00903"], MOTIVO["es"], AHORA, MODELOS,
        conserva="EODI-2026-00903",
    ) == 1  # fmt: skip
    almacen.guardar_cursor(revisados.CURSOR_SEPARAR + "EODI-2026-01002", {
        "fecha": "2026-11-27T13:17Z", "fuentes_conservadas": ["o1"],
        "partes": [{"candidato": "CAND-NINGUNO-1", "vueltos": []},
                   {"candidato": "CAND-NINGUNO-2", "vueltos": []}],
    })  # fmt: skip


def _con_revision(monkeypatch: pytest.MonkeyPatch, revision: dict[str, Any]) -> None:
    monkeypatch.setattr(revisados, "cargar", lambda *a, **k: {"separar": [revision]})


def test_sin_conserva_parte_queda_con_la_mas_temprana() -> None:
    assert revisados.conservada(_revision(None)) == 0
    assert revisados.conservada(_revision(1)) == 1


def test_la_ficha_fundida_pasa_a_la_de_su_parte(monkeypatch: pytest.MonkeyPatch) -> None:
    almacen = Almacen.abrir()
    _polonia(almacen)
    _con_revision(monkeypatch, _revision(1))
    despues = AHORA + timedelta(days=15)
    revisados.unir_coincidentes(almacen, despues, MODELOS)
    fundida = almacen.incidente("EODI-2026-01002")
    rusa = almacen.incidente("EODI-2026-00903")
    chelm = almacen.incidente("EODI-2026-00984")
    assert fundida is not None and fundida["fusionado_en"] == "EODI-2026-00984"
    # Las dos fichas siguen aparte y la de los misiles conserva la nota de odnako.org (es su
    # suceso); la del dron no la recibe.
    assert rusa is not None and "fusionado_en" not in rusa
    assert chelm is not None and "fusionado_en" not in chelm
    assert {f["id"] for f in rusa["fuentes"]} == {"m1", "o1"}
    assert {f["id"] for f in chelm["fuentes"]} == {"c1"}
    vigentes = [f for f in almacen.fusiones()
                if f["absorbido"] == "EODI-2026-01002" and not f["revertida"]]  # fmt: skip
    assert [f["destino"] for f in vigentes] == ["EODI-2026-00984"]
    # Una segunda pasada no cambia nada.
    revisados.unir_coincidentes(almacen, despues + timedelta(hours=1), MODELOS)
    assert almacen.incidente("EODI-2026-01002")["fusionado_en"] == "EODI-2026-00984"  # type: ignore[index]
    assert "fusionado_en" not in almacen.incidente("EODI-2026-00903")  # type: ignore[operator]


def test_sin_conserva_parte_no_cambia(monkeypatch: pytest.MonkeyPatch) -> None:
    """Las separaciones de antes, sin `conserva_parte`, siguen como se publican."""
    almacen = Almacen.abrir()
    _polonia(almacen)
    _con_revision(monkeypatch, _revision(None))
    revisados.unir_coincidentes(almacen, AHORA + timedelta(days=15), MODELOS)
    assert almacen.incidente("EODI-2026-01002")["fusionado_en"] == "EODI-2026-00903"  # type: ignore[index]
    assert "fusionado_en" not in almacen.incidente("EODI-2026-00984")  # type: ignore[operator]


def test_nunca_une_las_fichas_de_dos_partes(monkeypatch: pytest.MonkeyPatch) -> None:
    """La parte que conserva el identificador no tiene ficha a la que ir: la separación no une
    nada (antes, el identificador fundido en 00903 habría llevado 00903 y 00984 a una)."""
    almacen = Almacen.abrir()
    _polonia(almacen)
    revision = _revision(1)
    revision["partes"][1].pop("coincide_con")
    revision["partes"].append({"es_suceso": True, "fecha": "2026-11-24", "pais": "PL",
                               "descripcion": "otra", "coincide_con": "EODI-2026-00984",
                               "fuentes": []})  # fmt: skip
    almacen.guardar_cursor(revisados.CURSOR_SEPARAR + "EODI-2026-01002", {
        "fecha": "2026-11-27T13:17Z", "fuentes_conservadas": ["o1"],
        "partes": [{"candidato": "CAND-NINGUNO-1", "vueltos": []},
                   {"candidato": "CAND-NINGUNO-2", "vueltos": ["EODI-2026-01002"]},
                   {"candidato": "CAND-NINGUNO-3", "vueltos": []}],
    })  # fmt: skip
    _con_revision(monkeypatch, revision)
    revisados.unir_coincidentes(almacen, AHORA + timedelta(days=15), MODELOS)
    assert "fusionado_en" not in almacen.incidente("EODI-2026-00903")  # type: ignore[operator]
    assert "fusionado_en" not in almacen.incidente("EODI-2026-00984")  # type: ignore[operator]


def test_la_revision_de_01002_dice_con_que_parte_se_queda() -> None:
    datos = json.loads((RAIZ / "configuracion" / "incidentes_revisados.json").read_text("utf-8"))
    revision = next(r for r in datos["separar"] if r["incidente"] == "EODI-2026-01002")
    parte = revision["partes"][revisados.conservada(revision)]
    assert parte["coincide_con"] == "EODI-2026-00984"


def test_una_separacion_nueva_dice_con_que_parte_se_queda() -> None:
    """Desde el 12 de diciembre de 2026, una separación cuya parte más temprana es el suceso de
    otra ficha dice con qué parte se queda la dirección: la regla del más temprano ya no decide
    sola adónde lleva una dirección publicada."""
    datos = json.loads((RAIZ / "configuracion" / "incidentes_revisados.json").read_text("utf-8"))
    sin_decir = [
        r["incidente"] for r in datos["separar"]
        if str(r.get("revisado_el") or "") >= "2026-12-12"
        and "conserva_parte" not in r
        and r["partes"][revisados.conservada(r)].get("coincide_con")
    ]  # fmt: skip
    assert sin_decir == []


# --- La separada que quedó retirada sin que nadie lo decidiera ---------------------------------

RETIRADA = "EODI-2026-00185"
SUYA = "EODI-2026-00057"


def _lituania(almacen: Almacen, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Como estaba el 16 de diciembre de 2026: EODI-2026-00185 (el dron de Lituania del 20 de mayo
    de 2026), separada el 13 de octubre y retirada esa noche por la validación («pais: sin país
    del suceso»); el suceso lo cuenta EODI-2026-00057. Su dirección daba «no existe»."""
    for id_, fuentes, inicio in (
        (SUYA, [_fuente("l1", "https://a.lt/dronas", "2026-05-20T10:00:00Z", "dronas")],
         "2026-05-20T00:00Z"),
        ("EODI-2026-00130", [_fuente("e1", "https://b.ee/droon", "2026-05-19T10:00:00Z",
                                     "droon")], "2026-05-19T00:00Z"),
        (RETIRADA, [_fuente("v1", "https://voiceofvienna.org/x", "2026-05-21T08:30:00Z",
                            "NATO intercepts drone")], "2026-05-21T00:00Z"),
    ):  # fmt: skip
        almacen.guardar_incidente(_incidente(id_, fuentes, inicio), AHORA, MODELOS)
    # La retirada de aquella noche es anterior al cerrojo, que hoy no la dejaría pasar.
    with monkeypatch.context() as entonces:
        entonces.setattr(protegido, "modo", lambda ruta=None: protegido.OBSERVAR)
        assert extraccion.retirar(almacen, RETIRADA, "pais: sin país del suceso", AHORA, MODELOS)
    almacen.guardar_cursor(revisados.CURSOR_SEPARAR + RETIRADA, {
        "fecha": "2026-10-13T20:17Z", "fuentes_conservadas": ["v1"],
        "partes": [{"candidato": "CAND-NINGUNO-1", "vueltos": []},
                   {"candidato": "CAND-NINGUNO-2", "vueltos": []}],
    })  # fmt: skip
    return {
        "incidente": RETIRADA,
        "conserva_parte": 0,
        "conserva_motivo": {
            "es": "Su dirección es la del dron del 20 de mayo", "en": "Its address",
        },
        "motivo": MOTIVO,
        "partes": [
            {"es_suceso": True, "fecha": "2026-05-20", "pais": "LT", "descripcion": "dron en LT",
             "coincide_con": SUYA, "fuentes": ["x"]},
            {"es_suceso": True, "fecha": "2026-05-19", "pais": "EE", "descripcion": "derribo",
             "coincide_con": "EODI-2026-00130", "fuentes": ["v1"]},
        ],
    }  # fmt: skip


def test_la_separada_retirada_sin_decision_redirige_a_la_ficha_de_su_suceso(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    almacen = Almacen.abrir()
    revision = _lituania(almacen, monkeypatch)
    retirada = almacen.incidente(RETIRADA)
    assert retirada is not None and "retirado" in retirada
    _con_revision(monkeypatch, revision)
    despues = AHORA + timedelta(days=19)
    revisados.unir_coincidentes(almacen, despues, MODELOS)
    ahora = almacen.incidente(RETIRADA)
    assert ahora is not None and "retirado" not in ahora
    # Redirige a la ficha de su suceso, no a la del derribo de Estonia (la parte más temprana).
    assert ahora["fusionado_en"] == SUYA
    vigentes = [f for f in almacen.fusiones() if f["absorbido"] == RETIRADA and not f["revertida"]]
    assert [f["destino"] for f in vigentes] == [SUYA]
    assert vigentes[0]["motivo"].endswith("Su dirección es la del dron del 20 de mayo")
    # No da ni recibe fuentes: las dos fichas siguen como estaban.
    suya, estonia = almacen.incidente(SUYA), almacen.incidente("EODI-2026-00130")
    assert suya is not None and {f["id"] for f in suya["fuentes"]} == {"l1"}
    assert estonia is not None and "fusionado_en" not in estonia
    assert {f["id"] for f in estonia["fuentes"]} == {"e1"}
    # Otra pasada no cambia nada.
    revisados.unir_coincidentes(almacen, despues + timedelta(hours=1), MODELOS)
    assert almacen.incidente(RETIRADA)["fusionado_en"] == SUYA  # type: ignore[index]
    assert len([f for f in almacen.fusiones() if f["absorbido"] == RETIRADA]) == 1


def test_la_retirada_por_decision_o_sin_conserva_parte_se_queda_retirada(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Sin `conserva_parte`, la revisión no dice adónde lleva: no se toca.
    almacen = Almacen.abrir()
    revision = _lituania(almacen, monkeypatch)
    revision.pop("conserva_parte")
    _con_revision(monkeypatch, revision)
    revisados.unir_coincidentes(almacen, AHORA + timedelta(days=19), MODELOS)
    assert "retirado" in almacen.incidente(RETIRADA)  # type: ignore[operator]
    # Y la que retiró una decisión a mano («retirar») tampoco vuelve.
    almacen = Almacen.abrir()
    revision = _lituania(almacen, monkeypatch)
    monkeypatch.setattr(revisados, "cargar", lambda *a, **k: {
        "separar": [revision], "retirar": [{"incidente": RETIRADA, "motivo": MOTIVO}],
    })  # fmt: skip
    revisados.unir_coincidentes(almacen, AHORA + timedelta(days=19), MODELOS)
    assert "retirado" in almacen.incidente(RETIRADA)  # type: ignore[operator]


@pytest.mark.parametrize(
    ("separada", "suceso"),
    [
        # Llevaban a la ficha de otra parte (el fallo de 01002).
        ("EODI-2026-00072", "EODI-2026-00179"),
        # Retiradas la noche del 13 al 14 de octubre de 2026: daban «no existe».
        ("EODI-2026-00185", "EODI-2026-00057"),
        ("EODI-2026-00182", "EODI-2026-00179"),
        ("EODI-2025-00274", "EODI-2025-00295"),
        ("EODI-2025-00307", "EODI-2025-00309"),
    ],
)
def test_las_separaciones_antiguas_dicen_adonde_lleva_su_direccion(
    separada: str, suceso: str
) -> None:
    datos = json.loads((RAIZ / "configuracion" / "incidentes_revisados.json").read_text("utf-8"))
    revision = next(r for r in datos["separar"] if r["incidente"] == separada)
    assert revision["conserva_parte"] is not None
    assert revision["conserva_motivo"]["es"] and revision["conserva_motivo"]["en"]
    assert revision["partes"][revisados.conservada(revision)]["coincide_con"] == suceso


def test_la_alerta_de_los_trenes_de_letonia_vuelve_a_publicarse() -> None:
    # EODI-2026-00220, retirada aquella noche, no tiene otra ficha de su suceso: se repone.
    datos = json.loads((RAIZ / "configuracion" / "incidentes_revisados.json").read_text("utf-8"))
    assert "EODI-2026-00220" in {r["incidente"] for r in datos["reponer"]}


def test_ninguna_parte_coincide_con_una_ficha_que_redirige_a_otra() -> None:
    """`coincide_con` nombra la ficha viva del suceso. La separación de EODI-2026-00130 daba por
    ficha del dron de Lituania a EODI-2026-00185, retirada; al redirigirla a EODI-2026-00057, la
    unión de esa parte quería darle la vuelta (00057 dentro de 00185) en cada pasada: ensayo del
    16 de diciembre de 2026."""
    datos = json.loads((RAIZ / "configuracion" / "incidentes_revisados.json").read_text("utf-8"))
    redirigen = {
        r["incidente"]: r["partes"][revisados.conservada(r)].get("coincide_con")
        for r in datos["separar"]
        if r.get("conserva_parte") is not None
    }
    mal = [
        (r["incidente"], p["coincide_con"])
        for r in datos["separar"]
        for p in r["partes"]
        if p.get("coincide_con") in redirigen and redirigen[p["coincide_con"]]
    ]
    assert mal == []


def test_00218_sigue_con_la_union_revisada_que_dice_cual_es_su_suceso() -> None:
    """EODI-2026-00218 no cambia: una unión revisada el 11 de noviembre de 2026 dice que son las
    noticias del 20 de agosto con la conclusión del ejército letón y que su suceso es el de
    EODI-2026-00140. Llevar su dirección a Tulcea juntaba las dos fichas en cada pasada."""
    datos = json.loads((RAIZ / "configuracion" / "incidentes_revisados.json").read_text("utf-8"))
    revision = next(r for r in datos["separar"] if r["incidente"] == "EODI-2026-00218")
    assert "conserva_parte" not in revision
    union = next(u for u in datos["unir"] if "EODI-2026-00218" in u["registros"])
    assert union["conserva"] == "EODI-2026-00140"


def test_con_la_direccion_en_otra_parte_las_fichas_siguen_relacionadas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # La parte que tenía la dirección se queda sin registro propio: su ficha es la de su suceso
    # y sigue relacionada con la de la otra parte (EODI-2026-00007 y EODI-2026-00179, de 00072).
    almacen = Almacen.abrir()
    _polonia(almacen)
    _con_revision(monkeypatch, _revision(1))
    revisados.separar(almacen, AHORA + timedelta(days=15), MODELOS)
    rusa = almacen.incidente("EODI-2026-00903")
    chelm = almacen.incidente("EODI-2026-00984")
    assert rusa is not None and chelm is not None
    assert "EODI-2026-00984" in {r["id"] for r in rusa.get("relacionados", [])}
    assert "EODI-2026-00903" in {r["id"] for r in chelm.get("relacionados", [])}
