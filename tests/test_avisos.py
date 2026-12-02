"""Avisos públicos con ntfy (recogida/avisos.py, interno: avisos): qué se avisa, cómo se ve, que
cada incidente se avisa una sola vez y que la primera pasada no envía nada."""

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from recogida import avisos

AHORA = datetime(2026, 10, 10, 12, 0, tzinfo=UTC)
CONFIG = avisos.configuracion()


def fuente(medio: str = "Diario", fiabilidad: str = "C", autoridad: bool = False) -> dict[str, Any]:
    return {
        "id": f"f-{medio}",
        "medio": medio,
        "fiabilidad": fiabilidad,
        "es_autoridad": autoridad,
        "publica": True,
        "enlace": "https://ejemplo.org/noticia",
        "fecha": {"valor": "2026-10-10T08:30Z", "precision": "minuto"},
    }


def incidente(**cambios: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "EODI-2026-00500",
        "tipo": "incursion",
        "estado": {"actual": "confirmado", "historial": []},
        "presencia_dron": "confirmada",
        "titulo": {
            "es": "Dron militar entra en el espacio aéreo",
            "en": "Military drone enters the airspace",
        },
        "tiempo": {"inicio": {"valor": "2026-10-10T08:04Z", "precision": "minuto"}},
        "lugar": {"pais": "SK", "localidad": "Michalovce"},
        "consecuencias": {"cierre": {"valor": "desconocido"}},
        "pruebas": {"dron_estatal": True, "entrada_exterior": True, "evidencia": []},
        "fuentes": [fuente("Ministerstvo obrany SR", "A", True)],
    }
    base.update(cambios)
    return base


# --- Qué se avisa ----------------------------------------------------------------------------
def test_incursion_desde_la_guerra_en_pais_otan_prioridad_alta() -> None:
    aviso = avisos.clasificar(incidente(), CONFIG, AHORA)
    assert aviso is not None
    assert (aviso.clase, aviso.estado, aviso.prioridad) == ("incursion", "confirmado", 4)


def test_moldavia_tambien_prioridad_alta_y_un_pais_fuera_de_la_otan_no() -> None:
    moldavia = avisos.clasificar(incidente(lugar={"pais": "MD"}), CONFIG, AHORA)
    austria = avisos.clasificar(incidente(lugar={"pais": "AT"}), CONFIG, AHORA)
    assert moldavia is not None and moldavia.prioridad == 4
    assert austria is not None and austria.prioridad == 3


def test_notificado_solo_con_fuente_oficial() -> None:
    prensa = incidente(estado={"actual": "notificado"}, fuentes=[fuente("Diario")])
    oficial = incidente(
        estado={"actual": "notificado"}, fuentes=[fuente("Diario"), fuente("Aeropuerto", "A", True)]
    )
    assert avisos.clasificar(prensa, CONFIG, AHORA) is None
    aviso = avisos.clasificar(oficial, CONFIG, AHORA)
    assert aviso is not None and aviso.estado == "notificado"


def test_desmentido_retirado_fuera_de_europa_o_antiguo_no_avisan() -> None:
    assert avisos.clasificar(incidente(estado={"actual": "desmentido"}), CONFIG, AHORA) is None
    assert (
        avisos.clasificar(incidente(retirado={"fecha": "x", "motivo": "y"}), CONFIG, AHORA) is None
    )
    assert avisos.clasificar(incidente(lugar={"pais": "UA"}), CONFIG, AHORA) is None
    antiguo = incidente(tiempo={"inicio": {"valor": "2026-10-05T08:00Z", "precision": "minuto"}})
    assert avisos.clasificar(antiguo, CONFIG, AHORA) is None


def test_cierre_y_suspension_de_aeropuerto_con_prioridad_normal() -> None:
    cierre = avisos.clasificar(
        incidente(
            tipo="interrupcion_aeroportuaria",
            consecuencias={"cierre": {"valor": "si"}},
            lugar={"pais": "DK"},
        ),
        CONFIG,
        AHORA,
    )
    suspension = avisos.clasificar(
        incidente(tipo="interrupcion_aeroportuaria", lugar={"pais": "DE"}), CONFIG, AHORA
    )
    assert cierre is not None and (cierre.clase, cierre.prioridad) == ("cierre", 3)
    assert suspension is not None and suspension.clase == "suspension"


