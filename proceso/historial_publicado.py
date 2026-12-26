"""El historial del estado que ya salió en la web nunca pierde un paso.

EODI-2026-01089 (Baia Mare) salió «desmentido» el 15 de diciembre de 2026 y el 16 volvió a
«confirmado»: el desmentido no era tal (el alcalde negaba que hubiera entrado un dron en el país, no
la alerta) y una regla quitó el paso de la ficha. Quien la había visto desmentida no encontraba
rastro. Desde el 26 de diciembre de 2026 un paso erróneo publicado se queda en el historial y el
paso siguiente lo corrige, con su fecha, su motivo y su fuente.

La base guarda solo los pasos que se sostienen (proceso/estados.py, proceso/decidir.py): los
publicados se comparan con ellos al generar la publicación (`con_historial`, llamado por
exportacion/publicar.py) y salen todos. Lo publicado antes es la fila de la ficha en la tabla
`publicado`; lo que se perdió antes de esta regla está, con su motivo, en
configuracion/incidentes_revisados.json («historial_publicado»). El historial de la presencia no lo
necesita: sale de una tabla que solo crece (proceso/cambios_presencia.py)."""

import copy
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from esquema import Documento
from proceso import suceso

MOTIVO = {
    "es": "corrección: el paso anterior no se sostiene en las fuentes de la ficha",
    "en": "correction: the previous step is not supported by the record's sources",
}


def _estados(pasos: list[Documento]) -> list[str]:
    return [str(p["estado"]) for p in pasos]


def contiene(pasos: list[Documento], otros: list[Documento]) -> bool:
    """Si los estados de `otros` están todos en `pasos`, en el mismo orden."""
    quedan = iter(_estados(pasos))
    return all(estado in quedan for estado in _estados(otros))


def unir(publicados: list[Documento], estado: Documento, ahora: datetime) -> list[Documento]:
    """El historial que se publica: los pasos ya publicados, cada uno con lo que la base dice hoy
    de él, y detrás los nuevos. Si el último no es el estado de la ficha, un paso más lo corrige.
    Sin nada perdido, el historial de la base tal cual."""
    actuales: list[Documento] = estado["historial"]
    if not actuales or contiene(actuales, publicados):
        return actuales
    pasos = [copy.deepcopy(p) for p in publicados]
    desde = 0
    nuevos: list[Documento] = []
    for actual in actuales:
        donde = next(
            (
                i for i in range(desde, len(pasos))
                if pasos[i]["estado"] == actual["estado"] and not nuevos
            ),
            None,
        )  # fmt: skip
        if donde is None:
            nuevos.append(actual)
            continue
        # Un paso que corrige a otro conserva su fecha y su motivo.
        if "motivo" not in pasos[donde] or "motivo" in actual:
            pasos[donde] = actual
        desde = donde + 1
    pasos += nuevos
    if pasos[-1]["estado"] != estado["actual"]:
        pasos.append({
            "motivo": MOTIVO,
            **actuales[-1],
            "fecha": {"valor": ahora.strftime("%Y-%m-%dT%H:%MZ"), "precision": "minuto"},
        })  # fmt: skip
    return pasos


def _con_fuente_de_la_ficha(paso: Documento, fuentes: set[str]) -> Documento:
    """El paso sin la fuente que la ficha ya no tiene (hablaba de otro suceso): el estado y la fecha
    se quedan."""
    if paso.get("fuente_id") in fuentes:
        return paso
    return {k: v for k, v in paso.items() if k != "fuente_id"}


def revisados() -> dict[str, list[Documento]]:
    """{ficha: pasos publicados que se perdieron antes de esta regla}."""
    return {
        str(r["incidente"]): r["pasos"] for r in suceso.revisiones().get("historial_publicado", [])
    }


def con_historial(publicos: Iterable[Documento], almacen: Any, ahora: datetime) -> None:
    """Cada ficha que se publica, con todos los pasos del estado que ya salieron (in situ)."""
    filas: dict[str, Documento] = almacen.publicado()
    anteriores = revisados()
    for publico in publicos:
        id_ = str(publico.get("id"))
        estado = publico.get("estado")
        if not isinstance(estado, dict) or not estado.get("historial"):
            continue
        entrada: Documento = filas.get(id_, {}).get("entrada") or {}
        salio = entrada.get("properties", entrada).get("estado", {}).get("historial", [])
        if id_ in anteriores and not contiene(salio, anteriores[id_]):
            salio = anteriores[id_]
        pasos = unir(salio, estado, ahora)
        if pasos is estado["historial"]:
            continue
        fuentes = {str(f["id"]) for f in publico.get("fuentes", [])}
        publico["estado"] = {
            **estado, "historial": [_con_fuente_de_la_ficha(p, fuentes) for p in pasos]
        }  # fmt: skip
