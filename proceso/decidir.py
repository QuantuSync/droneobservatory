"""Un solo sitio decide los datos de un incidente: el estado, la presencia del dron, el tipo, la
instalación afectada (objetivo), el lugar, el día de inicio, el número de drones, el titular (en
español y en inglés) y, con ellos, la cabecera de la ficha.

Los demás pasos de la recogida (el extractor, las declaraciones oficiales, la competencia entre
autoridades, las rectificaciones, el control de las fichas, las fusiones y las revisiones a mano de
configuracion/incidentes_revisados.json) aportan pruebas: fuentes con su frase, pasos del historial
del estado con su fuente, afirmaciones y pasos de `presencia_historial`. `decidir_estado` y
`decidir_presencia` calculan el valor a partir de esas pruebas con el método
(docs/rectificaciones.md, docs/control_fichas.md) y devuelven también qué fuente y qué regla lo
deciden; `decidir_datos` decide los demás datos con las reglas de docs/control_fichas.md
(«Criterios de cada dato») y las revisiones a mano de esos datos, cada una con su cita
(configuracion/incidentes_revisados.json, «datos»). `aplicar` deja el incidente con esos valores;
lo llama `Almacen.guardar_incidente` cada vez que se guarda, así que lo que escriba otro paso
antes no es lo que queda.
"""

import copy
import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from esquema import Documento
from proceso import (
    atribucion,
    competencia,
    declaraciones,
    incidentes,
    negacion,
    rectificaciones,
    titulares,
)
from proceso.estados import Estado
from proceso.noticias import normalizar

CONFIGURACION = Path(__file__).resolve().parent.parent / "configuracion"
# Los datos que una revisión a mano puede fijar, con su cita («datos»).
CAMPOS_REVISABLES = (
    "objetivo", "lugar", "inicio", "drones", "modelo", "cierre", "danos", "titulo", "zona", "tipo",
)  # fmt: skip
# Los tipos que fija una revisión del tipo: la interrupción sale del cierre revisado («cierre»).
TIPOS_REVISABLES = ("incursion", "sobrevuelo")
# Una cárcel es una instalación de categoría «otra» (docs/control_fichas.md).
_CARCEL = re.compile(
    r"\b(?:centro penitenciario|prisi[oó]n|c[aá]rcel|prison|penitenciar|zak[lł]ad karny|"
    r"wi[eę]zienie|justizvollzugsanstalt|jva|f[aä]ngelse|vankila|v[aä]ngelse|gevangenis)",
    re.IGNORECASE,
)

# Las fuentes de una revisión a mano (configuracion/incidentes_revisados.json): mandan.
REVISADA = "revisada-"

# Las fichas fundidas en otra ({absorbida: la que queda}), que fija el almacén al abrirse y al
# guardar (almacen/base.Almacen): las revisiones a mano van por el número de la ficha, y las de
# una ficha fundida pasan a la que queda. Hasta el 7 de noviembre de 2026 se perdían: EODI-2026-
# 00746, con 1 dron y sin modelo revisados con cita, quedó dentro de 00760 el 6 de noviembre y la
# web enseñó 2 drones y un Gerán.
_FUNDIDO_EN: dict[str, str] = {}


def fijar_fusiones(fundido_en: dict[str, str]) -> None:
    """El almacén abierto da sus fusiones vigentes (el mismo diccionario, que mantiene al día)."""
    global _FUNDIDO_EN
    _FUNDIDO_EN = fundido_en


# Las fuentes de una ficha en que el control de las fichas lee que no se encontró el dron o que se
# desmiente (`negadas`), que fija el almacén al abrirse (almacen/base.Almacen._negadas_por_el_
# control): la validación las mira igual que `decidir_presencia` (`autoridad_que_atribuye`).
_NEGADAS: Callable[[str], set[str]] = lambda _id: set()  # noqa: E731


def fijar_negadas(negadas: Callable[[str], set[str]]) -> None:
    """El almacén abierto da sus negadas por ficha (una función: las lee al pedirlas)."""
    global _NEGADAS
    _NEGADAS = negadas


def negadas_de(id_: str) -> frozenset[str]:
    """Las negadas de la ficha según el almacén abierto; sin almacén (o ya cerrado), ninguna."""
    try:
        return frozenset(_NEGADAS(id_))
    except sqlite3.ProgrammingError:
        return frozenset()


def ficha_que_queda(id_: str) -> str:
    """La ficha en la que acaba fundida `id_` (la misma si no lo está)."""
    vistos = {id_}
    while (siguiente := _FUNDIDO_EN.get(id_)) is not None and siguiente not in vistos:
        vistos.add(siguiente)
        id_ = siguiente
    return id_


def fundida_por_error(id_: str, queda: str) -> bool:
    """Una revisión da `id_` y la ficha en la que está fundida por sucesos distintos
    («distintos»): esa unión se deshace en la misma pasada, y lo revisado de `id_` no es de la que
    queda. El 26 de diciembre de 2026, en el ensayo, la hora revisada de EODI-2026-01154 (la alerta
    del día 23) pasó a EODI-2026-01093 (los drones del día 18), en la que estaba fundida."""
    from proceso import suceso

    return id_ != queda and frozenset((id_, queda)) in suceso.pares_distintos()


def fundidas_en(id_: str) -> list[str]:
    """Las fichas fundidas en `id_`, también las fundidas en ellas, por orden de número; sin las
    que una revisión da por otro suceso (`fundida_por_error`)."""
    return sorted(
        a
        for a in _FUNDIDO_EN
        if a != id_ and ficha_que_queda(a) == id_ and not fundida_por_error(a, id_)
    )


def _con_las_fundidas[V](indice: dict[str, V]) -> dict[str, V]:
    """El índice por número de ficha con lo de cada ficha fundida también en la que queda, si la
    que queda no tiene lo suyo."""
    if not _FUNDIDO_EN:
        return indice
    resultado = dict(indice)
    for id_ in sorted(indice):
        if id_ in _FUNDIDO_EN and not fundida_por_error(id_, ficha_que_queda(id_)):
            resultado.setdefault(ficha_que_queda(id_), indice[id_])
    return resultado


@dataclass(frozen=True)
class Decision:
    valor: str
    fuente_id: str | None
    regla: str


