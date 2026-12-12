"""La comprobación «datos-publicados» valida lo que quedará publicado tras el cambio
(herramientas/datos_tras_el_cambio.py): lo de producción con las revisiones a mano del cambio que
aún no se han aplicado. El caso: el PR 507, que corregía el titular publicado de EODI-2026-01057
(«Roskilde Lufthavn», un nombre en otro idioma que la web no enseña), no podía ponerla en verde."""

import importlib.util
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from recogida import publicacion

RAIZ = Path(__file__).resolve().parent.parent


def _herramienta() -> ModuleType:
    ruta = RAIZ / "herramientas" / "datos_tras_el_cambio.py"
    especificacion = importlib.util.spec_from_file_location("datos_tras_el_cambio", ruta)
    assert especificacion is not None and especificacion.loader is not None
    modulo = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(modulo)
    return modulo


def _ficha(id_: str, titulo: str, fuentes: list[str]) -> dict[str, Any]:
    return {
        "id": id_,
        "titulo": {"es": titulo, "en": titulo},
        "presencia_dron": "confirmada",
        "fuentes": [{"id": f, "enlace": f"https://ejemplo.dk/{f}"} for f in fuentes],
        "afirmaciones_publicas": [{"campo": "presencia_dron", "fuente_id": f} for f in fuentes],
    }


def _publicados(carpeta: Path) -> None:
    carpeta.mkdir()
    mapa = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": _ficha("EODI-2026-01057", "Dron en Roskilde Lufthavn",
                                                     ["gdelt-1", "forsvaret_dk-1"])},
            {"type": "Feature", "properties": _ficha("EODI-2026-01058", "Otra", ["gdelt-2"])},
        ],
        "unidos": {},
        "retirados": {},
    }  # fmt: skip
    sin = {"incidentes": [_ficha("EODI-2026-01059", "Sin punto", ["gdelt-3"])]}
    (carpeta / "incidentes.geojson").write_text(json.dumps(mapa), encoding="utf-8")
    (carpeta / "incidentes_sin_ubicacion.json").write_text(json.dumps(sin), encoding="utf-8")


def test_solo_las_revisiones_que_trae_el_cambio() -> None:
    herramienta = _herramienta()
    vieja = {"incidente": "EODI-2026-00821", "titulo": {"es": "a", "en": "a"}}
    nueva = {"incidente": "EODI-2026-01057", "titulo": {"es": "b", "en": "b"}}
    base = {"titulares": [vieja]}
    cambio = {"titulares": [vieja, nueva], "citas": [{"incidente": "x"}]}
    assert herramienta.nuevas(base, cambio)["titulares"] == [nueva]
    assert "citas" not in herramienta.nuevas(base, cambio)


def test_lo_publicado_con_las_revisiones_del_cambio(tmp_path: Path) -> None:
    herramienta = _herramienta()
    carpeta = tmp_path / "pub"
    _publicados(carpeta)
    revisiones = {
        "titulares": [{
            "incidente": "EODI-2026-01057",
            "titulo": {"es": "Posible dron en el aeropuerto de Roskilde",
                       "en": "Possible drone near Roskilde Airport"},
            "presencia": {"valor": "no_confirmada"},
        }],
        "quitar_fuentes": [{"incidente": "EODI-2026-01057", "fuente": "forsvaret_dk-1"}],
        "unir": [{"registros": ["EODI-2026-01057", "EODI-2026-01058"],
                  "conserva": "EODI-2026-01057"}],
        "retirar": [{"incidente": "EODI-2026-01059", "motivo": {"es": "no", "en": "no"}}],
        "datos": [],
    }  # fmt: skip
    hecho = herramienta.aplicar(carpeta, revisiones, "2026-12-02T08:26:19Z")
    assert len(hecho) == 4
    mapa = json.loads((carpeta / "incidentes.geojson").read_text(encoding="utf-8"))
    sin = json.loads((carpeta / "incidentes_sin_ubicacion.json").read_text(encoding="utf-8"))
    [ficha] = [f["properties"] for f in mapa["features"]]
    assert ficha["titulo"]["es"] == "Posible dron en el aeropuerto de Roskilde"
    assert ficha["presencia_dron"] == "no_confirmada"
    assert [f["id"] for f in ficha["fuentes"]] == ["gdelt-1"]
    assert [a["fuente_id"] for a in ficha["afirmaciones_publicas"]] == ["gdelt-1"]
    assert mapa["unidos"] == {"EODI-2026-01058": "EODI-2026-01057"}
    assert mapa["retirados"]["EODI-2026-01059"]["fecha"] == "2026-12-02T08:26Z"
    assert sin["incidentes"] == []


