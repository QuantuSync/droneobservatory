"""Correcciones revisadas a mano: registros del mismo suceso que se unen y una ficha que mezcló
dos sucesos (configuracion/incidentes_revisados.json)."""

import copy
from datetime import UTC, datetime
from typing import Any

import pytest

from almacen.base import Almacen
from proceso import incidentes, suceso
from recogida import revisados
from tests import ejemplos

AHORA = datetime(2026, 10, 4, 16, 17, tzinfo=UTC)
MODELOS: frozenset[str] = frozenset()


def _registro(id_: str, inicio: str, origen: str, fuentes: list[tuple[str, str]],
              cierre: bool = False) -> dict[str, Any]:  # fmt: skip
    documento = ejemplos.incidente_minimo()
    documento.update(
        id=id_, titulo={"es": "Dron con explosivos en el aeropuerto de Leipzig",
                        "en": "Drone with explosives at Leipzig airport"},
        lugar={"punto": {"lat": 51.42, "lon": 12.24}, "radio_km": 5, "pais": "DE",
               "nivel": "instalacion", "suceso": "Flughafen Leipzig/Halle"},
    )  # fmt: skip
    documento["tiempo"] = {
        "inicio": ejemplos.instante(inicio, "hora"),
        "origen_inicio": {"tipo": origen, "fuente_id": fuentes[0][0], "motivo": "prueba"},
    }
    documento["fuentes"] = []
    for fuente_id, fecha in fuentes:
        fuente = ejemplos.fuente(fuente_id, "B")
        fuente["fecha"] = ejemplos.instante(fecha)
        fuente["enlace"] = f"https://ejemplo.de/{fuente_id}"
        documento["fuentes"].append(fuente)
    documento["estado"]["historial"][0]["fuente_id"] = fuentes[0][0]
    documento["estado"]["historial"][0]["fecha"] = ejemplos.instante(fuentes[0][1])
    documento["control"]["alta"] = ejemplos.instante(fuentes[0][1])
    if cierre:
        documento["consecuencias"] = {"cierre": {"valor": "si"}}
    return documento


@pytest.fixture
def leipzig(monkeypatch: pytest.MonkeyPatch) -> Almacen:
    almacen = Almacen.abrir()
    # Escrito por una fuente («dienstag»), pocas noticias.
    almacen.guardar_incidente(_registro(
        "EODI-2026-00391", "2026-08-03T22:00Z", "explicita",
        [("a1", "2026-08-05T09:30Z"), ("a2", "2026-08-05T09:45Z")]), AHORA, MODELOS)  # fmt: skip
    # Con el cierre y más noticias, pero con un inicio posterior a su primera noticia.
    almacen.guardar_incidente(_registro(
        "EODI-2026-00134", "2026-08-05T17:30Z", "explicita",
        [("b1", "2026-08-05T05:30Z"), ("b2", "2026-08-05T06:45Z"), ("b3", "2026-08-05T07:00Z")],
        cierre=True), AHORA, MODELOS)  # fmt: skip
    # Noticia de septiembre sobre la acusación, fechada por su publicación.
    almacen.guardar_incidente(_registro(
        "EODI-2026-00239", "2026-09-03T02:00Z", "publicacion",
        [("c1", "2026-09-03T02:15Z")]), AHORA, MODELOS)  # fmt: skip
    monkeypatch.setattr(revisados, "cargar", lambda: {
        "unir": [{"registros": ["EODI-2026-00391", "EODI-2026-00134", "EODI-2026-00239"],
                  "motivo": "el mismo suceso"}],
        "reextraer": [],
    })  # fmt: skip
    return almacen


