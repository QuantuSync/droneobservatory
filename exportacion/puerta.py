"""La puerta de la publicación (docs/ciclo_de_vida.md): lo que entra en la tabla `publicado`, la
única fuente de lo que sale en la web, en los datos abiertos y en los avisos.

Cerrada por defecto. La versión de una ficha que la base propone entra solo si:

- el control de las fichas terminó en esta pasada (`pase_del_control`);
- la ficha tiene el pase del control: está entre las vistas (recogida/control_fichas.retener);
- la auditoría de protección no la marca (P, R, V, W o X: `proceso/protegido.AUDITORIA`), si
  ya se ha publicado alguna vez (en una que nunca ha salido, lo que marcan lo corrige antes la
  coherencia: recogida/correccion.sin_publicar);
- cumple las invariantes de ficha (proceso/invariantes.py);
- su entrada pública se pudo generar y valida (exportacion/geojson.py, `apartados`);
- cada fuente y cada cita de su entrada pública lleva su traducción al español y al inglés, y
  cada fuente su copia archivada (`faltas`, desde el 16 de diciembre de 2026): lo que le falte se
  pide (el control traduce; el servicio de copias recibe sus enlaces, `Espera`) y la versión
  espera, como mucho `PLAZO_ESPERA`.

Si no, su fila no se toca: sigue saliendo su última versión buena y, si nunca salió, no sale.
Una ficha publicada que se une pasa a «unida» cuando la que queda está publicada; una que se
retira, a «retirada» con su motivo. Ninguna fila se borra: toda dirección publicada lleva a una
ficha, a la que queda o a la explicación de su retirada. El destino de una fila unida sale siempre
de su unión vigente: si la ficha cambia de unión (se deshace una y se une a otra), la fila se pone
al día en esa misma publicación.

Sustituye a la lista de retenidos del control como filtro de la publicación (lo que no estaba en
la lista salía: si el control fallaba, las fichas nuevas de esa hora se publicaban sin filtro) y a
la red de versiones buenas (un fichero al lado de la publicación). Lo que no pasa queda en el
cursor `publicacion_buena`, que leen el estado del control (control.json), la vigilancia y el
resumen diario («Fichas publicadas en su versión anterior: N»)."""

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from almacen.base import Almacen
from esquema import Documento
from modelo import coste
from proceso import suceso

registro = logging.getLogger(__name__)

CURSOR = "publicacion_buena"
CURSOR_CONTROL = "control_fichas"
PUBLICADA, UNIDA, RETIRADA = "publicada", "unida", "retirada"
# La clave de las entradas de cada fichero publicado.
LISTAS = {"incidentes.geojson": "features", "incidentes_sin_ubicacion.json": "incidentes"}
MAPA = "incidentes.geojson"
# Lo que dicen las diferencias: unos pocos campos y valores cortos (salud.json es público).
MAX_DIFERENCIAS = 6
MAX_VALOR = 80
DIAS = 8
BUENA, NINGUNA = "buena", "ninguna"
# Por qué no pasa una versión, además de las letras de la auditoría y de las invariantes.
SIN_CONTROL = "control"
SIN_PASE = "sin_pase"
SIN_AUDITORIA = "auditoria"
SIN_ENTRADA = "sin_entrada"
UNIDA_A_NO_PUBLICADA = "unida_a_no_publicada"
# A una fuente o a una cita de la entrada le falta la traducción a es y en, o a una fuente la
# copia archivada: la versión espera a tenerlas (`faltas`).
SIN_TRADUCCION = "sin_traduccion"
SIN_COPIA = "sin_copia"
# Lo que es retención normal de una ficha nueva: no es una ficha en su versión anterior. Tampoco
# la espera de una traducción o de una copia, que tiene plazo.
NORMALES = frozenset({SIN_PASE, SIN_TRADUCCION, SIN_COPIA})
# El cursor de las versiones que esperan una traducción o una copia: {ficha: desde cuándo}.
CURSOR_ESPERA = "publicacion_espera"
# Lo más que espera una versión a su traducción o a su copia archivada. Internet Archive no
# archiva algunos medios (de pago, o que no lo permiten: el 16/12/2026, 263 de las 10.116 fuentes
# publicadas, en 76 fichas): pasado el plazo la versión sale y la copia se sigue pidiendo cada
# semana (recogida/archivo_web.py). Sin plazo, un suceso contado solo por uno de esos medios no
# saldría nunca y una rectificación que llegara por uno de ellos no se publicaría.
PLAZO_ESPERA = timedelta(hours=24)
_INSTANTE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z$")
MOTIVO_SIN_MOTIVO = {
    "es": "Retirada tras su revisión: no cumplía los criterios del registro.",
    "en": "Withdrawn after review: it did not meet the criteria of the register.",
}


# Lo que un motivo de retirada dice de cómo se decidió (qué paso del proceso), que no es parte
# de la explicación pública: «… (repaso de entrada con el experto).»
_PROCESO = re.compile(
    r"\s*\((?:repaso de entrada[^)]*|entry review[^)]*)\)"
    r"|^(?:repaso de entrada[^:]*|entry review):\s*",
    re.IGNORECASE,
)


def _sin_proceso(motivo: str) -> str:
    """El motivo sin la nota del paso interno que lo decidió."""
    return _PROCESO.sub("", motivo).strip()


