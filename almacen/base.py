"""Base de datos SQLite. Nada se borra: los triggers impiden DELETE y registran cada cambio."""

import copy
import json
import logging
import sqlite3
from collections.abc import Iterable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from esquema import Documento, Esquema, validador, validador_definicion
from proceso import rectificaciones
from proceso.validaciones import (
    Error,
    traduccion_valida,
    validar_ataque_ucrania,
    validar_documento_oficial,
    validar_encuentro,
    validar_episodio,
    validar_estadistica_oficial,
    validar_incidente,
)

# Tablas de documentos con historial automático y sin DELETE.
TABLAS_CON_HISTORIAL = (
    "incidentes", "fuentes", "episodios", "ataques_ucrania", "regiones_ucrania", "focos_termicos",
    "encuentros", "estadisticas_oficiales", "documentos_oficiales",
    "impactos_guerra", "restricciones_aeropuertos",
    "trafico_aereo", "condiciones", "anomalias_trafico", "deducciones", "catalogo_vivo",
    "luces_nocturnas", "tipos_dron",
)  # fmt: skip
# Campos de la fuente que dependen del incidente y no se guardan en la tabla común.
CAMPOS_FUENTE_POR_ENTIDAD = frozenset({"credibilidad", "campos_respaldados"})
# Los modos del experto con su propio cupo y su parte del mes (modelo/coste.py): lo que gastan no
# cuenta contra el tope del experto y sí como un modo más del mes.
CUPOS_PROPIOS = ("segunda_busqueda", "control", "repaso_experto", "entrada", "repaso_entrada")
_CUPOS = ", ".join(f"'{m}'" for m in CUPOS_PROPIOS)
# Los modos con un presupuesto aparte del tope mensual (los créditos del plan): no cuentan en el
# total del mes, para que no paren la recogida ni el control (el repaso de todo lo publicado con el
# experto, 15 USD desde el 20 de octubre de 2026; el repaso de entrada, 40 desde el 28).
FUERA_DEL_MES = ("repaso_experto", "repaso_entrada")
_FUERA = ", ".join(f"'{m}'" for m in FUERA_DEL_MES)

_TABLAS = """
CREATE TABLE IF NOT EXISTS incidentes (
    id TEXT PRIMARY KEY,
    tipo TEXT NOT NULL,
    estado TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE TABLE IF NOT EXISTS fuentes (
    id TEXT PRIMARY KEY,
    fiabilidad TEXT NOT NULL,
    publica INTEGER NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE TABLE IF NOT EXISTS episodios (
    id TEXT PRIMARY KEY,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE TABLE IF NOT EXISTS ataques_ucrania (
    id TEXT PRIMARY KEY,
    sentido TEXT NOT NULL,
    estado TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE TABLE IF NOT EXISTS regiones_ucrania (
    id TEXT PRIMARY KEY,
    ataque_id TEXT NOT NULL REFERENCES ataques_ucrania (id),
    region TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento)),
    UNIQUE (ataque_id, region)
);
CREATE TABLE IF NOT EXISTS afirmaciones (
    id INTEGER PRIMARY KEY,
    entidad_id TEXT NOT NULL,
    campo TEXT NOT NULL,
    fuente_id TEXT NOT NULL REFERENCES fuentes (id),
    documento TEXT NOT NULL CHECK (json_valid(documento)),
    UNIQUE (entidad_id, documento)
);
CREATE TABLE IF NOT EXISTS historial (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tabla TEXT NOT NULL,
    entidad_id TEXT NOT NULL,
    operacion TEXT NOT NULL CHECK (operacion IN ('alta', 'cambio')),
    anterior TEXT,
    nuevo TEXT NOT NULL,
    fecha TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE TABLE IF NOT EXISTS cursores (
    fuente_id TEXT PRIMARY KEY,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE TABLE IF NOT EXISTS partes_fallidos (
    enlace TEXT PRIMARY KEY,
    fuente_id TEXT NOT NULL,
    motivo TEXT NOT NULL,
    fecha TEXT NOT NULL,
    resuelto INTEGER NOT NULL DEFAULT 0
);
-- Noticias: solo datos del artículo, nunca su texto. Tablas internas.
CREATE TABLE IF NOT EXISTS articulos (
    url TEXT PRIMARY KEY,
    medio TEXT NOT NULL,
    fecha TEXT NOT NULL,
    idioma TEXT,
    pais TEXT,
    titular TEXT NOT NULL,
    titular_normalizado TEXT NOT NULL,
    temas TEXT NOT NULL CHECK (json_valid(temas)),
    lugares TEXT NOT NULL CHECK (json_valid(lugares)),
    replicas INTEGER NOT NULL DEFAULT 0,
    candidato TEXT
);
CREATE INDEX IF NOT EXISTS articulos_fecha ON articulos (fecha);
CREATE TABLE IF NOT EXISTS candidatos (
    id TEXT PRIMARY KEY,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
-- Extractor: cada llamada con sus tokens y su coste, cada ficha (válida o no) y los
-- vocabularios que crecen con el uso. Tablas internas.
CREATE TABLE IF NOT EXISTS llamadas_extractor (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha TEXT NOT NULL,
    modo TEXT NOT NULL,
    candidato TEXT NOT NULL,
    lote INTEGER NOT NULL,
    entrada INTEGER NOT NULL,
    salida INTEGER NOT NULL,
    escritura_cache INTEGER NOT NULL,
    lectura_cache INTEGER NOT NULL,
    coste REAL NOT NULL
);
-- El modelo que hizo cada llamada y si fue un escalado al experto (docs/modelos.md). Las
-- llamadas de antes del 14 de octubre de 2026 no tienen fila: las hizo el único modelo de antes.
CREATE TABLE IF NOT EXISTS llamadas_modelo (
    llamada INTEGER PRIMARY KEY,
    modelo TEXT NOT NULL,
    escalada INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS extracciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidato TEXT NOT NULL,
    fecha TEXT NOT NULL,
    version TEXT NOT NULL,
    huella TEXT NOT NULL,
    valida INTEGER NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE INDEX IF NOT EXISTS extracciones_candidato ON extracciones (candidato);
CREATE TABLE IF NOT EXISTS vocabulario (
    tipo TEXT NOT NULL,
    clave TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento)),
    PRIMARY KEY (tipo, clave)
);
CREATE TABLE IF NOT EXISTS fusiones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha TEXT NOT NULL,
    absorbido TEXT NOT NULL,
    destino TEXT NOT NULL,
    motivo TEXT NOT NULL,
    fuentes TEXT NOT NULL CHECK (json_valid(fuentes)),
    revertida INTEGER NOT NULL DEFAULT 0
);
-- Lo publicado (docs/ciclo_de_vida.md): una fila por ficha que ha salido alguna vez en la web. Es
-- la única fuente de lo publicado: de aquí salen los ficheros de la web y los avisos. `entrada`
-- es lo que sale, tal cual; `interno`, el documento de la base de esa misma versión. Una ficha
-- unida o retirada conserva su fila, con adónde lleva su dirección o por qué se retiró.
CREATE TABLE IF NOT EXISTS publicado (
    id TEXT PRIMARY KEY,
    estado TEXT NOT NULL CHECK (estado IN ('publicada', 'unida', 'retirada')),
    fichero TEXT NOT NULL,
    entrada TEXT NOT NULL CHECK (json_valid(entrada)),
    interno TEXT NOT NULL CHECK (json_valid(interno)),
    detalle TEXT NOT NULL CHECK (json_valid(detalle)),
    primera TEXT NOT NULL,
    fecha TEXT NOT NULL
) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS publicado_sin_delete BEFORE DELETE ON publicado
BEGIN SELECT RAISE(ABORT, 'publicado: una dirección publicada no se borra'); END;
-- Los cambios de la presencia del dron de cada ficha (proceso/cambios_presencia.py): de qué valor
-- a qué valor, cuándo, la regla de proceso/decidir.py que lo decide y la frase de la fuente en que
-- se apoya. Los escribe el guardado de la ficha; los anteriores, una vez, el historial
-- (origen «historial»). Solo crece. De aquí sale el historial público de la presencia.
CREATE TABLE IF NOT EXISTS presencia_cambios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incidente TEXT NOT NULL,
    fecha TEXT NOT NULL,
    de TEXT NOT NULL,
    a TEXT NOT NULL,
    regla TEXT NOT NULL,
    fuente_id TEXT,
    frase TEXT,
    enlace TEXT,
    medio TEXT,
    anterior INTEGER NOT NULL DEFAULT 0,
    origen TEXT NOT NULL CHECK (origen IN ('guardado', 'historial'))
);
CREATE INDEX IF NOT EXISTS presencia_cambios_incidente ON presencia_cambios (incidente);
CREATE TRIGGER IF NOT EXISTS presencia_cambios_sin_update BEFORE UPDATE ON presencia_cambios
BEGIN SELECT RAISE(ABORT, 'presencia_cambios: solo admite inserciones'); END;
CREATE TRIGGER IF NOT EXISTS presencia_cambios_sin_delete BEFORE DELETE ON presencia_cambios
BEGIN SELECT RAISE(ABORT, 'presencia_cambios: nada se borra'); END;
-- Focos térmicos de NASA FIRMS (proceso/focos_termicos.py). La evaluación de cada impacto
-- (id del incidente, o del ataque y la región: «EODI-UA-2025-0201/UA-30») es un documento
-- con historial; los focos que han casado con un impacto, una fila por foco que no cambia.
-- Los CSV de FIRMS no están en la base: viven en el disco del servidor.
CREATE TABLE IF NOT EXISTS focos_termicos (
    id TEXT PRIMARY KEY,
    resultado TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE TABLE IF NOT EXISTS focos_casados (
    id INTEGER PRIMARY KEY,
    impacto_id TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento)),
    UNIQUE (impacto_id, documento)
);
-- Fuentes oficiales de detalle (recogida/detalle.py). Registros internos para AEGIS: los
-- encuentros de drones con aeronaves (UK Airprox Board), las estadísticas oficiales y los
-- documentos oficiales leídos con lo que se sacó de cada uno. Con historial y sin DELETE.
CREATE TABLE IF NOT EXISTS encuentros (
    id TEXT PRIMARY KEY,
    incidente TEXT,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE TABLE IF NOT EXISTS estadisticas_oficiales (
    id TEXT PRIMARY KEY,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE TABLE IF NOT EXISTS documentos_oficiales (
    id TEXT PRIMARY KEY,
    estado TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
-- Capa de guerra con lugar (proceso/impactos_guerra.py): cada impacto con su localidad o su
-- instalación, enlazado al ataque; las restricciones de aeropuertos rusos de Rosaviatsia; y
-- el registro de los mensajes leídos (sin su texto: enlace, huella y resultado).
CREATE TABLE IF NOT EXISTS impactos_guerra (
    id TEXT PRIMARY KEY,
    lugar_id TEXT NOT NULL,
    ataque_id TEXT,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE INDEX IF NOT EXISTS impactos_guerra_lugar ON impactos_guerra (lugar_id);
CREATE TABLE IF NOT EXISTS restricciones_aeropuertos (
    id TEXT PRIMARY KEY,
    aeropuerto TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE TABLE IF NOT EXISTS mensajes_guerra (
    enlace TEXT PRIMARY KEY,
    canal TEXT NOT NULL,
    fecha TEXT NOT NULL,
    huella TEXT NOT NULL,
    resultado TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE INDEX IF NOT EXISTS mensajes_guerra_resultado ON mensajes_guerra (resultado);
CREATE TRIGGER IF NOT EXISTS mensajes_guerra_sin_delete BEFORE DELETE ON mensajes_guerra
BEGIN SELECT RAISE(ABORT, 'mensajes_guerra: nada se borra'); END;
-- Tráfico aéreo medido con adsb.lol y condiciones medidas (proceso/mediciones.py). Por
-- incidente, el cierre medido, la respuesta militar y la interferencia GNSS
-- (trafico_aereo) y la meteorología y la astronomía (condiciones; también por ataque de la
-- capa de guerra), documentos con historial. Las interrupciones de cada aeropuerto
-- (anomalias_trafico: casadas con un incidente, explicadas por el tiempo o candidatas), con
-- historial. La cobertura por aeropuerto y día y la interferencia GNSS diaria por celda, una
-- fila por resultado que no cambia (una versión nueva de la regla es otra fila). Las trazas
-- no están en la base: viven en el disco del servidor.
CREATE TABLE IF NOT EXISTS trafico_aereo (
    id TEXT PRIMARY KEY,
    resultado TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE TABLE IF NOT EXISTS condiciones (
    id TEXT PRIMARY KEY,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE TABLE IF NOT EXISTS anomalias_trafico (
    id TEXT PRIMARY KEY,
    oaci TEXT NOT NULL,
    dia TEXT NOT NULL,
    estado TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE INDEX IF NOT EXISTS anomalias_trafico_dia ON anomalias_trafico (dia);
-- Motor de deducción (proceso/deduccion): por incidente, impacto con lugar o ataque, las clases
-- de dron compatibles, descartadas e indeterminadas con las reglas que lo deciden. Origen
-- deducido, interno. Lo calcula el servicio del motor fuera de la base; la recogida horaria lo
-- guarda aquí (recogida/deduccion.py). Documento con historial.
CREATE TABLE IF NOT EXISTS deducciones (
    id TEXT PRIMARY KEY,
    tipo TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
-- Tipo de dron de cada incidente (proceso/tipo_dron): lo que identificó la autoridad, los
-- rasgos descritos con su cita y la probabilidad de cada clase, con lo que se publica. Lo
-- calcula la recogida horaria (recogida/tipo_dron.py). Documento con historial.
CREATE TABLE IF NOT EXISTS tipos_dron (
    id TEXT PRIMARY KEY,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
-- Catálogo vivo (recogida/catalogo_vivo.py): lo que admite el barrido periódico del catálogo de
-- prestaciones (id «catalogo»), cada novedad («novedad:<id>»), el registro de tácticas
-- («tacticas») y las apariciones de cada modelo en los datos propios («apariciones»). Interno,
-- con historial: cada versión del catálogo vivo queda en él.
CREATE TABLE IF NOT EXISTS catalogo_vivo (
    id TEXT PRIMARY KEY,
    tipo TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
-- Pérdida de luz nocturna medida por satélite tras un ataque contra la red eléctrica
-- (proceso/luces.py): por ataque, las regiones y ciudades que perdieron luz. Origen medido. Lo
-- calcula el servicio de luces fuera de la base; la recogida horaria lo guarda aquí
-- (recogida/luces.py). Documento con historial.
CREATE TABLE IF NOT EXISTS luces_nocturnas (
    id TEXT PRIMARY KEY,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE TABLE IF NOT EXISTS cobertura_trafico (
    oaci TEXT NOT NULL,
    dia TEXT NOT NULL,
    version TEXT NOT NULL,
    vistos INTEGER NOT NULL,
    referencia REAL,
    origen_referencia TEXT,
    indice REAL,
    nivel TEXT NOT NULL,
    PRIMARY KEY (oaci, dia, version)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS gnss_diaria (
    dia TEXT NOT NULL,
    celda TEXT NOT NULL,
    version TEXT NOT NULL,
    aeronaves INTEGER NOT NULL,
    degradadas INTEGER NOT NULL,
    PRIMARY KEY (dia, celda, version)
) WITHOUT ROWID;
-- Registro de las previsiones publicadas (proceso/prevision): cada una con la hora en que se
-- hizo, antes de conocerse el resultado. No admite cambios ni borrados: el resultado se calcula
-- al publicar, al lado de la previsión, sin tocarla.
CREATE TABLE IF NOT EXISTS previsiones (
    id TEXT PRIMARY KEY,
    emitida TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
) WITHOUT ROWID;
-- Copias archivadas de los enlaces de las fuentes (recogida/archivo_web.py): por cada enlace, su
-- copia en Internet Archive y si el original está caído. Un resultado nuevo es una fila nueva; la
-- vigente es la última de su enlace.
CREATE TABLE IF NOT EXISTS copias_archivadas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    enlace TEXT NOT NULL,
    fecha TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE INDEX IF NOT EXISTS copias_archivadas_enlace ON copias_archivadas (enlace, id);
CREATE TRIGGER IF NOT EXISTS copias_archivadas_sin_update BEFORE UPDATE ON copias_archivadas
BEGIN SELECT RAISE(ABORT, 'copias_archivadas: un resultado nuevo es una fila nueva'); END;
CREATE TRIGGER IF NOT EXISTS copias_archivadas_sin_delete BEFORE DELETE ON copias_archivadas
BEGIN SELECT RAISE(ABORT, 'copias_archivadas: nada se borra'); END;
-- Control de calidad de las fichas (recogida/control_fichas.py): cada decisión (dos registros que
-- son o no el mismo suceso, la verificación de una ficha contra sus fuentes) es una fila nueva; la
-- vigente es la última de su clave.
CREATE TABLE IF NOT EXISTS control_fichas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clave TEXT NOT NULL,
    fecha TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
);
CREATE INDEX IF NOT EXISTS control_fichas_clave ON control_fichas (clave, id);
CREATE TRIGGER IF NOT EXISTS control_fichas_sin_update BEFORE UPDATE ON control_fichas
BEGIN SELECT RAISE(ABORT, 'control_fichas: una decisión nueva es una fila nueva'); END;
CREATE TRIGGER IF NOT EXISTS control_fichas_sin_delete BEFORE DELETE ON control_fichas
BEGIN SELECT RAISE(ABORT, 'control_fichas: nada se borra'); END;
-- Traducción de cada cita al español y al inglés, una sola vez por texto (huella SHA-256); si la
-- guardada no vale (restos sin traducir), la nueva va en otra fila, «<huella>#<n>».
CREATE TABLE IF NOT EXISTS traducciones (
    huella TEXT PRIMARY KEY,
    fecha TEXT NOT NULL,
    documento TEXT NOT NULL CHECK (json_valid(documento))
) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS traducciones_sin_update BEFORE UPDATE ON traducciones
BEGIN SELECT RAISE(ABORT, 'traducciones: una cita se traduce una sola vez'); END;
CREATE TRIGGER IF NOT EXISTS traducciones_sin_delete BEFORE DELETE ON traducciones
BEGIN SELECT RAISE(ABORT, 'traducciones: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS previsiones_sin_update BEFORE UPDATE ON previsiones
BEGIN SELECT RAISE(ABORT, 'previsiones: una previsión publicada no cambia'); END;
CREATE TRIGGER IF NOT EXISTS previsiones_sin_delete BEFORE DELETE ON previsiones
BEGIN SELECT RAISE(ABORT, 'previsiones: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS cobertura_trafico_sin_update BEFORE UPDATE ON cobertura_trafico
BEGIN SELECT RAISE(ABORT, 'cobertura_trafico: un resultado nuevo es una fila nueva'); END;
CREATE TRIGGER IF NOT EXISTS cobertura_trafico_sin_delete BEFORE DELETE ON cobertura_trafico
BEGIN SELECT RAISE(ABORT, 'cobertura_trafico: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS gnss_diaria_sin_update BEFORE UPDATE ON gnss_diaria
BEGIN SELECT RAISE(ABORT, 'gnss_diaria: un resultado nuevo es una fila nueva'); END;
CREATE TRIGGER IF NOT EXISTS gnss_diaria_sin_delete BEFORE DELETE ON gnss_diaria
BEGIN SELECT RAISE(ABORT, 'gnss_diaria: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS focos_casados_sin_update BEFORE UPDATE ON focos_casados
BEGIN SELECT RAISE(ABORT, 'focos_casados: un foco nuevo es una fila nueva'); END;
CREATE TRIGGER IF NOT EXISTS focos_casados_sin_delete BEFORE DELETE ON focos_casados
BEGIN SELECT RAISE(ABORT, 'focos_casados: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS llamadas_extractor_sin_delete BEFORE DELETE ON llamadas_extractor
BEGIN SELECT RAISE(ABORT, 'llamadas_extractor: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS extracciones_sin_delete BEFORE DELETE ON extracciones
BEGIN SELECT RAISE(ABORT, 'extracciones: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS vocabulario_sin_delete BEFORE DELETE ON vocabulario
BEGIN SELECT RAISE(ABORT, 'vocabulario: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS fusiones_sin_delete BEFORE DELETE ON fusiones
BEGIN SELECT RAISE(ABORT, 'fusiones: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS articulos_sin_delete BEFORE DELETE ON articulos
BEGIN SELECT RAISE(ABORT, 'articulos: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS candidatos_sin_delete BEFORE DELETE ON candidatos
BEGIN SELECT RAISE(ABORT, 'candidatos: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS cursores_sin_delete BEFORE DELETE ON cursores
BEGIN SELECT RAISE(ABORT, 'cursores: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS partes_fallidos_sin_delete BEFORE DELETE ON partes_fallidos
BEGIN SELECT RAISE(ABORT, 'partes_fallidos: nada se borra'); END;
CREATE TRIGGER IF NOT EXISTS historial_sin_update BEFORE UPDATE ON historial
BEGIN SELECT RAISE(ABORT, 'historial: solo admite inserciones'); END;
CREATE TRIGGER IF NOT EXISTS historial_sin_delete BEFORE DELETE ON historial
BEGIN SELECT RAISE(ABORT, 'historial: solo admite inserciones'); END;
CREATE TRIGGER IF NOT EXISTS afirmaciones_sin_update BEFORE UPDATE ON afirmaciones
BEGIN SELECT RAISE(ABORT, 'afirmaciones: una afirmación nueva es una fila nueva'); END;
CREATE TRIGGER IF NOT EXISTS afirmaciones_sin_delete BEFORE DELETE ON afirmaciones
BEGIN SELECT RAISE(ABORT, 'afirmaciones: nada se borra'); END;
"""