def _historial_vigente(incidente: Documento) -> Documento:
    """El incidente con el desmentido que no vale ya corregido (proceso/competencia.py): una frase
    que no niega nada o una autoridad que cede frente a otra competente que lo confirmó. Tampoco
    vale el desmentido que solo niega el dron o su hallazgo («n'avaient permis de retrouver aucun
    drone», EODI-2025-00357) o lo explica por otra causa (una bandada de pájaros, EODI-2026-00007):
    el suceso, el aviso, ocurrió; lo que se rectifica es la presencia. Ni el de una frase
    provisional o de quien no es la autoridad competente ni gestiona la instalación afectada
    (proceso/negacion.py; EODI-2026-01089, el alcalde de Baia Mare): con una autoridad que cuenta
    el suceso, `competencia.corregir_desmentido` lo deja confirmado con su paso y su motivo; sin
    ella, el suceso vuelve al estado de antes del desmentido."""
    corregido = competencia.corregir_desmentido(incidente)
    resultado = corregido[0] if corregido else incidente
    historial = resultado["estado"]["historial"]
    if len(historial) > 1 and historial[-1]["estado"] == Estado.DESMENTIDO:
        from proceso import presencia

        fuentes = {f["id"]: f for f in resultado.get("fuentes", [])}
        frase = str((fuentes.get(historial[-1].get("fuente_id") or "") or {}).get("frase_origen"))
        if (
            presencia.dice_no_hallado(frase)
            or presencia.otra_causa(resultado)
            or negacion.desmentido_sin_base(resultado) is not None
        ):
            resultado = copy.deepcopy(resultado)
            resultado["estado"]["historial"] = historial[:-1]
            resultado["estado"]["actual"] = historial[-2]["estado"]
            resultado.get("control", {}).pop("motivo_desmentido", None)
    return resultado


def _autoridad_que_lo_cuenta(incidente: Documento) -> Documento | None:
    """La primera autoridad u operador oficial que cuenta lo ocurrido (el portavoz del aeropuerto,
    el control aéreo, la policía o el ministerio), aunque diga que no encontró el dron o que era
    otra cosa: el suceso queda confirmado (docs/control_fichas.md, «estado»). No la que solo lo
    investiga o recibe el aviso, ni la de un artículo que dice que no está confirmado oficialmente
    (declaraciones.reconoce, EODI-2026-00937)."""
    autoridades = [
        f for f in incidente.get("fuentes", [])
        if str(f.get("frase_origen") or "").strip() and declaraciones.reconoce(f, incidente)
    ]  # fmt: skip
    return min(autoridades, key=lambda f: (f["fecha"]["valor"], f["id"]), default=None)


def decidir_estado(incidente: Documento) -> Decision:
    """El estado es el último paso de su historial (cada paso lo da una fuente: la noticia, la
    declaración de una autoridad, la revisión a mano o la rectificación del control), salvo un
    desmentido que no vale; y «confirmado» si sigue «notificado» y una autoridad cuenta lo
    ocurrido."""
    vigente = _historial_vigente(incidente)
    historial = vigente["estado"]["historial"]
    if not historial:
        return Decision(str(incidente["estado"]["actual"]), None, "sin_historial")
    ultimo = historial[-1]
    # Un paso que retira la confirmación con su motivo (una revisión a mano o el control de las
    # fichas) manda: la regla no la vuelve a confirmar.
    if (
        ultimo["estado"] == Estado.NOTIFICADO
        and not ultimo.get("motivo")
        and (cuenta := _autoridad_que_lo_cuenta(vigente))
    ):
        return Decision(Estado.CONFIRMADO.value, str(cuenta["id"]), "autoridad_lo_cuenta")
    regla = "competencia" if historial is not incidente["estado"]["historial"] else "historial"
    return Decision(str(ultimo["estado"]), ultimo.get("fuente_id"), regla)


def _afirmada(incidente: Documento, fuente_id: str) -> str | None:
    for afirmacion in incidente.get("afirmaciones", []):
        if afirmacion.get("campo") == "presencia_dron" and afirmacion.get("fuente_id") == fuente_id:
            return str(afirmacion["valor"])
    return None


def _revisadas() -> dict[str, str]:
    """La presencia revisada a mano de cada incidente, también la de las fichas fundidas en él."""
    return _con_las_fundidas(_revisadas_propias())


@cache
def _revisadas_propias() -> dict[str, str]:
    """La presencia revisada a mano de cada incidente, con su cita (configuracion/
    incidentes_revisados.json, «titulares»)."""
    from proceso import presencia

    datos = json.loads(presencia.REVISADOS.read_text(encoding="utf-8"))
    return {
        str(t["incidente"]): str(t["presencia"]["valor"])
        for t in datos.get("titulares", [])
        if isinstance(t.get("presencia"), dict) and t["presencia"].get("valor")
    }


@cache
def _citas_de_presencia_propias() -> dict[str, Documento]:
    """{incidente: {valor, cita, enlace}} de las presencias revisadas a mano («titulares»)."""
    from proceso import presencia

    datos = json.loads(presencia.REVISADOS.read_text(encoding="utf-8"))
    return {
        str(t["incidente"]): dict(t["presencia"])
        for t in datos.get("titulares", [])
        if isinstance(t.get("presencia"), dict) and t["presencia"].get("valor")
    }


def presencia_revisada_con_cita(id_: str) -> Documento | None:
    """La presencia revisada a mano de la ficha (o de una fundida en ella) con la cita y el enlace
    de la fuente que la dice: lo que cita el paso del historial público de la presencia
    (proceso/cambios_presencia.py)."""
    return _con_las_fundidas(_citas_de_presencia_propias()).get(id_)


def revisiones(incidente: Documento) -> dict[str, Documento]:
    """{dato: revisión} a mano de la ficha (incidentes_revisados.json, «datos»)."""
    return _revisiones(incidente)


def _inicios_revisados() -> frozenset[str]:
    """Los incidentes con el inicio revisado a mano, también por una ficha fundida en ellos."""
    propios = _inicios_revisados_propios()
    return propios | {
        ficha_que_queda(i)
        for i in propios
        if i in _FUNDIDO_EN and not fundida_por_error(i, ficha_que_queda(i))
    }


@cache
def _inicios_revisados_propios() -> frozenset[str]:
    """Los incidentes con el inicio revisado a mano («titulares.inicio» o «datos», «inicio»), sea
    cual sea la fuente de su cita (una noticia, una revisada-…)."""
    from proceso import presencia

    datos = json.loads(presencia.REVISADOS.read_text(encoding="utf-8"))
    ids = {
        str(t["incidente"]) for t in datos.get("titulares", []) if isinstance(t.get("inicio"), dict)
    }
    ids |= {str(r["incidente"]) for r in datos.get("datos", []) if r.get("campo") == "inicio"}
    return frozenset(ids)


def inicio_revisado(incidente: Documento) -> bool:
    """El inicio de la ficha está revisado a mano: ninguna regla lo pisa (lo reconoce por el
    identificador de la ficha, no por la fuente: el de EODI-2025-00154 cita una noticia)."""
    return str(incidente.get("id")) in _inicios_revisados()


def presencias_revisadas() -> dict[str, str]:
    """{incidente: presencia} revisada a mano con su cita: manda también en la validación."""
    return _revisadas()


