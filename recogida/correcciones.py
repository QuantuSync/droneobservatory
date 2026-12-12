"""Correcciones públicas de avisos de ntfy (interno: avisos, recogida/avisos.py).

Una corrección es un mensaje aparte que dice qué afirmó un aviso ya enviado y qué sostiene hoy su
ficha publicada: el aviso de ntfy no se puede retirar ni editar en el teléfono de quien lo recibió.
No las decide el programa: la lista la escribe una persona tras comprobar cada caso contra la
ficha publicada y sus fuentes, y este módulo solo la envía con el mismo mecanismo que los avisos
(`avisos.enviador`, el token del observatorio y el servidor de configuracion/avisos.json).

Reglas del envío:

- solo a los temas a los que fue el aviso original (tabla `avisos` de avisos.sqlite): drones-europe
  y el del país; una corrección por ficha y tema;
- con prioridad baja de ntfy (2: sin sonido ni vibración);
- en orden del aviso original más antiguo al más reciente, con al menos un minuto entre mensajes;
- el enlace lleva a la ficha publicada (la que queda, si se unió): antes de cada envío se pide su
  dirección y tiene que dar 200 con la ficha en la página (`avisos.comprobador`). Si no, no sale;
- cada envío queda en la tabla `correcciones` de avisos.sqlite con su tema, hora, título y texto.
  Se anota «enviando» antes de mandar y «enviada» con la respuesta 200: una corrección anotada no
  vuelve a salir. Un fallo de red sin respuesta queda «dudosa» y tampoco se repite sola: hay que
  mirar el canal y resolverla con la orden `resolver`. Un rechazo del servidor (código HTTP) queda
  «fallida» y se puede reintentar.

Órdenes: `ensayo` (compone y comprueba sin enviar ni anotar), `enviar` (con `--solo N` para mandar
solo las N primeras pendientes), `listar` y `resolver`.
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
import time
import urllib.error
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from recogida import avisos

registro = logging.getLogger("correcciones")

Documento = dict[str, Any]

PRIORIDAD_BAJA = 2
PAUSA_MINIMA_S = 60.0
PREFIJO_ES = "Corrección · "
PREFIJO_EN = "Correction · "
LARGO_MAXIMO = 1500
# Estados de la tabla `correcciones`.
ENVIANDO, ENVIADA, DUDOSA, FALLIDA = "enviando", "enviada", "dudosa", "fallida"
BLOQUEAN = frozenset({ENVIANDO, ENVIADA, DUDOSA})


class CorreccionInvalida(ValueError):
    """La lista pide algo que una corrección no puede ser."""


@dataclass(frozen=True)
class Correccion:
    ficha: str  # la ficha publicada a la que lleva el enlace (la que queda, si se unió)
    originales: tuple[str, ...]  # las fichas de los avisos que corrige
    aviso: str  # hora UTC del aviso original más antiguo (ISO), para el orden
    temas: tuple[str, ...]
    titulo: str
    texto_es: str
    titulo_en: str
    texto_en: str


def _texto(momento: datetime) -> str:
    return momento.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- La lista --------------------------------------------------------------------------------
def leer_lista(ruta: Path) -> list[Correccion]:
    datos: Documento = json.loads(ruta.read_text(encoding="utf-8"))
    lista = []
    for entrada in datos["correcciones"]:
        lista.append(
            Correccion(
                ficha=str(entrada["ficha"]),
                originales=tuple(str(i) for i in entrada["originales"]),
                aviso=str(entrada["aviso"]),
                temas=tuple(str(t) for t in entrada["temas"]),
                titulo=str(entrada["titulo"]),
                texto_es=str(entrada["es"]),
                titulo_en=str(entrada["titulo_en"]),
                texto_en=str(entrada["en"]),
            )
        )
    return sorted(lista, key=lambda c: (c.aviso, c.ficha))


def validar(correccion: Correccion, config: Documento, temas_avisados: set[str]) -> None:
    """Lo que la lista no puede pedir: otro tema, otro título, un texto vacío o demasiado largo."""
    if not correccion.titulo.startswith(PREFIJO_ES):
        raise CorreccionInvalida(f"{correccion.ficha}: el título empieza por «{PREFIJO_ES}»")
    if not correccion.titulo_en.startswith(PREFIJO_EN):
        raise CorreccionInvalida(f"{correccion.ficha}: el título inglés empieza por «{PREFIJO_EN}»")
    if not correccion.texto_es.strip() or not correccion.texto_en.strip():
        raise CorreccionInvalida(f"{correccion.ficha}: falta el texto en español o en inglés")
    if not correccion.originales or not correccion.temas:
        raise CorreccionInvalida(f"{correccion.ficha}: sin avisos originales o sin temas")
    publicos = set(avisos.temas_publicos(config))
    for tema in correccion.temas:
        if tema not in publicos:
            raise CorreccionInvalida(f"{correccion.ficha}: {tema} no es un tema público")
        if tema not in temas_avisados:
            raise CorreccionInvalida(
                f"{correccion.ficha}: ningún aviso de {', '.join(correccion.originales)} "
                f"fue a {tema}"
            )
    largo = len(correccion.texto_es) + len(correccion.titulo_en) + len(correccion.texto_en)
    if largo > LARGO_MAXIMO:
        raise CorreccionInvalida(f"{correccion.ficha}: texto de {largo} caracteres")


def mensaje(correccion: Correccion, config: Documento, tema: str) -> Documento:
    """El mensaje de ntfy: título en español, el texto en español y en inglés y, al final, el
    enlace a la ficha publicada. Sin Markdown: el texto no lleva formato."""
    enlace = f"{config['sitio']}/{correccion.ficha}"
    texto = (
        f"{correccion.texto_es.strip()}\n\n"
        f"{correccion.titulo_en.strip()}. {correccion.texto_en.strip()}\n\n"
        f"{enlace}"
    )
    return {
        "topic": tema,
        "title": correccion.titulo,
        "message": texto,
        "priority": PRIORIDAD_BAJA,
        "click": enlace,
        "icon": config["icono"],
        "actions": [{"action": "view", "label": avisos.ETIQUETA_MAPA, "url": enlace}],
    }


# --- El registro -----------------------------------------------------------------------------
class Registro:
    """Las correcciones enviadas, en la base de los avisos (avisos.sqlite), tabla aparte."""

    def __init__(self, ruta: Path) -> None:
        self._conexion = sqlite3.connect(ruta)
        self._conexion.executescript(
            "CREATE TABLE IF NOT EXISTS correcciones ("
            " ficha TEXT NOT NULL, tema TEXT NOT NULL, estado TEXT NOT NULL,"
            " momento TEXT NOT NULL, titulo TEXT NOT NULL, mensaje TEXT NOT NULL,"
            " enlace TEXT NOT NULL, originales TEXT NOT NULL, error TEXT,"
            " PRIMARY KEY (ficha, tema));"
        )
        self._conexion.commit()

    def cerrar(self) -> None:
        self._conexion.close()

    def temas_avisados(self, ids: tuple[str, ...]) -> set[str]:
        """Los temas a los que fueron los avisos de esas fichas (no los anotados al activar)."""
        temas: set[str] = set()
        for id_ in ids:
            temas |= {
                str(fila[0])
                for fila in self._conexion.execute(
                    "SELECT tema FROM avisos WHERE id = ? AND inicial = 0", (id_,)
                )
            }
        return temas

    def estado(self, ficha: str, tema: str) -> str | None:
        fila = self._conexion.execute(
            "SELECT estado FROM correcciones WHERE ficha = ? AND tema = ?", (ficha, tema)
        ).fetchone()
        return None if fila is None else str(fila[0])

    def anotar(
        self, correccion: Correccion, cuerpo: Documento, estado: str, momento: datetime,
        error: str | None = None,
    ) -> None:  # fmt: skip
        with self._conexion:
            self._conexion.execute(
                "INSERT INTO correcciones (ficha, tema, estado, momento, titulo, mensaje, enlace,"
                " originales, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (ficha, tema) DO UPDATE SET estado = excluded.estado,"
                " momento = excluded.momento, titulo = excluded.titulo,"
                " mensaje = excluded.mensaje, enlace = excluded.enlace,"
                " originales = excluded.originales, error = excluded.error",
                (
                    correccion.ficha,
                    cuerpo["topic"],
                    estado,
                    _texto(momento),
                    cuerpo["title"],
                    cuerpo["message"],
                    cuerpo["click"],
                    ",".join(correccion.originales),
                    error,
                ),
            )

    def resolver(self, ficha: str, tema: str, estado: str) -> bool:
        with self._conexion:
            cambiadas = self._conexion.execute(
                "UPDATE correcciones SET estado = ? WHERE ficha = ? AND tema = ?"
                " AND estado IN (?, ?)",
                (estado, ficha, tema, DUDOSA, ENVIANDO),
            ).rowcount
        return bool(cambiadas)

    def ultimo_envio(self) -> datetime | None:
        """El momento del último mensaje que salió o pudo salir (enviado, dudoso o fallido tras
        intentarlo), de esta pasada o de una anterior."""
        fila = self._conexion.execute("SELECT MAX(momento) FROM correcciones").fetchone()
        if fila is None or fila[0] is None:
            return None
        return datetime.strptime(str(fila[0]), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)

    def filas(self) -> list[tuple[Any, ...]]:
        return list(
            self._conexion.execute(
                "SELECT momento, ficha, tema, estado, titulo, mensaje, error FROM correcciones"
                " ORDER BY momento, ficha, tema"
            )
        )


# --- El envío --------------------------------------------------------------------------------
@dataclass
class Resultado:
    enviadas: int = 0
    saltadas: int = 0
    fallidas: int = 0
    pendientes: int = 0


def pasar(
    lista: list[Correccion],
    registro_bd: Registro,
    config: Documento,
    enviar: avisos.Enviar | None,
    servida: avisos.Comprobar,
    pausa_s: float = PAUSA_MINIMA_S,
    solo: int | None = None,
    reloj: Callable[[], datetime] = lambda: datetime.now(UTC),
    dormir: Callable[[float], None] = time.sleep,
) -> Resultado:
    """Envía lo que falta, en orden y con la pausa entre mensajes. Con `enviar` None, ensayo: lo
    compone y lo comprueba todo, sin enviar ni anotar. Una lista inválida no envía nada."""
    if pausa_s < PAUSA_MINIMA_S:
        raise CorreccionInvalida(f"la pausa entre mensajes es de {PAUSA_MINIMA_S:.0f} s o más")
    for correccion in lista:
        validar(correccion, config, registro_bd.temas_avisados(correccion.originales))
    claves = [(c.ficha, t) for c in lista for t in c.temas]
    if len(claves) != len(set(claves)):
        raise CorreccionInvalida("una ficha y un tema aparecen dos veces en la lista")
    resultado = Resultado()
    general = config["general"]["tema"]
    # La pausa vale entre dos mensajes cualesquiera, también entre los de dos órdenes seguidas:
    # el 12 de diciembre de 2026 la prueba («--solo 1») y la tanda salieron con 11 s entre una y
    # otra, porque cada orden empezaba a contar de cero. Cuenta desde el último anotado en la base.
    anterior = registro_bd.ultimo_envio()
    ultimo: float | None = (
        None
        if anterior is None
        else time.monotonic() - max(0.0, (reloj() - anterior).total_seconds())
    )
    for correccion in lista:
        if not servida(correccion.ficha):
            registro.error("%s: la web no sirve la ficha (200): no sale", correccion.ficha)
            resultado.fallidas += len(correccion.temas)
            continue
        # Toda Europa primero y luego el país, como los avisos.
        for tema in sorted(correccion.temas, key=lambda t: (t != general, t)):
            estado = registro_bd.estado(correccion.ficha, tema)
            if estado in BLOQUEAN:
                registro.info("%s a %s: ya %s, no se repite", correccion.ficha, tema, estado)
                resultado.saltadas += 1
                continue
            cuerpo = mensaje(correccion, config, tema)
            if enviar is None:
                registro.info("ensayo: %s a %s: %s", correccion.ficha, tema, cuerpo["title"])
                print(json.dumps(cuerpo, ensure_ascii=False, indent=1))
                resultado.pendientes += 1
                continue
            if solo is not None and resultado.enviadas + resultado.fallidas >= solo:
                resultado.pendientes += 1
                continue
            if ultimo is not None:
                espera = pausa_s - (time.monotonic() - ultimo)
                if espera > 0:
                    dormir(espera)
            registro_bd.anotar(correccion, cuerpo, ENVIANDO, reloj())
            ultimo = time.monotonic()
            try:
                enviar(cuerpo)
            except urllib.error.HTTPError as error:
                registro_bd.anotar(correccion, cuerpo, FALLIDA, reloj(), f"HTTP {error.code}")
                registro.error("%s a %s rechazada: HTTP %s", correccion.ficha, tema, error.code)
                resultado.fallidas += 1
                continue
            except avisos.EnvioDesactivado as error:
                registro_bd.anotar(correccion, cuerpo, FALLIDA, reloj(), str(error))
                registro.error("%s a %s: %s", correccion.ficha, tema, error)
                resultado.fallidas += 1
                continue
            except (urllib.error.URLError, OSError, ValueError) as error:
                texto = f"{type(error).__name__}: {error}"[:200]
                registro_bd.anotar(correccion, cuerpo, DUDOSA, reloj(), texto)
                registro.error("%s a %s sin respuesta (%s): mirar el canal", correccion.ficha,
                               tema, texto)  # fmt: skip
                resultado.fallidas += 1
                continue
            registro_bd.anotar(correccion, cuerpo, ENVIADA, reloj())
            registro.info("corrección de %s enviada a %s (prioridad %d)", correccion.ficha, tema,
                          PRIORIDAD_BAJA)  # fmt: skip
            resultado.enviadas += 1
    return resultado


# --- Órdenes ---------------------------------------------------------------------------------
def principal(argumentos: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    analizador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = analizador.add_subparsers(dest="orden", required=True)
    for nombre in ("ensayo", "enviar"):
        orden = sub.add_parser(nombre)
        orden.add_argument("--lista", type=Path, required=True)
        orden.add_argument("--datos", type=Path, required=True, help="carpeta de avisos.sqlite")
        if nombre == "enviar":
            orden.add_argument("--token", type=Path, required=True)
            orden.add_argument("--pausa", type=float, default=75.0)
            orden.add_argument("--solo", type=int)
    listar = sub.add_parser("listar")
    listar.add_argument("--datos", type=Path, required=True)
    resolver = sub.add_parser("resolver", help="tras mirar el canal: una dudosa salió o no")
    resolver.add_argument("--datos", type=Path, required=True)
    resolver.add_argument("--ficha", required=True)
    resolver.add_argument("--tema", required=True)
    resolver.add_argument("--como", choices=(ENVIADA, FALLIDA), required=True)
    args = analizador.parse_args(argumentos)
    config = avisos.configuracion()
    ruta = args.datos / avisos.BASE_AVISOS
    if not ruta.exists():
        registro.error("no existe %s", ruta)
        return 1
    registro_bd = Registro(ruta)
    try:
        if args.orden == "listar":
            for fila in registro_bd.filas():
                print(json.dumps(fila, ensure_ascii=False))
            return 0
        if args.orden == "resolver":
            hecho = registro_bd.resolver(args.ficha, args.tema, args.como)
            print("resuelta" if hecho else "no había una corrección dudosa con esa ficha y tema")
            return 0 if hecho else 1
        lista = leer_lista(args.lista)
        enviar = None
        if args.orden == "enviar":
            token = args.token.read_text(encoding="utf-8").strip()
            enviar = avisos.enviador(config["servidor"], token)
        try:
            resultado = pasar(
                lista,
                registro_bd,
                config,
                enviar,
                avisos.comprobador(config["sitio"]),
                pausa_s=getattr(args, "pausa", PAUSA_MINIMA_S),
                solo=getattr(args, "solo", None),
            )
        except CorreccionInvalida as error:
            registro.error("lista inválida, no sale nada: %s", error)
            return 1
    finally:
        registro_bd.cerrar()
    print(
        f"correcciones: {resultado.enviadas} enviadas, {resultado.saltadas} ya anotadas, "
        f"{resultado.fallidas} sin enviar, {resultado.pendientes} pendientes"
    )
    return 1 if resultado.fallidas else 0


if __name__ == "__main__":
    sys.exit(principal())