_SIN_DELETE = """CREATE TRIGGER IF NOT EXISTS {t}_sin_delete BEFORE DELETE ON {t}
BEGIN SELECT RAISE(ABORT, '{t}: nada se borra'); END;"""
_TRIGGERS_POR_TABLA = (
    "\n"
    + _SIN_DELETE
    + """
CREATE TRIGGER IF NOT EXISTS {t}_alta AFTER INSERT ON {t}
BEGIN
    INSERT INTO historial (tabla, entidad_id, operacion, anterior, nuevo)
    VALUES ('{t}', NEW.id, 'alta', NULL, NEW.documento);
END;
CREATE TRIGGER IF NOT EXISTS {t}_cambio AFTER UPDATE ON {t}
BEGIN
    INSERT INTO historial (tabla, entidad_id, operacion, anterior, nuevo)
    VALUES ('{t}', NEW.id, 'cambio', OLD.documento, NEW.documento);
END;
"""
)

ESQUEMA_SQL = _TABLAS + "".join(_TRIGGERS_POR_TABLA.format(t=t) for t in TABLAS_CON_HISTORIAL)


# Una traducción que sustituye a otra que no valía: «<huella>#<n>».
SEPARADOR_TRADUCCION = "#"
# Las traducciones corregidas a mano, con su motivo: mandan sobre la de la tabla (que no cambia
# filas). EODI-2026-01062: «GD har fått flere forespørsler…» salió como «La Dirección General de
# Aviación Civil (GD) ha recibido…»; GD es el periódico (Gudbrandsdølen Dagningen).
TRADUCCIONES_REVISADAS = (
    Path(__file__).resolve().parent.parent / "configuracion" / "traducciones_revisadas.json"
)


def traducciones_revisadas(ruta: Path = TRADUCCIONES_REVISADAS) -> dict[str, Documento]:
    """{huella: traducción} de configuracion/traducciones_revisadas.json, por la huella del texto
    original (la de la tabla traducciones)."""
    from proceso.declaraciones import huella_texto

    if not ruta.exists():
        return {}
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    return {
        huella_texto(str(t["original"])): {
            "idioma": str(t["idioma"]), "es": str(t["es"]), "en": str(t["en"]),
            "version": "revisada",
        }
        for t in datos.get("traducciones", [])
    }  # fmt: skip


# El cursor del control de las fichas (recogida/control_fichas.CURSOR): las que lo han pasado.
CURSOR_CONTROL = "control_fichas"


class DocumentoInvalido(ValueError):
    def __init__(self, errores: list[Error]) -> None:
        super().__init__("; ".join(f"{e.ruta}: {e.mensaje}" for e in errores))
        self.errores = errores


registro = logging.getLogger(__name__)


def _ahora_iso(ahora: datetime) -> str:
    return ahora.strftime("%Y-%m-%dT%H:%M:%SZ")


def _sin_hora(evaluacion: Documento, sin_huella: bool = False) -> Documento:
    fuera = {"evaluado", "huella"} if sin_huella else {"evaluado"}
    return {k: v for k, v in evaluacion.items() if k not in fuera}