def _abierta(incidente: Documento, negadas: frozenset[str]) -> bool:
    """Lo que deja abierta la presencia aunque una autoridad la atribuya a un dron (las mismas
    condiciones que proceso/presencia.pendientes): un desmentido,
    una fuente que cuenta que no se encontró el dron sin pruebas físicas, o una fuente
    en que el control de las fichas lee que no se encontró o que se desmiente."""
    from proceso import presencia

    if incidente["estado"]["actual"] == Estado.DESMENTIDO:
        return True
    if presencia.no_hallado(incidente) is not None and not (
        presencia.pruebas_fisicas_confirmadas(incidente)
    ):
        return True
    return bool(negadas & {str(f["id"]) for f in incidente.get("fuentes", [])})


def autoridad_que_atribuye(
    incidente: Documento, negadas: frozenset[str] | None = None
) -> Documento | None:
    """La regla única de «una autoridad atribuye el suceso a un dron, así que el dron está
    confirmado»: la fuente oficial que llevó el suceso a confirmado o atribuido y afirma el dron
    con su frase, en cualquier lengua (`declaraciones.afirma_el_dron`: la frase en otra lengua, con
    su traducción inglesa) y sin dejarlo abierto, ni ella ni la noticia que la cita. None si no la
    hay o si algo que la regla respeta manda sobre ella: la presencia revisada a mano, una
    rectificación, el documento oficial que dice la presencia, la autoridad que dice que los
    drones eran suyos o estaban autorizados (`DRONES_PROPIOS`) y lo que la deja abierta
    (`_abierta`: un desmentido, una fuente que cuenta que no se encontró el dron, las `negadas`).

    La usan los tres que juzgan la presencia, para que nunca juzguen distinto: la validación
    (validaciones.errores_presencia: con ella, la presencia no puede quedar «no confirmada»), la
    regla (`decidir_presencia` la confirma: esta fuente es una de las que la regla 5 acepta) y el
    cerrojo (proceso/protegido.py: deja pasar la presencia confirmada con esta frase, y si retiene
    la presencia retiene también el estado). El 28/11/2026 el cerrojo retuvo «no confirmada» en
    EODI-2026-01037 (Crocmaz) mientras la validación la exigía confirmada, y la escritura entera se
    rechazó."""
    from proceso.validaciones import _dict

    estado = _dict(incidente.get("estado"))
    if estado.get("actual") not in (Estado.CONFIRMADO, Estado.ATRIBUIDO):
        return None
    if incidente.get("id") in presencias_revisadas():
        return None
    # La rectificación decide la presencia (`decidir_presencia`, regla 1): si dice otra cosa que
    # «confirmada», manda sobre la autoridad que lo atribuía.
    pasos = rectificaciones.pasos_de_valor(incidente)
    if pasos and pasos[-1].get("valor") != "confirmada":
        return None
    fuentes = [f for f in incidente.get("fuentes", []) if isinstance(f, dict)]
    if any(
        f.get("documento_oficial") and "presencia_dron" in f.get("campos_respaldados", [])
        for f in fuentes
    ):
        return None
    # La autoridad que dice que los drones eran suyos o estaban autorizados manda sobre la que lo
    # atribuye (`decidir_presencia`, regla 4): EODI-2026-01080 tiene la frase del hallazgo y la
    # del dron polaco «wykorzystywany podczas ćwiczeń».
    if any(declaraciones.de_autoridad(f) and declaraciones.propios_de(f) for f in fuentes):
        return None
    # Las fuentes oficiales que llevaron el suceso a confirmado o atribuido.
    confirmantes = {
        p.get("fuente_id")
        for p in estado.get("historial", [])
        if isinstance(p, dict) and p.get("estado") in (Estado.CONFIRMADO, Estado.ATRIBUIDO)
    }
    # La frase de la noticia que cita a la autoridad también puede dejarlo abierto.
    contexto = {
        f.get("enlace"): str(f.get("frase_origen", ""))
        for f in fuentes
        if not f.get("es_autoridad")
    }
    for fuente in fuentes:
        if (
            fuente.get("id") in confirmantes
            and declaraciones.de_autoridad(fuente)
            and declaraciones.afirma_el_dron(fuente)
            and not declaraciones.abierto(contexto.get(fuente.get("enlace"), ""))
        ):
            if negadas is None:
                negadas = negadas_de(str(incidente.get("id")))
            return None if _abierta(incidente, negadas) else fuente
    return None


def decidir_presencia(
    incidente: Documento, negadas: frozenset[str] = frozenset(), confirmada: bool = False
) -> Decision:
    """La presencia del dron por orden de prioridad:

    1. rectificación: el último paso de `presencia_historial` (una autoridad lo rectificó; lo
       decide el experto o una revisión a mano con su cita);
    2. revisión a mano: la cita revisada de configuracion/incidentes_revisados.json, que entra como
       una fuente más con su afirmación;
    3. documento oficial: la autoridad lo dice en su propio documento;
    4. descartada: una fuente afirma que era otra cosa (la autoridad, o la noticia que cuenta lo
       que concluyó), o una autoridad dice que los drones eran suyos o estaban autorizados
       (`DRONES_PROPIOS`, declaraciones.drones_propios). Solo si lo dice la autoridad competente
       o quien gestiona la instalación afectada, y no con una frase provisional
       (`negacion.quien_descarta`): la decisión cita la fuente de esa autoridad;
    5. una autoridad lo atribuye a un dron (salvo lo que la deja abierta, `_abierta`; `negadas`
       son las fuentes en que el control de las fichas lee que no se encontró el dron), o
       pruebas físicas con el suceso confirmado: confirmada;
    6. si no, no confirmada (lo dejan abierto o solo lo cuentan la prensa o los testigos).

    Y en todos los casos, confirmada solo con el suceso confirmado: la autoridad que afirma el
    dron reconoce también el suceso. Una presencia confirmada con el suceso «notificado» es no
    confirmada (EODI-2025-00278: la revisión a mano confirmaba el dron con la frase del periódico y
    el estado seguía «notificado»; la cita de la policía que lo cuenta confirma los dos).
    """
    decision = _presencia_por_sus_pruebas(incidente, negadas, confirmada)
    if decision.valor == "confirmada" and incidente["estado"]["actual"] not in (
        incidentes.CONFIRMADOS
    ):
        return Decision("no_confirmada", decision.fuente_id, SIN_SUCESO_CONFIRMADO)
    return decision


# La regla de `decidir_presencia` cuando la presencia sería confirmada sin el suceso confirmado.
SIN_SUCESO_CONFIRMADO = "sin_suceso_confirmado"
# La de la frase de autoridad en otra lengua que aún no tiene traducción inglesa.
ESPERA_TRADUCCION = "espera_traduccion"
# La de la autoridad que dice que los drones eran suyos o estaban autorizados.
DRONES_PROPIOS = "drones_propios"
# La de la autoridad competente que dice que era otra cosa (un globo, un avión, unas aves).
DESCARTADA = "descartada"