def detalle_de_retirada(retirado: Documento, fecha: str) -> Documento:
    """Lo que explica la dirección de una ficha retirada: cuándo y por qué. El motivo se publica
    tal cual solo si la retirada lo trae en los dos idiomas (está escrito para leerse: las
    revisiones a mano, el filtro de entrada, el veredicto de que no es un suceso). El de una regla
    interna, que solo está en español y habla de pasos del proceso, no se publica: sale el motivo
    general."""
    es = _sin_proceso(str(retirado.get("motivo") or ""))
    en = _sin_proceso(str(retirado.get("motivo_en") or ""))
    motivo = {"es": es, "en": en} if es and en else dict(MOTIVO_SIN_MOTIVO)
    cuando = retirado.get("fecha")
    valor = str(cuando.get("valor") or "") if isinstance(cuando, dict) else ""
    # La web valida la fecha como un instante: una que no lo sea invalidaría el fichero entero.
    return {"fecha": valor if _INSTANTE.match(valor) else fecha, "motivo": motivo}


def _iso(ahora: datetime) -> str:
    return ahora.strftime("%Y-%m-%dT%H:%M:%SZ")


# --- El candado: un suceso, una ficha publicada (I8) ------------------------------------------

CURSOR_CANDADO = "candado"
MISMO_SUCESO = "I8"
# La cita de la ficha que se une: la frase de su primera fuente pública, recortada.
MAX_CITA = 200


@dataclass
class Candado:
    """Lo que hizo el candado antes de una publicación."""

    deshechas: list[str] = field(default_factory=list)
    unidas: list[str] = field(default_factory=list)
    sin_unir: dict[str, str] = field(default_factory=dict)


def _cita(ficha: Documento) -> str:
    """La frase de la primera fuente pública de la ficha, con su medio: la cita de la unión."""
    for fuente in sorted(ficha.get("fuentes", []), key=lambda f: str(f["fecha"]["valor"])):
        frase = " ".join(str(fuente.get("frase_origen") or "").split())
        if frase and fuente.get("publica", True) is not False:
            return f"«{frase[:MAX_CITA]}» ({fuente.get('medio') or fuente.get('id')})"
    return ""


def publicadas_activas(almacen: Almacen, filas: dict[str, Documento] | None = None
                       ) -> dict[str, Documento]:  # fmt: skip
    """{id: documento} de las fichas activas cuya fila está publicada."""
    from proceso import incidentes

    filas = almacen.publicado() if filas is None else filas
    salida = {}
    for id_, fila in filas.items():
        if fila["estado"] != PUBLICADA:
            continue
        documento = almacen.incidente(id_)
        if documento is not None and incidentes.activo(documento):
            salida[id_] = documento
    return salida


def mismo_suceso_publicado(
    ficha: Documento, publicadas: dict[str, Documento],
    del_experto: frozenset[frozenset[str]], decididas: dict[str, dict[str, str]],
) -> list[tuple[Documento, suceso.Veredicto]]:  # fmt: skip
    """Las fichas publicadas (sin ella) que la definición da por el mismo suceso que `ficha`."""
    otras = [d for i, d in publicadas.items() if i != ficha["id"]]
    return suceso.del_mismo_suceso(ficha, otras, del_experto, decididas)


def candado(almacen: Almacen, ahora: datetime, modelos: frozenset[str]) -> Candado:
    """Antes de generar lo que se publica (docs/ciclo_de_vida.md, I6 e I8):

    - las uniones vigentes que la definición da por sucesos distintos y que la revisión de las
      fusiones no pudo deshacer (I6: el cerrojo, un fallo) se deshacen aquí: cada suceso vuelve a
      su ficha y pasa por el control como cualquier otra;
    - ninguna ficha activa se queda al lado de una publicada del mismo suceso
      (`suceso.del_mismo_suceso`): se une a ella, con su cita, por el camino de las uniones del
      control (`recogida/control_fichas.unir`; queda la publicada, o la más antigua si lo están
      las dos). Si son varias, o la unión no se puede hacer, no se une: la puerta no la publica
      (`pasar`) y la invariante I8 avisa por el tema privado.

    Cada unión y cada reapertura, aislada: una que falla no corta las demás."""
    from proceso import incidentes, invariantes
    from recogida import control_fichas

    hecho = Candado()
    for rota in invariantes.uniones_de_sucesos_distintos(almacen):
        absorbido = rota.split("→", 1)[0]
        try:
            incidentes.revertir(almacen, absorbido, ahora, modelos)
            hecho.deshechas.append(rota)
            registro.warning("candado: unión deshecha (I6) %s", rota)
        except Exception as error:
            registro.warning("candado: unión sin deshacer %s: %s", rota, str(error)[:200])
    publicadas = publicadas_activas(almacen)
    del_experto = suceso.distintos_del_experto(almacen)
    decididas = suceso.autoridades_decididas(almacen)
    activas = sorted(
        (d for d in almacen.incidentes() if incidentes.activo(d)),
        key=lambda d: suceso.orden_registro(str(d["id"])),
    )
    for ficha in activas:
        id_ = str(ficha["id"])
        actual = almacen.incidente(id_)
        if actual is None or not incidentes.activo(actual):
            continue
        try:
            mismos = mismo_suceso_publicado(actual, publicadas, del_experto, decididas)
            if not mismos:
                continue
            if len(mismos) > 1:
                hecho.sin_unir[id_] = "el mismo suceso que varias publicadas: " + ", ".join(
                    str(m["id"]) for m, _ in mismos
                )
                continue
            otra, dicho = mismos[0]
            conserva, une = suceso.queda(otra, actual, almacen.sale_en_la_web)
            motivo = (
                f"candado de la publicación (I8), {dicho.regla}: {dicho.motivo}. {_cita(une)}"
            ).strip()
            nuevo = control_fichas.unir(almacen, conserva, une, motivo, ahora, modelos)
            if nuevo is None:
                hecho.sin_unir[id_] = f"el mismo suceso que {otra['id']}, sin poder unirse"
                continue
            hecho.unidas.append(f"{une['id']}→{conserva['id']}")
            registro.warning("candado: %s→%s (%s)", une["id"], conserva["id"], dicho.regla)
            publicadas.pop(str(une["id"]), None)
            if str(conserva["id"]) in publicadas:
                publicadas[str(conserva["id"])] = nuevo
        except Exception as error:
            registro.warning("candado: %s sin mirar: %s", id_, str(error)[:200])
    return hecho