def test_nunca_prioridad_maxima() -> None:
    for pais in CONFIG["paises"]:
        aviso = avisos.clasificar(incidente(lugar={"pais": pais}), CONFIG, AHORA)
        assert aviso is not None and aviso.prioridad in (3, 4)


# --- Cómo se ve ------------------------------------------------------------------------------
def test_formato_del_aviso() -> None:
    doc = incidente()
    aviso = avisos.clasificar(doc, CONFIG, AHORA)
    assert aviso is not None
    cuerpo = avisos.mensaje(aviso, doc, CONFIG, "drones-slovakia")
    assert cuerpo["title"] == "ESLOVAQUIA · Incursión confirmada"
    es, vacia, en = cuerpo["message"].split("\n")
    assert vacia == ""
    assert en.startswith("SLOVAKIA · Confirmed incursion")
    # Hora local de Eslovaquia (verano, UTC+2) y UTC; lugar y estado en negrita; fuente oficial.
    assert "10/10/2026, 10:04 hora local (08:04 UTC)" in es
    assert "**Michalovce, Eslovaquia**" in es and "**confirmado**" in es
    assert "**Michalovce, Slovakia**" in en
    # Una autoridad que no está en la tabla ni llega traducida: nunca en otra lengua.
    assert "Fuente: una autoridad." in es and "Ministerstvo obrany SR" not in es
    assert "Source: an authority." in en
    assert "10 Oct 2026, 10:04 local time (08:04 UTC)" in en and "**confirmed**" in en
    assert cuerpo["markdown"] is True and cuerpo["priority"] == 4
    assert cuerpo["click"] == "https://droneobservatory.eu/EODI-2026-00500"
    assert cuerpo["actions"] == [
        {
            "action": "view",
            "label": "Ver en el mapa / View on map",
            "url": "https://droneobservatory.eu/EODI-2026-00500",
        }
    ]
    assert cuerpo["icon"] == "https://droneobservatory.eu/marca/aviso-256.png"
    # Sin emoticonos ni etiquetas.
    assert "tags" not in cuerpo
    assert all(ord(c) < 0x2000 or c in "·" for c in cuerpo["title"] + cuerpo["message"])


def test_roskilde_sin_dron_confirmado_el_aviso_dice_posible_dron() -> None:
    """1 de diciembre de 2026, 12:45 UTC: EODI-2026-01057 (Roskilde, presencia «no confirmada»,
    suceso confirmado por la policía) salió a drones-denmark y drones-europe como «DINAMARCA ·
    Sobrevuelo de drones confirmado». El aviso dice del dron lo que dice la presencia."""
    doc = incidente(
        id="EODI-2026-01057",
        tipo="sobrevuelo",
        presencia_dron="no_confirmada",
        titulo={
            "es": "Posible dron en la zona prohibida del aeropuerto de Roskilde moviliza a la "
            "policía en Gadstrup",
            "en": "Possible drone in restricted zone near Roskilde Airport prompts police call-out "
            "at Gadstrup",
        },
        lugar={"pais": "DK", "localidad": "Gadstrup"},
        pruebas={"evidencia": []},
        fuentes=[fuente("Midt- og Vestsjællands Politi", "A", True)],
    )
    aviso = avisos.clasificar(doc, CONFIG, AHORA)
    assert aviso is not None and aviso.presencia == "no_confirmada"
    cuerpo = avisos.mensaje(aviso, doc, CONFIG, "drones-denmark")
    assert cuerpo["title"] == "DINAMARCA · Posible dron (suceso confirmado)"
    es, _, en = cuerpo["message"].split("\n")
    assert en.startswith("DENMARK · Possible drone (event confirmed)")
    assert "Estado: **confirmado**. Dron: **no confirmado**." in es
    assert "Status: **confirmed**. Drone: **not confirmed**." in en
    texto = (cuerpo["title"] + cuerpo["message"]).lower()
    assert "sobrevuelo de drones confirmado" not in texto and "confirmed drone" not in texto
    # Con la presencia confirmada, como antes; sin presencia, no confirmada.
    confirmada = avisos.clasificar({**doc, "presencia_dron": "confirmada"}, CONFIG, AHORA)
    assert confirmada is not None
    assert avisos.titulos(confirmada) == ("Sobrevuelo de drones confirmado",
                                          "Confirmed drone overflight")  # fmt: skip
    sin = {k: v for k, v in doc.items() if k != "presencia_dron"}
    sin_presencia = avisos.clasificar(sin, CONFIG, AHORA)
    assert sin_presencia is not None and sin_presencia.presencia == "no_confirmada"
    # Un cierre de aeropuerto sin el dron confirmado: el cierre consta, el dron es posible.
    cierre = avisos.clasificar({**doc, "consecuencias": {"cierre": {"valor": "si"}}}, CONFIG, AHORA)
    assert cierre is not None
    assert avisos.titulos(cierre)[0] == "Cierre de aeropuerto confirmado por un posible dron"
    # Con el dron no acreditado o descartado, no se avisa.
    for presencia in ("no_acreditada", "descartada"):
        assert avisos.clasificar({**doc, "presencia_dron": presencia}, CONFIG, AHORA) is None