def test_los_registros_del_mismo_suceso_quedan_en_uno(leipzig: Almacen) -> None:
    assert revisados.unir(leipzig, AHORA, MODELOS) == 2
    vivos = [i for i in leipzig.incidentes() if incidentes.activo(i)]
    assert [i["id"] for i in vivos] == ["EODI-2026-00134"]
    (unido,) = vivos
    assert {f["id"] for f in unido["fuentes"]} == {"a1", "a2", "b1", "b2", "b3", "c1"}
    # Su inicio era posterior a su primera noticia: toma el escrito del 4 de agosto.
    assert unido["tiempo"]["inicio"]["valor"] == "2026-08-03T22:00Z"
    assert unido["consecuencias"]["cierre"]["valor"] == "si"
    fusiones = leipzig.fusiones()
    assert {f["absorbido"] for f in fusiones} == {"EODI-2026-00391", "EODI-2026-00239"}
    assert all(f["motivo"] == "revisión: el mismo suceso" for f in fusiones)
    # Una regla no las deshace, y volver a pasar no cambia nada.
    assert incidentes.revisar_fusiones(leipzig, AHORA, MODELOS) == []
    assert revisados.unir(leipzig, AHORA, MODELOS) == 0


def test_un_grupo_que_no_valida_no_corta_los_demas(
    leipzig: Almacen, monkeypatch: pytest.MonkeyPatch
) -> None:
    """10:17 del 28/10/2026: la unión de 2025-00039 y 2025-00243 no validaba y cortó las de
    detrás. Ahora se salta, queda en `fallidos` y las demás se aplican."""
    grupos = [
        {"registros": ["EODI-2025-00039", "EODI-2025-00243"], "motivo": "no valida"},
        {"registros": ["EODI-2026-00391", "EODI-2026-00134", "EODI-2026-00239"],
         "motivo": "el mismo suceso"},
    ]  # fmt: skip
    monkeypatch.setattr(revisados, "cargar", lambda: {"unir": grupos, "reextraer": []})
    original = revisados.unir_grupo

    def unir_grupo(almacen: Almacen, registros: list[str], *args: Any) -> int:
        if "EODI-2025-00039" in registros:
            raise ValueError("atribucion: estado atribuido sin atribución")
        return original(almacen, registros, *args)

    monkeypatch.setattr(revisados, "unir_grupo", unir_grupo)
    fallidos: list[str] = []
    assert revisados.unir(leipzig, AHORA, MODELOS, fallidos) == 2
    assert fallidos == ["EODI-2025-00039+EODI-2025-00243: atribucion: estado atribuido sin "
                        "atribución"]  # fmt: skip


@pytest.mark.parametrize(
    ("motivo", "sale"),
    [
        ("mismo sitio y misma ventana", True),
        # EODI-2026-00959: el control de las fichas la fundió en el aviso de Rzeszów (00923).
        ("revisión: control de fichas: Ambas fichas cuentan el mismo episodio", True),
        # Una unión revisada a mano manda.
        ("revisión: el mismo suceso", False),
    ],
)
def test_un_registro_fundido_por_la_regla_en_otro_suceso_pasa_al_suyo(
    leipzig: Almacen, monkeypatch: pytest.MonkeyPatch, motivo: str, sale: bool
) -> None:
    """EODI-2025-00302 (nota del 25/09/2025 sobre el cierre de Aalborg del 24) estaba fundida por
    la regla de sitio y ventana en el cierre del 25 (00238): sale de él y se une al del 24. Lo
    mismo con una fusión del control de las fichas; una revisada a mano no se deshace."""
    origen = leipzig.incidente("EODI-2026-00239")
    destino = leipzig.incidente("EODI-2026-00391")
    assert origen is not None and destino is not None
    nuevo, aportadas = incidentes.absorber(destino, origen, AHORA)
    leipzig.guardar_incidente(nuevo, AHORA, MODELOS)
    leipzig.guardar_incidente({**origen, "fusionado_en": destino["id"]}, AHORA, MODELOS)
    leipzig.registrar_fusion("2026-10-04T16:17Z", origen["id"], destino["id"], motivo,
                             aportadas)  # fmt: skip
    grupo = {"registros": ["EODI-2026-00134", "EODI-2026-00239"], "conserva": "EODI-2026-00134",
             "antes_en": "EODI-2026-00391", "motivo": "el suceso de la víspera"}  # fmt: skip
    monkeypatch.setattr(revisados, "cargar", lambda: {"unir": [grupo], "reextraer": []})
    if not sale:
        registros = ["EODI-2026-00134", "EODI-2026-00239"]
        assert revisados.sacar_de(leipzig, registros, "EODI-2026-00391", AHORA, MODELOS) == []
        quieto = leipzig.incidente("EODI-2026-00239")
        assert quieto is not None and quieto["fusionado_en"] == "EODI-2026-00391"
        return
    assert revisados.unir(leipzig, AHORA, MODELOS) == 1
    movido = leipzig.incidente("EODI-2026-00239")
    assert movido is not None and movido["fusionado_en"] == "EODI-2026-00134"
    anterior = leipzig.incidente("EODI-2026-00391")
    assert anterior is not None and "fusionado_en" not in anterior
    assert not {"c1"} & {f["id"] for f in anterior["fuentes"]}
    # Ya hecho, no se repite.
    assert revisados.unir(leipzig, AHORA, MODELOS) == 0