@dataclass(frozen=True)
class Pase:
    """El pase del control de las fichas: las que ya pasó (`vistos`) y si terminó en esta pasada."""

    vistos: frozenset[str]
    terminado: bool


def pase_del_control(almacen: Almacen, ahora: datetime) -> Pase:
    """Lo que dejó el control (recogida/control_fichas.ejecutar) en su cursor: las fichas que han
    pasado el control y la pasada que terminó. Sin cursor, nadie ha pasado nada."""
    cursor = almacen.cursor(CURSOR_CONTROL) or {}
    return Pase(frozenset(cursor.get("vistos") or {}), cursor.get("pasada") == _iso(ahora))


def dar_pase(almacen: Almacen, ahora: datetime, ids: list[str] | None = None) -> None:
    """Anota en el cursor del control que terminó en esta pasada y, con `ids`, que esas fichas lo
    han pasado. Lo usa el propio control al terminar; fuera de él, solo las pruebas y las
    herramientas que publican una base que no ha pasado por la recogida."""
    cursor = dict(almacen.cursor(CURSOR_CONTROL) or {})
    vistos = dict(cursor.get("vistos") or {})
    for id_ in ids or []:
        vistos.setdefault(id_, _iso(ahora))
    almacen.guardar_cursor(CURSOR_CONTROL, {**cursor, "vistos": vistos, "pasada": _iso(ahora)})


def marcadas(almacen: Almacen, ahora: datetime) -> dict[str, list[str]]:
    """{ficha: [comprobaciones]} de las fichas vigentes en P, R, V, W o X ahora, con los mismos
    datos que la auditoría del control (recogida/control_fichas.auditoria_del_dia). En V cuenta la
    ficha que queda publicada (la de destino)."""
    from proceso import auditoria_fichas, protegido
    from recogida import revisados

    desde = (ahora - timedelta(hours=auditoria_fichas.HORAS_OSCILA)).strftime("%Y-%m-%dT%H:%M:%SZ")
    documentos = almacen.incidentes()
    cambios = almacen.cambios_desde(desde)
    permitidos = protegido.permitidos(almacen.controles(protegido.PREFIJO_PERMITIDO))
    resultado = auditoria_fichas.auditar(
        documentos,
        cambios,
        None,
        suceso.distintos_del_experto(almacen) | revisados.pares_de_partes(almacen),
        suceso.uniones_a_mano(almacen),
        almacen.fechas_extraccion(desde),
        permitidos,
        primeras=almacen.primeras_publicaciones(),
    )
    # X mira 48 horas de historial: aquí solo cuenta lo que la ficha aún tiene.
    resultado["X"] = x_vigentes(
        cambios, permitidos, {str(d["id"]): d for d in documentos},
        almacen.primeras_publicaciones(),
    )  # fmt: skip
    salida: dict[str, list[str]] = {}
    for comprobacion in protegido.AUDITORIA:
        for entrada in resultado.get(comprobacion, []):
            texto = str(entrada)
            id_ = texto.split("→")[-1] if "→" in texto else texto.split(" ")[0]
            if id_.startswith("EODI-") and comprobacion not in salida.get(id_, []):
                salida.setdefault(id_, []).append(comprobacion)
    return salida


def x_vigentes(
    cambios: list[Documento],
    permitidos: frozenset[tuple[str, str, str]],
    vigentes: dict[str, Documento],
    primeras: dict[str, str] | None = None,
) -> list[str]:
    """X (proceso/protegido.cambios_sin_permiso) de lo que la ficha aún tiene, la misma que la
    auditoría: un cambio sin permiso que ya se deshizo (una revisión, el control) o un dato que
    ahora fija una revisión no la dejan en su versión anterior, que taparía la corrección hasta
    que el cambio salga de las 48 horas."""
    from proceso import protegido

    return protegido.cambios_sin_permiso(cambios, permitidos, vigentes, primeras)


def _id(entrada: Documento) -> str:
    return str(entrada.get("id") or (entrada.get("properties") or {}).get("id") or "")


def _propiedades(entrada: Documento | None) -> Documento:
    entrada = entrada or {}
    propiedades = entrada.get("properties")
    return propiedades if isinstance(propiedades, dict) else entrada


def _traducida(traduccion: Any) -> bool:
    return (
        isinstance(traduccion, dict) and bool(traduccion.get("es")) and bool(traduccion.get("en"))
    )


