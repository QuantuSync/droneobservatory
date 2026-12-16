"""salud.json del servidor (recogida/vigilancia.py) y la decisión de reiniciar
(recogida/reinicio.py), sin systemd ni red."""

import gzip
import json
import os
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from recogida import reinicio, vigilancia, visitas

AHORA = datetime(2026, 10, 7, 14, 50, tzinfo=UTC)


@pytest.fixture(autouse=True)
def sin_gracia(monkeypatch: pytest.MonkeyPatch) -> None:
    """Las pruebas de cada problema lo ven en su primera pasada; las de la espera la ponen. Sin
    red: los certificados, al día."""
    monkeypatch.setattr(vigilancia, "GRACIA", timedelta(0))
    monkeypatch.setattr(vigilancia, "dias_de_certificado", lambda _host: 60.0)
    # La limpieza diaria de robots de la base de visitas, al día (la suya tiene prueba propia).
    monkeypatch.setattr(
        visitas,
        "leer_purga",
        lambda ruta=None: {"momento": _iso(AHORA - timedelta(hours=3)), "correcto": True},
    )


def test_un_certificado_sin_renovar_es_problema() -> None:
    assert vigilancia.certificados_que_caducan(lambda h: 60.0) == []
    caducan = vigilancia.certificados_que_caducan(lambda h: 10.0 if h.startswith("stats") else 60.0)
    assert caducan == ["stats.droneobservatory.eu (10 días)"]


def _iso(momento: datetime) -> str:
    return momento.strftime("%Y-%m-%dT%H:%M:%SZ")


class Sistema:
    """Responde a systemctl show y a journalctl como lo haría el servidor."""

    def __init__(
        self,
        codigo: int,
        fin: datetime,
        diario: list[str],
        seguimiento: str = "active",
        alertas: str = "active",
        recogida: str = "failed",
    ):
        self.codigo, self.fin, self.diario, self.seguimiento = codigo, fin, diario, seguimiento
        self.alertas, self.recogida = alertas, recogida

    def __call__(self, orden: Sequence[str]) -> str:
        if orden[0] == "journalctl":
            return "\n".join(self.diario)
        if orden[2] == vigilancia.UNIDAD_SEGUIMIENTO:
            return f"ActiveState={self.seguimiento}\n"
        if orden[2] == vigilancia.UNIDAD_ALERTAS:
            return f"ActiveState={self.alertas}\n"
        inicio = int((self.fin - timedelta(minutes=15)).timestamp())
        return (
            f"ActiveState={self.recogida}\nExecMainStatus={self.codigo}\n"
            f"ExecMainStartTimestamp=@{inicio}\nExecMainExitTimestamp=@{int(self.fin.timestamp())}\n"
        )


def preparar(tmp_path: Path, recepcion: datetime, copia: datetime) -> tuple[Path, Path]:
    secretos, datos = tmp_path / "secretos", tmp_path / "seguimiento"
    (datos / "copias").mkdir(parents=True)
    secretos.mkdir()
    (secretos / "base_modo").write_text("disco\n", encoding="utf-8")
    (secretos / "seguimiento.json").write_text(
        json.dumps({"ultima_recepcion": _iso(recepcion)}), encoding="utf-8"
    )
    (secretos / "replica.json").write_text(json.dumps({"ultima": _iso(copia)}), encoding="utf-8")
    (secretos / "alertas.json").write_text(
        json.dumps({"ultima_respuesta": _iso(recepcion)}), encoding="utf-8"
    )
    (datos / "copias" / "2026-10-07.json").write_text(
        json.dumps({"objetos": {"neptun/x.gz": {"copiado": _iso(copia)}}}), encoding="utf-8"
    )
    return secretos, datos