def test_el_que_queda_toma_el_cierre_y_con_el_el_tipo(monkeypatch: pytest.MonkeyPatch) -> None:
    """EODI-2026-00183 (Gran Canaria, sobrevuelo) y EODI-2026-00398 (el mismo suceso, con el
    cierre del aeropuerto): la unión no se guardaba («hay interrupción de aeropuerto»)."""
    almacen = Almacen.abrir()
    objetivo = {"categoria": "aeropuerto", "nombre": "Flughafen Leipzig/Halle", "oaci": "EDDP"}
    queda = _registro("EODI-2026-00183", "2026-08-03T22:00Z", "explicita",
                      [("a1", "2026-08-04T09:30Z")])  # fmt: skip
    otro = _registro("EODI-2026-00398", "2026-08-05T10:00Z", "publicacion",
                     [("b1", "2026-08-05T10:30Z")], cierre=True)  # fmt: skip
    for documento, tipo in ((queda, "sobrevuelo"), (otro, "interrupcion_aeroportuaria")):
        documento.update(objetivo=objetivo, tipo=tipo)
        almacen.guardar_incidente(documento, AHORA, MODELOS)
    monkeypatch.setattr(revisados, "cargar", lambda: {
        "unir": [{"registros": ["EODI-2026-00183", "EODI-2026-00398"],
                  "conserva": "EODI-2026-00183", "motivo": "el mismo suceso"}],
        "reextraer": [],
    })  # fmt: skip
    assert revisados.unir(almacen, AHORA, MODELOS) == 1
    unido = almacen.incidente("EODI-2026-00183")
    assert unido is not None and unido["consecuencias"]["cierre"]["valor"] == "si"
    assert unido["tipo"] == "interrupcion_aeroportuaria"