def _sin_traducir(entrada: Documento | None) -> set[str]:
    """Las frases y citas de la entrada pública sin su traducción al español y al inglés."""
    propiedades = _propiedades(entrada)
    textos: set[str] = set()
    for fuente in propiedades.get("fuentes") or []:
        frase = " ".join(str(fuente.get("frase_origen") or "").split())
        if frase and not _traducida(fuente.get("traduccion")):
            textos.add(frase)
    for clave in ("afirmaciones_publicas", "investigacion"):
        for cita in propiedades.get(clave) or []:
            texto = " ".join(str(cita.get("cita") or "").split())
            if texto and not _traducida(cita.get("cita_traduccion")):
                textos.add(texto)
    return textos


def _sin_copia(entrada: Documento | None) -> dict[str, str]:
    """{enlace: fecha de la fuente} de las fuentes de la entrada pública sin copia archivada. El
    enlace ya caído sin copia no la tendrá nunca: no se espera."""
    enlaces: dict[str, str] = {}
    for fuente in _propiedades(entrada).get("fuentes") or []:
        enlace = fuente.get("enlace")
        if (
            isinstance(enlace, str)
            and enlace.startswith(("http://", "https://"))
            and not fuente.get("copia_archivada")
            and not fuente.get("enlace_caido")
        ):
            fecha = str((fuente.get("fecha") or {}).get("valor") or "")
            enlaces[enlace] = min(fecha, enlaces.get(enlace, fecha))
    return enlaces


def faltas(entrada: Documento, publicada: Documento | None = None) -> dict[str, list[str]]:
    """Lo que le falta a la entrada pública de una ficha para salir: {SIN_TRADUCCION: frases y
    citas sin traducir, SIN_COPIA: enlaces de fuentes sin copia archivada}; vacío si nada.

    Ninguna ficha se publica si a una fuente o a una cita le falta la traducción a es y en, o si a
    una fuente le falta la copia archivada: EODI-2026-01089 (Baia Mare) salió el 15 de diciembre
    de 2026 a los veinte minutos de su alta, sin una sola traducción ni copia, y así se quedó
    cuando la auditoría retuvo sus versiones siguientes. Lo que la versión publicada ya enseña sin
    traducción o sin copia (`publicada`) no cuenta: retener la versión nueva no se lo daría."""
    ya_sin_traducir = _sin_traducir(publicada) if publicada else set()
    ya_sin_copia = _sin_copia(publicada) if publicada else {}
    salida: dict[str, list[str]] = {}
    textos = sorted(_sin_traducir(entrada) - ya_sin_traducir)
    if textos:
        salida[SIN_TRADUCCION] = textos
    enlaces = sorted(set(_sin_copia(entrada)) - set(ya_sin_copia))
    if enlaces:
        salida[SIN_COPIA] = enlaces
    return salida


class Espera:
    """Las versiones que esperan una traducción o una copia archivada, con su plazo
    (`PLAZO_ESPERA`): desde cuándo espera cada ficha (cursor `CURSOR_ESPERA`) y los enlaces que
    hay que archivar, que se dejan al servicio de copias (recogida/archivo_web.py)."""

    def __init__(self, almacen: Almacen, ahora: datetime, activa: bool | None = None) -> None:
        from recogida import archivo_web

        self.almacen, self.ahora = almacen, ahora
        # Solo donde hay servicio de copias (el servidor y sus ensayos, con la carpeta de ese
        # servicio en `archivo_web.VARIABLE_DATOS`): en una base de prueba o en un equipo sin él
        # ninguna copia llegaría nunca y nada se publicaría hasta pasar el plazo.
        self.activa = bool(os.environ.get(archivo_web.VARIABLE_DATOS)) if activa is None else activa
        cursor = almacen.cursor(CURSOR_ESPERA) or {}
        self.anterior: dict[str, str] = dict(cursor.get("fichas") or {})
        self.vigente: dict[str, str] = {}
        self.enlaces: dict[str, str] = {}

    def motivos(self, id_: str, entrada: Documento, publicada: Documento | None) -> list[str]:
        """Por qué espera la versión de esa ficha (vacío si no le falta nada o se acabó el
        plazo). Los enlaces sin copia se apuntan para pedirla aunque el plazo haya pasado.

        La copia que falta no retiene la versión que corrige una publicada que hoy no cumple la
        regla (`publicada_no_cumple`): esperar la copia dejaría en la web, hasta un día más, el
        desmentido o la descartada sin base o la localidad como objetivo que la versión nueva
        quita. EODI-2026-01089 (Baia Mare) siguió «desmentido» por el alcalde toda la tarde del 16
        de diciembre de 2026, con la versión corregida y traducida esperando la copia del
        comunicado de mapn.ro, que Internet Archive no conseguía guardar (520). La copia se sigue
        pidiendo; la traducción sí se espera siempre."""
        falta = faltas(entrada, publicada) if self.activa else {}
        if not falta:
            return []
        sin_copia = _sin_copia(entrada)
        self.enlaces.update({e: sin_copia.get(e, "") for e in falta.get(SIN_COPIA, [])})
        if set(falta) == {SIN_COPIA} and publicada is not None and self.publicada_no_cumple(id_):
            registro.info(
                "%s sale sin esperar la copia de %d enlaces: su versión publicada no cumple la "
                "regla", id_, len(falta[SIN_COPIA]),
            )  # fmt: skip
            return []
        desde = self.anterior.get(id_) or _iso(self.ahora)
        self.vigente[id_] = desde
        try:
            esperado = self.ahora - datetime.fromisoformat(desde.replace("Z", "+00:00"))
        except (ValueError, TypeError):
            esperado = timedelta(0)
        if esperado >= PLAZO_ESPERA:
            registro.warning(
                "%s sale tras %s de espera sin %s", id_, PLAZO_ESPERA, " ni ".join(sorted(falta))
            )
            return []
        return sorted(falta)

    def publicada_no_cumple(self, id_: str) -> bool:
        """Si la versión publicada de la ficha (su documento interno) no cumple hoy la regla de
        quién desmiente o descarta ni la del objetivo (validaciones.errores_negacion y
        errores_objetivo, las mismas del cerrojo y de las auditorías AN y AO)."""
        from proceso import validaciones

        try:
            interno = self.almacen.publicado_interno([id_]).get(id_)
            return bool(
                interno
                and (
                    validaciones.errores_negacion(interno) or validaciones.errores_objetivo(interno)
                )
            )
        except Exception as error:
            # Sin poder comprobarlo, la versión espera su copia como las demás.
            registro.warning("versión publicada de %s sin comprobar: %s", id_, str(error)[:200])
            return False

    def anotar(self) -> None:
        """Guarda quién espera desde cuándo (solo si cambia) y deja los enlaces al servicio de
        copias. Un fallo aquí no para la publicación."""
        if not self.activa:
            return
        try:
            if self.vigente != self.anterior:
                self.almacen.guardar_cursor(
                    CURSOR_ESPERA, {"fichas": dict(sorted(self.vigente.items()))}
                )
            from recogida import archivo_web

            archivo_web.guardar_pendientes(self.enlaces)
        except Exception as error:
            registro.warning("espera de traducciones y copias sin anotar: %s", str(error)[:200])


