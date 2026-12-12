"""Los datos que quedarán publicados tras un cambio, para la comprobación «datos-publicados» de la
integración continua.

Hasta el 2 de diciembre de 2026 esa comprobación validaba lo que ya estaba en producción con las
reglas del cambio. Un PR que corrige una ficha publicada con una revisión a mano
(configuracion/incidentes_revisados.json) no cambia lo publicado hasta que se fusiona y la
recogida siguiente lo aplica, así que el PR que la arreglaba fallaba siempre (el PR 507, con el
titular de EODI-2026-01057, se fusionó en rojo).

Ahora la comprobación parte de lo publicado y le aplica las revisiones a mano que el cambio trae y
que aún no están en producción: las de la configuración del cambio que no están en la del commit
que generó lo publicado (`codigo` del manifiesto que sube recogida/publicacion.py; si un manifiesto
antiguo no lo trae, el commit que se le pasa con --base, y si tampoco vale, el punto en que la
rama sale de main). Se aplica lo que se puede aplicar a los
ficheros publicados sin la base de datos:

- «titulares»: el titular en español y en inglés y, si la revisión la trae, la presencia del dron;
- «datos» del titular (`campo` «titulo»);
- «quitar_fuentes»: la fuente y las afirmaciones públicas que la citan;
- «unir»: las fichas que no se conservan pasan a redirigir a la que queda (`unidos`);
- «retirar»: la ficha sale de lo publicado (`retirados`, con su motivo);
- «distintos» y «separar»: el motivo nuevo, en la nota de los sucesos relacionados que ya están
  publicados (desde el 12 de diciembre de 2026: los motivos de EODI-2026-00261 y 00263/00509 se
  corrigieron y la comprobación seguía viendo los de producción).

Lo demás (citas, lugares, separaciones…) depende de la recogida y no se simula: si la ficha que
corrige seguía mal, la comprobación sigue en rojo, y el cambio se prueba con el ensayo en el
servidor. Todas las fichas que el cambio no toca se validan como antes, tal como están en
producción: no se pierde nada de lo que se vigilaba.

Uso: python herramientas/datos_tras_el_cambio.py --carpeta <datos bajados> [--base <commit>]
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent
REVISADOS = "configuracion/incidentes_revisados.json"
MAPA = "incidentes.geojson"
SIN_UBICACION = "incidentes_sin_ubicacion.json"
MANIFIESTO = "manifiesto.json"
SECCIONES = ("titulares", "datos", "quitar_fuentes", "unir", "retirar", "distintos", "separar")

Documento = dict[str, Any]


def nuevas(base: Documento, cambio: Documento) -> dict[str, list[Documento]]:
    """Las revisiones del cambio que no están, igual, en la configuración de la base."""
    return {s: [e for e in cambio.get(s, []) if e not in base.get(s, [])] for s in SECCIONES}


def _leer(ruta: Path) -> Any:
    return json.loads(ruta.read_text(encoding="utf-8"))


def _escribir(ruta: Path, datos: Any) -> None:
    ruta.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8", newline="\n")


def aplicar(carpeta: Path, revisiones: dict[str, list[Documento]], generado: str) -> list[str]:
    """Aplica las revisiones a los ficheros de `carpeta` (los sobrescribe) y dice qué hizo."""
    mapa = _leer(carpeta / MAPA)
    sin = _leer(carpeta / SIN_UBICACION)
    fichas: dict[str, Documento] = {
        f["properties"]["id"]: f["properties"] for f in mapa["features"]
    }
    fichas.update({i["id"]: i for i in sin["incidentes"]})
    hecho: list[str] = []
    for revision in revisiones.get("titulares", []):
        ficha = fichas.get(str(revision.get("incidente")))
        if ficha is None:
            continue
        ficha["titulo"] = dict(revision["titulo"])
        if isinstance(revision.get("presencia"), dict):
            ficha["presencia_dron"] = revision["presencia"]["valor"]
        hecho.append(f"{ficha['id']}: titular revisado")
    for revision in revisiones.get("datos", []):
        ficha = fichas.get(str(revision.get("incidente")))
        if ficha is None or revision.get("campo") != "titulo":
            continue
        ficha["titulo"] = dict(revision["valor"])
        hecho.append(f"{ficha['id']}: titular revisado (datos)")
    for revision in revisiones.get("quitar_fuentes", []):
        ficha = fichas.get(str(revision.get("incidente")))
        if ficha is None:
            continue
        fuente = str(revision["fuente"])
        antes = len(ficha.get("fuentes", []))
        ficha["fuentes"] = [f for f in ficha.get("fuentes", []) if f.get("id") != fuente]
        ficha["afirmaciones_publicas"] = [
            a for a in ficha.get("afirmaciones_publicas", []) if a.get("fuente_id") != fuente
        ]
        if len(ficha["fuentes"]) != antes:
            hecho.append(f"{ficha['id']}: sin la fuente {fuente}")
    for seccion in ("distintos", "separar"):
        for revision in revisiones.get(seccion, []):
            motivo = revision.get("motivo") or {}
            if not (motivo.get("es") and motivo.get("en")):
                continue
            pareja = set(revision.get("incidentes") or [])
            for ficha in fichas.values():
                for relacionado in ficha.get("relacionados") or []:
                    if seccion == "distintos":
                        suyo = ficha["id"] in pareja and relacionado.get("id") in pareja
                    else:
                        suyo = relacionado.get("separado_de") == revision.get("incidente")
                    nota = {"es": motivo["es"], "en": motivo["en"]}
                    if suyo and relacionado.get("nota") != nota:
                        relacionado["nota"] = nota
                        hecho.append(f"{ficha['id']}: nota de {relacionado['id']} revisada")
    fuera: dict[str, str] = {}
    for revision in revisiones.get("unir", []):
        conserva = str(revision.get("conserva") or "")
        for id_ in revision.get("registros", []):
            if id_ != conserva and id_ in fichas:
                mapa.setdefault("unidos", {})[id_] = conserva
                fuera[id_] = f"unida en {conserva}"
    for revision in revisiones.get("retirar", []):
        id_ = str(revision.get("incidente"))
        if id_ in fichas:
            mapa.setdefault("retirados", {})[id_] = {
                "fecha": generado[:16] + "Z",
                "motivo": revision["motivo"],
            }
            fuera[id_] = "retirada"
    if fuera:
        mapa["features"] = [f for f in mapa["features"] if f["properties"]["id"] not in fuera]
        sin["incidentes"] = [i for i in sin["incidentes"] if i["id"] not in fuera]
        hecho += [f"{id_}: {que}" for id_, que in sorted(fuera.items())]
    _escribir(carpeta / MAPA, mapa)
    _escribir(carpeta / SIN_UBICACION, sin)
    return hecho


def configuracion_en(commit: str) -> Documento:
    """incidentes_revisados.json tal como estaba en `commit` (lo baja si el clon no lo tiene)."""
    orden = ["git", "-C", str(RAIZ), "show", f"{commit}:{REVISADOS}"]
    salida = subprocess.run(orden, capture_output=True, text=True, encoding="utf-8", check=False)
    if salida.returncode != 0:
        subprocess.run(
            ["git", "-C", str(RAIZ), "fetch", "--quiet", "--depth=1", "origin", commit],
            check=False,
        )  # fmt: skip
        salida = subprocess.run(orden, capture_output=True, text=True, encoding="utf-8", check=True)
    datos: Documento = json.loads(salida.stdout)
    return datos


def desde_main() -> str:
    """El commit en que la rama sale de main (el primer push de una rama nueva no trae el anterior:
    `github.event.before` es todo ceros)."""
    salida = subprocess.run(
        ["git", "-C", str(RAIZ), "merge-base", "HEAD", "origin/main"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    return salida.stdout.strip() if salida.returncode == 0 else ""


def principal(argumentos: list[str] | None = None) -> int:
    opciones = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    opciones.add_argument("--carpeta", type=Path, required=True)
    opciones.add_argument(
        "--base", default="", help="commit de lo publicado si el manifiesto no lo dice"
    )
    args = opciones.parse_args(argumentos)
    manifiesto = _leer(args.carpeta / MANIFIESTO) if (args.carpeta / MANIFIESTO).exists() else {}
    base = str(manifiesto.get("codigo") or "")
    if not base and args.base.strip("0"):
        base = args.base
    if not base:
        base = desde_main()
    if not base:
        print("sin commit de lo publicado: se validan los datos tal como están en producción")
        return 0
    revisiones = nuevas(configuracion_en(base), _leer(RAIZ / REVISADOS))
    hecho = aplicar(args.carpeta, revisiones, str(manifiesto.get("generado") or ""))
    print(f"lo publicado (código {base[:12]}) con las revisiones del cambio que aún no están en "
          f"producción: {len(hecho)}")  # fmt: skip
    for linea in hecho:
        print(f"  {linea}")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