def _presencia_por_sus_pruebas(
    incidente: Documento, negadas: frozenset[str], confirmada: bool
) -> Decision:
    """`decidir_presencia` sin mirar el estado."""
    pasos = rectificaciones.pasos_de_valor(incidente)
    if pasos:
        return Decision(str(pasos[-1]["valor"]), pasos[-1].get("fuente_id"), "rectificacion")
    fuentes = incidente.get("fuentes", [])
    # La presencia revisada a mano manda sobre lo que afirma una cita revisada: la cita del MApN
    # en EODI-2025-00378 confirma la alerta, y la revisión dice que el dron no entró en Rumanía.
    if incidente["id"] in _revisadas():
        return Decision(_revisadas()[incidente["id"]], REVISADA + "titular", "revision")
    for afirmacion in incidente.get("afirmaciones", []):
        if afirmacion.get("campo") == "presencia_dron" and str(
            afirmacion.get("fuente_id", "")
        ).startswith(REVISADA):
            return Decision(str(afirmacion["valor"]), str(afirmacion["fuente_id"]), "revision")
    for fuente in fuentes:
        if fuente.get("documento_oficial") and "presencia_dron" in fuente.get(
            "campos_respaldados", []
        ):
            valor = _afirmada(incidente, str(fuente["id"]))
            if valor is not None:
                return Decision(valor, str(fuente["id"]), "documento_oficial")
    for afirmacion in incidente.get("afirmaciones", []):
        # La autoridad dice que era otra cosa, en su declaración o en la noticia que la cuenta.
        if afirmacion.get("campo") == "presencia_dron" and afirmacion.get("valor") == (
            rectificaciones.DESCARTADA
        ):
            # Solo descarta la autoridad competente (o quien gestiona la instalación) y sin
            # frase provisional: EODI-2026-01089, el alcalde de Baia Mare frente al Ministerio
            # de Defensa, que dijo qué era el objeto.
            quien = negacion.quien_descarta(incidente, str(afirmacion.get("fuente_id")))
            if quien is not None:
                return Decision(rectificaciones.DESCARTADA, str(quien["id"]), DESCARTADA)
    for fuente in fuentes:
        # La autoridad dice que los drones eran suyos o estaban autorizados (un entrenamiento,
        # unas pruebas, un permiso): no hubo suceso de dron. EODI-2026-01062 (Lillehammer) salió
        # confirmada por «politiet holder på med dronetrening».
        if declaraciones.de_autoridad(fuente) and declaraciones.propios_de(fuente):
            return Decision(rectificaciones.DESCARTADA, str(fuente["id"]), DRONES_PROPIOS)
    # Lo que la deja abierta impide confirmarla de nuevo, pero no baja la que ya estaba confirmada
    # (`confirmada`, lo guardado): eso lo hacen las rectificaciones y el criterio de presencia.
    for fuente in fuentes if confirmada or not _abierta(incidente, negadas) else []:
        # Una autoridad lo atribuye a un dron sin dejarlo abierto, en cualquier lengua: la frase
        # en otra lengua, también en su traducción inglesa (declaraciones.afirma_el_dron).
        if declaraciones.de_autoridad(fuente) and declaraciones.afirma_el_dron(fuente):
            return Decision("confirmada", str(fuente["id"]), "autoridad_atribuye")
    fisicas = set((incidente.get("pruebas") or {}).get("evidencia", [])) & (
        incidentes.PRUEBAS_FISICAS
    )
    if fisicas and incidente["estado"]["actual"] in incidentes.CONFIRMADOS:
        return Decision("confirmada", None, "pruebas_fisicas")
    # La frase en otra lengua que lo afirmaría espera a su traducción inglesa: el control de las
    # fichas la pide y, con ella, vuelve a decidir (control_fichas.subida_con_su_traduccion).
    for fuente in fuentes if confirmada or not _abierta(incidente, negadas) else []:
        if declaraciones.de_autoridad(fuente) and declaraciones.espera_traduccion(fuente):
            return Decision("no_confirmada", str(fuente["id"]), ESPERA_TRADUCCION)
    return Decision("no_confirmada", None, "sin_autoridad")


@cache
def _revisiones_de_datos() -> dict[str, dict[str, Documento]]:
    """{incidente: {dato: revisión}} de configuracion/incidentes_revisados.json, «datos»: el
    valor correcto de un dato que la regla no puede sacar de las fuentes de la ficha, con la cita
    de la fuente que lo dice y su enlace."""
    from proceso import presencia

    datos = json.loads(presencia.REVISADOS.read_text(encoding="utf-8"))
    resultado: dict[str, dict[str, Documento]] = {}
    for revision in datos.get("datos", []):
        resultado.setdefault(str(revision["incidente"]), {})[str(revision["campo"])] = revision
    return resultado


def _revisiones_por_ficha(id_: str) -> dict[str, Documento]:
    """{dato: revisión} de la ficha y de las fundidas en ella; la suya manda en cada dato."""
    indice = _revisiones_de_datos()
    resultado = dict(indice.get(id_, {}))
    for fundida in fundidas_en(id_):
        for campo, revision in indice.get(fundida, {}).items():
            resultado.setdefault(campo, revision)
    return resultado


def _revisiones(incidente: Documento) -> dict[str, Documento]:
    """Las revisiones de datos de este incidente (y de las fichas fundidas en él): las que citan
    una de sus fuentes o, si la fuente leída no está en la ficha, las de su país (una ficha de
    prueba con el mismo identificador no las toma)."""
    enlaces = {f.get("enlace") for f in incidente.get("fuentes", [])}
    pais = (incidente.get("lugar") or {}).get("pais")
    return {
        campo: revision
        for campo, revision in _revisiones_por_ficha(str(incidente.get("id"))).items()
        if revision.get("enlace") in enlaces or revision.get("pais") == pais
    }


# Lo que fija una revisión de «titulares», como el dato de «datos» que fija lo mismo.
_DATOS_DE_TITULARES = {"presencia": "presencia", "inicio": "inicio", "titulo": "titulo",
                       "drones": "drones", "lugar": "lugar", "objetivo": "objetivo"}  # fmt: skip
# Lo que no es el valor de una revisión: su cita, su enlace, su motivo.
_NO_ES_EL_VALOR = frozenset({"cita", "enlace", "motivo", "motivo_en", "fuente", "medio", "fecha"})


def _valor_revisado(valor: Any) -> str:
    if isinstance(valor, dict):
        if "valor" in valor and set(valor) <= {"valor", "precision"} | _NO_ES_EL_VALOR:
            valor = valor["valor"]
        else:
            valor = {k: v for k, v in valor.items() if k not in _NO_ES_EL_VALOR}
    return json.dumps(valor, ensure_ascii=False, sort_keys=True)