def _json(documento: Any) -> str:
    # Serialización canónica: el mismo documento produce siempre el mismo texto.
    return json.dumps(documento, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sin_afirmaciones_repetidas(documento: Documento) -> Documento:
    """El documento sin las afirmaciones repetidas (iguales en todo), con la primera de cada una;
    el mismo documento si no hay ninguna."""
    afirmaciones = documento.get("afirmaciones")
    if not afirmaciones:
        return documento
    unicas: list[Documento] = []
    vistas: set[str] = set()
    for afirmacion in afirmaciones:
        clave = json.dumps(afirmacion, sort_keys=True, ensure_ascii=False)
        if clave not in vistas:
            vistas.add(clave)
            unicas.append(afirmacion)
    if len(unicas) == len(afirmaciones):
        return documento
    return {**documento, "afirmaciones": unicas}


class Almacen:
    def __init__(self, conexion: sqlite3.Connection) -> None:
        self._conexion = conexion
        # El cerrojo (proceso/protegido.py): el último guardado, para deshacerlo si la unión que
        # venía detrás no se hace, y las uniones retenidas que ya no se anotan.
        self._ultimo_guardado: tuple[str, Documento | None] | None = None
        # Las fichas que han pasado el control (su cursor), leídas una vez: `en_el_filtro`.
        self._vistos: frozenset[str] | bool | None = None
        self._uniones_retenidas: set[tuple[str, str]] = set()
        self._reaperturas_retenidas: set[str] = set()
        # recursive_triggers hace que INSERT OR REPLACE dispare los triggers de DELETE.
        conexion.execute("PRAGMA recursive_triggers = ON")
        conexion.execute("PRAGMA foreign_keys = ON")
        conexion.executescript(ESQUEMA_SQL)
        # La instantánea de cada unión (docs/ciclo_de_vida.md): una base anterior no tiene la
        # columna, y las uniones que ya tiene se quedan sin ella (`instantanea_del_historial`).
        columnas = {fila[1] for fila in conexion.execute("PRAGMA table_info(fusiones)")}
        if "instantanea" not in columnas:
            try:
                conexion.execute("ALTER TABLE fusiones ADD COLUMN instantanea TEXT")
            except sqlite3.OperationalError:
                # Abierta en solo lectura (quien solo la lee): la añade la recogida siguiente.
                registro.info("fusiones sin la columna de la instantánea: base de solo lectura")
        # Las fichas fundidas en otra ({absorbida: la que queda}): las revisiones a mano de la
        # absorbida pasan a la que queda (proceso/decidir.fijar_fusiones).
        self._fundido_en: dict[str, str] = {
            str(id_): str(destino)
            for id_, destino in conexion.execute(
                "SELECT id, json_extract(documento, '$.fusionado_en') FROM incidentes "
                "WHERE json_extract(documento, '$.fusionado_en') IS NOT NULL "
                "AND json_extract(documento, '$.retirado') IS NULL"
            )
        }
        from proceso import decidir, declaraciones

        decidir.fijar_fusiones(self._fundido_en)
        # Las traducciones guardadas: la frase de autoridad en otra lengua solo confirma el dron si
        # su traducción inglesa también lo afirma (proceso/declaraciones.afirma_el_dron).
        self._traducciones_leidas: dict[str, Documento] | None = None
        declaraciones.fijar_traducciones(self._traducciones_vigentes)
        # Las fuentes que el control lee como «no se encontró el dron»: la validación de la
        # presencia las mira igual que la regla (decidir.autoridad_que_atribuye).
        decidir.fijar_negadas(self._negadas_por_el_control)

    @classmethod
    def abrir(cls, ruta: Path | str = ":memory:") -> "Almacen":
        return cls(sqlite3.connect(ruta))

    @property
    def conexion(self) -> sqlite3.Connection:
        return self._conexion

    def cerrar(self) -> None:
        self._conexion.close()

    # --- Escritura ----------------------------------------------------------

    def _upsert(self, tabla: str, columnas: dict[str, Any]) -> None:
        nombres = ", ".join(columnas)
        huecos = ", ".join("?" for _ in columnas)
        cambios = ", ".join(f"{c} = excluded.{c}" for c in columnas if c != "id")
        self._conexion.execute(
            f"INSERT INTO {tabla} ({nombres}) VALUES ({huecos}) "
            f"ON CONFLICT (id) DO UPDATE SET {cambios} "
            f"WHERE {tabla}.documento IS NOT excluded.documento",
            tuple(columnas.values()),
        )

    def _guardar_fuentes(self, fuentes: list[Documento]) -> None:
        for fuente in fuentes:
            comun = {k: v for k, v in fuente.items() if k not in CAMPOS_FUENTE_POR_ENTIDAD}
            self._upsert(
                "fuentes",
                {
                    "id": fuente["id"],
                    "fiabilidad": fuente["fiabilidad"],
                    "publica": int(fuente["publica"]),
                    "documento": _json(comun),
                },
            )

    def _guardar_afirmaciones(self, entidad_id: str, afirmaciones: list[Documento]) -> None:
        for afirmacion in afirmaciones:
            self._conexion.execute(
                "INSERT INTO afirmaciones (entidad_id, campo, fuente_id, documento) "
                "VALUES (?, ?, ?, ?) ON CONFLICT (entidad_id, documento) DO NOTHING",
                (entidad_id, afirmacion["campo"], afirmacion["fuente_id"], _json(afirmacion)),
            )

    def guardar_incidente(
        self, documento: Documento, ahora: datetime, vocabulario_modelos: frozenset[str]
    ) -> bool:
        """Guarda la versión nueva del incidente y devuelve si escribió algo. Las afirmaciones
        repetidas no se escriben, y una versión igual a la guardada no deja cambio en el historial;
        tampoco la que solo cambia la fecha de su última actualización (docs/ciclo_de_vida.md: lo
        que el control proponía cada hora y el cerrojo retenía cada hora dejaba una versión nueva
        por hora, EODI-2026-00773). Lo que rectificó una autoridad oficial en la presencia del dron
        se conserva (proceso/rectificaciones.mantener). El estado y la presencia los decide un solo
        sitio a partir de las pruebas (proceso/decidir.py). Una fuente que la revisión a mano
        quitó del incidente no vuelve, la traiga el paso que la traiga (recogida/revisados.py,
        `sin_quitadas`)."""
        from proceso import decidir, invariantes
        from recogida import revisados

        guardado = self.incidente(documento["id"])
        documento = revisados.sin_quitadas(self, documento)
        entrada = rectificaciones.mantener(documento, guardado)
        negadas = frozenset(self._negadas_por_el_control(documento["id"]))
        confirmada = guardado is not None and guardado.get("presencia_dron") == "confirmada"
        documento = decidir.aplicar(entrada, negadas, confirmada)
        documento = sin_afirmaciones_repetidas(documento)
        documento = self._cerrojo(documento, guardado, ahora, vocabulario_modelos)
        errores = validar_incidente(documento, ahora, vocabulario_modelos)
        if errores:
            raise DocumentoInvalido(errores)
        self._ultimo_guardado = (documento["id"], guardado)
        if invariantes.dice_lo_mismo(guardado, documento):
            return False
        self._escribir_incidente(documento)
        self._con_las_revisiones_de_la_fundida(documento, guardado, ahora, vocabulario_modelos)
        # Lo que cambió la decisión queda en el historial con la regla que lo decide, solo si
        # cambia lo guardado (o, en el alta, lo que proponía el documento): un paso que vuelve a
        # proponer lo mismo no engorda el historial.
        previo = guardado or entrada
        if documento is not entrada and any(
            antes is not None and antes != despues
            for antes, despues in (
                (previo["estado"].get("actual"), documento["estado"]["actual"]),
                (previo.get("presencia_dron"), documento.get("presencia_dron")),
            )
        ):
            from proceso import presencia

            presencia.anotar(self, entrada, documento, decidir.motivo(entrada, negadas, confirmada))
        if guardado is not None and guardado.get("presencia_dron") != documento.get(
            "presencia_dron"
        ):
            self._anotar_cambio_de_presencia(guardado, documento, negadas)
        return True

    def _anotar_cambio_de_presencia(
        self, guardado: Documento, documento: Documento, negadas: frozenset[str]
    ) -> None:
        """El cambio de presencia que acaba de guardarse, con su regla y su frase
        (proceso/cambios_presencia.py). Si falla, la ficha queda guardada igual."""
        from proceso import cambios_presencia

        try:
            cambio = cambios_presencia.describir(
                str(documento["id"]), cambios_presencia.ahora_utc(), guardado, documento, negadas
            )
            if cambio is not None:
                self.anotar_cambios_presencia([cambio], origen="guardado")
        except Exception:
            registro.exception("%s: cambio de presencia sin anotar", documento.get("id"))

    def en_el_filtro(self, id_: str) -> bool:
        """La ficha es nueva y sigue en el filtro de entrada: el control ya lleva la cuenta de las
        que han pasado (`vistos`), esta no está entre ellas y nunca ha salido en la web. Lo que el
        cerrojo protege de una ficha publicada («con cita») no vale para ella: el filtro puede
        corregirle el día, el lugar o una autoridad (docs/ciclo_de_vida.md). Sin cursor del control
        (una base que no ha pasado por él) ninguna ficha está en el filtro."""
        if self._vistos is None:
            cursor = self.cursor(CURSOR_CONTROL) or {}
            self._vistos = frozenset(cursor["vistos"]) if "vistos" in cursor else False
        vistos = self._vistos
        if not isinstance(vistos, frozenset) or id_ in vistos:
            return False
        return not self.esta_publicada(id_)

    def _con_las_revisiones_de_la_fundida(
        self, documento: Documento, guardado: Documento | None, ahora: datetime,
        vocabulario_modelos: frozenset[str],
    ) -> None:  # fmt: skip
        """Recién fundida una ficha con revisiones a mano, la que queda se vuelve a decidir con
        ellas: se guardó justo antes de marcar la fundida, cuando aún no eran suyas."""
        from proceso import decidir

        destino = documento.get("fusionado_en")
        if not destino or (guardado or {}).get("fusionado_en") == destino:
            return
        if not decidir.con_revisiones(str(documento["id"])):
            return
        queda = self.incidente(decidir.ficha_que_queda(str(destino)))
        if queda is None or "fusionado_en" in queda or "retirado" in queda:
            return
        # El cerrojo mira el último guardado (la que queda, antes de la fundida): se conserva.
        ultimo = self._ultimo_guardado
        self.guardar_incidente(queda, ahora, vocabulario_modelos)
        self._ultimo_guardado = ultimo

    def _restaurar_incidente(self, anterior: Documento) -> None:
        """Vuelve a escribir la versión anterior de una ficha recién guardada (el cerrojo deshace
        una unión o una reapertura). Si con ello vuelve la presencia de antes, el cambio de vuelta
        queda también en presencia_cambios (proceso/cambios_presencia.py)."""
        from proceso import cambios_presencia

        actual = self.incidente(str(anterior["id"]))
        self._escribir_incidente(anterior)
        if actual is None or actual.get("presencia_dron") == anterior.get("presencia_dron"):
            return
        try:
            self.anotar_cambios_presencia(
                [cambios_presencia.deshecho(actual, anterior)], origen="guardado"
            )
        except Exception:
            registro.exception("%s: vuelta de la presencia sin anotar", anterior.get("id"))

    def _escribir_incidente(self, documento: Documento) -> None:
        id_ = str(documento["id"])
        if documento.get("fusionado_en") and "retirado" not in documento:
            self._fundido_en[id_] = str(documento["fusionado_en"])
        else:
            self._fundido_en.pop(id_, None)
        with self._conexion:
            self._guardar_fuentes(documento["fuentes"])
            self._upsert(
                "incidentes",
                {
                    "id": documento["id"],
                    "tipo": documento["tipo"],
                    "estado": documento["estado"]["actual"],
                    "documento": _json(documento),
                },
            )
            self._guardar_afirmaciones(documento["id"], documento.get("afirmaciones", []))

    def _cerrojo(
        self, documento: Documento, guardado: Documento | None, ahora: datetime,
        vocabulario_modelos: frozenset[str],
    ) -> Documento:  # fmt: skip
        """Lo protegido (proceso/protegido.py) frente a la versión guardada. Devuelve lo que se
        escribe: el mismo documento en «observar» o sin nada que retener. Nunca para la recogida.
        Si falla (también si lo retenido no valida), lo apunta y, en «aplicar», retiene la versión
        guardada entera: lo que no se puede comprobar no pasa (EODI-2026-00622, 7/11/2026: la
        escritura pasaba y la fecha revisada a mano se perdía). En «observar» pasa como siempre."""
        from proceso import protegido

        if guardado is None or guardado == documento:
            return documento
        modo = protegido.modo()
        aplica = modo == protegido.APLICAR
        try:
            pasos = protegido.pila()
            veredicto = protegido.juzgar(
                guardado, documento, pasos, self.texto_guardado,
                publicada=not self.en_el_filtro(str(documento["id"])),
            )  # fmt: skip
            for cambio, motivo in veredicto.permitidos:
                self._apuntar_control(
                    f"{protegido.PREFIJO_PERMITIDO}{documento['id']}:{cambio.dato}:"
                    f"{protegido.huella(cambio.dato, documento)}",
                    {"motivo": motivo, "antes": cambio.antes, "despues": cambio.despues,
                     "nivel": cambio.nivel, "pila": pasos, "fecha": _ahora_iso(ahora)},
                    ahora,
                )  # fmt: skip
            for cambio in veredicto.retenidos:
                self._apuntar_control(
                    f"{protegido.PREFIJO_RETENIDO}{documento['id']}:{cambio.dato}:"
                    f"{protegido.huella(cambio.dato, documento)}",
                    {"ficha": documento["id"], "dato": cambio.dato, "nivel": cambio.nivel,
                     "antes": cambio.antes, "despues": cambio.despues, "modo": modo,
                     "quien": pasos[0] if pasos else "", "pila": pasos,
                     "fecha": _ahora_iso(ahora)},
                    ahora,
                )  # fmt: skip
            resultado = documento
            if aplica and veredicto.retenidos:
                resultado = protegido.conservar(documento, guardado, veredicto.retenidos)
                if errores := validar_incidente(resultado, ahora, vocabulario_modelos):
                    raise ValueError(f"lo retenido no valida: {errores[:3]}")
            resultado = self._cerrojo_vuelta(resultado, guardado, pasos, aplica, ahora)
            resultado = self._cerrojo_union(resultado, guardado, pasos, aplica, ahora)
            return self._cerrojo_reapertura(resultado, guardado, pasos, aplica, ahora)
        except Exception as error:
            self._fallo_del_cerrojo(documento, error, ahora)
            if not aplica:
                return documento
            return self._guardada_valida(guardado, ahora, vocabulario_modelos)

    def _guardada_valida(
        self, guardado: Documento, ahora: datetime, vocabulario_modelos: frozenset[str]
    ) -> Documento:
        """La versión guardada que deja el cerrojo cuando no puede comprobar la nueva. Si con la
        regla de hoy ya no valida (una traducción que llegó, una regla nueva: EODI-2026-01037 el
        28/11/2026), la misma regla aplicada a sus propias fuentes (proceso/decidir.aplicar): así el
        cerrojo nunca devuelve algo que la validación rechaza."""
        from proceso import decidir

        respaldo = copy.deepcopy(guardado)
        if not validar_incidente(respaldo, ahora, vocabulario_modelos):
            return respaldo
        id_ = str(guardado["id"])
        confirmada = guardado.get("presencia_dron") == "confirmada"
        return decidir.aplicar(respaldo, decidir.negadas_de(id_), confirmada)

    def _cerrojo_vuelta(
        self, documento: Documento, guardado: Documento, pasos: list[str], aplica: bool,
        ahora: datetime,
    ) -> Documento:  # fmt: skip
        """Una ficha retirada que deja de estarlo sin que nadie lo decida: la versión que rehace
        una extracción o una reconstrucción sale sin `retirado` y la ficha volvía a la web. Solo
        vuelve por una revisión a mano o la reextracción pedida a mano (`protegido.
        por_reposicion`) o, si nunca llegó a salir en la web, con un artículo que la retirada no
        tenía (la nota oficial que llega después de retirarla el filtro por falta de fecha). Si
        no, con el cerrojo en «aplicar» sigue retirada, con la versión nueva debajo."""
        from proceso import protegido

        if "retirado" not in guardado or "retirado" in documento:
            return documento
        if protegido.por_reposicion(pasos):
            return documento
        id_ = str(documento["id"])
        if not self.esta_publicada(id_) and protegido.fuentes_nuevas(guardado, documento):
            return documento
        fecha = str(((guardado["retirado"] or {}).get("fecha") or {}).get("valor") or "")
        self._apuntar_control(
            f"{protegido.PREFIJO_RETENIDO}{id_}:vuelta:{fecha}",
            {"ficha": id_, "dato": "vuelta", "nivel": "retirada", "antes": True, "despues": False,
             "modo": protegido.modo(), "quien": pasos[0] if pasos else "", "pila": pasos,
             "fecha": _ahora_iso(ahora)},
            ahora,
        )  # fmt: skip
        if not aplica:
            return documento
        resultado = {k: v for k, v in documento.items() if k != "episodio"}
        resultado["retirado"] = copy.deepcopy(guardado["retirado"])
        return resultado

    def _cerrojo_union(
        self, documento: Documento, guardado: Documento, pasos: list[str], aplica: bool,
        ahora: datetime,
    ) -> Documento:  # fmt: skip
        """Una ficha que se iba a marcar como fundida en otra con la que hay una unión prohibida,
        por grupos, no se marca; con el cerrojo en «aplicar», la destinataria recién guardada
        vuelve a lo que era y la fusión no se anota."""
        from proceso import protegido

        destino = documento.get("fusionado_en")
        if not destino or destino == guardado.get("fusionado_en"):
            return documento
        if protegido.por_revision(pasos):
            return documento
        ultimo = self._ultimo_guardado
        renumerada = (
            ultimo is not None and ultimo[0] == destino and ultimo[1] is not None
            and ultimo[1].get("fusionado_en") == documento["id"]
            # Si su reapertura se retuvo, sigue colgando: no se ha renumerado nada.
            and "fusionado_en" not in (self.incidente(str(destino)) or {})
        )  # fmt: skip
        prohibida = protegido.union_prohibida(
            self, documento, str(destino), renumerada
        ) or protegido.union_de_manual(self, guardado, str(destino), renumerada)
        if prohibida is None:
            return documento
        self._apuntar_control(
            f"{protegido.PREFIJO_RETENIDO}{documento['id']}:fusionado_en:{destino}",
            {"ficha": documento["id"], "dato": "fusionado_en", "nivel": "union",
             "antes": guardado.get("fusionado_en"), "despues": destino, **prohibida,
             "modo": protegido.modo(), "quien": pasos[0] if pasos else "", "pila": pasos,
             "fecha": _ahora_iso(ahora)},
            ahora,
        )  # fmt: skip
        if not aplica:
            return documento
        self._uniones_retenidas.add((str(documento["id"]), str(destino)))
        if ultimo is not None and ultimo[0] == destino and ultimo[1] is not None:
            self._restaurar_incidente(ultimo[1])
        resultado = {k: v for k, v in documento.items() if k != "fusionado_en"}
        if "fusionado_en" in guardado:
            resultado["fusionado_en"] = guardado["fusionado_en"]
        return resultado

    def _cerrojo_reapertura(
        self, documento: Documento, guardado: Documento, pasos: list[str], aplica: bool,
        ahora: datetime,
    ) -> Documento:  # fmt: skip
        """Una ficha fundida que deja de estarlo sin una revisión a mano ni una separación. Con el
        cerrojo en «aplicar» sigue fundida, la destinataria recién guardada vuelve a lo que era y
        la fusión no se da por revertida."""
        from proceso import protegido

        destino = guardado.get("fusionado_en")
        if not destino or "fusionado_en" in documento:
            return documento
        if protegido.por_revision(pasos) or protegido.por_renumeracion(pasos):
            return documento
        if protegido.es_separacion(self, documento, str(destino)):
            return documento
        self._apuntar_control(
            f"{protegido.PREFIJO_RETENIDO}{documento['id']}:reapertura:{destino}",
            {"ficha": documento["id"], "dato": "reapertura", "nivel": "reapertura",
             "antes": destino, "despues": None, "modo": protegido.modo(),
             "quien": pasos[0] if pasos else "", "pila": pasos, "fecha": _ahora_iso(ahora)},
            ahora,
        )  # fmt: skip
        if not aplica:
            return documento
        self._reaperturas_retenidas.add(str(documento["id"]))
        ultimo = self._ultimo_guardado
        if ultimo is not None and ultimo[0] == destino and ultimo[1] is not None:
            self._restaurar_incidente(ultimo[1])
        return {**documento, "fusionado_en": destino}

    def _apuntar_control(self, clave: str, documento: Documento, ahora: datetime) -> None:
        """Una anotación del cerrojo: cada clave, una vez (la tabla solo crece)."""
        ya = self._conexion.execute(
            "SELECT 1 FROM control_fichas WHERE clave = ? LIMIT 1", (clave,)
        ).fetchone()
        if ya is None:
            with self._conexion:
                self._conexion.execute(
                    "INSERT INTO control_fichas (clave, fecha, documento) VALUES (?, ?, ?)",
                    (clave, _ahora_iso(ahora), _json(documento)),
                )

    def _fallo_del_cerrojo(self, documento: Documento, error: Exception, ahora: datetime) -> None:
        """Lo cuenta para la vigilancia; si ni eso se puede, queda en el registro."""
        from proceso import protegido

        registro.exception("cerrojo de %s: %s", documento.get("id"), str(error)[:200])
        try:
            self._apuntar_control(
                f"{protegido.PREFIJO_FALLO}{documento.get('id')}:{_ahora_iso(ahora)}",
                {"ficha": documento.get("id"), "error": str(error)[:300],
                 "fecha": _ahora_iso(ahora)},
                ahora,
            )  # fmt: skip
        except Exception:
            registro.exception("el fallo del cerrojo no se pudo apuntar")

    def enlaces_de_fusion(self) -> dict[str, str]:
        """{ficha: en la que está fundida}, sin leer los documentos enteros."""
        filas = self._conexion.execute(
            "SELECT id, json_extract(documento, '$.fusionado_en') FROM incidentes "
            "WHERE json_extract(documento, '$.fusionado_en') IS NOT NULL"
        ).fetchall()
        return {str(id_): str(destino) for id_, destino in filas}

    def texto_guardado(self, fuente: Documento) -> str:
        """Lo que queda guardado del artículo de una fuente (su texto completo no se guarda): su
        titular y las frases de la última extracción de su candidato, literales en el texto desde
        `proceso/validacion_ficha.py`."""
        fila = self._conexion.execute(
            "SELECT titular, candidato FROM articulos WHERE url = ? LIMIT 1",
            (fuente.get("enlace"),),
        ).fetchone()
        if fila is None:
            return ""
        titular, candidato = fila
        extraida = self._conexion.execute(
            "SELECT documento FROM extracciones WHERE candidato = ? ORDER BY id DESC LIMIT 1",
            (candidato,),
        ).fetchone()
        campos = (json.loads(extraida[0]).get("campos") or {}) if extraida else {}
        frases = [str(c.get("frase") or "") for c in campos.values() if isinstance(c, dict)]
        return " ".join([str(titular or ""), *frases])

    def _negadas_por_el_control(self, id_: str) -> set[str]:
        """Las fuentes del incidente en que la verificación vigente del control de las fichas lee
        que no se encontró el dron o que se desmiente (proceso/presencia.negadas_por_el_control)."""
        from proceso import presencia

        decision = self.controles(f"verificacion:{id_}").get(f"verificacion:{id_}") or {}
        dato = (decision.get("datos") or {}).get("presencia")
        if decision.get("anulada") or not isinstance(dato, list) or len(dato) < 2:
            return set()
        return {str(dato[1])} if dato[0] in presencia.NIEGAN_CONTROL else set()

    def guardar_ataque_ucrania(self, documento: Documento, ahora: datetime) -> None:
        errores = validar_ataque_ucrania(documento, ahora)
        if errores:
            raise DocumentoInvalido(errores)
        with self._conexion:
            self._guardar_fuentes(documento["fuentes"])
            self._upsert(
                "ataques_ucrania",
                {
                    "id": documento["id"],
                    "sentido": documento["sentido"],
                    "estado": documento["estado"]["actual"],
                    "documento": _json(documento),
                },
            )
            for region in documento.get("regiones", []):
                self._upsert(
                    "regiones_ucrania",
                    {
                        "id": f"{documento['id']}/{region['region']}",
                        "ataque_id": documento["id"],
                        "region": region["region"],
                        "documento": _json(region),
                    },
                )
            self._guardar_afirmaciones(documento["id"], documento.get("afirmaciones", []))

    def guardar_episodio(self, documento: Documento, ahora: datetime) -> None:
        errores = validar_episodio(documento, ahora)
        if errores:
            raise DocumentoInvalido(errores)
        with self._conexion:
            self._upsert("episodios", {"id": documento["id"], "documento": _json(documento)})

    # --- Focos térmicos -------------------------------------------------------

    def guardar_foco_termico(self, impacto_id: str, documento: Documento) -> bool:
        """Guarda la evaluación del impacto si ha cambiado algo más que la hora en que se hizo:
        así el historial solo crece cuando cambia el resultado. True si la ha guardado."""
        errores = sorted(validador_definicion("foco_termico").iter_errors(documento), key=str)
        if errores:
            raise DocumentoInvalido([Error("foco_termico", e.message) for e in errores])
        anterior = self.focos_termicos().get(impacto_id)
        if anterior is not None and _sin_hora(anterior) == _sin_hora(documento):
            return False
        with self._conexion:
            self._upsert(
                "focos_termicos",
                {
                    "id": impacto_id,
                    "resultado": documento["resultado"],
                    "documento": _json(documento),
                },
            )
        return True

    def guardar_focos_casados(self, impacto_id: str, focos: list[Documento]) -> int:
        """Añade los focos que casan con el impacto y aún no estaban. Devuelve cuántos."""
        nuevos = 0
        with self._conexion:
            for foco in focos:
                cursor = self._conexion.execute(
                    "INSERT INTO focos_casados (impacto_id, documento) VALUES (?, ?) "
                    "ON CONFLICT (impacto_id, documento) DO NOTHING",
                    (impacto_id, _json(foco)),
                )
                nuevos += cursor.rowcount
        return nuevos

    def focos_termicos(self) -> dict[str, Documento]:
        filas = self._conexion.execute(
            "SELECT id, documento FROM focos_termicos ORDER BY id"
        ).fetchall()
        return {id_: json.loads(documento) for id_, documento in filas}

    def focos_casados(self, impacto_id: str) -> list[Documento]:
        return self._documentos(
            "SELECT documento FROM focos_casados WHERE impacto_id = ? ORDER BY id", (impacto_id,)
        )

    # --- Fuentes oficiales de detalle ------------------------------------------

    def _guardar_registro(
        self, tabla: str, documento: Documento, errores: list[Error], columnas: dict[str, Any]
    ) -> bool:
        """Guarda el registro si es nuevo o ha cambiado. True si lo ha guardado."""
        if errores:
            raise DocumentoInvalido(errores)
        texto = _json(documento)
        fila = self._conexion.execute(
            f"SELECT documento FROM {tabla} WHERE id = ?", (documento["id"],)
        ).fetchone()
        if fila is not None and fila[0] == texto:
            return False
        with self._conexion:
            self._upsert(tabla, {"id": documento["id"], **columnas, "documento": texto})
        return True

    def guardar_encuentro(self, documento: Documento, ahora: datetime) -> bool:
        return self._guardar_registro(
            "encuentros", documento, validar_encuentro(documento, ahora),
            {"incidente": documento.get("incidente")},
        )  # fmt: skip

    def guardar_estadistica_oficial(self, documento: Documento, ahora: datetime) -> bool:
        return self._guardar_registro(
            "estadisticas_oficiales", documento, validar_estadistica_oficial(documento, ahora), {}
        )

    def guardar_documento_oficial(self, documento: Documento, ahora: datetime) -> bool:
        return self._guardar_registro(
            "documentos_oficiales", documento, validar_documento_oficial(documento, ahora),
            {"estado": documento["estado"]},
        )  # fmt: skip

    def encuentros(self) -> list[Documento]:
        return self._documentos("SELECT documento FROM encuentros ORDER BY id")

    def encuentro(self, id_: str) -> Documento | None:
        encontrados = self._documentos("SELECT documento FROM encuentros WHERE id = ?", (id_,))
        return encontrados[0] if encontrados else None

    def encuentros_de(self, incidente_id: str) -> list[Documento]:
        return self._documentos(
            "SELECT documento FROM encuentros WHERE incidente = ? ORDER BY id", (incidente_id,)
        )

    def documentos_oficiales_de(self, incidente_id: str) -> list[Documento]:
        """Documentos con algún suceso enlazado al incidente."""
        return self._documentos(
            "SELECT documento FROM documentos_oficiales WHERE EXISTS (SELECT 1 FROM "
            "json_each(documento, '$.sucesos') WHERE json_extract(value, '$.incidente') = ?) "
            "ORDER BY id",
            (incidente_id,),
        )

    def estadistica_oficial(self, id_: str) -> Documento | None:
        encontrados = self._documentos(
            "SELECT documento FROM estadisticas_oficiales WHERE id = ?", (id_,)
        )
        return encontrados[0] if encontrados else None

    def estadisticas_oficiales(self) -> list[Documento]:
        return self._documentos("SELECT documento FROM estadisticas_oficiales ORDER BY id")

    def documentos_oficiales(self, estado: str | None = None) -> list[Documento]:
        if estado is None:
            return self._documentos("SELECT documento FROM documentos_oficiales ORDER BY id")
        return self._documentos(
            "SELECT documento FROM documentos_oficiales WHERE estado = ? ORDER BY id", (estado,)
        )

    def documento_oficial(self, id_: str) -> Documento | None:
        encontrados = self._documentos(
            "SELECT documento FROM documentos_oficiales WHERE id = ?", (id_,)
        )
        return encontrados[0] if encontrados else None

    # --- Capa de guerra con lugar ----------------------------------------------

    def guardar_impacto_guerra(self, documento: Documento) -> None:
        errores = sorted(validador(Esquema.IMPACTO_GUERRA).iter_errors(documento), key=str)
        if errores:
            raise DocumentoInvalido([Error(".".join(map(str, e.path)), e.message) for e in errores])
        with self._conexion:
            self._guardar_fuentes(documento["fuentes"])
            self._upsert(
                "impactos_guerra",
                {
                    "id": documento["id"],
                    "lugar_id": documento["lugar"]["id"],
                    "ataque_id": documento.get("ataque"),
                    "documento": _json(documento),
                },
            )

    def impactos_guerra(self) -> list[Documento]:
        return self._documentos("SELECT documento FROM impactos_guerra ORDER BY id")

    def impactos_guerra_en(self, lugar_id: str) -> list[Documento]:
        return self._documentos(
            "SELECT documento FROM impactos_guerra WHERE lugar_id = ? ORDER BY id", (lugar_id,)
        )

    def siguiente_id_impacto_guerra(self, anio: int) -> str:
        prefijo = f"EODI-IG-{anio:04d}-"
        fila = self._conexion.execute(
            "SELECT max(id) FROM impactos_guerra WHERE id LIKE ?", (prefijo + "%",)
        ).fetchone()
        ultimo = int(fila[0][len(prefijo) :]) if fila and fila[0] else 0
        return f"{prefijo}{ultimo + 1:05d}"

    def guardar_restriccion(self, documento: Documento) -> None:
        errores = sorted(validador(Esquema.RESTRICCION_AEROPUERTO).iter_errors(documento), key=str)
        if errores:
            raise DocumentoInvalido([Error(".".join(map(str, e.path)), e.message) for e in errores])
        with self._conexion:
            self._upsert(
                "restricciones_aeropuertos",
                {
                    "id": documento["id"],
                    "aeropuerto": documento["aeropuerto"]["nombre"],
                    "documento": _json(documento),
                },
            )

    def restricciones(self) -> list[Documento]:
        return self._documentos("SELECT documento FROM restricciones_aeropuertos ORDER BY id")

    def mensaje_guerra(self, enlace: str) -> Documento | None:
        fila = self._conexion.execute(
            "SELECT huella, resultado, documento FROM mensajes_guerra WHERE enlace = ?", (enlace,)
        ).fetchone()
        if fila is None:
            return None
        return {"huella": fila[0], "resultado": fila[1], **json.loads(fila[2])}

    def guardar_mensaje_guerra(
        self, enlace: str, canal: str, fecha: str, huella: str, resultado: str,
        documento: Documento,
    ) -> None:  # fmt: skip
        with self._conexion:
            self._conexion.execute(
                "INSERT INTO mensajes_guerra (enlace, canal, fecha, huella, resultado, documento) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (enlace) DO UPDATE SET "
                "huella = excluded.huella, resultado = excluded.resultado, "
                "documento = excluded.documento, fecha = excluded.fecha "
                "WHERE mensajes_guerra.documento IS NOT excluded.documento "
                "OR mensajes_guerra.huella IS NOT excluded.huella",
                (enlace, canal, fecha, huella, resultado, _json(documento)),
            )

    def huellas_mensajes_guerra(self, canal: str) -> dict[str, str]:
        """Enlace → huella de las publicaciones de un canal que ya tienen registro."""
        filas = self._conexion.execute(
            "SELECT enlace, huella FROM mensajes_guerra WHERE canal = ?", (canal,)
        ).fetchall()
        return {f[0]: f[1] for f in filas}

    def mensajes_guerra(self, resultado: str | None = None) -> list[Documento]:
        sql = "SELECT enlace, canal, fecha, huella, resultado, documento FROM mensajes_guerra"
        parametros: tuple[Any, ...] = ()
        if resultado is not None:
            sql += " WHERE resultado = ?"
            parametros = (resultado,)
        filas = self._conexion.execute(sql + " ORDER BY fecha, enlace", parametros).fetchall()
        return [
            {"enlace": e, "canal": c, "fecha": f, "huella": h, "resultado": r, **json.loads(d)}
            for e, c, f, h, r, d in filas
        ]

    # --- Tráfico aéreo y condiciones medidas ------------------------------------

    def _guardar_medicion(
        self,
        tabla: str,
        id_: str,
        documento: Documento,
        columnas: dict[str, Any],
        sin_huella: bool = False,
    ) -> bool:
        """Guarda el documento si ha cambiado algo más que la hora en que se evaluó (y, con
        sin_huella, la huella de lo que usó): el historial solo crece cuando cambia el
        resultado. True si lo ha guardado."""
        fila = self._conexion.execute(
            f"SELECT documento FROM {tabla} WHERE id = ?", (id_,)
        ).fetchone()
        if fila is not None and _sin_hora(json.loads(fila[0]), sin_huella) == _sin_hora(
            documento, sin_huella
        ):
            return False
        with self._conexion:
            self._upsert(tabla, {"id": id_, **columnas, "documento": _json(documento)})
        return True

    def _validar(self, definicion: str, documento: Documento) -> None:
        errores = sorted(validador_definicion(definicion).iter_errors(documento), key=str)
        if errores:
            raise DocumentoInvalido([Error(definicion, e.message) for e in errores])

    def guardar_trafico_aereo(self, incidente_id: str, documento: Documento) -> bool:
        self._validar("trafico_aereo", documento)
        resultado = documento["cierre"]["resultado"]
        return self._guardar_medicion(
            "trafico_aereo", incidente_id, documento, {"resultado": resultado}
        )

    def trafico_aereo(self) -> dict[str, Documento]:
        filas = self._conexion.execute(
            "SELECT id, documento FROM trafico_aereo ORDER BY id"
        ).fetchall()
        return {id_: json.loads(documento) for id_, documento in filas}

    def guardar_condiciones(self, entidad_id: str, documento: Documento) -> bool:
        self._validar("condiciones", documento)
        return self._guardar_medicion("condiciones", entidad_id, documento, {})

    def condiciones(self) -> dict[str, Documento]:
        filas = self._conexion.execute(
            "SELECT id, documento FROM condiciones ORDER BY id"
        ).fetchall()
        return {id_: json.loads(documento) for id_, documento in filas}

    def guardar_deduccion(self, entidad_id: str, tipo: str, documento: Documento) -> bool:
        """Guarda lo deducido de una entidad si ha cambiado el resultado: ni la hora ni la
        huella de lo que usó cuentan (un parte meteorológico nuevo que deja lo deducido igual
        escribía cada hora en el historial unas 400 deducciones idénticas, el 15 de octubre
        de 2026). La huella que manda para no recalcular es la de resultados.jsonl.gz."""
        self._validar("deduccion", documento)
        return self._guardar_medicion(
            "deducciones", entidad_id, documento, {"tipo": tipo}, sin_huella=True
        )

    def deducciones(self, tipo: str | None = None) -> dict[str, Documento]:
        sql = "SELECT id, documento FROM deducciones ORDER BY id"
        parametros: tuple[str, ...] = ()
        if tipo is not None:
            sql, parametros = (
                "SELECT id, documento FROM deducciones WHERE tipo = ? ORDER BY id",
                (tipo,),
            )
        filas = self._conexion.execute(sql, parametros).fetchall()
        return {id_: json.loads(documento) for id_, documento in filas}

    def guardar_tipo_dron(self, incidente_id: str, documento: Documento) -> bool:
        """Guarda el tipo de dron de un incidente si ha cambiado (el historial guarda el
        anterior)."""
        self._validar("tipo_dron", documento)
        return self._guardar_medicion("tipos_dron", incidente_id, documento, {})

    def tipos_dron(self) -> dict[str, Documento]:
        filas = self._conexion.execute(
            "SELECT id, documento FROM tipos_dron ORDER BY id"
        ).fetchall()
        return {id_: json.loads(documento) for id_, documento in filas}

    def guardar_catalogo_vivo(self, id_: str, tipo: str, documento: Documento) -> bool:
        """Guarda un documento del catálogo vivo si ha cambiado. True si lo ha guardado."""
        fila = self._conexion.execute(
            "SELECT documento FROM catalogo_vivo WHERE id = ?", (id_,)
        ).fetchone()
        if fila is not None and json.loads(fila[0]) == documento:
            return False
        with self._conexion:
            self._upsert("catalogo_vivo", {"id": id_, "tipo": tipo, "documento": _json(documento)})
        return True

    def catalogo_vivo(self, tipo: str | None = None) -> dict[str, Documento]:
        """Los documentos del catálogo vivo (de un tipo: catalogo, novedad, tacticas...)."""
        if tipo is None:
            filas = self._conexion.execute(
                "SELECT id, documento FROM catalogo_vivo ORDER BY id"
            ).fetchall()
        else:
            filas = self._conexion.execute(
                "SELECT id, documento FROM catalogo_vivo WHERE tipo = ? ORDER BY id", (tipo,)
            ).fetchall()
        return {id_: json.loads(documento) for id_, documento in filas}

    def guardar_luces_nocturnas(self, ataque_id: str, documento: Documento) -> bool:
        """Guarda las pérdidas de luz de un ataque si han cambiado."""
        for perdida in documento["perdidas"]:
            self._validar("perdida_luz", perdida)
        return self._guardar_medicion("luces_nocturnas", ataque_id, documento, {})

    def luces_nocturnas(self) -> dict[str, Documento]:
        filas = self._conexion.execute(
            "SELECT id, documento FROM luces_nocturnas ORDER BY id"
        ).fetchall()
        return {id_: json.loads(documento) for id_, documento in filas}

    def guardar_anomalia(self, documento: Documento) -> bool:
        self._validar("anomalia_trafico", documento)
        id_ = f"{documento['oaci']}/{documento['inicio']}"
        columnas = {
            "oaci": documento["oaci"], "dia": documento["inicio"][:10],
            "estado": documento["estado"],
        }  # fmt: skip
        return self._guardar_medicion("anomalias_trafico", id_, documento, columnas)

    def anomalias(self, dia: str | None = None) -> list[Documento]:
        if dia is None:
            return self._documentos("SELECT documento FROM anomalias_trafico ORDER BY id")
        return self._documentos(
            "SELECT documento FROM anomalias_trafico WHERE dia = ? ORDER BY id", (dia,)
        )

    def guardar_coberturas(self, version: str, filas: list[Documento]) -> int:
        """Añade la cobertura de cada aeropuerto y día que aún no estaba. Devuelve cuántas."""
        nuevas = 0
        with self._conexion:
            for f in filas:
                cursor = self._conexion.execute(
                    "INSERT INTO cobertura_trafico (oaci, dia, version, vistos, referencia, "
                    "origen_referencia, indice, nivel) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT DO NOTHING",
                    (f["oaci"], f["dia"], version, f["vistos"], f.get("referencia"),
                     f.get("origen_referencia"), f.get("indice"), f["nivel"]),
                )  # fmt: skip
                nuevas += cursor.rowcount
        return nuevas

    def coberturas(self, oaci: str | None = None) -> list[Documento]:
        sql = (
            "SELECT oaci, dia, version, vistos, referencia, origen_referencia, indice, nivel "
            "FROM cobertura_trafico"
        )
        parametros: tuple[Any, ...] = ()
        if oaci is not None:
            sql += " WHERE oaci = ?"
            parametros = (oaci,)
        claves = ("oaci", "dia", "version", "vistos", "referencia", "origen_referencia",
                  "indice", "nivel")  # fmt: skip
        filas = self._conexion.execute(sql + " ORDER BY oaci, dia, version", parametros)
        return [dict(zip(claves, f, strict=True)) for f in filas.fetchall()]

    def registrar_previsiones(self, entradas: list[Documento]) -> int:
        """Añade las previsiones que aún no estaban (una ya registrada no cambia). Devuelve
        cuántas."""
        nuevas = 0
        with self._conexion:
            for entrada in entradas:
                cursor = self._conexion.execute(
                    "INSERT INTO previsiones (id, emitida, documento) VALUES (?, ?, ?) "
                    "ON CONFLICT DO NOTHING",
                    (entrada["id"], entrada["emitida"],
                     json.dumps(entrada, ensure_ascii=False, sort_keys=True)),
                )  # fmt: skip
                nuevas += cursor.rowcount
        return nuevas

    def copias_archivadas(self) -> dict[str, Documento]:
        """Lo vigente de cada enlace: su copia archivada y si el original está caído."""
        filas = self._conexion.execute(
            "SELECT enlace, documento FROM copias_archivadas WHERE id IN "
            "(SELECT max(id) FROM copias_archivadas GROUP BY enlace)"
        )
        return {enlace: json.loads(documento) for enlace, documento in filas.fetchall()}

    def guardar_copias_archivadas(self, resultados: dict[str, Documento], fecha: str) -> int:
        """Apunta los resultados que cambian lo vigente de su enlace; devuelve cuántos."""
        vigentes = self.copias_archivadas()
        nuevas = 0
        with self._conexion:
            for enlace, documento in sorted(resultados.items()):
                if vigentes.get(enlace) == documento:
                    continue
                self._conexion.execute(
                    "INSERT INTO copias_archivadas (enlace, fecha, documento) VALUES (?, ?, ?)",
                    (enlace, fecha, _json(documento)),
                )
                nuevas += 1
        return nuevas

    def controles(self, prefijo: str = "") -> dict[str, Documento]:
        """La decisión vigente de cada clave del control de las fichas que empieza por `prefijo`."""
        filas = self._conexion.execute(
            "SELECT clave, documento FROM control_fichas WHERE id IN "
            "(SELECT max(id) FROM control_fichas WHERE clave LIKE ? GROUP BY clave)",
            (prefijo + "%",),
        )
        return {clave: json.loads(documento) for clave, documento in filas.fetchall()}

    def guardar_controles(self, decisiones: dict[str, Documento], fecha: str) -> int:
        """Apunta las decisiones que cambian la vigente de su clave; devuelve cuántas."""
        vigentes = self.controles()
        nuevas = 0
        with self._conexion:
            for clave, documento in sorted(decisiones.items()):
                if vigentes.get(clave) == documento:
                    continue
                self._conexion.execute(
                    "INSERT INTO control_fichas (clave, fecha, documento) VALUES (?, ?, ?)",
                    (clave, fecha, _json(documento)),
                )
                nuevas += 1
        return nuevas

    def traducciones(self) -> dict[str, Documento]:
        """La traducción de cada cita, por la huella de su texto. Una con restos sin traducir
        (validaciones.traduccion_valida) no cuenta: la cita queda pendiente y se vuelve a pedir;
        la nueva se guarda aparte («<huella>#<n>», la tabla no cambia filas) y vale la primera
        que sirve."""
        filas = self._conexion.execute(
            "SELECT huella, documento FROM traducciones ORDER BY fecha, huella"
        )
        resultado: dict[str, Documento] = {}
        for clave, documento in filas.fetchall():
            huella = clave.split(SEPARADOR_TRADUCCION)[0]
            traduccion = json.loads(documento)
            if huella not in resultado and traduccion_valida(traduccion):
                resultado[huella] = traduccion
        resultado.update(traducciones_revisadas())
        return resultado

    def _traducciones_vigentes(self) -> dict[str, Documento]:
        """`traducciones`, leídas una vez hasta que se guarda una nueva."""
        if self._traducciones_leidas is None:
            self._traducciones_leidas = self.traducciones()
        return self._traducciones_leidas

    def guardar_traducciones(self, traducciones: dict[str, Documento], fecha: str) -> int:
        """Guarda las traducciones nuevas (una cita traducida no cambia; si la guardada no vale,
        la nueva va en otra fila); devuelve cuántas."""
        nuevas = 0
        with self._conexion:
            for huella, documento in sorted(traducciones.items()):
                if not traduccion_valida(documento):
                    continue
                guardadas = [
                    json.loads(fila[0])
                    for fila in self._conexion.execute(
                        "SELECT documento FROM traducciones WHERE huella = ? OR huella LIKE ?",
                        (huella, huella + SEPARADOR_TRADUCCION + "%"),
                    ).fetchall()
                ]
                if any(traduccion_valida(g) for g in guardadas):
                    continue
                clave = f"{huella}{SEPARADOR_TRADUCCION}{len(guardadas)}" if guardadas else huella
                cursor = self._conexion.execute(
                    "INSERT OR IGNORE INTO traducciones (huella, fecha, documento) "
                    "VALUES (?, ?, ?)",
                    (clave, fecha, _json(documento)),
                )
                nuevas += cursor.rowcount
        if nuevas:
            self._traducciones_leidas = None
        return nuevas

    def previsiones(self) -> list[Documento]:
        filas = self._conexion.execute("SELECT documento FROM previsiones ORDER BY id")
        return [json.loads(f[0]) for f in filas.fetchall()]

    def guardar_gnss_diaria(self, version: str, dia: str, filas: list[tuple[str, int, int]]) -> int:
        nuevas = 0
        with self._conexion:
            for celda, aeronaves, degradadas in filas:
                cursor = self._conexion.execute(
                    "INSERT INTO gnss_diaria (dia, celda, version, aeronaves, degradadas) "
                    "VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                    (dia, celda, version, aeronaves, degradadas),
                )
                nuevas += cursor.rowcount
        return nuevas

    def gnss_diaria(self, dia: str | None = None) -> list[Documento]:
        sql = "SELECT dia, celda, version, aeronaves, degradadas FROM gnss_diaria"
        parametros: tuple[Any, ...] = ()
        if dia is not None:
            sql += " WHERE dia = ?"
            parametros = (dia,)
        claves = ("dia", "celda", "version", "aeronaves", "degradadas")
        filas = self._conexion.execute(sql + " ORDER BY dia, celda", parametros)
        return [dict(zip(claves, f, strict=True)) for f in filas.fetchall()]

    def dias_gnss(self, version: str) -> set[str]:
        filas = self._conexion.execute(
            "SELECT DISTINCT dia FROM gnss_diaria WHERE version = ?", (version,)
        ).fetchall()
        return {f[0] for f in filas}

    def guardar_fuente(self, fuente: Documento) -> None:
        """Una fuente de una medición: solo la tabla común, sin los campos por entidad."""
        with self._conexion:
            self._guardar_fuentes([fuente])

    def guardar_afirmaciones(self, entidad_id: str, afirmaciones: list[Documento]) -> None:
        with self._conexion:
            self._guardar_afirmaciones(entidad_id, afirmaciones)

    # --- Recogida ----------------------------------------------------------

    def cursor(self, fuente_id: str) -> Documento | None:
        """Hasta dónde leyó la fuente en la última ejecución."""
        encontrados = self._documentos(
            "SELECT documento FROM cursores WHERE fuente_id = ?", (fuente_id,)
        )
        return encontrados[0] if encontrados else None

    def guardar_cursor(self, fuente_id: str, documento: Documento) -> None:
        if fuente_id == CURSOR_CONTROL:
            self._vistos = None
        with self._conexion:
            self._conexion.execute(
                "INSERT INTO cursores (fuente_id, documento) VALUES (?, ?) "
                "ON CONFLICT (fuente_id) DO UPDATE SET documento = excluded.documento "
                "WHERE cursores.documento IS NOT excluded.documento",
                (fuente_id, _json(documento)),
            )

    def registrar_fallido(self, enlace: str, fuente_id: str, motivo: str, fecha: str) -> None:
        """Parte que el parser no entiende: no se publica, queda aquí con su enlace."""
        with self._conexion:
            self._conexion.execute(
                "INSERT INTO partes_fallidos (enlace, fuente_id, motivo, fecha) "
                "VALUES (?, ?, ?, ?) ON CONFLICT (enlace) DO UPDATE SET "
                "motivo = excluded.motivo, fecha = excluded.fecha, resuelto = 0 "
                "WHERE partes_fallidos.motivo IS NOT excluded.motivo "
                "OR partes_fallidos.fecha IS NOT excluded.fecha OR partes_fallidos.resuelto = 1",
                (enlace, fuente_id, motivo, fecha),
            )

    def resolver_fallido(self, enlace: str) -> None:
        with self._conexion:
            self._conexion.execute(
                "UPDATE partes_fallidos SET resuelto = 1 WHERE enlace = ? AND resuelto = 0",
                (enlace,),
            )

    def fallidos(self, fuente_id: str) -> list[Documento]:
        filas = self._conexion.execute(
            "SELECT enlace, motivo, fecha FROM partes_fallidos "
            "WHERE fuente_id = ? AND resuelto = 0 ORDER BY fecha, enlace",
            (fuente_id,),
        ).fetchall()
        return [{"enlace": e, "motivo": m, "fecha": f} for e, m, f in filas]

    def ataque_con_fuente(self, fuente_id: str) -> Documento | None:
        encontrados = self._documentos(
            "SELECT documento FROM ataques_ucrania WHERE EXISTS ("
            "SELECT 1 FROM json_each(documento, '$.fuentes') "
            "WHERE json_extract(value, '$.id') = ?) ORDER BY id",
            (fuente_id,),
        )
        return encontrados[0] if encontrados else None

    def ataque_con_periodo(self, sentido: str, inicio: str) -> Documento | None:
        """Ataque del mismo sentido cuyo periodo declarado empieza en el mismo instante."""
        encontrados = self._documentos(
            "SELECT documento FROM ataques_ucrania WHERE sentido = ? "
            "AND json_extract(documento, '$.periodo.inicio.valor') = ? ORDER BY id",
            (sentido, inicio),
        )
        return encontrados[0] if encontrados else None

    def siguiente_id_ataque(self, anio: int) -> str:
        prefijo = f"EODI-UA-{anio:04d}-"
        fila = self._conexion.execute(
            "SELECT max(id) FROM ataques_ucrania WHERE id LIKE ?", (prefijo + "%",)
        ).fetchone()
        ultimo = int(fila[0][len(prefijo) :]) if fila and fila[0] else 0
        return f"{prefijo}{ultimo + 1:04d}"

    # --- Noticias ------------------------------------------------------------

    def guardar_articulo(self, articulo: Documento) -> bool:
        """Guarda el artículo si su URL canónica es nueva. True si lo ha guardado."""
        with self._conexion:
            cursor = self._conexion.execute(
                "INSERT INTO articulos (url, medio, fecha, idioma, pais, titular, "
                "titular_normalizado, temas, lugares) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (url) DO NOTHING",
                (
                    articulo["url"],
                    articulo["medio"],
                    articulo["fecha"],
                    articulo.get("idioma"),
                    articulo.get("pais"),
                    articulo["titular"],
                    articulo["titular_normalizado"],
                    _json(articulo.get("temas", [])),
                    _json(articulo.get("lugares", [])),
                ),
            )
        return cursor.rowcount > 0

    def existe_articulo(self, url: str) -> bool:
        fila = self._conexion.execute("SELECT 1 FROM articulos WHERE url = ?", (url,)).fetchone()
        return fila is not None

    def sumar_replica(self, url: str) -> None:
        with self._conexion:
            self._conexion.execute(
                "UPDATE articulos SET replicas = replicas + 1 WHERE url = ?", (url,)
            )

    def titulares_desde(self, fecha: str) -> list[tuple[str, str, str]]:
        """(URL, titular normalizado, fecha) de los artículos publicados desde `fecha`."""
        filas = self._conexion.execute(
            "SELECT url, titular_normalizado, fecha FROM articulos WHERE fecha >= ? "
            "ORDER BY fecha, url",
            (fecha,),
        ).fetchall()
        return [(u, t, f) for u, t, f in filas]

    def asignar_candidato(self, url: str, candidato: str) -> None:
        with self._conexion:
            self._conexion.execute(
                "UPDATE articulos SET candidato = ? WHERE url = ? AND candidato IS NOT ?",
                (candidato, url, candidato),
            )

    def guardar_candidato(self, documento: Documento) -> None:
        with self._conexion:
            self._upsert("candidatos", {"id": documento["id"], "documento": _json(documento)})

    def corregir_candidatos(self, documentos: list[Documento], motivo: str) -> None:
        """Guarda candidatos que cambian por una regla nueva (un candidato que se separa en
        dos, uno que recibe artículos que antes no se situaban) y deja cada cambio en el
        historial con su motivo: la tabla de candidatos no lleva historial automático porque
        cambia con cada artículo nuevo."""
        with self._conexion:
            for documento in documentos:
                fila = self._conexion.execute(
                    "SELECT documento FROM candidatos WHERE id = ?", (documento["id"],)
                ).fetchone()
                nuevo = _json(documento)
                if fila is not None and fila[0] == nuevo:
                    continue
                self._upsert("candidatos", {"id": documento["id"], "documento": nuevo})
                self._conexion.execute(
                    "INSERT INTO historial (tabla, entidad_id, operacion, anterior, nuevo) "
                    "VALUES ('candidatos', ?, ?, ?, ?)",
                    (documento["id"], "alta" if fila is None else "cambio",
                     fila[0] if fila else None, _json({"motivo": motivo, "documento": documento})),
                )  # fmt: skip
                for url in documento["articulos"]:
                    self._conexion.execute(
                        "UPDATE articulos SET candidato = ? WHERE url = ? AND candidato IS NOT ?",
                        (documento["id"], url, documento["id"]),
                    )

    def corregir_lugares_articulo(self, url: str, lugares: list[str], motivo: str) -> bool:
        """Los lugares de un artículo con el nomenclátor de ahora, con el cambio en el
        historial. True si cambian."""
        with self._conexion:
            fila = self._conexion.execute(
                "SELECT lugares FROM articulos WHERE url = ?", (url,)
            ).fetchone()
            if fila is None or json.loads(fila[0]) == lugares:
                return False
            self._conexion.execute(
                "UPDATE articulos SET lugares = ? WHERE url = ?", (_json(lugares), url)
            )
            self._conexion.execute(
                "INSERT INTO historial (tabla, entidad_id, operacion, anterior, nuevo) "
                "VALUES ('articulos', ?, 'cambio', ?, ?)",
                (url, _json({"lugares": json.loads(fila[0])}),
                 _json({"lugares": lugares, "motivo": motivo})),
            )  # fmt: skip
        return True

    def corregir_fecha_articulo(self, url: str, fecha: str, motivo: str) -> bool:
        """La fecha de publicación de un artículo, con la que conste (la anterior queda en el
        historial). True si cambia."""
        with self._conexion:
            fila = self._conexion.execute(
                "SELECT fecha FROM articulos WHERE url = ?", (url,)
            ).fetchone()
            if fila is None or fila[0] == fecha:
                return False
            self._conexion.execute("UPDATE articulos SET fecha = ? WHERE url = ?", (fecha, url))
            self._conexion.execute(
                "INSERT INTO historial (tabla, entidad_id, operacion, anterior, nuevo) "
                "VALUES ('articulos', ?, 'cambio', ?, ?)",
                (url, _json({"fecha": fila[0]}), _json({"fecha": fecha, "motivo": motivo})),
            )
        return True

    def candidatos_desde(self, fecha: str) -> list[Documento]:
        """Candidatos con actividad desde `fecha`: los que aún pueden crecer."""
        return self._documentos(
            "SELECT documento FROM candidatos "
            "WHERE json_extract(documento, '$.ultimo') >= ? ORDER BY id",
            (fecha,),
        )

    def candidatos(self) -> list[Documento]:
        return self._documentos("SELECT documento FROM candidatos ORDER BY id")

    def articulos(self) -> list[Documento]:
        return self._articulos("")

    def articulos_de(self, urls: list[str]) -> list[Documento]:
        """Los artículos con esas URL, en orden de fecha."""
        return self._articulos(
            "WHERE url IN (SELECT value FROM json_each(?))", (_json(sorted(set(urls))),)
        )

    def _articulos(self, donde: str, parametros: tuple[Any, ...] = ()) -> list[Documento]:
        filas = self._conexion.execute(
            "SELECT url, medio, fecha, idioma, pais, titular, temas, lugares, replicas, candidato "
            f"FROM articulos {donde} ORDER BY fecha, url",
            parametros,
        ).fetchall()
        claves = ("url", "medio", "fecha", "idioma", "pais", "titular", "temas", "lugares")
        return [
            {
                **dict(zip(claves, fila[:6], strict=False)),
                "temas": json.loads(fila[6]),
                "lugares": json.loads(fila[7]),
                "replicas": fila[8],
                "candidato": fila[9],
            }
            for fila in filas
        ]

    # --- Extractor ------------------------------------------------------------

    def registrar_llamada(self, llamada: Documento) -> None:
        """Anota una llamada; con «modelo» (y «escalada»), también qué modelo la hizo."""
        with self._conexion:
            cursor = self._conexion.execute(
                "INSERT INTO llamadas_extractor (fecha, modo, candidato, lote, entrada, salida, "
                "escritura_cache, lectura_cache, coste) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    llamada["fecha"], llamada["modo"], llamada["candidato"],
                    int(llamada["lote"]), llamada["entrada"], llamada["salida"],
                    llamada["escritura_cache"], llamada["lectura_cache"], llamada["coste"],
                ),
            )  # fmt: skip
            if llamada.get("modelo"):
                self._conexion.execute(
                    "INSERT INTO llamadas_modelo (llamada, modelo, escalada) VALUES (?, ?, ?)",
                    (cursor.lastrowid, llamada["modelo"], int(bool(llamada.get("escalada")))),
                )

    def gastado_modelo(self, prefijo: str, dia: str) -> float:
        """Dólares que gastó hoy (`dia`, AAAA-MM-DD) un modelo, en todos los modos salvo los que
        llevan su propio cupo (CUPOS_PROPIOS: no cuentan contra el tope del experto)."""
        if not prefijo:
            return 0.0
        fila = self._conexion.execute(
            "SELECT coalesce(sum(l.coste), 0) FROM llamadas_extractor l JOIN llamadas_modelo m "
            "ON m.llamada = l.id WHERE substr(l.fecha, 1, 10) = ? AND m.modelo LIKE ? || '%' "
            f"AND l.modo NOT IN ({_CUPOS})",
            (dia, prefijo),
        ).fetchone()
        return float(fila[0])

    def llamadas_por_modelo(self, desde: str, hasta: str) -> list[Documento]:
        """Llamadas, escaladas y gasto de cada modelo con fecha en [desde, hasta)."""
        filas = self._conexion.execute(
            "SELECT coalesce(m.modelo, ''), count(*), coalesce(sum(m.escalada), 0), "
            "coalesce(sum(l.coste), 0) FROM llamadas_extractor l LEFT JOIN llamadas_modelo m "
            "ON m.llamada = l.id WHERE l.fecha >= ? AND l.fecha < ? GROUP BY 1 ORDER BY 1",
            (desde, hasta),
        ).fetchall()
        return [
            {"modelo": f[0], "llamadas": int(f[1]), "escaladas": int(f[2]), "coste": float(f[3])}
            for f in filas
        ]

    def gasto_entre(self, desde: str, hasta: str) -> float:
        """Dólares de todas las llamadas (todos los modos y modelos) con día UTC en [desde, hasta]
        (AAAA-MM-DD)."""
        fila = self._conexion.execute(
            "SELECT coalesce(sum(coste), 0) FROM llamadas_extractor WHERE substr(fecha, 1, 10) "
            "BETWEEN ? AND ?",
            (desde, hasta),
        ).fetchone()
        return float(fila[0])

    def gastado(self, modo: str, dia: str | None = None) -> float:
        """Dólares gastados en un modo; con `dia` (AAAA-MM-DD), solo ese día UTC. Las llamadas al
        experto (escaladas) no cuentan: van solo contra su tope (modelo/coste.py)."""
        sql = (
            "SELECT coalesce(sum(coste), 0) FROM llamadas_extractor WHERE modo = ? AND id NOT IN "
            "(SELECT llamada FROM llamadas_modelo WHERE escalada = 1)"
        )
        parametros: tuple[Any, ...] = (modo,)
        if dia is not None:
            sql += " AND substr(fecha, 1, 10) = ?"
            parametros += (dia,)
        return float(self._conexion.execute(sql, parametros).fetchone()[0])

    def gastos_del_mes(self, mes: str, hoy: str, prefijo_experto: str
                       ) -> tuple[float, dict[str, float], float]:  # fmt: skip
        """Lo gastado en el mes (AAAA-MM, UTC): en total (con hoy); antes de hoy (AAAA-MM-DD), por
        modo sin las llamadas al experto; y antes de hoy, del experto (por su prefijo)."""
        total = self._conexion.execute(
            "SELECT coalesce(sum(coste), 0) FROM llamadas_extractor WHERE substr(fecha, 1, 7) = ? "
            f"AND modo NOT IN ({_FUERA})",
            (mes,),
        ).fetchone()[0]
        modos = self._conexion.execute(
            "SELECT modo, coalesce(sum(coste), 0) FROM llamadas_extractor WHERE "
            "substr(fecha, 1, 7) = ? AND substr(fecha, 1, 10) < ? AND (id NOT IN "
            "(SELECT llamada FROM llamadas_modelo WHERE escalada = 1) "
            f"OR modo IN ({_CUPOS})) GROUP BY modo",
            (mes, hoy),
        ).fetchall()
        experto = 0.0
        if prefijo_experto:
            experto = self._conexion.execute(
                "SELECT coalesce(sum(l.coste), 0) FROM llamadas_extractor l JOIN llamadas_modelo m "
                "ON m.llamada = l.id WHERE substr(l.fecha, 1, 7) = ? "
                "AND substr(l.fecha, 1, 10) < ? AND m.modelo LIKE ? || '%' "
                f"AND l.modo NOT IN ({_CUPOS})",
                (mes, hoy, prefijo_experto),
            ).fetchone()[0]
        return float(total), {str(m): float(g) for m, g in modos}, float(experto)

    def gastado_experto_en(self, modo: str, dia: str) -> float:
        """Dólares que gastó el experto (llamadas escaladas) en un modo el día `dia` (UTC)."""
        fila = self._conexion.execute(
            "SELECT coalesce(sum(coste), 0) FROM llamadas_extractor WHERE modo = ? AND "
            "substr(fecha, 1, 10) = ? AND id IN (SELECT llamada FROM llamadas_modelo WHERE "
            "escalada = 1)",
            (modo, dia),
        ).fetchone()
        return float(fila[0])

    def llamadas(self) -> list[Documento]:
        filas = self._conexion.execute(
            "SELECT fecha, modo, candidato, lote, entrada, salida, escritura_cache, "
            "lectura_cache, coste FROM llamadas_extractor ORDER BY id"
        ).fetchall()
        claves = ("fecha", "modo", "candidato", "lote", "entrada", "salida",
                  "escritura_cache", "lectura_cache", "coste")  # fmt: skip
        return [dict(zip(claves, fila, strict=True)) for fila in filas]

    def ultima_llamada(self, modo: str) -> str | None:
        """La fecha de la última llamada al extractor en un modo, o None."""
        fila = self._conexion.execute(
            "SELECT max(fecha) FROM llamadas_extractor WHERE modo = ?", (modo,)
        ).fetchone()
        return fila[0] if fila else None

    def ultima_alta(self, tabla: str) -> str | None:
        """La fecha del último alta del historial en una tabla (un incidente nuevo), o None."""
        fila = self._conexion.execute(
            "SELECT max(fecha) FROM historial WHERE tabla = ? AND operacion = 'alta'", (tabla,)
        ).fetchone()
        return fila[0] if fila else None

    def altas_desde(self, tabla: str, fecha: str) -> int:
        """Cuántas altas del historial tiene la tabla desde `fecha` (ISO)."""
        fila = self._conexion.execute(
            "SELECT count(DISTINCT entidad_id) FROM historial "
            "WHERE tabla = ? AND operacion = 'alta' AND fecha >= ?",
            (tabla, fecha),
        ).fetchone()
        return int(fila[0])

    def candidatos_nuevos_desde(self, fecha: str) -> int:
        """Cuántos candidatos empiezan (su primer artículo) desde `fecha` (ISO)."""
        fila = self._conexion.execute(
            "SELECT count(*) FROM candidatos WHERE json_extract(documento, '$.inicio') >= ?",
            (fecha,),
        ).fetchone()
        return int(fila[0])

    def articulos_candidatos_entre(self, desde: str, hasta: str) -> int:
        """Cuántos artículos de algún candidato tienen fecha en [desde, hasta) (ISO)."""
        fila = self._conexion.execute(
            "SELECT count(*) FROM articulos WHERE fecha >= ? AND fecha < ? "
            "AND candidato IS NOT NULL",
            (desde, hasta),
        ).fetchone()
        return int(fila[0])

    def articulos_candidatos_desde(self, fecha: str) -> int:
        """Cuántos artículos de algún candidato tienen fecha desde `fecha` (ISO)."""
        fila = self._conexion.execute(
            "SELECT count(*) FROM articulos WHERE fecha >= ? AND candidato IS NOT NULL", (fecha,)
        ).fetchone()
        return int(fila[0])

    def articulos_por_candidato_desde(self, fecha: str) -> dict[str, int]:
        """Cuántos artículos con fecha desde `fecha` (ISO) tiene cada candidato."""
        filas = self._conexion.execute(
            "SELECT candidato, count(*) FROM articulos WHERE fecha >= ? AND candidato IS NOT NULL "
            "GROUP BY candidato",
            (fecha,),
        ).fetchall()
        return {str(f[0]): int(f[1]) for f in filas}

    def guardar_extraccion(
        self, candidato: str, fecha: str, version: str, huella: str, valida: bool,
        documento: Documento,
    ) -> None:  # fmt: skip
        with self._conexion:
            self._conexion.execute(
                "INSERT INTO extracciones (candidato, fecha, version, huella, valida, documento) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (candidato, fecha, version, huella, int(valida), _json(documento)),
            )

    def candidatos_extraidos_desde(self, fecha: str) -> list[str]:
        """Los candidatos con alguna extracción desde esa fecha (ISO), por orden de llegada."""
        filas = self._conexion.execute(
            "SELECT candidato FROM extracciones WHERE fecha >= ? GROUP BY candidato "
            "ORDER BY MIN(id)",
            (fecha,),
        ).fetchall()
        return [str(f[0]) for f in filas]

    def fechas_extraccion(self, desde: str) -> dict[str, list[str]]:
        """Las fechas de las extracciones de cada candidato desde `desde` (ISO UTC): lo que lee la
        comprobación W de la auditoría (proceso/auditoria_fichas.perdidos_al_extraer)."""
        resultado: dict[str, list[str]] = {}
        for candidato, fecha in self._conexion.execute(
            "SELECT candidato, fecha FROM extracciones WHERE fecha >= ? ORDER BY id", (desde,)
        ).fetchall():
            resultado.setdefault(candidato, []).append(fecha)
        return resultado

    def extracciones(self, candidato: str) -> list[Documento]:
        filas = self._conexion.execute(
            "SELECT fecha, version, huella, valida, documento FROM extracciones "
            "WHERE candidato = ? ORDER BY id",
            (candidato,),
        ).fetchall()
        return [
            {"fecha": f, "version": v, "huella": h, "valida": bool(ok), **json.loads(d)}
            for f, v, h, ok, d in filas
        ]

    def vocabulario(self, tipo: str) -> dict[str, Documento]:
        filas = self._conexion.execute(
            "SELECT clave, documento FROM vocabulario WHERE tipo = ? ORDER BY clave", (tipo,)
        ).fetchall()
        return {clave: json.loads(documento) for clave, documento in filas}

    def ampliar_vocabulario(self, tipo: str, clave: str, documento: Documento) -> bool:
        """Añade la entrada si la clave es nueva. True si la ha añadido."""
        with self._conexion:
            cursor = self._conexion.execute(
                "INSERT INTO vocabulario (tipo, clave, documento) VALUES (?, ?, ?) "
                "ON CONFLICT (tipo, clave) DO NOTHING",
                (tipo, clave, _json(documento)),
            )
        return cursor.rowcount > 0

    def registrar_fusion(
        self, fecha: str, absorbido: str, destino: str, motivo: str, fuentes: list[str],
        instantanea: Documento | None = None,
    ) -> None:  # fmt: skip
        """Anota una fusión con las fuentes que el absorbido aportó al destino (salvo la que el
        cerrojo acaba de retener: esa no se ha hecho). `instantanea`: las dos fichas justo antes
        de unirse («absorbido», «destino») y la que queda justo después («despues»), para poder
        deshacerla dejando todo como estaba (proceso/incidentes.revertir)."""
        if (absorbido, destino) in self._uniones_retenidas:
            self._uniones_retenidas.discard((absorbido, destino))
            return
        with self._conexion:
            self._conexion.execute(
                "INSERT INTO fusiones (fecha, absorbido, destino, motivo, fuentes, instantanea) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (fecha, absorbido, destino, motivo, _json(fuentes),
                 _json(instantanea) if instantanea is not None else None),
            )  # fmt: skip

    def ampliar_fusion(self, absorbido: str, fuentes: Iterable[str]) -> None:
        """Suma a la unión vigente de `absorbido` las fuentes que la ficha que queda ha vuelto a
        recibir por ella: al deshacerla se van también (proceso/incidentes.revertir)."""
        fila = self._conexion.execute(
            "SELECT id, fuentes FROM fusiones WHERE absorbido = ? AND revertida = 0 "
            "ORDER BY id DESC LIMIT 1",
            (absorbido,),
        ).fetchone()
        if fila is None:
            return
        id_, antes = fila
        ya = json.loads(antes)
        nuevas = [f for f in fuentes if f not in ya]
        if nuevas:
            with self._conexion:
                self._conexion.execute(
                    "UPDATE fusiones SET fuentes = ? WHERE id = ?", (_json([*ya, *nuevas]), id_)
                )

    def instantanea_de_fusion(self, absorbido: str) -> Documento | None:
        """La instantánea de la unión vigente de `absorbido`: la que guardó la unión o, en las
        anteriores al 10 de noviembre de 2026, la que se saca del historial de la ficha que queda
        (la versión justo antes y justo después de recibir las fuentes aportadas). None si no hay
        unión vigente o no se puede saber."""
        fila = self._conexion.execute(
            "SELECT destino, fuentes, instantanea FROM fusiones "
            "WHERE absorbido = ? AND revertida = 0 ORDER BY id DESC LIMIT 1",
            (absorbido,),
        ).fetchone()
        if fila is None:
            return None
        destino, fuentes, instantanea = fila
        if instantanea:
            guardada: Documento = json.loads(instantanea)
            return guardada
        aportadas = set(json.loads(fuentes))
        if not aportadas:
            return None
        versiones = self._conexion.execute(
            "SELECT anterior, nuevo FROM historial WHERE tabla = 'incidentes' "
            "AND entidad_id = ? AND operacion = 'cambio' ORDER BY id DESC",
            (destino,),
        )
        for anterior, nuevo in versiones:
            if anterior is None:
                continue
            antes, despues = json.loads(anterior), json.loads(nuevo)
            tenia = {f["id"] for f in antes.get("fuentes", [])}
            tiene = {f["id"] for f in despues.get("fuentes", [])}
            if aportadas <= tiene and not aportadas & tenia:
                return {"destino": antes, "despues": despues}
        return None

    def revertir_fusion(self, absorbido: str) -> None:
        """Da la fusión por revertida (salvo si el cerrojo acaba de retener la reapertura)."""
        if absorbido in self._reaperturas_retenidas:
            self._reaperturas_retenidas.discard(absorbido)
            return
        with self._conexion:
            self._conexion.execute(
                "UPDATE fusiones SET revertida = 1 WHERE absorbido = ? AND revertida = 0",
                (absorbido,),
            )

    def fusiones(self) -> list[Documento]:
        """Las fusiones anotadas, sin su instantánea (`instantanea_de_fusion`)."""
        filas = self._conexion.execute(
            "SELECT fecha, absorbido, destino, motivo, fuentes, revertida FROM fusiones ORDER BY id"
        ).fetchall()
        return [
            {"fecha": f, "absorbido": a, "destino": d, "motivo": m,
             "fuentes": json.loads(fu), "revertida": bool(r)}
            for f, a, d, m, fu, r in filas
        ]  # fmt: skip

    # --- Lo publicado (docs/ciclo_de_vida.md) ------------------------------------------------

    def publicado(self) -> dict[str, Documento]:
        """{ficha: fila} de lo publicado, sin el documento interno (`publicado_interno`)."""
        filas = self._conexion.execute(
            "SELECT id, estado, fichero, entrada, detalle, primera, fecha FROM publicado "
            "ORDER BY id"
        ).fetchall()
        return {
            str(id_): {"id": str(id_), "estado": estado, "fichero": fichero,
                       "entrada": json.loads(entrada), "detalle": json.loads(detalle),
                       "primera": primera, "fecha": fecha}
            for id_, estado, fichero, entrada, detalle, primera, fecha in filas
        }  # fmt: skip

    def estados_publicados(self) -> dict[str, str]:
        """{ficha: estado} de lo publicado, sin leer las entradas."""
        filas = self._conexion.execute("SELECT id, estado FROM publicado").fetchall()
        return {str(id_): str(estado) for id_, estado in filas}

    def primeras_publicaciones(self) -> dict[str, str]:
        """{ficha: desde cuándo está publicada} (ISO UTC), para saber si un cambio se hizo con la
        ficha ya en la web (proceso/protegido.cambios_sin_permiso). Las que ya estaban publicadas
        cuando se sembró la tabla (las de fecha más antigua) cuentan desde siempre: «»."""
        filas = self._conexion.execute("SELECT id, primera FROM publicado").fetchall()
        siembra = min((str(primera) for _, primera in filas), default="")
        return {str(id_): "" if str(primera) == siembra else str(primera) for id_, primera in filas}

    def esta_publicada(self, id_: str) -> bool:
        """La ficha ha salido alguna vez en la web (tiene dirección publicada)."""
        fila = self._conexion.execute(
            "SELECT 1 FROM publicado WHERE id = ? LIMIT 1", (id_,)
        ).fetchone()
        return fila is not None

    def sale_en_la_web(self, id_: str) -> bool:
        """La ficha tiene ahora su página en la web: está publicada, no unida a otra ni
        retirada."""
        fila = self._conexion.execute(
            "SELECT estado FROM publicado WHERE id = ? LIMIT 1", (id_,)
        ).fetchone()
        return fila is not None and fila[0] == "publicada"

    def publicado_interno(self, ids: Iterable[str]) -> dict[str, Documento]:
        """El documento interno de la versión publicada de esas fichas."""
        resultado: dict[str, Documento] = {}
        lista = sorted(set(ids))
        for i in range(0, len(lista), 500):
            trozo = lista[i : i + 500]
            filas = self._conexion.execute(
                f"SELECT id, interno FROM publicado WHERE id IN ({','.join('?' * len(trozo))})",
                trozo,
            ).fetchall()
            resultado.update({str(id_): json.loads(interno) for id_, interno in filas})
        return resultado

    def guardar_publicado(
        self, id_: str, estado: str, fichero: str, entrada: Documento, interno: Documento,
        detalle: Documento, fecha: str,
    ) -> bool:  # fmt: skip
        """Pone la fila de la ficha en lo publicado. No toca una fila igual (la fecha es la del
        último cambio) y conserva la fecha de la primera publicación. True si cambió algo.

        La primera publicación es la hora en que se guarda, no `fecha` (el principio de la
        recogida): lo que el filtro de entrada cambió antes en la misma recogida no se hizo con la
        ficha en la web. Con `fecha`, la bajada de estado de EODI-2026-00997 (13:34 del 24/11)
        contó como hecha tras publicarse (13:17, principio de la recogida) y la retuvo el cerrojo
        (X). Una `fecha` posterior (las pruebas) manda."""
        cursor = self._conexion.execute(
            "INSERT INTO publicado "
            "(id, estado, fichero, entrada, interno, detalle, primera, fecha) "
            "VALUES (?, ?, ?, ?, ?, ?, MAX(?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now')), ?) "
            "ON CONFLICT (id) DO UPDATE SET estado = excluded.estado, "
            "fichero = excluded.fichero, "
            "entrada = excluded.entrada, interno = excluded.interno, detalle = excluded.detalle, "
            "fecha = excluded.fecha "
            "WHERE publicado.estado IS NOT excluded.estado "
            "OR publicado.fichero IS NOT excluded.fichero "
            "OR publicado.entrada IS NOT excluded.entrada "
            "OR publicado.interno IS NOT excluded.interno "
            "OR publicado.detalle IS NOT excluded.detalle",
            (id_, estado, fichero, _json(entrada), _json(interno), _json(detalle), fecha, fecha),
        )
        self._conexion.commit()
        return cursor.rowcount > 0

    def cambiar_estado_publicado(
        self, id_: str, estado: str, detalle: Documento, fecha: str
    ) -> bool:
        """Cambia el estado de una fila (unida, retirada) sin tocar su última entrada publicada."""
        cursor = self._conexion.execute(
            "UPDATE publicado SET estado = ?, detalle = ?, fecha = ? WHERE id = ? "
            "AND (estado IS NOT ? OR detalle IS NOT ?)",
            (estado, _json(detalle), fecha, id_, estado, _json(detalle)),
        )
        self._conexion.commit()
        return cursor.rowcount > 0

    def siguiente_id_incidente(self, anio: int) -> str:
        prefijo = f"EODI-{anio:04d}-"
        fila = self._conexion.execute(
            "SELECT max(id) FROM incidentes WHERE id LIKE ?", (prefijo + "%",)
        ).fetchone()
        ultimo = int(fila[0][len(prefijo) :]) if fila and fila[0] else 0
        return f"{prefijo}{ultimo + 1:05d}"

    def siguiente_id_episodio(self, anio: int) -> str:
        """El siguiente número del año, contando también los episodios purgados, que siguen
        en el historial: un identificador que llegó a publicarse no vuelve a usarse."""
        prefijo = f"EODI-EP-{anio:04d}-"
        fila = self._conexion.execute(
            "SELECT max(id) FROM (SELECT id FROM episodios WHERE id LIKE ? "
            "UNION SELECT entidad_id FROM historial "
            "WHERE tabla = 'episodios' AND entidad_id LIKE ?)",
            (prefijo + "%", prefijo + "%"),
        ).fetchone()
        ultimo = int(fila[0][len(prefijo) :]) if fila and fila[0] else 0
        return f"{prefijo}{ultimo + 1:04d}"

    def purgar_episodios_deshechos(self, ahora: datetime) -> list[str]:
        """Quita los episodios deshechos, que ningún incidente enlaza. Es la única baja de la
        base: cada uno queda antes en el historial, como cambio a una marca de purgado, con su
        documento, y su número no se reutiliza (siguiente_id_episodio). Devuelve los quitados."""
        filas = self._conexion.execute("SELECT id, documento FROM episodios ORDER BY id").fetchall()
        purgados = [id_ for id_, documento in filas if "deshecho" in json.loads(documento)]
        if not purgados:
            return []
        marca = _json({"purgado": ahora.strftime("%Y-%m-%dT%H:%MZ")})
        huecos = ", ".join("?" for _ in purgados)
        with self._conexion:
            self._conexion.execute(
                "INSERT INTO historial (tabla, entidad_id, operacion, anterior, nuevo) "
                "SELECT 'episodios', id, 'cambio', documento, ? FROM episodios "
                f"WHERE id IN ({huecos})",
                (marca, *purgados),
            )
            self._conexion.execute("DROP TRIGGER episodios_sin_delete")
            self._conexion.execute(f"DELETE FROM episodios WHERE id IN ({huecos})", purgados)
            # Todo en la misma transacción: el disparador vuelve antes de confirmarla.
            self._conexion.execute(_SIN_DELETE.format(t="episodios"))
        return purgados

    # --- Lectura ------------------------------------------------------------

    def _documentos(self, sql: str, parametros: tuple[Any, ...] = ()) -> list[Documento]:
        filas = self._conexion.execute(sql, parametros).fetchall()
        return [json.loads(fila[0]) for fila in filas]

    def incidente(self, id_: str) -> Documento | None:
        encontrados = self._documentos("SELECT documento FROM incidentes WHERE id = ?", (id_,))
        return encontrados[0] if encontrados else None

    def incidentes(self) -> list[Documento]:
        return self._documentos("SELECT documento FROM incidentes ORDER BY id")

    def ataques_ucrania(self) -> list[Documento]:
        return self._documentos("SELECT documento FROM ataques_ucrania ORDER BY id")

    def regiones_ucrania(self, ataque_id: str) -> list[Documento]:
        return self._documentos(
            "SELECT documento FROM regiones_ucrania WHERE ataque_id = ? ORDER BY region",
            (ataque_id,),
        )

    def episodios(self) -> list[Documento]:
        return self._documentos("SELECT documento FROM episodios ORDER BY id")

    def fuentes(self) -> dict[str, Documento]:
        return {f["id"]: f for f in self._documentos("SELECT documento FROM fuentes ORDER BY id")}

    def afirmaciones(self, entidad_id: str) -> list[Documento]:
        return self._documentos(
            "SELECT documento FROM afirmaciones WHERE entidad_id = ? ORDER BY id", (entidad_id,)
        )

    # --- Exportación ---------------------------------------------------------

    def todas_las_afirmaciones(self) -> list[tuple[str, Documento]]:
        """(entidad, afirmación) de todas, también las que ya no están en su entidad."""
        filas = self._conexion.execute(
            "SELECT entidad_id, documento FROM afirmaciones ORDER BY entidad_id, id"
        ).fetchall()
        return [(entidad, json.loads(documento)) for entidad, documento in filas]

    def todas_las_regiones_ucrania(self) -> list[tuple[str, Documento]]:
        filas = self._conexion.execute(
            "SELECT ataque_id, documento FROM regiones_ucrania ORDER BY ataque_id, region"
        ).fetchall()
        return [(ataque, json.loads(documento)) for ataque, documento in filas]

    def todos_los_fallidos(self) -> list[Documento]:
        filas = self._conexion.execute(
            "SELECT enlace, fuente_id, motivo, fecha, resuelto FROM partes_fallidos "
            "ORDER BY fuente_id, fecha, enlace"
        ).fetchall()
        return [
            {"enlace": e, "fuente_id": f, "motivo": m, "fecha": d, "resuelto": bool(r)}
            for e, f, m, d, r in filas
        ]

    def ultimo_cambio(self) -> str | None:
        """Fecha (UTC) del último cambio registrado en el historial."""
        fila = self._conexion.execute("SELECT max(fecha) FROM historial").fetchone()
        return str(fila[0]) if fila and fila[0] else None

    def anotar_motivo(
        self, tabla: str, entidad_id: str, anterior: Documento, nuevo: Documento, motivo: str
    ) -> None:
        """Deja en el historial el motivo de un cambio por una regla (los campos que cambian,
        antes y después): el documento ya guardado lleva su propia versión anterior."""
        with self._conexion:
            self._conexion.execute(
                "INSERT INTO historial (tabla, entidad_id, operacion, anterior, nuevo) "
                "VALUES (?, ?, 'cambio', ?, ?)",
                (tabla, entidad_id, _json(anterior), _json({**nuevo, "motivo": motivo})),
            )

    def anotar_cambios_presencia(self, cambios: Iterable[Any], origen: str) -> None:
        """Guarda cambios de presencia (proceso/cambios_presencia.Cambio)."""
        with self._conexion:
            self._conexion.executemany(
                "INSERT INTO presencia_cambios (incidente, fecha, de, a, regla, fuente_id, frase, "
                "enlace, medio, anterior, origen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (c.incidente, c.fecha, c.de, c.a, c.regla, c.fuente_id, c.frase, c.enlace,
                     c.medio, int(c.anterior), origen)
                    for c in cambios
                ],
            )  # fmt: skip

    def cambios_presencia(self, ids: Iterable[str] | None = None) -> dict[str, list[Documento]]:
        """{ficha: [cambio...]} de la tabla presencia_cambios, por orden."""
        filas = self._conexion.execute(
            "SELECT id, incidente, fecha, de, a, regla, fuente_id, frase, enlace, medio, anterior "
            "FROM presencia_cambios ORDER BY fecha, id"
        ).fetchall()
        quiero = None if ids is None else set(ids)
        resultado: dict[str, list[Documento]] = {}
        for id_, incidente, fecha, de, a, regla, fuente_id, frase, enlace, medio, anterior in filas:
            if quiero is not None and incidente not in quiero:
                continue
            resultado.setdefault(str(incidente), []).append(
                {"id": id_, "fecha": fecha, "de": de, "a": a, "regla": regla,
                 "fuente_id": fuente_id, "frase": frase, "enlace": enlace, "medio": medio,
                 "anterior": bool(anterior)}
            )  # fmt: skip
        return resultado

    def primer_cambio_de_presencia(self) -> str | None:
        """La fecha del primer cambio guardado en la tabla presencia_cambios por el guardado
        (los anteriores salen del historial); None si no hay ninguno."""
        fila = self._conexion.execute(
            "SELECT min(fecha) FROM presencia_cambios WHERE origen = 'guardado'"
        ).fetchone()
        return str(fila[0]) if fila and fila[0] else None

    def motivos_guardados(self) -> dict[str, list[tuple[str, str]]]:
        """{ficha: [(fecha, motivo)...]} de los motivos que dejaron las reglas en el historial
        (`anotar_motivo`, tabla incidentes_motivos), por orden."""
        resultado: dict[str, list[tuple[str, str]]] = {}
        for entidad_id, fecha, motivo in self._conexion.execute(
            "SELECT entidad_id, fecha, json_extract(nuevo, '$.motivo') FROM historial "
            "WHERE tabla = 'incidentes_motivos' ORDER BY id"
        ):
            resultado.setdefault(str(entidad_id), []).append((str(fecha), str(motivo or "")))
        return resultado

    def versiones_con_cambio_de_presencia(
        self, hasta: str | None
    ) -> Iterator[tuple[str, str, Documento, Documento]]:
        """(ficha, fecha, versión anterior, versión nueva) de cada cambio de la presencia del dron
        que guardó el historial antes de `hasta` (sin él, todos), por orden."""
        cursor = self._conexion.execute(
            "SELECT entidad_id, fecha, anterior, nuevo FROM historial "
            "WHERE tabla = 'incidentes' AND operacion = 'cambio' AND (? IS NULL OR fecha < ?) "
            "AND json_extract(anterior, '$.presencia_dron') IS NOT "
            "json_extract(nuevo, '$.presencia_dron') ORDER BY id",
            (hasta, hasta),
        )
        for entidad_id, fecha, anterior, nuevo in cursor:
            yield str(entidad_id), str(fecha), json.loads(anterior), json.loads(nuevo)

    def cambios_desde(self, fecha: str) -> list[Documento]:
        """Los cambios de los incidentes y de sus motivos desde `fecha` (ISO UTC), por orden: lo
        que lee la comprobación K de la auditoría (proceso/auditoria_fichas.oscilan)."""
        filas = self._conexion.execute(
            "SELECT entidad_id, tabla, anterior, nuevo, fecha FROM historial "
            "WHERE tabla IN ('incidentes', 'incidentes_motivos') AND operacion != 'alta' "
            "AND fecha >= ? ORDER BY id",
            (fecha,),
        ).fetchall()
        return [
            {
                "entidad_id": entidad_id,
                "tabla": tabla,
                "anterior": json.loads(anterior) if anterior is not None else {},
                "nuevo": json.loads(nuevo) if nuevo is not None else {},
                "fecha": fecha_,
            }
            for entidad_id, tabla, anterior, nuevo, fecha_ in filas
        ]

    def historial(self, entidad_id: str) -> list[Documento]:
        filas = self._conexion.execute(
            "SELECT tabla, operacion, anterior, nuevo, fecha FROM historial "
            "WHERE entidad_id = ? ORDER BY id",
            (entidad_id,),
        ).fetchall()
        return [
            {
                "tabla": tabla,
                "operacion": operacion,
                "anterior": json.loads(anterior) if anterior is not None else None,
                "nuevo": json.loads(nuevo),
                "fecha": fecha,
            }
            for tabla, operacion, anterior, nuevo, fecha in filas
        ]