def test_una_revision_de_una_ficha_que_no_se_publica_no_cambia_nada(tmp_path: Path) -> None:
    herramienta = _herramienta()
    carpeta = tmp_path / "pub"
    _publicados(carpeta)
    revisiones = {"titulares": [{"incidente": "EODI-2026-09999", "titulo": {"es": "x", "en": "x"}}]}
    assert herramienta.aplicar(carpeta, revisiones, "2026-12-02T08:26:19Z") == []


def test_el_manifiesto_dice_con_que_commit_se_generaron_los_datos(tmp_path: Path) -> None:
    carpeta = tmp_path / "pub"
    carpeta.mkdir()
    (carpeta / "prevision.json").write_text("{}", encoding="utf-8")
    ahora = datetime(2026, 12, 2, 9, 17, tzinfo=UTC)
    assert "codigo" not in publicacion.manifiesto(carpeta, ahora)
    assert publicacion.manifiesto(carpeta, ahora, "a" * 40)["codigo"] == "a" * 40
    git = subprocess.run(["git", "-C", str(RAIZ), "rev-parse", "HEAD"], capture_output=True,
                         text=True, check=False).stdout.strip()  # fmt: skip
    assert publicacion.codigo_actual() == (git or None)
    assert publicacion.codigo_actual(tmp_path) is None


def test_sin_commit_valido_parte_de_donde_la_rama_sale_de_main(
    tmp_path: Path, monkeypatch: Any
) -> None:
    herramienta = _herramienta()
    carpeta = tmp_path / "pub"
    _publicados(carpeta)
    usados: list[str] = []
    monkeypatch.setattr(herramienta, "desde_main", lambda: "b" * 40)

    def configuracion_en(commit: str) -> dict[str, Any]:
        usados.append(commit)
        return {}

    monkeypatch.setattr(herramienta, "configuracion_en", configuracion_en)
    monkeypatch.setattr(
        herramienta, "_leer", lambda r: {} if r.name != "incidentes.geojson" else None
    )
    monkeypatch.setattr(herramienta, "aplicar", lambda *a: [])
    # El primer push de una rama nueva trae `before` todo ceros.
    assert herramienta.principal(["--carpeta", str(carpeta), "--base", "0" * 40]) == 0
    assert herramienta.principal(["--carpeta", str(carpeta), "--base", "c" * 40]) == 0
    assert usados == ["b" * 40, "c" * 40]


def test_el_motivo_revisado_de_unos_distintos_llega_a_la_nota_publicada(tmp_path: Path) -> None:
    """EODI-2026-00263/00509 (12/12/2026): el motivo corregido de «distintos» («distrito de
    Anenii Noi» en vez de «raionul») no llegaba a la nota que la comprobación validaba."""
    herramienta = _herramienta()
    carpeta = tmp_path / "pub"
    _publicados(carpeta)
    mapa = json.loads((carpeta / "incidentes.geojson").read_text(encoding="utf-8"))
    vieja = {"es": "en el raionul Anenii Noi", "en": "in Anenii Noi district"}
    a, b = (f["properties"] for f in mapa["features"])
    a["relacionados"] = [{"id": b["id"], "separado_de": a["id"], "nota": vieja}]
    b["relacionados"] = [{"id": a["id"], "separado_de": a["id"], "nota": vieja}]
    (carpeta / "incidentes.geojson").write_text(json.dumps(mapa), encoding="utf-8")
    nueva = {"es": "en el distrito de Anenii Noi", "en": "in Anenii Noi district"}
    revisiones = {"distintos": [{
        "incidentes": [a["id"], b["id"]], "separado_de": a["id"], "motivo": nueva,
    }]}  # fmt: skip
    hecho = herramienta.aplicar(carpeta, revisiones, "2026-12-12T10:00:00Z")
    assert len(hecho) == 2
    mapa = json.loads((carpeta / "incidentes.geojson").read_text(encoding="utf-8"))
    for ficha in mapa["features"]:
        assert ficha["properties"]["relacionados"][0]["nota"] == nueva
    # Otra pareja no se toca.
    assert herramienta.aplicar(carpeta, {"distintos": [{
        "incidentes": ["EODI-2026-00001", "EODI-2026-00002"], "separado_de": "EODI-2026-00001",
        "motivo": {"es": "otro", "en": "other"},
    }]}, "2026-12-12T10:00:00Z") == []  # fmt: skip