@cache
def _titulares_revisados() -> dict[str, dict[str, str]]:
    """{incidente: {dato: valor}} de «titulares» de incidentes_revisados.json."""
    from proceso import presencia

    datos = json.loads(presencia.REVISADOS.read_text(encoding="utf-8"))
    resultado: dict[str, dict[str, str]] = {}
    for revision in datos.get("titulares", []):
        propios = resultado.setdefault(str(revision.get("incidente")), {})
        for clave, campo in _DATOS_DE_TITULARES.items():
            if revision.get(clave) is not None:
                propios.setdefault(campo, _valor_revisado(revision[clave]))
    return resultado


def _datos_revisados(id_: str) -> dict[str, str]:
    """{dato: valor} revisado a mano de la ficha y de las fundidas en ella («datos» y
    «titulares»), para comparar dos fichas antes de unirlas."""
    resultado: dict[str, str] = {}
    for uno in (id_, *fundidas_en(id_)):
        for campo, revision in _revisiones_de_datos().get(uno, {}).items():
            resultado.setdefault(campo, _valor_revisado(revision.get("valor")))
        for campo, valor in _titulares_revisados().get(uno, {}).items():
            resultado.setdefault(campo, valor)
    return resultado


def revisiones_en_conflicto(a: str, b: str) -> list[str]:
    """Los datos que las dos fichas (o las fundidas en ellas) tienen revisados a mano con valores
    distintos. Con alguno, la unión se retiene y no se hace: no hay a cuál de las dos revisiones
    hacer caso (docs/control_fichas.md, «Uniones»)."""
    de_a, de_b = _datos_revisados(a), _datos_revisados(b)
    return sorted(campo for campo in de_a.keys() & de_b.keys() if de_a[campo] != de_b[campo])


def con_revisiones(id_: str) -> bool:
    """La ficha (o una fundida en ella) tiene alguna revisión a mano por su número."""
    return bool(_datos_revisados(id_))


def distinto_de_su_revision(incidente: Documento) -> list[str]:
    """Los datos de la ficha que una revisión a mano fija y que la ficha tiene con otro valor
    (docs/ciclo_de_vida.md, invariante I3): lo que saldría distinto si se volviera a decidir. Una
    ficha recién guardada no tiene ninguno; si lo tiene, algo escribió por fuera del guardado o la
    revisión no se pudo aplicar."""
    revisiones = _revisiones(incidente)
    distintos: list[str] = []
    decidido = copy.deepcopy(incidente)
    for campo in ("lugar", "inicio", "cierre", "danos"):
        if campo in revisiones:
            _con_revision(decidido, campo, revisiones[campo])
    if "lugar" in revisiones and decidido.get("lugar") != incidente.get("lugar"):
        distintos.append("lugar")
    if "inicio" in revisiones and (decidido.get("tiempo") or {}).get("inicio") != (
        incidente.get("tiempo") or {}
    ).get("inicio"):
        distintos.append("inicio")
    if "inicio" not in revisiones:
        # El inicio revisado en «titulares» (el día o la hora que escribe una fuente, con su cita):
        # el de EODI-2026-00622, el 18 de septiembre, que una relectura cambiaba por la fecha de
        # publicación.
        from recogida import revisados

        fijado = revisados.inicios_revisados().get(str(incidente.get("id")))
        inicio = (incidente.get("tiempo") or {}).get("inicio") or {}
        if fijado is not None and any(
            inicio.get(c) != fijado.get(c) for c in ("valor", "precision") if c in fijado
        ):
            distintos.append("inicio")
    for campo in ("cierre", "danos"):
        if campo in revisiones and (decidido.get("consecuencias") or {}).get(campo) != (
            incidente.get("consecuencias") or {}
        ).get(campo):
            distintos.append(campo)
    if "drones" in revisiones and decidir_drones(incidente) != (incidente.get("drones") or {}).get(
        "numero"
    ):
        distintos.append("drones")
    if "modelo" in revisiones and revisiones["modelo"]["valor"] != (
        incidente.get("drones") or {}
    ).get("modelo"):
        distintos.append("modelo")
    revisado = "titulo" in revisiones or str(incidente.get("id")) in _titulos_revisados()
    if revisado and incidente.get("titulo") and decidir_titulo(incidente) != incidente["titulo"]:
        distintos.append("titulo")
    id_ = str(incidente.get("id"))
    if (
        id_ in _revisadas()
        and not rectificaciones.pasos_de_valor(incidente)
        and _revisadas()[id_] != incidente.get("presencia_dron")
    ):
        distintos.append("presencia_dron")
    return distintos


def revision_de(incidente: Documento, campo: str) -> Documento | None:
    """La revisión a mano de un dato de este incidente (la zona la lee proceso/zona.py)."""
    return _revisiones(incidente).get(campo)


@cache
def _nomenclator() -> dict[tuple[str, str], Documento]:
    """{(país, nombre normalizado): instalación} de los aeropuertos, bases e instalaciones del
    nomenclátor; con el mismo alias en un país, la del nomenclátor inicial (lugares_europa.json)."""
    indice: dict[tuple[str, str], Documento] = {}
    for fichero in ("lugares_europa.json", "instalaciones_europa.json"):
        lugares = json.loads((CONFIGURACION / fichero).read_text(encoding="utf-8"))["lugares"]
        for lugar in lugares.values():
            for alias in {lugar["nombre"], *lugar.get("alias", [])}:
                indice.setdefault((str(lugar.get("pais")), normalizar(alias)), lugar)
    return indice


def instalacion_del_nomenclator(objetivo: Documento, pais: str | None) -> Documento | None:
    """La instalación del nomenclátor que nombra el objetivo en su país, si la hay: la de ese
    nombre o, si no, la única con OACI cuyo nombre lo contiene («Schiphol», Luchthaven
    Schiphol)."""
    nombre = normalizar(str(objetivo.get("nombre") or ""))
    if not nombre:
        return None
    if (exacta := _nomenclator().get((str(pais), nombre))) is not None:
        return exacta
    patron = re.compile(rf"(?<!\w){re.escape(nombre)}(?!\w)")
    candidatas = {
        lugar["oaci"]: lugar
        for (p, alias), lugar in _nomenclator().items()
        if p == str(pais) and lugar.get("oaci") and patron.search(alias)
    }
    return next(iter(candidatas.values())) if len(candidatas) == 1 else None