def _entradas(documento: Documento | None, nombre: str) -> list[Documento]:
    lista = (documento or {}).get(LISTAS[nombre])
    return lista if isinstance(lista, list) else []


def _corto(valor: Any) -> str:
    texto = json.dumps(valor, ensure_ascii=False, sort_keys=True)
    return texto if len(texto) <= MAX_VALOR else texto[: MAX_VALOR - 1] + "…"


def diferencias(publicada: Documento | None, actual: Documento | None) -> dict[str, list[str]]:
    """Los campos que cambian entre lo que se publica y lo que tiene ahora la base, con los dos
    valores recortados."""
    uno = {**(publicada or {}), **((publicada or {}).get("properties") or {})}
    otro = {**(actual or {}), **((actual or {}).get("properties") or {})}
    salida: dict[str, list[str]] = {}
    for campo in sorted(set(uno) | set(otro)):
        if campo in ("properties", "citas", "fuentes", "afirmaciones_publicas"):
            continue
        if uno.get(campo) != otro.get(campo):
            salida[campo] = [_corto(uno.get(campo)), _corto(otro.get(campo))]
        if len(salida) >= MAX_DIFERENCIAS:
            break
    return salida


def final_de(id_: str, destino: dict[str, str]) -> str:
    """La ficha en que acaba la cadena de uniones de `id_` (ella misma si no está unida)."""
    actual, vistos = id_, set()
    while actual in destino and actual not in vistos:
        vistos.add(actual)
        actual = destino[actual]
    return actual


@dataclass
class Resultado:
    """Lo que hizo la puerta en una publicación."""

    ficheros: dict[str, Documento] = field(default_factory=dict)
    # Fichas que no pasaron: {"id", "comprobaciones", "origen", "diferencias"}.
    retenidas: list[Documento] = field(default_factory=list)
    entradas: int = 0
    cambiadas: int = 0
    unidas: list[str] = field(default_factory=list)
    retiradas: list[str] = field(default_factory=list)
    terminado: bool = True

    def sustituidas(self) -> list[Documento]:
        """Las fichas que salen en su versión anterior, o que no salen, por algo que no es la
        retención normal de una ficha nueva: lo que mira la vigilancia."""
        return [r for r in self.retenidas if not set(r["comprobaciones"]) <= NORMALES]


def _motivos_de_ficha(
    id_: str, interno: Documento, pase: Pase, marcas: dict[str, list[str]] | None,
    nunca_publicada: bool = False,
) -> list[str]:  # fmt: skip
    """Por qué la versión de la base de esa ficha no entra en lo publicado (vacío si entra).

    Las comprobaciones de protección (P, R, V, W, X) guardan lo publicado: a una ficha publicada
    la dejan en su última versión buena. Una ficha que nunca se ha publicado no tiene versión
    que guardar, y frenarla era dejar fuera de la web un suceso (EODI-2026-00847, Chișinău, 11
    recogidas el 15 y 16 de noviembre de 2026, por la P): lo que marcan lo corrige antes la
    coherencia (recogida/correccion.sin_publicar) y la ficha sale. El control, el pase, la
    auditoría que no se pudo hacer, las invariantes y el candado siguen frenándola."""
    from proceso import invariantes, protegido

    motivos: list[str] = []
    if not pase.terminado:
        motivos.append(SIN_CONTROL)
    if id_ not in pase.vistos:
        motivos.append(SIN_PASE)
    if marcas is None:
        motivos.append(SIN_AUDITORIA)
    elif nunca_publicada:
        motivos += [m for m in marcas.get(id_, []) if m not in protegido.AUDITORIA]
    else:
        motivos += marcas.get(id_, [])
    try:
        motivos += invariantes.de_ficha(interno)
    except Exception as error:
        registro.warning("invariantes de %s sin comprobar: %s", id_, str(error)[:200])
        motivos.append(invariantes.SIN_COMPROBAR)
    return motivos