def test_todas_las_combinaciones_tienen_titulo() -> None:
    for clave in avisos.FRASE_ES:
        assert (
            clave in avisos.FRASE_EN and clave in avisos.POSIBLE_ES and clave in avisos.POSIBLE_EN
        )
        assert "posible" in avisos.POSIBLE_ES[clave].lower()
        assert "possible" in avisos.POSIBLE_EN[clave].lower()
        assert "dron" not in avisos.POSIBLE_ES[clave].lower().replace("posible dron", "").replace(
            "posibles drones", ""
        ).replace("posible incursión de drones", "")


def test_sin_hora_precisa_y_texto_sin_signos_de_markdown() -> None:
    doc = incidente(
        tiempo={"inicio": {"valor": "2026-10-10T00:00Z", "precision": "dia"}},
        titulo={"es": "Dron *sobre* la base_aérea", "en": "Drone *over* the air_base"},
    )
    aviso = avisos.clasificar(doc, CONFIG, AHORA)
    assert aviso is not None
    cuerpo = avisos.mensaje(aviso, doc, CONFIG, "drones-europe")
    assert (
        "(hora no precisada)" in cuerpo["message"] and "(time not specified)" in cuerpo["message"]
    )
    assert "Dron sobre la base aérea" in cuerpo["message"]


# --- Una sola vez ----------------------------------------------------------------------------
def _publicar(carpeta: Path, ids: list[str]) -> None:
    carpeta.mkdir(parents=True, exist_ok=True)
    rasgos = [{"type": "Feature", "id": i, "properties": {"id": i}, "geometry": None} for i in ids]
    (carpeta / "incidentes.geojson").write_text(json.dumps({"features": rasgos}), encoding="utf-8")
    (carpeta / "incidentes_sin_ubicacion.json").write_text(
        json.dumps({"incidentes": []}), encoding="utf-8"
    )


def test_primera_pasada_anota_y_no_envia_y_despues_un_solo_aviso(tmp_path: Path) -> None:
    enviados_a: list[str] = []
    enviados = avisos.Enviados(tmp_path / "avisos.sqlite")
    viejo = incidente(id="EODI-2026-00499")
    nuevo = incidente()

    primera = avisos.pasar(
        {viejo["id"]},
        {viejo["id"]: viejo},
        enviados,
        CONFIG,
        AHORA,
        lambda c: enviados_a.append(c["topic"]),
    )
    assert (primera.marcados, primera.enviados, enviados_a) == (1, 0, [])

    internos = {viejo["id"]: viejo, nuevo["id"]: nuevo}
    segunda = avisos.pasar(
        set(internos), internos, enviados, CONFIG, AHORA, lambda c: enviados_a.append(c["topic"])
    )
    assert segunda.enviados == 2 and enviados_a == ["drones-europe", "drones-slovakia"]

    # Una actualización (otro estado, otro titular) no vuelve a avisar.
    internos[nuevo["id"]] = incidente(
        estado={"actual": "atribuido"}, titulo={"es": "Otro", "en": "Other"}
    )
    tercera = avisos.pasar(
        set(internos),
        internos,
        enviados,
        CONFIG,
        AHORA + timedelta(hours=1),
        lambda c: enviados_a.append(c["topic"]),
    )
    assert tercera.enviados == 0 and len(enviados_a) == 2
    enviados.cerrar()