def decidir_objetivo(incidente: Documento) -> Documento | None:
    """La instalación afectada: la revisión a mano con su cita; la que nombran el titular y las
    fuentes si la ficha no tiene una (proceso/objetivo_del_titular.py); si no, la de la ficha con el
    OACI de la instalación del nomenclátor que su nombre nombra (el nombre es uno de los suyos:
    la cabecera lo escribe en cada idioma con proceso/nombres_lugar.py); con OACI, la categoría es
    «aeropuerto» (también una base aérea: Kleine-Brogel, EBBL); una cárcel es «otra»."""
    revision = _revisiones(incidente).get("objetivo")
    if revision is not None:
        # Sin OACI, sin la clave (el esquema no admite un OACI nulo).
        valor = revision["valor"]
        return None if valor is None else {k: v for k, v in valor.items() if v is not None}
    objetivo = incidente.get("objetivo")
    if objetivo_sin_instalacion(incidente):
        # Una localidad no es un objetivo: sin instalación concreta, queda vacío.
        objetivo = None
    if not objetivo or objetivo.get("categoria") in (None, "otra"):
        # La instalación que nombran el titular y las fuentes y la ficha no reconoció.
        from proceso import objetivo_del_titular

        if (nombrado := objetivo_del_titular.objetivo_nombrado(incidente)) is not None:
            return nombrado
    if not objetivo or not objetivo.get("nombre"):
        return copy.deepcopy(objetivo)
    nuevo = dict(objetivo)
    if es_carcel(objetivo):
        nuevo["categoria"] = "otra"
    elif objetivo.get("categoria") in ("aeropuerto", "base_militar"):
        lugar = instalacion_del_nomenclator(objetivo, (incidente.get("lugar") or {}).get("pais"))
        if lugar is not None and lugar.get("oaci"):
            nuevo.update(categoria="aeropuerto", oaci=lugar["oaci"])
    return nuevo


def objetivo_sin_instalacion(incidente: Documento) -> bool:
    """El objetivo de la ficha es un lugar y no una instalación concreta con nombre
    (`incidentes.objetivo_es_un_lugar`: «Baia Mare», EODI-2026-01089), y ninguna revisión a mano lo
    fija. La misma regla para decidir, validar (validaciones.errores_objetivo), el cerrojo y la
    auditoría (AP)."""
    objetivo = incidente.get("objetivo")
    if not objetivo or "objetivo" in _revisiones(incidente):
        return False
    from recogida import revisados

    if objetivo == revisados.objetivo_revisado(str(incidente.get("id"))):
        return False
    return incidentes.objetivo_es_un_lugar(objetivo, incidente.get("lugar") or {})


def descartada_sin_base(incidente: Documento) -> bool:
    """La presencia «descartada» de la ficha no sale de sus pruebas con la regla de hoy: nadie que
    pueda descartar lo dice, o lo dice con una frase provisional (proceso/negacion.py)."""
    if incidente.get("presencia_dron") != rectificaciones.DESCARTADA:
        return False
    return _presencia_por_sus_pruebas(incidente, frozenset(), False).valor != (
        rectificaciones.DESCARTADA
    )


def decidir_drones(incidente: Documento) -> Any:
    """El número de drones: la revisión a mano con su cita; si no, «desconocido» cuando la
    autoridad concluye que no era un dron (presencia descartada); si no, el de la ficha. Los drones
    propios o autorizados (DRONES_PROPIOS) sí eran drones: guardan su número (EODI-2026-00648, la
    máquina de prácticas del instituto militar que cayó en Józefów). «Al menos N» (mínimo sin
    máximo) espera al esquema que lo admita: el 1.20.0 exige el máximo."""
    revision = _revisiones(incidente).get("drones")
    if revision is not None:
        return copy.deepcopy(revision["valor"])
    numero = (incidente.get("drones") or {}).get("numero", "desconocido")
    if (
        incidente.get("presencia_dron") == rectificaciones.DESCARTADA
        and decidir_presencia(incidente).regla != DRONES_PROPIOS
    ):
        return "desconocido"
    return copy.deepcopy(numero)


def _sin_afirmaciones_contrarias(incidente: Documento, campo: str, valor: Any) -> Documento:
    """Sin las afirmaciones de `campo` que dicen otra cosa que la revisión a mano: la ficha pública
    las enseña (EODI-2026-00160, un dron con la afirmación de los «trei drone» de todo el día)."""
    afirmaciones = incidente.get("afirmaciones", [])
    quedan = [a for a in afirmaciones if a.get("campo") != campo or a.get("valor") == valor]
    return incidente if len(quedan) == len(afirmaciones) else {**incidente, "afirmaciones": quedan}


def _con_drones(incidente: Documento) -> Documento:
    """El incidente con el número de drones que decide `decidir_drones` (sin cambios si ya lo
    tenía) y el modelo de la revisión a mano («modelo»: su valor, o null para quitarlo)."""
    revisiones = _revisiones(incidente)
    if "drones" not in incidente and not revisiones.get("drones"):
        return incidente
    resultado = incidente
    numero = decidir_drones(incidente)
    if (incidente.get("drones") or {}).get("numero") != numero:
        resultado = {**resultado, "drones": {**resultado.get("drones", {}), "numero": numero}}
    if "drones" in revisiones:
        resultado = _sin_afirmaciones_contrarias(resultado, "drones", numero)
    if "modelo" in revisiones:
        modelo = revisiones["modelo"]["valor"]
        drones = {k: v for k, v in resultado.get("drones", {}).items() if k != "modelo"}
        if modelo is not None:
            drones["modelo"] = str(modelo)
        if drones != resultado.get("drones"):
            resultado = {**resultado, "drones": drones}
        resultado = _sin_afirmaciones_contrarias(resultado, "modelo_dron", modelo)
    return resultado


def _con_revision(resultado: Documento, campo: str, revision: Documento) -> None:
    valor = copy.deepcopy(revision["valor"])
    if campo == "lugar":
        # La localidad del suceso que dice la fuente (no la instalación, la provincia ni el
        # destino del avión); en el mar, sin localidad ni nombre del sitio.
        quitar = {"localidad"} if valor is not None else {"localidad", "suceso"}
        lugar = {k: v for k, v in resultado.get("lugar", {}).items() if k not in quitar}
        if valor is not None:
            lugar.update(valor)
            if "punto" not in valor:
                lugar = en_la_localidad_revisada(lugar)
        resultado["lugar"] = lugar
    elif campo == "inicio":
        # El día local del suceso que dice la fuente (no el de la publicación ni el de UTC), o su
        # hora en UTC («2026-10-12T22:30Z»), que se publica local y en UTC (desde el 28/10/2026:
        # EODI-2026-00512 salía el 12, el día UTC de la 01:30 hora de Bulgaria del 13).
        if isinstance(valor, dict):
            inicio = valor
        elif len(str(valor)) == 10:
            inicio = {"valor": f"{valor}T00:00Z", "precision": "dia"}
        else:
            inicio = {"valor": str(valor), "precision": "minuto"}
        if (resultado.get("tiempo") or {}).get("inicio") != inicio:
            origen = {"tipo": "explicita", "motivo": str(revision["motivo"])[:200]}
            resultado["tiempo"] = {"inicio": inicio, "origen_inicio": origen}
    elif campo == "cierre":
        # Si hubo cierre; su duración con su cita (el control de las fichas) se queda: antes se
        # perdía en cada guardado y el control la volvía a poner (EODI-2025-00001, 2026-00322).
        anterior = (resultado.get("consecuencias") or {}).get("cierre") or {}
        if isinstance(valor, dict):
            # El cierre con su duración revisada: la que daba la ficha se perdió al volver a
            # extraerla (EODI-2025-00183, «efter cirka en time», 29 de octubre de 2026).
            cierre = valor
        else:
            cierre = {**anterior, "valor": valor} if valor == "si" else {"valor": valor}
        resultado["consecuencias"] = {**resultado.get("consecuencias", {}), "cierre": cierre}
    elif campo == "danos":
        # Los daños con la frase de la fuente que los cuenta: el esquema no tiene dónde contar
        # los buques alcanzados, y la frase los dice (EODI-2026-00512, mar Negro).
        resultado["consecuencias"] = {**resultado.get("consecuencias", {}), "danos": valor}