def pasar(
    almacen: Almacen,
    ahora: datetime,
    generados: dict[str, Documento],
    base: dict[str, Documento],
    apartados: dict[str, str] | None = None,
    esperar: bool | None = None,
) -> Resultado:
    """Pasa por la puerta las entradas generadas de la base y deja la tabla `publicado` al día.
    Devuelve los ficheros que se escriben, hechos solo con las filas publicadas.

    `generados`: los documentos de `LISTAS` recién generados de la base (los que no se pudieron
    generar no vienen, y sus fichas quedan como estaban). `base`: {ficha: documento de la base}.
    `apartados`: {ficha: motivo} de las que no se pudieron preparar (exportacion/geojson.py).
    `esperar`: si las versiones esperan su traducción y su copia archivada (`Espera`); por
    defecto, solo donde hay servicio de copias."""
    resultado = Resultado()
    pase = pase_del_control(almacen, ahora)
    resultado.terminado = pase.terminado
    marcas: dict[str, list[str]] | None
    try:
        marcas = marcadas(almacen, ahora)
    except Exception as error:
        # Sin auditoría no se sabe qué está protegido: ninguna versión nueva pasa.
        registro.warning("puerta de la publicación sin auditoría: %s", str(error)[:200])
        marcas = None
    filas = almacen.publicado()
    fecha = _iso(ahora)
    candidatas = {
        _id(e): (nombre, e) for nombre, d in generados.items() for e in _entradas(d, nombre)
    }
    # El candado (I8), por su cuenta: una ficha que no está publicada no entra si hay otra
    # publicada del mismo suceso. Lo normal es que el candado de antes ya la haya unido; si no
    # pudo, aquí se para.
    publicadas = {i: d for i, d in base.items() if (filas.get(i) or {}).get("estado") == PUBLICADA}
    del_experto: frozenset[frozenset[str]] | None = None
    decididas: dict[str, dict[str, str]] = {}
    espera = Espera(almacen, ahora, esperar)
    for id_, (nombre, entrada) in sorted(candidatas.items()):
        interno = base.get(id_)
        fila = filas.get(id_)
        if interno is None:
            continue
        try:
            motivos = _motivos_de_ficha(id_, interno, pase, marcas, fila is None)
            ya_sale = fila is not None and fila["estado"] == PUBLICADA
            if not (ya_sale and fila is not None and fila["entrada"] == entrada):
                # La traducción de cada fuente y de cada cita, y la copia archivada de cada
                # fuente: sin ellas la versión espera (una entrada igual a la publicada, no).
                motivos += espera.motivos(
                    id_, entrada, fila["entrada"] if ya_sale and fila is not None else None
                )
            if fila is None or fila["estado"] != PUBLICADA:
                if del_experto is None:
                    del_experto = suceso.distintos_del_experto(almacen)
                    decididas = suceso.autoridades_decididas(almacen)
                if mismo_suceso_publicado(interno, publicadas, del_experto, decididas):
                    motivos.append(MISMO_SUCESO)
            if not motivos:
                if almacen.guardar_publicado(id_, PUBLICADA, nombre, entrada, interno, {}, fecha):
                    resultado.cambiadas += 1
                filas[id_] = {"id": id_, "estado": PUBLICADA, "fichero": nombre,
                              "entrada": entrada, "detalle": {}}  # fmt: skip
                continue
        except Exception as error:
            # Cada ficha, aislada: la que falla se queda como estaba y las demás siguen.
            registro.exception("puerta de la publicación: %s se queda como estaba", id_)
            motivos = [f"fallo: {type(error).__name__}"]
        igual = fila is not None and fila["estado"] == PUBLICADA and fila["entrada"] == entrada
        if igual:
            continue
        publicada = fila is not None and fila["estado"] == PUBLICADA
        resultado.retenidas.append({
            "id": id_, "comprobaciones": motivos, "origen": BUENA if publicada else NINGUNA,
            "diferencias": diferencias(fila["entrada"] if publicada and fila else None, entrada),
        })  # fmt: skip
    espera.anotar()
    _sin_candidata(almacen, resultado, filas, candidatas, base, apartados or {}, pase, fecha)
    resultado.ficheros = ficheros(generados, filas, base)
    resultado.entradas = sum(
        len(_entradas(d, n)) for n, d in resultado.ficheros.items() if n in LISTAS
    )
    anotar(almacen, ahora, resultado)
    for s in resultado.sustituidas():
        registro.warning("%s (%s): %s", *linea(s))
    return resultado