def test_si_falla_se_reintenta_sin_duplicar(tmp_path: Path) -> None:
    enviados = avisos.Enviados(tmp_path / "avisos.sqlite")
    avisos.pasar(set(), {}, enviados, CONFIG, AHORA, lambda c: None)
    doc = incidente()
    temas: list[str] = []

    def falla_el_pais(cuerpo: dict[str, Any]) -> None:
        if cuerpo["topic"] != "drones-europe":
            raise OSError("sin conexión")
        temas.append(cuerpo["topic"])

    pasada = avisos.pasar({doc["id"]}, {doc["id"]: doc}, enviados, CONFIG, AHORA, falla_el_pais)
    assert (pasada.enviados, pasada.fallidos) == (1, 1)
    estado = avisos.guardar_estado(tmp_path / "avisos.json", pasada, AHORA)
    assert estado["fallos_seguidos"] == 1 and avisos.problema_para_vigilancia(estado) is None

    otra = avisos.pasar({doc["id"]}, {doc["id"]: doc}, enviados, CONFIG, AHORA, falla_el_pais)
    estado = avisos.guardar_estado(tmp_path / "avisos.json", otra, AHORA)
    assert estado["fallos_seguidos"] == 2
    assert "2 recogidas seguidas" in (avisos.problema_para_vigilancia(estado) or "")

    reintento = avisos.pasar(
        {doc["id"]}, {doc["id"]: doc}, enviados, CONFIG, AHORA, lambda c: temas.append(c["topic"])
    )
    assert reintento.enviados == 1 and temas == ["drones-europe", "drones-slovakia"]
    estado = avisos.guardar_estado(tmp_path / "avisos.json", reintento, AHORA)
    assert estado["fallos_seguidos"] == 0
    enviados.cerrar()


def test_lo_avisado_con_el_tema_anterior_no_se_repite(tmp_path: Path) -> None:
    """general y slovakia pasaron a drones-europe y drones-slovakia: lo ya enviado con el nombre
    de antes cuenta como enviado al nuevo."""
    enviados = avisos.Enviados(tmp_path / "avisos.sqlite", CONFIG["temas_anteriores"])
    avisos.pasar(set(), {}, enviados, CONFIG, AHORA, lambda c: None)
    doc = incidente()
    enviados.anotar(doc["id"], "general", AHORA)
    enviados.anotar(doc["id"], "slovakia", AHORA)
    temas: list[str] = []
    pasada = avisos.pasar(
        {doc["id"]}, {doc["id"]: doc}, enviados, CONFIG, AHORA, lambda c: temas.append(c["topic"])
    )
    assert pasada.enviados == 0 and temas == []
    assert enviados.temas(doc["id"]) == {"drones-europe", "drones-slovakia"}
    enviados.cerrar()


def test_temas_anteriores_llevan_a_los_nuevos() -> None:
    anteriores = CONFIG["temas_anteriores"]
    assert anteriores["general"] == "drones-europe"
    assert sorted(anteriores.values()) == sorted(avisos.temas_publicos(CONFIG))
    assert not set(anteriores) & set(avisos.temas_publicos(CONFIG))


def test_ensayo_no_envia_ni_anota(tmp_path: Path) -> None:
    enviados = avisos.Enviados(tmp_path / "avisos.sqlite")
    avisos.pasar(set(), {}, enviados, CONFIG, AHORA, lambda c: None)
    doc = incidente()
    pasada = avisos.pasar({doc["id"]}, {doc["id"]: doc}, enviados, CONFIG, AHORA, None)
    assert pasada.enviados == 2 and enviados.temas(doc["id"]) == set()
    enviados.cerrar()


def test_ids_publicados_lee_los_dos_ficheros(tmp_path: Path) -> None:
    _publicar(tmp_path, ["EODI-2026-00001"])
    (tmp_path / "incidentes_sin_ubicacion.json").write_text(
        json.dumps({"incidentes": [{"id": "EODI-2026-00002"}]}), encoding="utf-8"
    )
    assert avisos.ids_publicados(tmp_path) == {"EODI-2026-00001", "EODI-2026-00002"}


# --- Canales ---------------------------------------------------------------------------------
def test_un_canal_por_pais_cubierto_y_nombres_validos() -> None:
    cubiertos = json.loads(
        (avisos.RAIZ / "configuracion" / "paises_europa.json").read_text(encoding="utf-8")
    )["cajas"]
    assert sorted(CONFIG["paises"]) == sorted(cubiertos)
    temas = avisos.temas_publicos(CONFIG)
    assert temas[0] == "drones-europe" and len(set(temas)) == len(temas)
    for tema in temas:
        assert tema == tema.lower() and all(c.isalnum() or c == "-" for c in tema)
        assert tema.startswith("drones-")
    for clave in ("SK", "PL", "RO", "MD", "LT", "LV", "EE", "DE", "DK", "CZ", "HU", "GB"):
        assert CONFIG["paises"][clave]["tema"] in temas
    assert CONFIG["paises"]["GB"]["tema"] == "drones-united-kingdom"