# Lo más lejos que puede quedar el punto de la localidad revisada, además del radio de esta: el
# de la instalación de la ficha suele estar a pocos km (la base aérea junto a Geilenkirchen); más
# lejos, el punto es de otro sitio que dejó una extracción anterior.
MAX_KM_LOCALIDAD_REVISADA = 15.0


def en_la_localidad_revisada(lugar: Documento) -> Documento:
    """El lugar de una revisión a mano que da la localidad sin el punto, con el nivel y el punto
    de esa localidad (la del nomenclátor, si es una sola) cuando el punto que tenía queda lejos
    de ella: la revisión fija la localidad, y lo que deje después una extracción no la mueve a
    otro sitio (EODI-2026-00278: Dublín con el punto y el nivel de antes de revisarlo). Sin
    cambios si la localidad no está en el nomenclátor o el punto ya es de ella."""
    from proceso import control_fichas, noticias
    from proceso.deduccion.geo import distancia_km

    pais, nombre = lugar.get("pais"), lugar.get("localidad")
    if not pais or not nombre:
        return lugar
    hallado = control_fichas.lugar_de_nombre(
        str(nombre), "localidad", str(pais), lugar.get("region"), noticias.nomenclator()
    )
    if hallado is None:
        return lugar
    sitio = hallado[0]
    punto = lugar.get("punto")
    if punto and distancia_km(punto["lat"], punto["lon"], sitio.lat, sitio.lon) <= (
        MAX_KM_LOCALIDAD_REVISADA + sitio.radio_km
    ):
        return lugar
    nuevo = {k: v for k, v in lugar.items() if k != "fuente_punto"}
    nuevo.update(
        nivel="localidad",
        punto={"lat": round(sitio.lat, incidentes.DECIMALES),
               "lon": round(sitio.lon, incidentes.DECIMALES)},
        radio_km=sitio.radio_km,
    )  # fmt: skip
    return nuevo


# Los inicios que no da una noticia y que ninguna frase de noticia corrige.
ORIGENES_SIN_HORA_DE_FRASE = frozenset({"oficial", "parte", "medido"})


def _con_hora_de_la_frase(resultado: Documento) -> None:
    """Un inicio con solo el día gana la hora que dice la frase de una de sus fuentes
    (proceso/fechas.hora_de_las_frases), en UTC: EODI-2026-00719, «la ora 17:04» en Iași, 15:04
    UTC. El origen del día no cambia; el motivo dice de dónde sale la hora."""
    from proceso import fechas

    tiempo = resultado.get("tiempo") or {}
    origen = tiempo.get("origen_inicio") or {}
    if origen.get("tipo") in ORIGENES_SIN_HORA_DE_FRASE:
        return
    hora = fechas.hora_de_las_frases(resultado)
    if hora is None:
        return
    motivo = (
        f"{origen.get('motivo', '')}; la hora la dice la frase de {hora.fuente_id} ({hora.local}, "
        f"hora local, {hora.zona}): en UTC, {hora.valor.strftime('%H:%M')}"
    ).lstrip("; ")
    resultado["tiempo"] = {
        **tiempo,
        "inicio": {"valor": hora.valor.strftime("%Y-%m-%dT%H:%MZ"), "precision": "minuto"},
        "origen_inicio": {**origen, "motivo": motivo[:300]},
    }


def _con_lo_que_dicen_las_frases(resultado: Documento, revisiones: Documento) -> None:
    """Sin punto, las localidades de su región que nombra la fuente («Frătăuți și Horodnic»,
    EODI-2026-00725); con solo el día, la hora que dice una frase (EODI-2026-00719)."""
    from proceso import noticias, ubicacion

    if "lugar" not in revisiones:
        nombradas = ubicacion.lugar_de_las_localidades(resultado, noticias.nomenclator())
        if nombradas is not None:
            resultado["lugar"] = nombradas
    if "inicio" not in revisiones and not inicio_revisado(resultado):
        _con_hora_de_la_frase(resultado)


def con_lo_que_dicen_las_frases(incidente: Documento) -> Documento:
    """El incidente con solo esas dos reglas aplicadas; el mismo objeto si no cambia nada. Lo usa
    recogida/revisados.py para volver a guardar las fichas guardadas antes de las reglas, que nada
    más vuelve a guardar."""
    resultado = copy.deepcopy(incidente)
    _con_lo_que_dicen_las_frases(resultado, _revisiones(incidente))
    return incidente if resultado == incidente else resultado


def decidir_datos(incidente: Documento) -> Documento:
    """El incidente con el objetivo, el lugar, el inicio, el cierre y los daños que deciden sus
    fuentes y sus revisiones a mano (el titular, al final de `aplicar`). Sin cambios si ya los
    tenía. Si cambia la instalación o el lugar, los nombres publicados se vuelven a calcular."""
    resultado = copy.deepcopy(incidente)
    revisiones = _revisiones(incidente)
    for campo in ("lugar", "inicio", "cierre", "danos"):
        if campo in revisiones:
            _con_revision(resultado, campo, revisiones[campo])
    if "lugar" not in revisiones:
        # Con homónimos, la localidad que dice la fuente (su municipio): Józefów de Nieporęt.
        from proceso import noticias, ubicacion

        homonimo = ubicacion.lugar_del_homonimo(resultado, noticias.nomenclator())
        if homonimo is not None:
            resultado["lugar"] = {"localidad": homonimo.get("suceso"), **homonimo}
    _con_lo_que_dicen_las_frases(resultado, revisiones)
    objetivo = decidir_objetivo(resultado)
    if objetivo:
        resultado["objetivo"] = objetivo
    else:
        resultado.pop("objetivo", None)
    if resultado == incidente:
        return incidente
    if "nombres" in resultado and any(
        resultado.get(c) != incidente.get(c) for c in ("objetivo", "lugar", "titulo")
    ):
        # Una ficha ya publicada (las copias de la referencia): los nombres de lo que cambia.
        from proceso import nombres_lugar

        nombres = resultado.pop("nombres")
        nuevos = nombres_lugar.nombres_publicos(resultado)
        if resultado.get("objetivo") != incidente.get("objetivo"):
            nombres["objetivo"] = nuevos.get("objetivo")
            nombres["localidad"] = nuevos.get("localidad") or nombres.get("localidad")
        if resultado.get("lugar") != incidente.get("lugar"):
            nombres["localidad"] = nuevos.get("localidad")
        resultado["nombres"] = {k: v for k, v in nombres.items() if v is not None}
    return resultado