def test_todo_bien_con_avisos_de_la_recogida_y_titulares_retenidos(tmp_path: Path) -> None:
    hace = AHORA - timedelta(seconds=20)
    secretos, datos = preparar(tmp_path, hace, AHORA - timedelta(minutes=47))
    retenido = "WARNING exportacion.geojson: EODI-2026-00486 no se publica: su cita no respalda"
    diario = [
        "WARNING recogida.oficiales: oficiales: tope de 240 s agotado; fuentes sin leer: 2",
        retenido + " el titular",
        retenido + " el titular",
        "INFO recogida.horaria: ficheros publicados",
    ]
    sistema = Sistema(2, AHORA - timedelta(minutes=17), diario)
    salud, detalle = vigilancia.componer(
        AHORA, secretos, datos, tmp_path, sistema, lambda: AHORA - timedelta(minutes=18)
    )
    assert salud["problemas"] == []
    ids = [a["id"] for a in salud["avisos"]]
    assert ids == ["recogida_con_avisos", "titulares_retenidos"]
    assert "tope de 240 s agotado" in salud["avisos"][0]["frase"]
    assert "retiene 1 incidentes" in salud["avisos"][1]["frase"]
    # El identificador sin publicar no sale en el fichero público, solo en el diario.
    assert "EODI-2026-00486" not in json.dumps(salud)
    assert any("EODI-2026-00486" in linea for linea in detalle)
    # La hora de la última publicación queda en el registro.
    memoria = json.loads((secretos / "vigilancia.json").read_text(encoding="utf-8"))
    assert memoria["ultima_publicacion"] == _iso(AHORA - timedelta(minutes=17))


def test_cada_problema_tiene_su_frase(tmp_path: Path) -> None:
    secretos, datos = preparar(tmp_path, AHORA - timedelta(minutes=25), AHORA - timedelta(hours=4))
    sistema = Sistema(1, AHORA - timedelta(hours=3), [], seguimiento="failed", alertas="failed")
    (secretos / "alertas.json").write_text(
        json.dumps({"error_autorizacion": {"momento": _iso(AHORA), "http": 401}}), encoding="utf-8"
    )
    # Dos recogidas anteriores también fallidas: con esta son tres seguidas.
    anteriores = [{"fin": _iso(AHORA - timedelta(hours=h)), "codigo": 1} for h in (5, 4)]
    (secretos / "vigilancia.json").write_text(
        json.dumps({"recogidas": anteriores}), encoding="utf-8"
    )
    salud, _ = vigilancia.componer(
        AHORA, secretos, datos, tmp_path, sistema, lambda: AHORA - timedelta(hours=4)
    )
    ids = {p["id"] for p in salud["problemas"]}
    assert ids == {
        "publicacion",
        "recogida",
        "seguimiento",
        "alertas",
        "alertas_autorizacion",
        "copia_base",
        "copia_archivo",
        "replica",
    }