@pytest.mark.parametrize("tema", ["drones-europe", "drones-slovakia", "general", "slovakia"])
def test_ejemplo_nunca_a_un_tema_publico(tema: str, tmp_path: Path) -> None:
    token = tmp_path / "token"
    token.write_text("tk_x", encoding="utf-8")
    codigo = avisos.principal(
        [
            "ejemplo",
            "--base",
            str(tmp_path / "base.sqlite"),
            "--id",
            "EODI-2026-00001",
            "--tema",
            tema,
            "--token",
            str(token),
        ]
    )
    assert codigo == 1


# --- Avisos con retraso (retenidos por la barrera de titulares) -------------------------------
RETRASO = {
    **CONFIG,
    "con_retraso": {
        "desde": "2026-10-09T00:00:00Z",
        "nota": avisos.NOTA_RETRASO,
        "incidentes": {"EODI-2026-00500": "retenido por la barrera"},
    },
}
DIAS_DESPUES = AHORA + timedelta(days=5)


def retenido(alta: str = "2026-10-10T09:17Z", **cambios: Any) -> dict[str, Any]:
    return incidente(control={"alta": {"valor": alta, "precision": "minuto"}}, **cambios)


def test_retenido_por_la_barrera_se_avisa_aunque_pasen_72_horas() -> None:
    aviso = avisos.clasificar(retenido(), RETRASO, DIAS_DESPUES)
    assert aviso is not None and aviso.retraso and aviso.prioridad == 4
    cuerpo = avisos.mensaje(aviso, retenido(), RETRASO, "drones-slovakia")
    assert cuerpo["message"].endswith(
        "\n\nAviso con retraso por un fallo de publicación. / "
        "Delayed alert due to a publishing fault."
    )
    # Sin la lista, el mismo incidente ya no se avisa: es antiguo.
    assert avisos.clasificar(retenido(), CONFIG, DIAS_DESPUES) is None


def test_con_retraso_solo_si_lo_habria_merecido_a_tiempo_y_desde_el_9_de_octubre() -> None:
    # Dado de alta 4 días después del suceso: tampoco a tiempo habría avisado.
    assert avisos.clasificar(retenido("2026-10-14T09:17Z"), RETRASO, DIAS_DESPUES) is None
    # Dado de alta antes del 9 de octubre: la lista no vale para él.
    viejo = retenido(
        "2026-10-08T09:17Z",
        tiempo={"inicio": {"valor": "2026-10-08T08:04Z", "precision": "minuto"}},
    )
    assert avisos.clasificar(viejo, RETRASO, DIAS_DESPUES) is None
    # Las demás reglas siguen: una noticia de prensa notificada no avisa.
    prensa = retenido(estado={"actual": "notificado", "historial": []}, fuentes=[fuente()])
    assert avisos.clasificar(prensa, RETRASO, DIAS_DESPUES) is None
    # Otro incidente fuera de la lista no se avisa con retraso.
    otro = retenido(id="EODI-2026-00501")
    assert avisos.clasificar(otro, RETRASO, DIAS_DESPUES) is None


def test_con_retraso_una_sola_vez(tmp_path: Path) -> None:
    enviados = avisos.Enviados(tmp_path / "avisos.sqlite")
    avisos.pasar(set(), {}, enviados, RETRASO, AHORA, lambda c: None)
    doc = retenido()
    mensajes: list[str] = []
    for hora in range(3):
        avisos.pasar(
            {doc["id"]},
            {doc["id"]: doc},
            enviados,
            RETRASO,
            DIAS_DESPUES + timedelta(hours=hora),
            lambda c: mensajes.append(c["message"]),
        )
    assert len(mensajes) == 2 and all("Delayed alert" in m for m in mensajes)
    enviados.cerrar()


def test_la_lista_de_avisos_con_retraso() -> None:
    lista = avisos.configuracion()["con_retraso"]
    assert lista["desde"] == "2026-10-09T00:00:00Z"
    assert lista["nota"] == avisos.NOTA_RETRASO
    assert all(re.fullmatch(r"EODI-2026-\d{5}", i) for i in lista["incidentes"])