def es_carcel(objetivo: Documento | None) -> bool:
    return bool(_CARCEL.search(str((objetivo or {}).get("nombre") or "")))


def aplicar(
    incidente: Documento, negadas: frozenset[str] = frozenset(), confirmada: bool = False
) -> Documento:
    """El incidente con el estado, la presencia y los demás datos que deciden sus pruebas, y el
    titular que decide `decidir_titulo` con todo eso. Sin cambios si ya los tenía."""
    incidente = decidir_datos(incidente)
    resultado = _historial_vigente(incidente)
    estado = decidir_estado(resultado)
    if resultado is incidente and estado.valor == incidente["estado"]["actual"]:
        resultado = incidente
    else:
        resultado = copy.deepcopy(resultado)
        if estado.regla == "autoridad_lo_cuenta":
            fuente = next(f for f in resultado["fuentes"] if f["id"] == estado.fuente_id)
            resultado["estado"]["historial"].append({
                "estado": estado.valor, "fecha": copy.deepcopy(fuente["fecha"]),
                "fuente_id": estado.fuente_id,
            })  # fmt: skip
        resultado["estado"]["actual"] = estado.valor
        if estado.valor != Estado.DESMENTIDO:
            resultado.get("control", {}).pop("motivo_desmentido", None)
    presencia = decidir_presencia(resultado, negadas, confirmada)
    if presencia.valor != resultado.get("presencia_dron"):
        resultado = {**copy.deepcopy(resultado), "presencia_dron": presencia.valor}
    # Los drones y el tipo, con el estado y la presencia ya decididos (sin dron según la
    # autoridad, número desconocido; la atribución demuestra la entrada).
    resultado = _con_drones(resultado)
    tipo = _con_tipo_revisado(incidentes.con_tipo(copy.deepcopy(resultado)))
    if (tipo.get("tipo"), tipo.get("origen_demostrado_por")) != (
        resultado.get("tipo"),
        resultado.get("origen_demostrado_por"),
    ):
        resultado = tipo
    titulo = decidir_titulo(resultado)
    if titulo != resultado.get("titulo"):
        resultado = {**resultado, "titulo": titulo}
    # La zona, con todo lo demás decidido: un guardado que rehacía la ficha sin ella la quitaba y
    # la clasificación horaria la volvía a poner en la misma recogida (EODI-2026-00019, 23/10).
    if "fusionado_en" not in resultado and "retirado" not in resultado:
        from proceso import zona

        grupo = zona.clasificar(resultado)
        if grupo != resultado.get("zona"):
            resultado = {**resultado, "zona": grupo}
    return resultado


def _con_tipo_revisado(documento: Documento) -> Documento:
    """El documento (modificado) con el tipo de su revisión a mano, si la tiene: una autoridad
    dice que el dron cruzó la frontera y las reglas no lo leen de las fuentes (EODI-2026-00281,
    el Shahed que la Policía de Fronteras de Moldavia vio cruzar hacia Crocmaz, 28 de octubre de
    2026). La interrupción de un aeropuerto manda."""
    revision = _revisiones(documento).get("tipo")
    if (
        revision is None
        or revision.get("valor") not in TIPOS_REVISABLES
        or documento.get("tipo") == "interrupcion_aeroportuaria"
    ):
        return documento
    documento["tipo"] = revision["valor"]
    if revision["valor"] == "incursion":
        documento["origen_demostrado_por"] = documento.get("origen_demostrado_por") or ["autoridad"]
    else:
        documento.pop("origen_demostrado_por", None)
    return documento


def _titulos_revisados() -> dict[str, dict[str, str]]:
    """{incidente: titular} revisado a mano, también el de una ficha fundida en él."""
    return _con_las_fundidas(_titulos_revisados_propios())


@cache
def _titulos_revisados_propios() -> dict[str, dict[str, str]]:
    """{incidente: titular} revisado a mano en «titulares» de incidentes_revisados.json."""
    from proceso import presencia

    datos = json.loads(presencia.REVISADOS.read_text(encoding="utf-8"))
    return {
        str(t["incidente"]): dict(t["titulo"])
        for t in datos.get("titulares", [])
        if isinstance(t.get("titulo"), dict)
    }


def decidir_titulo(incidente: Documento) -> dict[str, str]:
    """El titular en español y en inglés, decidido con lo que ya está decidido:

    1. el texto: el revisado a mano con su cita (incidentes_revisados.json, «datos» y si no
       «titulares»); si no, el de la ficha (el extractor, la barrera de titulares, el de país);
    2. el dron como confirmado o posible según la presencia (proceso/titulares.py);
    3. sin atribución de una autoridad, sin el país del dron ni su autor
       (proceso/atribucion.titulo_sin_atribucion), lo mismo en los dos idiomas.

    Cada paso deja igual un titular que ya lo cumple: guardar dos veces da el mismo titular, y
    ningún otro paso de la recogida lo escribe (antes cuatro reglas se pisaban cada hora y quedaba
    el valor viejo: EODI-2025-00378, 22-23 de octubre de 2026)."""
    revision = _revisiones(incidente).get("titulo")
    if revision is not None:
        base = dict(revision["valor"])
    elif (revisado := _titulos_revisados().get(str(incidente.get("id")))) is not None:
        base = revisado
    else:
        base = dict(incidente.get("titulo") or {})
    if not base:
        return base
    ajustado = titulares.ajustar_incidente({**incidente, "titulo": base})
    return atribucion.titulo_segun_atribucion(ajustado)


def motivo(
    incidente: Documento, negadas: frozenset[str] = frozenset(), confirmada: bool = False
) -> str:
    """El motivo del cambio que hace `aplicar`, para el historial: el del criterio de presencia
    si es una presencia sin base (proceso/presencia.py); si no, la regla que decide."""
    from proceso import presencia

    if presencia.sin_base(incidente):
        return presencia.motivo_sin_base(incidente)
    estado, decision = decidir_estado(incidente), decidir_presencia(incidente, negadas, confirmada)
    return (
        f"un solo sitio decide (proceso/decidir.py): estado por {estado.regla}, presencia "
        f"{decision.valor} por {decision.regla}"
    )