def _sin_candidata(
    almacen: Almacen,
    resultado: Resultado,
    filas: dict[str, Documento],
    candidatas: dict[str, tuple[str, Documento]],
    base: dict[str, Documento],
    apartados: dict[str, str],
    pase: Pase,
    fecha: str,
) -> None:
    """Las filas cuya ficha no da una entrada: unida, retirada o que no se puede publicar como
    está. Las dos primeras cambian de estado (con el control terminado); la tercera se queda como
    estaba.

    Una fila ya «unida» se vuelve a mirar en cada publicación: su destino es el final de la unión
    vigente de la ficha, no el que tenía cuando se unió. EODI-2026-00218 y EODI-2026-00522 (12 de
    noviembre de 2026) salieron de la ficha en que estaban (EODI-2026-00230, de Rumanía, y
    EODI-2026-00130, de Estonia) y se unieron a la de su suceso (EODI-2026-00140 y
    EODI-2026-00057), y sus filas siguieron diciendo el destino antiguo: solo se miraban las
    filas publicadas."""
    destino = {i: str(d["fusionado_en"]) for i, d in base.items() if "fusionado_en" in d}
    pendientes: list[tuple[str, str]] = []
    for id_, fila in sorted(filas.items()):
        if id_ in candidatas or fila["estado"] not in (PUBLICADA, UNIDA):
            continue
        interno = base.get(id_)
        if interno is None:
            continue
        unida = fila["estado"] == UNIDA
        if unida and "retirado" not in interno:
            if "fusionado_en" not in interno:
                # Vuelve a estar activa y no da una entrada: su fila no cambia hasta que la dé.
                continue
            if final_de(id_, destino) == str(fila["detalle"].get("destino") or ""):
                continue
        if not pase.terminado:
            if not unida:
                resultado.retenidas.append({"id": id_, "comprobaciones": [SIN_CONTROL],
                                            "origen": BUENA, "diferencias": {}})  # fmt: skip
        elif "retirado" in interno:
            detalle = detalle_de_retirada(interno["retirado"], fecha)
            almacen.cambiar_estado_publicado(id_, RETIRADA, detalle, fecha)
            filas[id_] = {**fila, "estado": RETIRADA, "detalle": detalle}
            resultado.retiradas.append(id_)
        elif "fusionado_en" in interno:
            pendientes.append((id_, final_de(id_, destino)))
        else:
            motivo = apartados.get(id_, SIN_ENTRADA)
            resultado.retenidas.append({
                "id": id_, "comprobaciones": [SIN_ENTRADA], "origen": BUENA,
                "diferencias": {"motivo": ["", motivo[:MAX_VALOR]]},
            })  # fmt: skip
    for id_, final in pendientes:
        # La dirección de una ficha unida solo redirige a una ficha que está publicada; si la que
        # queda aún no lo está (nueva, sin pase), la unida sigue saliendo como estaba (y la que
        # ya redirigía, redirigiendo adonde lo hacía).
        queda = filas.get(final)
        if queda is not None and queda["estado"] == PUBLICADA:
            almacen.cambiar_estado_publicado(id_, UNIDA, {"destino": final}, fecha)
            filas[id_] = {**filas[id_], "estado": UNIDA, "detalle": {"destino": final}}
            resultado.unidas.append(f"{id_}→{final}")
        elif queda is not None and queda["estado"] == RETIRADA:
            almacen.cambiar_estado_publicado(id_, RETIRADA, queda["detalle"], fecha)
            filas[id_] = {**filas[id_], "estado": RETIRADA, "detalle": queda["detalle"]}
            resultado.retiradas.append(id_)
        else:
            resultado.retenidas.append({
                "id": id_, "comprobaciones": [UNIDA_A_NO_PUBLICADA], "origen": BUENA,
                "diferencias": {"fusionado_en": ["", final]},
            })  # fmt: skip


def sin_enlaces_rotos(entrada: Documento, publicadas: set[str]) -> Documento:
    """La entrada sin los sucesos relacionados que no están publicados: su página no existe y el
    enlace daría 404 (EODI-2025-00066 enlazaba a la 00444, retenida, el 20 de octubre de 2026).
    El enlace vuelve solo cuando la otra se publica."""
    propiedades = entrada.get("properties", entrada)
    relacionados = propiedades.get("relacionados")
    if not relacionados or all(r.get("id") in publicadas for r in relacionados):
        return entrada
    quedan = [r for r in relacionados if r.get("id") in publicadas]
    nuevas = {k: v for k, v in propiedades.items() if k != "relacionados"}
    if quedan:
        nuevas["relacionados"] = quedan
    return {**entrada, "properties": nuevas} if "properties" in entrada else nuevas


def direcciones(
    filas: dict[str, Documento], base: dict[str, Documento]
) -> tuple[dict[str, str], dict[str, Documento]]:
    """Adónde lleva cada dirección que no es una ficha publicada: ({unida: la que queda},
    {retirada: {fecha, motivo}}). El destino de una unida sale de su unión vigente en la base
    (también las de antes de existir la tabla); el de la fila solo vale si la base ya no la
    tiene unida o si su unión vigente aún no acaba en una ficha publicada (la que queda es nueva
    y no tiene el pase): hasta entonces la dirección sigue llevando adonde llevaba, no a un 404.
    Una cadena que acaba en una retirada explica esa retirada."""
    publicadas = {i for i, f in filas.items() if f["estado"] == PUBLICADA}
    vigente = {i: str(d["fusionado_en"]) for i, d in base.items() if "fusionado_en" in d}
    de_la_fila = {
        i: str(f["detalle"].get("destino") or "") for i, f in filas.items() if f["estado"] == UNIDA
    }
    destino = {**de_la_fila, **vigente}
    unidos: dict[str, str] = {}
    retirados: dict[str, Documento] = {
        i: dict(f["detalle"]) for i, f in filas.items() if f["estado"] == RETIRADA
    }
    for origen in destino:
        if origen in publicadas or origen in retirados:
            continue
        final = final_de(origen, destino)
        if final in publicadas:
            unidos[origen] = final
        elif final in retirados and origen in filas:
            retirados[origen] = dict(retirados[final])
        elif origen in de_la_fila:
            anterior = final_de(de_la_fila[origen], destino)
            if anterior in publicadas:
                unidos[origen] = anterior
    return dict(sorted(unidos.items())), dict(sorted(retirados.items()))


