"""Correcciones públicas de avisos (recogida/correcciones.py): solo a los temas del aviso original,
con prioridad baja, en orden, con pausa, con el enlace comprobado y una vez por ficha y tema."""

import json
import sqlite3
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from recogida import avisos, correcciones

CONFIG = avisos.configuracion()
AHORA = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)


def base_avisos(carpeta: Path) -> Path:
    """Una base de avisos con lo enviado de dos fichas a sus temas."""
    ruta = carpeta / avisos.BASE_AVISOS
    enviados = avisos.Enviados(ruta)
    enviados.activar(["EODI-2026-00001"], AHORA)
    enviados.anotar("EODI-2026-00762", "drones-europe", AHORA)
    enviados.anotar("EODI-2026-00762", "drones-romania", AHORA)
    enviados.anotar("EODI-2026-00971", "drones-europe", AHORA)
    enviados.anotar("EODI-2026-00971", "drones-romania", AHORA)
    enviados.anotar("EODI-2026-00967", "drones-europe", AHORA)
    enviados.cerrar()
    return ruta


def correccion(**cambios: Any) -> correcciones.Correccion:
    datos: dict[str, Any] = {
        "ficha": "EODI-2026-00762",
        "originales": ("EODI-2026-00762",),
        "aviso": "2026-11-06T11:42:12Z",
        "temas": ("drones-romania", "drones-europe"),
        "titulo": "Corrección · RUMANÍA · Tulcea, 6/11/2026",
        "texto_es": "El aviso del 6/11/2026 a las 11:42 UTC daba el dron por confirmado.",
        "titulo_en": "Correction · ROMANIA · Tulcea, 6 Nov 2026",
        "texto_en": "The alert of 6 Nov 2026 at 11:42 UTC gave the drone as confirmed.",
    }
    datos.update(cambios)
    return correcciones.Correccion(**datos)


class Canal:
    def __init__(self, fallo: Exception | None = None) -> None:
        self.mensajes: list[dict[str, Any]] = []
        self.fallo = fallo

    def __call__(self, cuerpo: dict[str, Any]) -> None:
        if self.fallo is not None:
            raise self.fallo
        self.mensajes.append(cuerpo)


def pasar(
    ruta: Path, lista: list[correcciones.Correccion], canal: avisos.Enviar | None, **opciones: Any
) -> tuple[correcciones.Resultado, list[float]]:
    pausas: list[float] = []
    registro = correcciones.Registro(ruta)
    try:
        resultado = correcciones.pasar(
            lista,
            registro,
            CONFIG,
            canal,
            opciones.pop("servida", lambda id_: True),
            reloj=lambda: AHORA,
            dormir=pausas.append,
            **opciones,
        )
    finally:
        registro.cerrar()
    return resultado, pausas


def test_el_mensaje_es_de_prioridad_baja_con_las_dos_lenguas_y_el_enlace_al_final(
    tmp_path: Path,
) -> None:
    cuerpo = correcciones.mensaje(correccion(), CONFIG, "drones-europe")
    enlace = "https://droneobservatory.eu/EODI-2026-00762"
    assert cuerpo["priority"] == 2
    assert cuerpo["title"] == "Corrección · RUMANÍA · Tulcea, 6/11/2026"
    assert cuerpo["message"].startswith("El aviso del 6/11/2026")
    assert "\n\nCorrection · ROMANIA · Tulcea, 6 Nov 2026. The alert" in cuerpo["message"]
    assert cuerpo["message"].endswith(enlace)
    assert cuerpo["click"] == enlace and cuerpo["actions"][0]["url"] == enlace
    assert "markdown" not in cuerpo


def test_sale_a_los_temas_del_aviso_europa_primero_con_pausa_y_queda_anotada(
    tmp_path: Path,
) -> None:
    ruta = base_avisos(tmp_path)
    canal = Canal()
    resultado, pausas = pasar(ruta, [correccion()], canal, pausa_s=75)
    assert resultado.enviadas == 2
    assert [m["topic"] for m in canal.mensajes] == ["drones-europe", "drones-romania"]
    assert pausas and all(p >= 60 for p in pausas)
    filas = sqlite3.connect(ruta).execute("SELECT ficha, tema, estado FROM correcciones").fetchall()
    assert sorted(filas) == [
        ("EODI-2026-00762", "drones-europe", "enviada"),
        ("EODI-2026-00762", "drones-romania", "enviada"),
    ]


def test_una_correccion_enviada_no_se_repite(tmp_path: Path) -> None:
    ruta = base_avisos(tmp_path)
    pasar(ruta, [correccion()], Canal())
    canal = Canal()
    resultado, _ = pasar(ruta, [correccion()], canal)
    assert canal.mensajes == [] and resultado.saltadas == 2


def test_solo_envia_las_primeras(tmp_path: Path) -> None:
    ruta = base_avisos(tmp_path)
    canal = Canal()
    resultado, _ = pasar(ruta, [correccion()], canal, solo=1)
    assert [m["topic"] for m in canal.mensajes] == ["drones-europe"]
    assert resultado.pendientes == 1
    otra = Canal()
    pasar(ruta, [correccion()], otra)
    assert [m["topic"] for m in otra.mensajes] == ["drones-romania"]