def test_el_disco_avisa_antes_del_80(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secretos, datos = preparar(tmp_path, AHORA, AHORA)

    class Uso:
        total, used, free = 100, 76, 24

    monkeypatch.setattr("recogida.vigilancia.shutil.disk_usage", lambda _ruta: Uso())
    salud, _ = vigilancia.componer(
        AHORA, secretos, datos, tmp_path, Sistema(0, AHORA - timedelta(minutes=10), []),
        lambda: AHORA,
    )  # fmt: skip
    assert [p["id"] for p in salud["problemas"]] == ["disco"]


@pytest.mark.parametrize(("minutos", "problema"), [(14, False), (16, True)])
def test_alertas_sin_respuesta_mas_de_15_minutos(
    tmp_path: Path, minutos: int, problema: bool
) -> None:
    secretos, datos = preparar(tmp_path, AHORA, AHORA)
    (secretos / "alertas.json").write_text(
        json.dumps({"ultima_respuesta": _iso(AHORA - timedelta(minutes=minutos))}), encoding="utf-8"
    )
    salud, _ = vigilancia.componer(
        AHORA, secretos, datos, tmp_path, Sistema(0, AHORA - timedelta(minutes=10), []),
        lambda: AHORA,
    )  # fmt: skip
    ids = [p["id"] for p in salud["problemas"] if p["id"] != "disco"]
    assert ids == (["alertas"] if problema else [])
    assert salud["alertas"]["unidad"] == "active"


# --- Reinicio ---------------------------------------------------------------------------------
def flujo(tmp_path: Path, mensajes: list[dict[str, object]], cuando: datetime) -> Path:
    carpeta = tmp_path / "neptun" / f"{cuando:%Y}" / f"{cuando:%m}"
    carpeta.mkdir(parents=True, exist_ok=True)
    lineas = [
        json.dumps({"recibido": _iso(cuando), "via": "ws", "crudo": json.dumps(m)})
        for m in mensajes
    ]
    ruta = carpeta / f"neptun-{cuando:%Y-%m-%dT%H}.jsonl.gz"
    ruta.write_bytes(gzip.compress(("\n".join(lineas) + "\n").encode()))
    return tmp_path


def amenaza(ident: str, tipo: str = "uav") -> dict[str, object]:
    return {"id": ident, "type": tipo, "status": "active"}


def test_sin_ataque_se_puede_reiniciar(tmp_path: Path) -> None:
    mensajes: list[dict[str, object]] = [
        {"type": "snapshot", "data": {"threats": [amenaza(f"t{i}") for i in range(25)]}},
        *({"type": "remove", "data": {"id": f"t{i}"}} for i in range(10)),  # type: ignore[list-item]
        {"type": "upsert", "data": amenaza("k1", "kab")},
    ]
    datos = flujo(tmp_path, mensajes, AHORA - timedelta(minutes=1))
    se_puede, motivo = reinicio.decidir(AHORA, datos, lambda: ["eodi-directo.service"])
    assert se_puede, motivo
    assert "15 drones y 0 misiles" in motivo


@pytest.mark.parametrize(
    ("mensajes", "frase"),
    [
        ([{"type": "upsert", "data": amenaza("m1", "missile")}], "ataque en curso"),
        ([{"type": "snapshot", "data": {"threats": [amenaza(f"t{i}") for i in range(21)]}}],
         "ataque en curso"),
    ],
)  # fmt: skip
def test_con_ataque_no_se_reinicia(
    tmp_path: Path, mensajes: list[dict[str, object]], frase: str
) -> None:
    datos = flujo(tmp_path, mensajes, AHORA - timedelta(minutes=1))
    se_puede, motivo = reinicio.decidir(AHORA, datos, lambda: [])
    assert not se_puede
    assert frase in motivo


def test_ni_en_la_hora_de_la_recogida_ni_con_trabajos_ni_sin_neptun(tmp_path: Path) -> None:
    datos = flujo(tmp_path, [{"type": "heartbeat"}], AHORA - timedelta(minutes=1))
    assert not reinicio.decidir(AHORA.replace(minute=20), datos, lambda: [])[0]
    assert "trafico" in reinicio.decidir(AHORA, datos, lambda: ["eodi-trafico.service"])[1]
    viejo = flujo(tmp_path / "otro", [{"type": "heartbeat"}], AHORA - timedelta(hours=2))
    assert "NEPTUN" in reinicio.decidir(AHORA, viejo, lambda: [])[1]


def test_tras_tres_dias_pedido_no_espera_a_neptun(tmp_path: Path) -> None:
    datos = flujo(tmp_path, [{"type": "upsert", "data": amenaza("m1", "missile")}], AHORA)
    assert not reinicio.decidir(AHORA, datos, lambda: [], timedelta(days=2))[0]
    se_puede, motivo = reinicio.decidir(AHORA, datos, lambda: [], timedelta(days=3))
    assert se_puede and "3 días" in motivo
    # Los minutos de la recogida y los trabajos en marcha mandan siempre.
    tarde = timedelta(days=5)
    assert not reinicio.decidir(AHORA.replace(minute=20), datos, lambda: [], tarde)[0]
    assert not reinicio.decidir(AHORA, datos, lambda: ["eodi-trafico.service"], tarde)[0]


def test_cuanto_lleva_pedido_el_reinicio(tmp_path: Path) -> None:
    marca = tmp_path / "reboot-required"
    assert reinicio.pendiente(AHORA, marca) is None
    marca.write_text("*** System restart required ***\n")
    hace = AHORA.timestamp() - 4 * 86400
    os.utime(marca, (hace, hace))
    assert reinicio.pendiente(AHORA, marca) == timedelta(days=4)


def test_ntfy_sin_responder_y_avisos_que_fallan_dos_recogidas(tmp_path: Path) -> None:
    secretos, datos = preparar(
        tmp_path, AHORA - timedelta(seconds=20), AHORA - timedelta(minutes=47)
    )
    sistema = Sistema(0, AHORA - timedelta(minutes=17), [])
    copia = lambda: AHORA - timedelta(minutes=18)  # noqa: E731
    # Sin el token de ntfy (otro servidor, o antes de instalarlo), no se mira.
    salud, _ = vigilancia.componer(AHORA, secretos, datos, tmp_path, sistema, copia, lambda: False)
    assert salud["problemas"] == []
    (secretos / "ntfy_observatorio").write_text("tk_x", encoding="utf-8")
    (secretos / "avisos.json").write_text(json.dumps({"fallos_seguidos": 1}), encoding="utf-8")
    visitas_al_dia(secretos)
    salud, _ = vigilancia.componer(
        AHORA, secretos, datos, tmp_path, sistema, copia, lambda: True, lambda: True, list
    )
    assert salud["problemas"] == []
    (secretos / "avisos.json").write_text(
        json.dumps({"fallos_seguidos": 2, "error": "URLError: sin red"}), encoding="utf-8"
    )
    salud, _ = vigilancia.componer(
        AHORA, secretos, datos, tmp_path, sistema, copia, lambda: False, lambda: True, list
    )
    assert {p["id"] for p in salud["problemas"]} == {"ntfy", "avisos"}
    assert "2 recogidas seguidas" in next(
        p["frase"] for p in salud["problemas"] if p["id"] == "avisos"
    )


def visitas_al_dia(secretos: Path) -> None:
    (secretos / "visitas.json").write_text(
        json.dumps({
            "resumen": {"dia": "2026-10-06", "enviado": "2026-10-07T06:00:20Z"},
            "copia": {"ultima": _iso(AHORA - timedelta(minutes=30))},
        }),
        encoding="utf-8",
    )  # fmt: skip


def test_contador_de_visitas_resumen_y_su_copia(tmp_path: Path) -> None:
    secretos, datos = preparar(
        tmp_path, AHORA - timedelta(seconds=20), AHORA - timedelta(minutes=47)
    )
    sistema = Sistema(0, AHORA - timedelta(minutes=17), [])
    copia = lambda: AHORA - timedelta(minutes=18)  # noqa: E731
    (secretos / "ntfy_observatorio").write_text("tk_x", encoding="utf-8")
    visitas_al_dia(secretos)
    salud, _ = vigilancia.componer(
        AHORA, secretos, datos, tmp_path, sistema, copia, lambda: True, lambda: False,
        lambda: ["el panel de visitas se abre sin usuario (HTTP 200)"],
    )  # fmt: skip
    assert [p["id"] for p in salud["problemas"]] == ["goatcounter", "visitas_privadas"]
    # El resumen del día anterior sin enviar a las 16:50 de Madrid y la copia de hace 4 horas.
    (secretos / "visitas.json").write_text(
        json.dumps({
            "resumen": {"dia": "2026-10-05", "error": "URLError: sin red"},
            "copia": {"ultima": _iso(AHORA - timedelta(hours=4))},
        }),
        encoding="utf-8",
    )  # fmt: skip
    salud, _ = vigilancia.componer(
        AHORA, secretos, datos, tmp_path, sistema, copia, lambda: True, lambda: True, list
    )
    problemas = {p["id"]: p["frase"] for p in salud["problemas"]}
    assert set(problemas) == {"resumen", "copia_visitas"}
    assert "2026-10-06" in problemas["resumen"] and "sin red" in problemas["resumen"]
    # La limpieza diaria de robots de la base de visitas que falla.
    visitas_al_dia(secretos)
    salud, _ = vigilancia.componer(
        AHORA, secretos, datos, tmp_path, sistema, copia, lambda: True, lambda: True, list,
        purga_visitas=lambda: {"momento": _iso(AHORA), "correcto": False, "error": "sin disco"},
    )  # fmt: skip
    problemas = {p["id"]: p["frase"] for p in salud["problemas"]}
    assert set(problemas) == {"purga_bots"} and "sin disco" in problemas["purga_bots"]


def test_el_resumen_sin_enviar_se_avisa_una_vez_al_dia(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin gracia (la hora límite ya es la espera) y con un aviso privado, solo uno por día; si
    el aviso no sale, se intenta en la pasada siguiente."""
    monkeypatch.setattr(vigilancia, "GRACIA", timedelta(minutes=30))
    secretos, datos = preparar(
        tmp_path, AHORA - timedelta(seconds=20), AHORA - timedelta(minutes=47)
    )
    sistema = Sistema(0, AHORA - timedelta(minutes=17), [])
    copia = lambda: AHORA - timedelta(minutes=18)  # noqa: E731
    (secretos / "ntfy_observatorio").write_text("tk_x", encoding="utf-8")
    (secretos / "visitas.json").write_text(
        json.dumps({
            "resumen": {"dia": "2026-10-05"},
            "copia": {"ultima": _iso(AHORA - timedelta(minutes=30))},
        }),
        encoding="utf-8",
    )  # fmt: skip
    avisos: list[str] = []
    fallar = [True]

    def avisar(texto: str) -> None:
        if fallar[0]:
            raise OSError("sin red")
        avisos.append(texto)

    def pasar() -> list[str]:
        salud, _ = vigilancia.componer(
            AHORA, secretos, datos, tmp_path, sistema, copia, lambda: True, lambda: True, list,
            aviso_privado=lambda: avisar,
        )  # fmt: skip
        return [p["id"] for p in salud["problemas"]]

    assert pasar() == ["resumen"]  # incidencia en la primera pasada, sin esperar la gracia
    assert avisos == []
    fallar[0] = False
    pasar()
    pasar()
    assert len(avisos) == 1 and "2026-10-06" in avisos[0]
    registro = json.loads((secretos / "vigilancia.json").read_text(encoding="utf-8"))
    assert registro["aviso_resumen"] == "2026-10-06"
    # Sin quien avise (pruebas, fuera del servidor) no pasa nada.
    assert not vigilancia.avisar_resumen([{"id": "resumen", "frase": "x"}], {}, AHORA, lambda: None)


# --- Que se cura sola -------------------------------------------------------------------------
def test_una_o_dos_recogidas_fallidas_son_aviso_y_la_tercera_problema(tmp_path: Path) -> None:
    secretos, datos = preparar(tmp_path, AHORA, AHORA - timedelta(minutes=30))
    copia = lambda: AHORA - timedelta(minutes=18)  # noqa: E731
    for horas, esperado in ((2, "aviso"), (1, "aviso"), (0, "problema")):
        fin = AHORA - timedelta(hours=horas, minutes=1)
        salud, _ = vigilancia.componer(
            fin + timedelta(minutes=1), secretos, datos, tmp_path, Sistema(1, fin, []), copia
        )
        ids = {p["id"] for p in salud["problemas"]}
        avisos = {a["id"] for a in salud["avisos"]}
        if esperado == "aviso":
            assert "recogida" not in ids and "recogida_fallida" in avisos
        else:
            assert "recogida" in ids
    # La siguiente publica: se acabó el problema y queda como resuelto para el resumen.
    fin = AHORA + timedelta(hours=1)
    salud, _ = vigilancia.componer(
        fin + timedelta(minutes=1), secretos, datos, tmp_path, Sistema(0, fin, []), copia
    )
    assert "recogida" not in {p["id"] for p in salud["problemas"]}
    memoria = json.loads((secretos / "vigilancia.json").read_text(encoding="utf-8"))
    resueltos = {r["id"]: r for r in memoria["resueltos"]}
    assert set(resueltos) == {"recogida", "publicacion"}
    assert resueltos["recogida"]["incidencia"] is True


def test_una_recogida_en_marcha_no_se_juzga(tmp_path: Path) -> None:
    secretos, datos = preparar(tmp_path, AHORA, AHORA - timedelta(minutes=30))
    copia = lambda: AHORA - timedelta(minutes=18)  # noqa: E731
    anteriores = [{"fin": _iso(AHORA - timedelta(hours=h)), "codigo": 1} for h in (3, 2, 1)]
    (secretos / "vigilancia.json").write_text(
        json.dumps({"recogidas": anteriores, "ultima_publicacion": _iso(AHORA)}), encoding="utf-8"
    )
    # La unidad en marcha dice código 0 (systemd lo pone a cero al arrancar): no cierra nada.
    en_marcha = Sistema(0, AHORA - timedelta(hours=1), [], recogida="activating")
    salud, _ = vigilancia.componer(AHORA, secretos, datos, tmp_path, en_marcha, copia)
    assert "recogida" in {p["id"] for p in salud["problemas"]}
    assert salud["recogida"]["en_marcha"] is True


def test_un_fallo_suelto_queda_en_observacion_y_luego_en_resueltos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vigilancia, "GRACIA", timedelta(minutes=30))
    secretos, datos = preparar(tmp_path, AHORA, AHORA)
    sistema = Sistema(0, AHORA - timedelta(minutes=10), [], alertas="failed")
    copia = lambda: AHORA  # noqa: E731
    salud, _ = vigilancia.componer(AHORA, secretos, datos, tmp_path, sistema, copia)
    assert "alertas" not in {p["id"] for p in salud["problemas"]}
    assert "observacion_alertas" in {a["id"] for a in salud["avisos"]}
    # Sigue igual a los 30 minutos: ahora sí es problema.
    despues = AHORA + timedelta(minutes=31)
    salud, _ = vigilancia.componer(despues, secretos, datos, tmp_path, sistema, copia)
    assert "alertas" in {p["id"] for p in salud["problemas"]}
    # Se arregla: sale de los problemas y queda en resueltos con la incidencia que tuvo.
    (secretos / "alertas.json").write_text(
        json.dumps({"ultima_respuesta": _iso(despues)}), encoding="utf-8"
    )
    bien = Sistema(0, despues, [])
    salud, _ = vigilancia.componer(despues, secretos, datos, tmp_path, bien, copia)
    assert "alertas" not in {p["id"] for p in salud["problemas"]}
    memoria = json.loads((secretos / "vigilancia.json").read_text(encoding="utf-8"))
    assert [(r["id"], r["incidencia"]) for r in memoria["resueltos"]] == [("alertas", True)]


def test_un_fallo_que_se_arregla_antes_de_la_espera_no_llega_a_incidencia(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vigilancia, "GRACIA", timedelta(minutes=30))
    secretos, datos = preparar(tmp_path, AHORA, AHORA)
    copia = lambda: AHORA  # noqa: E731
    mal = Sistema(0, AHORA - timedelta(minutes=10), [], seguimiento="failed")
    vigilancia.componer(AHORA, secretos, datos, tmp_path, mal, copia)
    bien = Sistema(0, AHORA - timedelta(minutes=10), [])
    salud, _ = vigilancia.componer(
        AHORA + timedelta(minutes=5), secretos, datos, tmp_path, bien, copia
    )
    assert salud["problemas"] == []
    memoria = json.loads((secretos / "vigilancia.json").read_text(encoding="utf-8"))
    assert [(r["id"], r["incidencia"]) for r in memoria["resueltos"]] == [("seguimiento", False)]


def test_un_fallo_que_vuelve_una_y_otra_vez_queda_como_incidencia_aunque_se_arregle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """13 de diciembre de 2026: el almacén de Núremberg respondió 503 y 504 a ratos durante dos
    horas. Cada problema se abría y se arreglaba solo antes de los 30 minutos, así que nada llegó
    a incidencia por sí mismo, y las que abrió el vigía de fuera se cerraron solas en minutos.
    Un mismo fallo que vuelve más de 3 veces en 24 horas queda abierto aunque se recupere."""
    monkeypatch.setattr(vigilancia, "GRACIA", timedelta(minutes=30))
    secretos, datos = preparar(tmp_path, AHORA, AHORA)

    def pasada(momento: datetime, falla: bool) -> dict[str, Any]:
        # Todo lo demás, al día en cada pasada: solo falla (o no) el servicio de las alertas.
        for nombre, clave in (("seguimiento.json", "ultima_recepcion"), ("replica.json", "ultima"),
                              ("alertas.json", "ultima_respuesta")):  # fmt: skip
            (secretos / nombre).write_text(json.dumps({clave: _iso(momento)}), encoding="utf-8")
        (datos / "copias" / "2026-10-07.json").write_text(
            json.dumps({"objetos": {"neptun/x.gz": {"copiado": _iso(momento)}}}), encoding="utf-8"
        )
        sistema = Sistema(0, momento, [], alertas="failed" if falla else "active")
        salud, _ = vigilancia.componer(momento, secretos, datos, tmp_path, sistema, lambda: momento)
        return salud

    def problemas(salud: dict[str, Any]) -> set[str]:
        # Sin el disco del equipo que pasa la prueba, que no es de este caso.
        return {p["id"] for p in salud["problemas"]} - {"disco"}

    # Tres veces falla y se arregla a los 5 minutos: fallos sueltos, en observación y resueltos.
    momento = AHORA
    for _ in range(vigilancia.MAX_VUELTAS):
        salud = pasada(momento, falla=True)
        assert problemas(salud) == set()
        assert "observacion_alertas" in {a["id"] for a in salud["avisos"]}
        assert problemas(pasada(momento + timedelta(minutes=5), falla=False)) == set()
        momento += timedelta(minutes=20)
    # La cuarta vez en el día ya no es un fallo suelto: incidencia, sin esperar la media hora.
    salud = pasada(momento, falla=True)
    assert problemas(salud) == {"repetido_alertas"}
    [repetido] = [p for p in salud["problemas"] if p["id"] == "repetido_alertas"]
    assert "4 veces" in repetido["frase"] and "24 horas" in repetido["frase"]
    # Se arregla otra vez, y la incidencia sigue abierta: eso es lo que los reintentos tapaban.
    momento += timedelta(minutes=5)
    assert problemas(pasada(momento, falla=False)) == {"repetido_alertas"}
    assert problemas(pasada(momento + timedelta(hours=12), falla=False)) == {"repetido_alertas"}
    # A las 24 horas sin repetirse se cierra sola, como las demás.
    assert problemas(pasada(momento + timedelta(hours=24, minutes=10), falla=False)) == set()


def test_el_fallo_que_ya_es_incidencia_no_sale_ademas_como_repetido() -> None:
    ahora = AHORA
    resueltos = [
        {"id": "reserva", "frase": "x", "hasta": _iso(ahora - timedelta(hours=h))}
        for h in (1, 2, 3)
    ]
    abiertos = {"reserva": {"desde": _iso(ahora), "frase": "La copia de reserva no está al día."}}
    # Abierto y con tres vueltas antes: la cuarta. Si ya es firme por sí mismo, basta con ese.
    assert vigilancia.repetidos(abiertos, resueltos, ahora, {"reserva"}) == []
    [repetido] = vigilancia.repetidos(abiertos, resueltos, ahora, set())
    assert repetido["id"] == "repetido_reserva"
    assert repetido["frase"].endswith("La copia de reserva no está al día.")
    # Lo de hace más de 24 horas no cuenta.
    viejos = [{**r, "hasta": _iso(ahora - timedelta(hours=30))} for r in resueltos]
    assert vigilancia.repetidos(abiertos, viejos, ahora, set()) == []


def test_si_el_almacen_no_deja_listar_las_copias_no_se_dice_que_falten(tmp_path: Path) -> None:
    # 13/12/2026: «La última copia cifrada… es desconocida: más de 2 horas sin copia» mientras el
    # almacén respondía 503 al listado; las copias de las 05:35 y las 06:36 estaban hechas.
    secretos, datos = preparar(tmp_path, AHORA, AHORA)
    (secretos / "base_modo").write_text("disco\n", encoding="utf-8")

    def sin_listar() -> datetime:
        raise OSError("listado base/: GET 503")

    sistema = Sistema(0, AHORA - timedelta(minutes=10), [])
    salud, detalle = vigilancia.componer(AHORA, secretos, datos, tmp_path, sistema, sin_listar)
    frases = [a["frase"] for a in (*salud["avisos"], *salud["problemas"]) if "copia" in a["id"]]
    assert any("no se pueden listar" in f for f in frases)
    assert not any("más de 2 horas sin copia" in f for f in frases)
    assert any("GET 503" in linea for linea in detalle)


def test_memoria_solo_avisa_por_la_propia() -> None:
    # La caché de ficheros no cuenta: servidor/recogida.sh mide solo anon y shmem.
    gb = 1024**3
    assert vigilancia.problemas_de_memoria({"pico_bytes": 1 * gb, "tope_bytes": 5 * gb}) == []
    assert vigilancia.problemas_de_memoria({}) == []
    assert vigilancia.problemas_de_memoria({"pico_bytes": 4 * gb, "tope_bytes": 0}) == []
    [problema] = vigilancia.problemas_de_memoria({"pico_bytes": 4 * gb, "tope_bytes": 5 * gb})
    assert problema["id"] == "memoria_recogida"
    assert "80 %" in problema["frase"]


def test_un_medio_publico_sin_leer_mas_de_3_horas_es_un_problema(tmp_path: Path) -> None:
    # fuentes.json lo deja la recogida (recogida/vigilancia_fuentes.py): LRT es la única fuente
    # de Lituania; una fuente oficial en la misma situación se ve como aviso.
    secretos, datos = preparar(tmp_path, AHORA, AHORA)
    desde = _iso(AHORA - timedelta(hours=4))
    (secretos / "fuentes.json").write_text(
        json.dumps({
            "fecha": _iso(AHORA - timedelta(minutes=30)),
            "medios_publicos": {
                "lrt_en": {"fallos_seguidos": 5, "primer_fallo": desde, "motivo": "código 503"}
            },
            "oficiales": {
                "lgs": {"fallos_seguidos": 5, "primer_fallo": desde, "motivo": "cortada"},
                "mil_lv": {"fallos_seguidos": 1, "primer_fallo": _iso(AHORA), "motivo": "cortada"},
            },
        }),
        encoding="utf-8",
    )  # fmt: skip
    salud, _ = vigilancia.componer(
        AHORA, secretos, datos, tmp_path, Sistema(0, AHORA - timedelta(minutes=10), []),
        lambda: AHORA,
    )  # fmt: skip
    problema = next(p for p in salud["problemas"] if p["id"] == "medios_publicos")
    assert "lrt_en desde el" in problema["frase"] and "código 503" in problema["frase"]
    aviso = next(a for a in salud["avisos"] if a["id"] == "fuentes_oficiales")
    assert "lgs desde el" in aviso["frase"] and "mil_lv" not in aviso["frase"]