def test_lo_que_una_revision_separo_como_distinto_no_lo_vuelve_a_juntar_la_regla(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """EODI-2025-00397 y EODI-2025-00468 (Fuerteventura, 18 y 19 de octubre de 2025): separados
    por la revisión, la regla de fusión los volvió a juntar porque el del 19 solo tenía la fecha
    de publicación. Solo la marca «distintos» lo impide: sin ella, un enlace de `relacionados`
    (una parte que coincide con otra ficha) no cambia nada."""
    # Otro número: la EODI-2025-00468 real tiene desde el 2 de diciembre de 2026 su fecha
    # revisada (un par de «distintos»), y la regla ya no la mueve.
    id_otro = "EODI-2025-09468"
    almacen = Almacen.abrir()
    vispera = _registro("EODI-2025-00397", "2026-08-04T06:40Z", "explicita",
                        [("a1", "2026-08-04T07:37Z")])  # fmt: skip
    otro = _registro(id_otro, "2026-08-05T17:15Z", "publicacion",
                     [("b1", "2026-08-05T17:15Z")])  # fmt: skip
    otro["tiempo"]["inicio"] = ejemplos.instante("2026-08-05T17:15Z", "aproximada")
    otro["control"]["alta"] = ejemplos.instante("2026-08-05T17:15Z")
    for documento, pareja in ((vispera, otro), (otro, vispera)):
        documento["relacionados"] = [{"id": pareja["id"], "separado_de": "EODI-2025-00397",
                                      "nota": {"es": "separados", "en": "separated"}}]  # fmt: skip
    monkeypatch.setattr(suceso, "separaciones_distintas", lambda: frozenset())
    assert suceso.encajan(vispera, otro)
    monkeypatch.setattr(suceso, "separaciones_distintas",
                        lambda: frozenset({"EODI-2025-00397"}))  # fmt: skip
    assert not suceso.encajan(vispera, otro)
    for documento in (vispera, otro):
        almacen.guardar_incidente(documento, AHORA, MODELOS)
    assert incidentes.fusionar(almacen, AHORA, MODELOS) == 0
    # La fusión que ya se hizo se deshace.
    monkeypatch.setattr(suceso, "separaciones_distintas", lambda: frozenset())
    assert incidentes.fusionar(almacen, AHORA, MODELOS) == 1
    monkeypatch.setattr(suceso, "separaciones_distintas",
                        lambda: frozenset({"EODI-2025-00397"}))  # fmt: skip
    assert incidentes.revisar_fusiones(almacen, AHORA, MODELOS) == [id_otro]


def test_la_marca_distintos_solo_esta_en_las_separaciones_revisadas() -> None:
    # Fuerteventura y, desde el 19 de octubre de 2026, las ocho que la regla de fusión había vuelto
    # a juntar (Kleine-Brogel, Volkel, Moldavia, Rumanía, Aalborg, Palanca y Hîrbovăț) y, desde
    # el 20, los tres drones de Moldavia del 30 de septiembre de 2026 (EODI-2026-00263).
    assert suceso.separaciones_distintas() == frozenset(
        {
            "EODI-2025-00397",
            "EODI-2025-00131",
            "EODI-2025-00080",
            "EODI-2025-00066",
            "EODI-2025-00261",
            "EODI-2025-00268",
            "EODI-2025-00349",
            "EODI-2026-00203",
            "EODI-2026-00263",
            "EODI-2026-00281",
            "EODI-2026-00064",
            # Zaventem: el cierre del 5/12/2025 y el del 11/09/2026 (25 de octubre de 2026).
            "EODI-2025-00199",
            # Sulina: el petrolero YARA J del 14/10/2026 y el dron de las 01:34 del 15 (28/10).
            "EODI-2026-00541",
            # Eindhoven: el dron del 18/12/2025 y la nota del 28/11 sobre la noche del 22/11, y los
            # restos de Robeasca del 21/10/2026 y dos notas de julio (Z, 3/11/2026).
            "EODI-2025-00200",
            "EODI-2026-00655",
            # Letonia: el dron del domingo 1/11/2026 y el del martes 3/11 (EODI-2026-00746),
            # «w niedzielę i wtorek» en una sola frase (AA, 6/11/2026).
            "EODI-2026-00756",
            # Leipzig/Halle: el cierre de pista del sábado 7/11/2026 y el del domingo 8/11, «am
            # Samstag und Sonntag jeweils» en una sola frase (AA con días seguidos, 9/11/2026).
            "EODI-2026-00770",
            # Rumanía: el derribo del domingo 26/7/2026 y el dron del lunes 27 (EODI-2026-00313), y
            # Rzeszów: el aviso a la policía del 20/11/2026 y los misiles de ese día (control del
            # 27/11/2026).
            "EODI-2026-00316",
            "EODI-2026-00923",
        }
    )
    # Dos registros de una misma parte se unen a mano: la marca no los deja juntarse solos.
    unir = {frozenset(u["registros"]) for u in revisados.cargar()["unir"]}
    assert frozenset({"EODI-2025-00344", "EODI-2025-00447"}) in unir
    assert frozenset({"EODI-2026-00141", "EODI-2026-00531"}) in unir
    assert frozenset({"EODI-2026-00527", "EODI-2026-00159"}) in unir
    # Copenhague: las notas del 7 de octubre de 2025 hablan del cierre del 22 de septiembre.
    assert frozenset({"EODI-2025-00154", "EODI-2025-00097"}) in unir


def test_la_ficha_que_mezcla_dos_sucesos_se_vuelve_a_extraer_una_vez(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    almacen = Almacen.abrir()
    mezclado = _registro("EODI-2026-00283", "2026-08-04T18:00Z", "explicita",
                         [("w1", "2026-09-18T10:15Z")])  # fmt: skip
    almacen.guardar_incidente(mezclado, AHORA, MODELOS)
    almacen.guardar_candidato({"id": "CAND-W", "articulos": ["https://ejemplo.de/w1"]})
    almacen.guardar_extraccion("CAND-W", "2026-09-18T11:00Z", "ficha/5", "h", True,
                               {"incidente": "EODI-2026-00283"})  # fmt: skip
    revision_ = {"incidente": "EODI-2026-00283", "candidato": "CAND-W", "motivo": "mezcla",
                 "no_lugar": "Leipzig", "no_antes_de": "2026-09-01"}  # fmt: skip
    monkeypatch.setattr(revisados, "cargar", lambda: {"unir": [], "reextraer": [revision_]})
    llamadas = []

    def falsa(almacen_: Almacen, cliente: Any, candidato: Any, ahora: datetime) -> int:
        # Con la hora de la ejecución, la misma con que se valida lo publicado.
        assert ahora == AHORA
        llamadas.append(candidato["id"])
        # La ficha nueva vuelve a dar Leipzig.
        almacen_.guardar_incidente(copy.deepcopy(mezclado), AHORA, MODELOS)
        return 1

    monkeypatch.setattr(revisados, "_extraer", falsa)
    assert revisados.reextraer(almacen, object(), AHORA, MODELOS) == ["EODI-2026-00283"]
    retirado = almacen.incidente("EODI-2026-00283")
    assert retirado is not None and "sigue mezclándolos" in retirado["retirado"]["motivo"]
    # Una sola vez.
    assert revisados.reextraer(almacen, object(), AHORA, MODELOS) == []
    assert llamadas == ["CAND-W"]


def test_la_configuracion_revisada() -> None:
    datos = revisados.cargar()
    leipzig, wunstorf = datos["unir"][:2]
    # 00346 se une en la revisión del contenido: era Leipzig con el lugar de Rzeszów.
    assert "EODI-2026-00391" in leipzig["registros"] and len(leipzig["registros"]) == 17
    assert "EODI-2026-00346" in leipzig["registros"]
    # Otro suceso en el mismo aeropuerto: no se une.
    assert "EODI-2026-00058" not in leipzig["registros"]
    # Wunstorf, aparte de Leipzig.
    assert "EODI-2026-00309" in wunstorf["registros"] and len(wunstorf["registros"]) == 6
    assert not set(leipzig["registros"]) & set(wunstorf["registros"])
    (revision_,) = datos["reextraer"]
    assert revision_["incidente"] == "EODI-2026-00283"


def test_ninguna_presencia_revisada_contradice_una_rectificacion_oficial() -> None:
    # EODI-2025-00164 (Lakenheath) estaba revisada «no_confirmada» con la rectificación del UK
    # Airprox Board que la deja «descartada»: ahora dicen lo mismo, y el control lo comprueba.
    assert revisados.revisiones_contra_rectificaciones() == []
    lakenheath = next(t for t in revisados.cargar()["titulares"]
                      if t["incidente"] == "EODI-2025-00164" and "presencia" in t)  # fmt: skip
    assert lakenheath["presencia"]["valor"] == "descartada"


def test_una_presencia_revisada_contra_la_rectificacion_se_detecta_y_no_se_aplica() -> None:
    revision = {
        "incidente": "EODI-2025-09001",
        "presencia": {"valor": "no_confirmada", "cita": "x"},
    }
    oficiales = {"rectificaciones": [
        {"incidente": "EODI-2025-09001", "tipo": "parcial", "fecha_declaracion": "2025-07-01"},
        {"incidente": "EODI-2025-09001", "tipo": "descartada", "fecha_declaracion": "2025-06-26"},
    ]}  # fmt: skip
    assert revisados.revisiones_contra_rectificaciones({"titulares": [revision]}, oficiales) == [
        "EODI-2025-09001: revisada «no_confirmada», rectificada «descartada» el 2025-06-26"
    ]
    acorde = {**revision, "presencia": {"valor": "descartada", "cita": "x"}}
    assert revisados.revisiones_contra_rectificaciones({"titulares": [acorde]}, oficiales) == []
    # En la ficha: el último paso de su historial que no es parcial manda.
    ficha = {"presencia_historial": [{"valor": "no_confirmada"}, {"valor": "descartada"},
                                     {"valor": "descartada", "parcial": True}]}  # fmt: skip
    assert revisados.contradice_rectificacion(revision, ficha)
    assert not revisados.contradice_rectificacion(acorde, ficha)
    assert not revisados.contradice_rectificacion(revision, {"presencia_historial": [
        {"valor": "confirmada"}]})  # fmt: skip


def test_las_citas_revisadas_caben_en_la_frase_de_una_fuente() -> None:
    # El esquema admite como mucho 25 palabras en frase_origen: una cita más larga no se guarda
    # (EODI-2026-00113, 27 de octubre de 2026, «revisión sin guardar»).
    datos = revisados.cargar()
    frases = [c["frase"] for c in datos["citas"]] + [
        t["inicio"][clave]
        for t in datos["titulares"]
        if isinstance(t.get("inicio"), dict)
        for clave in ("cita", "fin_cita")
        if clave in t["inicio"]
    ]
    largas = [f for f in frases if len(f.split()) > 25]
    assert largas == []


def test_el_motivo_de_cada_separacion_cabe_en_la_nota_de_sus_relacionados() -> None:
    # El motivo es la nota de «relacionados» de las fichas que quedan (esquema: 600 letras); el
    # 28 de octubre de 2026 uno de 849 dejaba sin guardar los enlaces de la separación de Sulina.
    import json

    import esquema as esquemas

    esquema = json.loads((esquemas.DIRECTORIO / "incidente.schema.json").read_text("utf-8"))
    nota = esquema["properties"]["relacionados"]["items"]["properties"]["nota"]["properties"]
    for revision in revisados.cargar()["separar"]:
        for lengua in ("es", "en"):
            maximo = nota[lengua]["maxLength"]
            assert len(revision["motivo"][lengua]) <= maximo, revision["incidente"]


def test_los_drones_y_el_tipo_revisados_se_guardan_sin_esperar_a_otro_guardado(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Las revisiones del repaso de entrada del 28 de octubre de 2026 (cierres, drones, tipo)
    # esperaban a que otro paso volviera a guardar la ficha.
    from proceso import decidir

    almacen = Almacen.abrir()
    id_ = "EODI-2026-00391"
    almacen.guardar_incidente(
        _registro(id_, "2026-08-03T22:00Z", "explicita", [("a1", "2026-08-05T09:30Z")]),
        AHORA, MODELOS,
    )  # fmt: skip
    comun = {"incidente": id_, "cita": "zes drones", "enlace": "https://ejemplo.de/a1",
             "motivo": "prueba"}  # fmt: skip
    drones = {**comun, "campo": "drones", "valor": {"min": 6, "max": 6}}
    tipo = {**comun, "campo": "tipo", "valor": "incursion"}
    monkeypatch.setattr(revisados, "cargar", lambda: {"datos": [drones, tipo]})
    monkeypatch.setattr(decidir, "_revisiones_de_datos",
                        lambda: {id_: {"drones": drones, "tipo": tipo}})  # fmt: skip
    hechos = revisados.corregir(almacen, AHORA, MODELOS)
    guardado = almacen.incidente(id_)
    assert guardado is not None
    assert guardado["drones"]["numero"] == {"min": 6, "max": 6}
    assert guardado["tipo"] == "incursion"
    assert guardado["origen_demostrado_por"] == ["autoridad"]
    assert id_ in hechos.otros
    assert revisados.corregir(almacen, AHORA, MODELOS).otros == []


def _revision_de_drones(
    monkeypatch: pytest.MonkeyPatch, modelo: str | None, numero: dict[str, int] | None = None
) -> tuple[Almacen, str]:
    from proceso import decidir

    almacen = Almacen.abrir()
    id_ = "EODI-2026-00392"
    registro = _registro(id_, "2026-08-03T22:00Z", "explicita", [("a1", "2026-08-05T09:30Z")])
    registro["drones"] = {"numero": {"min": 3, "max": 3}, "modelo": "Shahed-136"}
    registro["afirmaciones"] = [
        {"campo": "modelo_dron", "valor": "Shahed-136", "fuente_id": "a1",
         "confianza_extraccion": 0.9},
        {"campo": "drones", "valor": {"min": 3, "max": 3}, "fuente_id": "a1",
         "confianza_extraccion": 0.9},
    ]  # fmt: skip
    almacen.guardar_incidente(registro, AHORA, frozenset({"Shahed-136"}))
    comun = {"incidente": id_, "cita": "de tip Gerbera", "enlace": "https://ejemplo.de/a1",
             "motivo": "prueba"}  # fmt: skip
    revisiones: dict[str, dict[str, Any]] = {
        "modelo": {**comun, "campo": "modelo", "valor": modelo}
    }
    if numero:
        revisiones["drones"] = {**comun, "campo": "drones", "valor": numero}
    monkeypatch.setattr(revisados, "cargar", lambda: {"datos": list(revisiones.values())})
    monkeypatch.setattr(decidir, "_revisiones_de_datos", lambda: {id_: revisiones})
    return almacen, id_


def test_la_revision_fija_el_modelo_y_quita_la_afirmacion_contraria(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # EODI-2025-00261: publicada con «Shahed» cuando la Policía identificó un Gerbera, y el modelo
    # no se podía revisar. «Gerbera-X» no está en el vocabulario: la revisión lo añade.
    almacen, id_ = _revision_de_drones(monkeypatch, "Gerbera-X", {"min": 1, "max": 1})
    hechos = revisados.corregir(almacen, AHORA, MODELOS)
    guardado = almacen.incidente(id_)
    assert guardado is not None
    assert guardado["drones"]["modelo"] == "Gerbera-X"
    assert guardado["drones"]["numero"] == {"min": 1, "max": 1}
    # EODI-2026-00160: la ficha no enseña ya el total del día ni el modelo descartado.
    assert [a for a in guardado["afirmaciones"] if a["campo"] in ("modelo_dron", "drones")] == []
    assert id_ in hechos.otros
    assert "Gerbera-X" in almacen.vocabulario("modelo_dron")
    assert revisados.corregir(almacen, AHORA, MODELOS).otros == []


def test_la_revision_quita_el_modelo_con_valor_nulo(monkeypatch: pytest.MonkeyPatch) -> None:
    almacen, id_ = _revision_de_drones(monkeypatch, None)
    revisados.corregir(almacen, AHORA, MODELOS)
    guardado = almacen.incidente(id_)
    assert guardado is not None
    assert "modelo" not in guardado["drones"]
    assert guardado["drones"]["numero"] == {"min": 3, "max": 3}
    assert [a["campo"] for a in guardado["afirmaciones"]] == ["drones"]


def _con_otros_lugares(monkeypatch: pytest.MonkeyPatch, revision: dict[str, Any]) -> dict[str, Any]:
    monkeypatch.setattr(revisados, "dentro_del_pais", lambda *_: True)
    monkeypatch.setattr(revisados, "con_citas", lambda incidente, _: copy.deepcopy(incidente))
    monkeypatch.setattr(revisados, "fuente_de_cita", lambda *_: {"id": "f"})
    monkeypatch.setattr("recogida.revisados.decidir.revision_de", lambda *_: None)
    punto = {"lat": 46.84106, "lon": 29.3592}
    otros = [{"nombre": "Brănești (raionul Orhei), segundo dron", "punto": punto}]
    incidente = {
        "id": "EODI-2026-00263",
        "lugar": {"pais": "MD", "punto": punto, "radio_km": 4.0, "otros_lugares": otros},
    }
    base = {
        "lugar": {"nombre": "Hîrbovăț", "nivel": "localidad", **punto, "radio_km": 4},
        "fuente": {"frase": "o dronă a căzut în extravilanul satului Hîrbovăț"},
    }
    instante = {"valor": "2026-11-01T17:00Z", "precision": "exacta"}
    resultado = revisados.con_lugar(incidente, {**base, **revision}, instante)
    assert resultado is not None
    return resultado["lugar"]  # type: ignore[no-any-return]


def test_otros_lugares_vacio_los_quita(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "otros_lugares" not in _con_otros_lugares(monkeypatch, {"otros_lugares": []})


def test_sin_otros_lugares_en_la_revision_se_quedan(monkeypatch: pytest.MonkeyPatch) -> None:
    assert len(_con_otros_lugares(monkeypatch, {})["otros_lugares"]) == 1


def test_otros_lugares_fija_la_lista_entera(monkeypatch: pytest.MonkeyPatch) -> None:
    lugar = _con_otros_lugares(monkeypatch, {"otros_lugares": [{"nombre": "Lunga"}]})
    assert lugar["otros_lugares"] == [{"nombre": "Lunga"}]


def test_ninguna_union_revisada_tiene_revisiones_en_conflicto() -> None:
    # EODI-2026-00015 ← 00075 (21/11/2026): las dos fichas tenían el lugar revisado con valores
    # distintos y la unión revisada quedaba retenida, con el mismo suceso en dos fichas (I8).
    from proceso import decidir

    datos = revisados.cargar()
    en_conflicto = []
    for union in datos.get("unir", []):
        ids = [str(i) for i in union.get("registros") or union.get("incidentes") or []]
        conserva = str(union.get("conserva") or ids[0])
        for otra in ids:
            if otra != conserva and (campos := decidir.revisiones_en_conflicto(conserva, otra)):
                en_conflicto.append((conserva, otra, campos))
    assert en_conflicto == []


def test_la_autoridad_corregida_de_una_cita_ya_aplicada_llega_a_la_ficha() -> None:
    # EODI-2026-00152 (Constanza): la frase que atribuye el dron a una operación ucraniana es del
    # mensaje del presidente de Rumanía en X, no del MApN. La fuente tiene el mismo identificador
    # (sale del enlace y la frase) y antes se saltaba: seguía con la autoridad de antes.
    import json

    from proceso import referencia

    ruta = referencia.DIRECTORIO / "fichas" / "EODI-2026-00152.json"
    ficha = json.loads(ruta.read_text(encoding="utf-8"))
    citas = [c for c in revisados.cargar()["citas"] if c["incidente"] == "EODI-2026-00152"]
    cita = next(c for c in citas if (c.get("declaracion") or {}).get("afirma") == "autoria")
    fuente_id = revisados.fuente_de_cita(cita, ficha)["id"]
    antes = copy.deepcopy(ficha)
    for fuente in antes["fuentes"]:
        if fuente["id"] == fuente_id:
            fuente["medio"] = (
                "Ministerul Apărării Naționale (declaración oficial citada en adevarul.ro)"
            )
    antes["atribucion"] = {"actor": "Ucraina", "autoridad": "Ministerul Apărării Naționale",
                           "fecha": {"valor": "2026-06-05T00:00Z", "precision": "dia"},
                           "pais": "UA", "tipo": "estado"}  # fmt: skip
    despues = revisados.con_citas(antes, citas)
    medio = next(f["medio"] for f in despues["fuentes"] if f["id"] == fuente_id)
    assert medio == "Președintele României (declaración oficial citada en adevarul.ro)"
    assert despues["atribucion"]["autoridad"] == "Președintele României"
    assert despues["estado"] == antes["estado"]
    # Sin nada que corregir, la ficha no cambia.
    assert revisados.con_citas(despues, citas)["fuentes"] == despues["fuentes"]