def test_la_pausa_cuenta_desde_el_mensaje_de_la_orden_anterior(tmp_path: Path) -> None:
    """El 12 de diciembre de 2026 la prueba («--solo 1») y la tanda salieron con 11 s entre una
    y otra: cada orden empezaba a contar de cero. La pausa vale entre dos mensajes cualesquiera."""
    ruta = base_avisos(tmp_path)
    pasar(ruta, [correccion()], Canal(), solo=1)
    registro = correcciones.Registro(ruta)
    pausas: list[float] = []
    canal = Canal()
    try:
        correcciones.pasar(
            [correccion()], registro, CONFIG, canal, lambda id_: True,
            reloj=lambda: AHORA + timedelta(seconds=11), dormir=pausas.append,
        )  # fmt: skip
    finally:
        registro.cerrar()
    assert [m["topic"] for m in canal.mensajes] == ["drones-romania"]
    # Espera lo que falta del minuto desde la prueba: unos 49 s, no 0.
    assert len(pausas) == 1 and 48 <= pausas[0] <= 49.5


def test_sin_mensajes_anteriores_no_espera(tmp_path: Path) -> None:
    ruta = base_avisos(tmp_path)
    _, pausas = pasar(ruta, [correccion()], Canal(), solo=1)
    assert pausas == []


def test_en_orden_del_aviso_original(tmp_path: Path) -> None:
    ruta = base_avisos(tmp_path)
    lista_json = tmp_path / "lista.json"
    tarde = {
        "ficha": "EODI-2026-00967",
        "originales": ["EODI-2026-00967", "EODI-2026-00971"],
        "aviso": "2026-11-22T14:48:44Z",
        "temas": ["drones-europe", "drones-romania"],
        "titulo": "Corrección · RUMANÍA · Tulcea, 22/11/2026",
        "es": "x",
        "titulo_en": "Correction · ROMANIA · Tulcea, 22 Nov 2026",
        "en": "y",
    }
    temprana = dict(tarde, ficha="EODI-2026-00762", originales=["EODI-2026-00762"],
                    aviso="2026-11-06T11:42:12Z")  # fmt: skip
    lista_json.write_text(json.dumps({"correcciones": [tarde, temprana]}), encoding="utf-8")
    lista = correcciones.leer_lista(lista_json)
    assert [c.ficha for c in lista] == ["EODI-2026-00762", "EODI-2026-00967"]
    canal = Canal()
    pasar(ruta, lista, canal)
    # La unida: el tema del país lo tuvo el aviso de la ficha absorbida (00971).
    assert [(m["click"][-5:], m["topic"]) for m in canal.mensajes] == [
        ("00762", "drones-europe"),
        ("00762", "drones-romania"),
        ("00967", "drones-europe"),
        ("00967", "drones-romania"),
    ]


def test_nunca_a_un_tema_al_que_no_fue_el_aviso(tmp_path: Path) -> None:
    ruta = base_avisos(tmp_path)
    canal = Canal()
    with pytest.raises(correcciones.CorreccionInvalida):
        pasar(ruta, [correccion(temas=("drones-europe", "drones-moldova"))], canal)
    with pytest.raises(correcciones.CorreccionInvalida):
        pasar(ruta, [correccion(temas=("lucas-resumen",))], canal)
    assert canal.mensajes == []


def test_titulo_sin_correccion_o_pausa_corta_no_envia_nada(tmp_path: Path) -> None:
    ruta = base_avisos(tmp_path)
    canal = Canal()
    with pytest.raises(correcciones.CorreccionInvalida):
        pasar(ruta, [correccion(titulo="RUMANÍA · Tulcea")], canal)
    with pytest.raises(correcciones.CorreccionInvalida):
        pasar(ruta, [correccion()], canal, pausa_s=30)
    assert canal.mensajes == []


def test_sin_la_ficha_en_la_web_no_sale(tmp_path: Path) -> None:
    ruta = base_avisos(tmp_path)
    canal = Canal()
    resultado, _ = pasar(ruta, [correccion()], canal, servida=lambda id_: False)
    assert canal.mensajes == [] and resultado.fallidas == 2


def test_un_fallo_sin_respuesta_queda_dudoso_y_no_se_repite_solo(tmp_path: Path) -> None:
    ruta = base_avisos(tmp_path)
    resultado, _ = pasar(ruta, [correccion()], Canal(TimeoutError("sin respuesta")), solo=1)
    assert resultado.fallidas == 1
    canal = Canal()
    pasar(ruta, [correccion()], canal)
    assert [m["topic"] for m in canal.mensajes] == ["drones-romania"]
    registro = correcciones.Registro(ruta)
    assert registro.estado("EODI-2026-00762", "drones-europe") == "dudosa"
    assert registro.resolver("EODI-2026-00762", "drones-europe", "enviada")
    assert registro.estado("EODI-2026-00762", "drones-europe") == "enviada"
    registro.cerrar()


def test_un_rechazo_del_servidor_se_puede_reintentar(tmp_path: Path) -> None:
    ruta = base_avisos(tmp_path)
    rechazo = urllib.error.HTTPError("https://ntfy", 429, "demasiadas", None, None)  # type: ignore[arg-type]
    pasar(ruta, [correccion()], Canal(rechazo), solo=1)
    canal = Canal()
    pasar(ruta, [correccion()], canal)
    assert [m["topic"] for m in canal.mensajes] == ["drones-europe", "drones-romania"]


def test_el_ensayo_no_envia_ni_anota(tmp_path: Path) -> None:
    ruta = base_avisos(tmp_path)
    resultado, _ = pasar(ruta, [correccion()], None)
    assert resultado.pendientes == 2 and resultado.enviadas == 0
    assert sqlite3.connect(ruta).execute("SELECT COUNT(*) FROM correcciones").fetchone() == (0,)


def test_con_el_envio_desactivado_no_sale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EODI_SIN_AVISOS", "1")
    ruta = base_avisos(tmp_path)
    enviar = avisos.enviador("https://ntfy.invalid", "token")
    resultado, _ = pasar(ruta, [correccion()], enviar, solo=1)
    assert resultado.enviadas == 0 and resultado.fallidas == 1