def ficheros(
    generados: dict[str, Documento], filas: dict[str, Documento], base: dict[str, Documento]
) -> dict[str, Documento]:
    """Los ficheros que se escriben: lo que traía cada documento generado fuera de su lista (el
    tipo, lo que añada la proyección) y, en la lista, las filas publicadas de ese fichero."""
    publicadas = {i for i, f in filas.items() if f["estado"] == PUBLICADA}
    salida: dict[str, Documento] = {}
    for nombre, documento in generados.items():
        if nombre not in LISTAS:
            salida[nombre] = documento
            continue
        lista = [
            sin_enlaces_rotos(f["entrada"], publicadas)
            for i, f in sorted(filas.items())
            if f["estado"] == PUBLICADA and f["fichero"] == nombre
        ]
        nuevo = {k: v for k, v in documento.items() if k not in (LISTAS[nombre], "unidos")}
        nuevo[LISTAS[nombre]] = lista
        if nombre == MAPA:
            unidos, retirados = direcciones(filas, base)
            if unidos:
                nuevo["unidos"] = unidos
            if retirados:
                nuevo["retirados"] = retirados
        salida[nombre] = nuevo
    return salida


def sembrar(almacen: Almacen, ahora: datetime, publicacion: Path) -> int:
    """La tabla `publicado`, vacía, con lo que hay publicado en `publicacion`: la migración (una
    vez). Cada ficha de los ficheros, tal como sale, con su documento de la base; las unidas de
    `unidos`; y las retiradas de la base que habían pasado el control (tenían dirección). Devuelve
    cuántas filas pone; 0 si la tabla ya tiene alguna o no hay ficheros."""
    if almacen.estados_publicados():
        return 0
    base = {str(d["id"]): d for d in almacen.incidentes()}
    fecha = _iso(ahora)
    puestas = 0
    unidos: dict[str, str] = {}
    for nombre in LISTAS:
        ruta = publicacion / nombre
        if not ruta.exists():
            continue
        documento = json.loads(ruta.read_text(encoding="utf-8"))
        if nombre == MAPA:
            unidos = dict(documento.get("unidos") or {})
        for entrada in _entradas(documento, nombre):
            id_ = _id(entrada)
            if id_ in base:
                almacen.guardar_publicado(id_, PUBLICADA, nombre, entrada, base[id_], {}, fecha)
                puestas += 1
    if not puestas:
        return 0
    for id_, final in sorted(unidos.items()):
        if id_ in base:
            minima = {"id": id_}
            almacen.guardar_publicado(
                id_, UNIDA, MAPA, minima, base[id_], {"destino": final}, fecha
            )
            puestas += 1
    vistos = set((almacen.cursor(CURSOR_CONTROL) or {}).get("vistos") or {})
    ya = almacen.estados_publicados()
    for id_, documento in sorted(base.items()):
        if id_ in ya or "retirado" not in documento or id_ not in vistos:
            continue
        detalle = detalle_de_retirada(documento["retirado"], fecha)
        almacen.guardar_publicado(id_, RETIRADA, MAPA, {"id": id_}, documento, detalle, fecha)
        puestas += 1
    registro.info("lo publicado, sembrado con lo que había en %s: %d filas", publicacion, puestas)
    return puestas


def linea(retenida: Documento) -> tuple[str, str, str]:
    """Lo que dice el registro de una ficha que no pasó: «publicada en su versión buena» o «no
    publicada» (nunca salió en la web)."""
    if retenida["origen"] == NINGUNA:
        que = f"{retenida['id']} no publicada"
    else:
        que = f"{retenida['id']} publicada en su versión {retenida['origen']}"
    cambios = ", ".join(retenida["diferencias"]) or "sin diferencias"
    return que, ", ".join(retenida["comprobaciones"]), cambios


def anotar(almacen: Almacen, ahora: datetime, resultado: Resultado) -> None:
    """El cursor: lo de la última publicación y, por día UTC, las fichas en su versión anterior.
    No se vuelve a escribir si dice lo mismo que el anterior salvo la fecha: una recogida sin nada
    nuevo no cambia la base."""
    anterior = almacen.cursor(CURSOR) or {}
    sustituidas = resultado.sustituidas()
    limite = coste.dia(ahora - timedelta(days=DIAS))
    dias = {d: v for d, v in (anterior.get("dias") or {}).items() if d >= limite}
    hoy = coste.dia(ahora)
    if sustituidas or hoy in dias:
        dias[hoy] = sorted(set(dias.get(hoy, [])) | {str(s["id"]) for s in sustituidas})
    nuevo = {
        "fecha": _iso(ahora),
        "sustituidas": sustituidas,
        "dias": dict(sorted(dias.items())),
        "terminado": resultado.terminado,
        "sin_pase": sorted(
            str(r["id"]) for r in resultado.retenidas if set(r["comprobaciones"]) <= NORMALES
        ),
    }
    if {k: v for k, v in nuevo.items() if k != "fecha"} == {
        k: v for k, v in anterior.items() if k != "fecha"
    }:
        return
    almacen.guardar_cursor(CURSOR, nuevo)
