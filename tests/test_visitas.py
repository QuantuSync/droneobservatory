"""Visitas y resumen diario (recogida/visitas.py), sin red ni systemd: una base de GoatCounter de
prueba con su esquema, ntfy y el almacén sustituidos."""

import dataclasses
import gzip
import json
import re
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from recogida import visitas

DIA = date(2026, 10, 11)


def _sql(momento: datetime) -> str:
    return momento.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")


def base_goatcounter(ruta: Path, paginas: list[tuple[str, str, str, str, str, int, str]]) -> Path:
    """Las tablas de GoatCounter 2.7 que lee el resumen. Cada página vista: (momento UTC, sesión,
    ruta, referente, esquema del referente, ancho, sistema y país «sistema|país»)."""
    conexion = sqlite3.connect(ruta)
    conexion.executescript(
        """
        create table paths (path_id integer primary key, site_id int, path text, title text,
                            event int default 0);
        create table refs (ref_id integer primary key, ref text, ref_scheme text);
        create table systems (system_id integer primary key, name text, version text);
        create table locations (location_id integer primary key, country text, region text,
                                country_name text, region_name text);
        create table hits (hit_id integer primary key autoincrement, site_id int, path_id int,
                           ref_id int, session blob, first_visit int, browser_id int,
                           system_id int, width int, location text, created_at text);
        create table browsers (browser_id integer primary key, name text, version text);
        insert into browsers values (1, 'Chrome', '156.0.7390.54');
        insert into refs values (1, '', 'o');
        insert into locations values (1, '', '', '(unknown)', ''),
            (2, 'US', '', 'United States', ''), (3, 'ES', '', 'Spain', ''),
            (4, 'SC', '', 'Seychelles', '');
        """
    )
    for momento, sesion, camino, ref, esquema, ancho, sistema_pais in paginas:
        sistema, pais = sistema_pais.split("|")
        path_id = _id(
            conexion,
            "paths",
            "path",
            camino,
            "insert into paths (site_id, path, title) values (1, ?, '')",
        )
        ref_id = _id(
            conexion,
            "refs",
            "ref",
            ref,
            f"insert into refs (ref, ref_scheme) values (?, '{esquema}')",
        )
        system_id = _id(
            conexion,
            "systems",
            "name",
            sistema,
            "insert into systems (name, version) values (?, '')",
        )
        conexion.execute(
            "insert into hits (site_id, path_id, ref_id, session, first_visit, browser_id,"
            " system_id, width, location, created_at) values (1, ?, ?, ?, 1, 1, ?, ?, ?, ?)",
            (path_id, ref_id, sesion.encode(), system_id, ancho, pais, momento),
        )
    conexion.commit()
    conexion.close()
    return ruta


def _id(conexion: sqlite3.Connection, tabla: str, columna: str, valor: str, insertar: str) -> int:
    fila = conexion.execute(f"select rowid from {tabla} where {columna} = ?", (valor,)).fetchone()
    if fila:
        return int(fila[0])
    return int(conexion.execute(insertar, (valor,)).lastrowid or 0)


def en_madrid(dia: date, h: int, m: int = 0) -> str:
    return _sql(datetime(dia.year, dia.month, dia.day, h, m, tzinfo=visitas.MADRID))


@pytest.fixture
def goatcounter(tmp_path: Path) -> Path:
    paginas = [
        # Visitante a: móvil desde LinkedIn en España, tres páginas.
        (en_madrid(DIA, 0, 5), "a", "/", "www.linkedin.com/feed", "h", 390, "iOS|ES"),
        (
            en_madrid(DIA, 0, 6),
            "a",
            "/EODI-2026-00509",
            "www.linkedin.com/feed",
            "h",
            390,
            "iOS|ES",
        ),
        (en_madrid(DIA, 0, 7), "a", "/", "", "o", 390, "iOS|ES"),
        # Visitante b: ordenador desde Google en EE. UU.
        (en_madrid(DIA, 12), "b", "/metodologia", "www.google.com/", "h", 1920, "Windows|US"),
        # Visitante c: directo, Seychelles (sin nombre en español: el de GoatCounter).
        (en_madrid(DIA, 23, 59), "c", "/", "", "o", 1440, "macOS|SC"),
        # Fuera del día de Madrid (las 00:30 del día siguiente en Madrid).
        (en_madrid(DIA + timedelta(days=1), 0, 30), "d", "/", "", "o", 390, "Android|ES"),
        # El día anterior: una visita.
        (en_madrid(DIA - timedelta(days=1), 10), "e", "/", "", "o", 390, "Android|ES"),
    ]
    return base_goatcounter(tmp_path / "goatcounter.sqlite3", paginas)


def test_limites_del_dia_con_el_cambio_de_hora() -> None:
    inicio, fin = visitas.limites_del_dia(date(2026, 10, 25))
    assert inicio == datetime(2026, 10, 24, 22, tzinfo=UTC)
    assert fin - inicio == timedelta(hours=25)
    inicio, fin = visitas.limites_del_dia(DIA)
    assert (inicio.hour, fin - inicio) == (22, timedelta(hours=24))


def test_visitas_del_dia(goatcounter: Path) -> None:
    conexion = visitas.abrir_goatcounter(goatcounter)
    v = visitas.visitas_del_dia(conexion, DIA)
    assert (v.visitas, v.visitantes) == (5, 3)
    assert v.paginas[0] == ("/", 3)
    assert dict(v.procedencias) == {"LinkedIn": 1, "Google": 1, "Directo": 1}
    assert dict(v.paises) == {"España": 1, "Estados Unidos": 1, "Seychelles": 1}
    assert (v.movil, v.ordenador) == (1, 2)
    assert visitas.totales(conexion, DIA - timedelta(days=1)) == (1, 1)
    assert (v.automaticas, v.huellas) == (0, [])
    conexion.close()


def test_el_trafico_automatico_se_aparta_de_todas_las_cifras(tmp_path: Path) -> None:
    """20 de noviembre de 2026: unas 590 de 606 sesiones eran de un navegador sin pantalla desde
    Alemania (Linux, Chrome 156, 1920 px), una ficha cada una, sin referente. Una huella así que
    se repite `UMBRAL_AUTOMATICO` veces en el día se aparta de todo y se cuenta aparte; las
    personas con la misma huella pero que vienen de un enlace o ven varias páginas, no."""
    robot = [
        (en_madrid(DIA, 1, n % 60), f"r{n}", f"/en/EODI-2026-{n:05d}", "", "o", 1920, "Linux|DE")
        for n in range(visitas.UMBRAL_AUTOMATICO + 5)
    ]
    personas = [
        # La misma huella, pero con dos páginas.
        (en_madrid(DIA, 9), "p1", "/", "", "o", 1920, "Linux|DE"),
        (en_madrid(DIA, 9, 1), "p1", "/metodologia", "", "o", 1920, "Linux|DE"),
        # La misma huella, desde Google.
        (en_madrid(DIA, 10), "p2", "/", "www.google.com/", "h", 1920, "Linux|DE"),
        # Una sola página directa con otra huella.
        (en_madrid(DIA, 11), "p3", "/", "", "o", 390, "iOS|ES"),
        # El día anterior, el mismo robot.
        *(
            (en_madrid(DIA - timedelta(days=1), 3), f"q{n}", "/en", "", "o", 1920, "Linux|DE")
            for n in range(visitas.UMBRAL_AUTOMATICO)
        ),
        (en_madrid(DIA - timedelta(days=1), 4), "q-persona", "/", "", "o", 390, "iOS|ES"),
    ]
    base = base_goatcounter(tmp_path / "goatcounter.sqlite3", robot + personas)
    conexion = visitas.abrir_goatcounter(base)
    v = visitas.visitas_del_dia(conexion, DIA)
    assert (v.visitas, v.visitantes) == (4, 3)
    assert v.automaticas == visitas.UMBRAL_AUTOMATICO + 5
    assert v.huellas == [("Alemania, Linux, Chrome 156, 1920 px", visitas.UMBRAL_AUTOMATICO + 5)]
    assert all(not camino.startswith("/en/EODI") for camino, _ in v.paginas)
    assert (v.movil, v.ordenador) == (1, 2)
    assert visitas.totales(conexion, DIA - timedelta(days=1)) == (1, 1)
    conexion.close()


def _con_navegador(
    ruta: Path, visitas_: list[tuple[str, str, int, str, str, str, int, str, bool, str]]
) -> None:
    """Páginas vistas con su navegador y su primera visita: (momento UTC, sesión, ancho, país,
    sistema, versión del sistema, versión de Chrome, ruta, primera visita, referente)."""
    conexion = sqlite3.connect(ruta)
    for momento, sesion, ancho, pais, sistema, version, chrome, camino, primera, ref in visitas_:
        navegador = _id(
            conexion, "browsers", "version", f"{chrome}.0.0.0",
            "insert into browsers (name, version) values ('Chrome', ?)",
        )  # fmt: skip
        fila = conexion.execute(
            "select system_id from systems where name = ? and version = ?", (sistema, version)
        ).fetchone()
        sistema_id = int(fila[0]) if fila else int(
            conexion.execute(
                "insert into systems (name, version) values (?, ?)", (sistema, version)
            ).lastrowid or 0
        )  # fmt: skip
        ruta_id = _id(
            conexion, "paths", "path", camino,
            "insert into paths (site_id, path, title) values (1, ?, '')",
        )  # fmt: skip
        ref_id = _id(
            conexion, "refs", "ref", ref,
            f"insert into refs (ref, ref_scheme) values (?, '{'h' if ref else 'o'}')",
        )  # fmt: skip
        conexion.execute(
            "insert into hits (site_id, path_id, ref_id, session, first_visit, browser_id,"
            " system_id, width, location, created_at) values (1, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ruta_id, ref_id, sesion.encode(), int(primera), navegador, sistema_id, ancho, pais,
             momento),
        )  # fmt: skip
    conexion.commit()
    conexion.close()


def _segundos(dia: date, h: int, m: int, s: int) -> str:
    return _sql(datetime(dia.year, dia.month, dia.day, h, m, s, tzinfo=UTC))


def test_las_rafagas_de_paginas_se_apartan_y_quien_lee_sigue_contando(tmp_path: Path) -> None:
    """11 de diciembre de 2026, 16:11 UTC: un navegador desde EE. UU. (Windows, Chrome 155,
    2560 px) abrió 70 fichas en un minuto en tres sesiones (32, 28 y 10), con 0 a 1 s entre una y
    otra. Contaban como personas porque cada sesión tenía varias páginas. La persona de España
    (Windows, Chrome 156, 1280 px) que el 9/12 leyó 91 páginas con pausas de un minuto sigue
    contando, y también quien abre unas cuantas seguidas (14 en un minuto con 4 s, el 28/11)."""
    rafagas = [
        (_segundos(DIA, 14, 11, 9 + n // 2), f"r{sesion}", 2560, "US", "Windows", "10", 155,
         f"/en/EODI-2026-{sesion}{n:04d}", True, "")
        for sesion, paginas in ((1, 32), (2, 28), (3, 10))
        for n in range(paginas)
    ]  # fmt: skip
    lectora = [
        (_segundos(DIA, 7 + n // 60, n % 60, 30), "lectora", 1280, "ES", "Windows", "10", 156,
         f"/EODI-2025-{n:05d}", n == 0, "")
        for n in range(91)
    ]  # fmt: skip
    deprisa = [
        (_segundos(DIA, 9, 52, 4 * n), "deprisa", 390, "ES", "Windows", "10", 158,
         f"/EODI-2026-{n:05d}", True, "")
        for n in range(14)
    ]  # fmt: skip
    base = base_goatcounter(tmp_path / "goatcounter.sqlite3", [])
    _con_navegador(base, rafagas + lectora + deprisa)
    conexion = visitas.abrir_goatcounter(base)
    v = visitas.visitas_del_dia(conexion, DIA)
    assert (v.visitas, v.visitantes) == (91 + 14, 2)
    assert v.automaticas == 3
    assert v.huellas == [(f"Chrome, {visitas.RAFAGA}", 3)]
    assert dict(v.paises) == {"España": 2}
    conexion.close()


def test_el_robot_de_ancho_cambiante_se_aparta_sin_mirar_el_pais(tmp_path: Path) -> None:
    """24 de noviembre de 2026, desde las 16:00 UTC: un robot visita una ficha distinta cada pocos
    minutos con Chrome 148, 149 o 150 en macOS 10.15 o Windows 10 y un ancho de pantalla distinto
    cada vez, de primera visita, una página y sin referente, desde China, Singapur, Hong Kong,
    EE. UU. y México. Se aparta por ese comportamiento; las personas de esos mismos países, y las
    que usan Chrome 148–150, siguen contando."""
    combinaciones = [
        ("macOS", "10.15", 148), ("macOS", "10.15", 149), ("macOS", "10.15", 150),
        ("Windows", "10", 148), ("Windows", "10", 149), ("Windows", "10", 150),
    ]  # fmt: skip
    paises = ["CN", "SG", "HK", "US", "MX"]
    robot = [
        (
            en_madrid(DIA, 17 + n // 12, (n * 5) % 60), f"r{n}", 1049 + 7 * n, paises[n % 5],
            *combinaciones[n % 6], f"/en/EODI-2025-{n + 100:05d}", True, "",
        )
        for n in range(30)
    ]  # fmt: skip
    personas = [
        # Chrome 150 en Windows desde China, directa y de una página, con un ancho corriente.
        (en_madrid(DIA, 9), "p1", 1920, "CN", "Windows", "10", 150, "/en/EODI-1", True, ""),
        (en_madrid(DIA, 9, 30), "p2", 1920, "CN", "Windows", "10", 156, "/", True, ""),
        # Chrome 148 desde Rumanía, catorce páginas (aquí, dos) con un ancho que nadie más tiene.
        (en_madrid(DIA, 10), "p3", 1536, "RO", "Windows", "10", 148, "/", True, ""),
        (en_madrid(DIA, 10, 1), "p3", 1536, "RO", "Windows", "10", 148, "/incidentes", True, ""),
        # Desde Singapur, con Chrome 149, llega de un enlace.
        (en_madrid(DIA, 11), "p4", 1288, "SG", "macOS", "10.15", 149, "/en/EODI-2", True, "t.co/x"),
        # Desde Hong Kong, Chrome 148, una página directa, pero vuelve (no es primera visita).
        (en_madrid(DIA, 12), "p5", 1311, "HK", "Windows", "10", 148, "/en", False, ""),
        # Una persona sola con un ancho que nadie más tiene ese día (25/11: Chrome 155, 2560 px).
        (en_madrid(DIA, 13), "p6", 2560, "US", "Windows", "10", 155, "/en/EODI-3", True, ""),
    ]
    base = base_goatcounter(tmp_path / "goatcounter.sqlite3", [])
    _con_navegador(base, robot + personas)
    conexion = visitas.abrir_goatcounter(base)
    v = visitas.visitas_del_dia(conexion, DIA)
    assert v.automaticas == 30
    assert v.huellas == [(f"Chrome, {visitas.ANCHO_CAMBIANTE}", 30)]
    assert (v.visitas, v.visitantes) == (7, 6)
    assert dict(v.paises) == {
        "China": 2, "Rumanía": 1, "Singapur": 1, "Hong Kong": 1, "Estados Unidos": 1,
    }  # fmt: skip
    assert all(not camino.startswith("/en/EODI-2025") for camino, _ in v.paginas)
    # Con menos de UMBRAL_ANCHOS_SUELTOS no se aparta nada: un día normal tiene como mucho 3.
    pocas = base_goatcounter(tmp_path / "pocas.sqlite3", [])
    _con_navegador(pocas, robot[: visitas.UMBRAL_ANCHOS_SUELTOS - 1] + personas)
    otra = visitas.abrir_goatcounter(pocas)
    assert visitas.visitas_del_dia(otra, DIA).automaticas == 0
    conexion.close()
    otra.close()


def _con_navegadores(
    ruta: Path, visitas_: list[tuple[str, str, int, str, str, str, str, str, bool, str]]
) -> None:
    """Como `_con_navegador`, con cualquier navegador: (momento UTC, sesión, ancho, país, sistema,
    versión del sistema, navegador «Safari 27.2», ruta, primera visita, referente)."""
    conexion = sqlite3.connect(ruta)
    for momento, sesion, ancho, pais, sistema, version, navegador, camino, primera, ref in visitas_:
        nombre, numero = navegador.split(" ")
        fila = conexion.execute(
            "select browser_id from browsers where name = ? and version = ?", (nombre, numero)
        ).fetchone()
        navegador_id = int(fila[0]) if fila else int(
            conexion.execute(
                "insert into browsers (name, version) values (?, ?)", (nombre, numero)
            ).lastrowid or 0
        )  # fmt: skip
        fila = conexion.execute(
            "select system_id from systems where name = ? and version = ?", (sistema, version)
        ).fetchone()
        sistema_id = int(fila[0]) if fila else int(
            conexion.execute(
                "insert into systems (name, version) values (?, ?)", (sistema, version)
            ).lastrowid or 0
        )  # fmt: skip
        ruta_id = _id(
            conexion, "paths", "path", camino,
            "insert into paths (site_id, path, title) values (1, ?, '')",
        )  # fmt: skip
        ref_id = _id(
            conexion, "refs", "ref", ref,
            f"insert into refs (ref, ref_scheme) values (?, '{'h' if ref else 'o'}')",
        )  # fmt: skip
        conexion.execute(
            "insert into hits (site_id, path_id, ref_id, session, first_visit, browser_id,"
            " system_id, width, location, created_at) values (1, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ruta_id, ref_id, sesion.encode(), int(primera), navegador_id, sistema_id, ancho, pais,
             momento),
        )  # fmt: skip
    conexion.commit()
    conexion.close()


def test_el_robot_que_se_hace_pasar_por_un_movil_se_aparta_sin_mirar_el_pais(
    tmp_path: Path,
) -> None:
    """2 de diciembre de 2026: el robot de China, Singapur y Hong Kong se presenta como un iPhone
    (Safari 27.2 en iOS 11.0, 12.2, 14.4, 17.5… y también en iOS 18.7) o como una tableta Android
    con Chrome 89 o 91 a 800 px, y vuelve a cada ficha tres o cuatro veces en una o dos horas con
    otra identidad. Las reglas de antes solo miraban las sesiones de ordenador: del 2 al 15/12
    contaron como personas 92 sesiones así. Las horas y las fichas son las de ese día."""
    f453, f094, f089 = "/en/EODI-2025-00453", "/EODI-2026-00094", "/EODI-2026-01089"
    s27, c158 = "Safari 27.2", "Chrome 158"

    def visita(
        hora: str, sesion: str, ancho: int, pais: str, sistema: str, navegador: str, ruta: str,
        ref: str = "",
    ) -> tuple[str, str, int, str, str, str, str, str, bool, str]:  # fmt: skip
        nombre, version = sistema.split(" ")
        h, m, s = (int(x) for x in hora.split(":"))
        momento = _segundos(DIA, h, m, s)
        return (momento, sesion, ancho, pais, nombre, version, navegador, ruta, True, ref)

    robot = [
        # /en/EODI-2025-00453: cinco identidades en hora y media, una de ordenador.
        visita("13:54:42", "r1", 430, "CN", "iOS 18.7", s27, f453),
        visita("14:15:50", "r2", 414, "SG", "iOS 12.2", s27, f453),
        visita("14:39:24", "r3", 375, "CN", "iOS 12.2", s27, f453),
        visita("15:03:16", "r4", 1242, "CN", "macOS 10.15", "Chrome 148", f453),
        visita("15:27:56", "r5", 430, "SG", "iOS 17.5", s27, f453),
        # /EODI-2026-00094: un iPhone con iOS 14.4 y dos con el iOS 18.7 que tiene cualquiera.
        visita("03:26:53", "r6", 375, "HK", "iOS 14.4", s27, f094),
        visita("06:27:06", "r7", 393, "CN", "iOS 18.7", s27, f094),
        visita("07:28:03", "r8", 440, "HK", "iOS 18.7", s27, f094),
        # La tableta Android con un Chrome de 2021, desde China y desde México.
        visita("18:02:00", "r9", 800, "CN", "Android 10", "Chrome 89", "/en/EODI-2026-00013"),
        visita("18:20:00", "r10", 800, "MX", "Android 11", "Chrome 91", "/en/EODI-2025-00199"),
    ]
    personas = [
        # Un iPhone de verdad desde China: iOS 18.7 con Safari 27.2, una página y sin referente
        # (un enlace de mensajería), en una ficha que el robot no ha tocado.
        visita("09:00:00", "p1", 393, "CN", "iOS 18.7", s27, f089),
        # Lo mismo desde Rumanía, en la portada, mientras el robot pasa por otra ficha.
        visita("14:20:00", "p2", 402, "RO", "iOS 18.7", s27, "/"),
        # Un iPhone viejo de verdad: Safari 11 en iOS 11, que sí van juntos.
        visita("10:00:00", "p3", 375, "DE", "iOS 11.0", "Safari 11.0", "/en" + f089),
        # Android de verdad: Chrome 158 y 159 (el agente deja «Android 10»), con y sin referente.
        visita(
            "11:00:00", "p4", 360, "RO", "Android 10", c158, "/en/countries/ro", "www.google.com/"
        ),
        visita("11:01:00", "p4", 360, "RO", "Android 10", c158, "/en" + f089),
        visita("12:00:00", "p5", 384, "ES", "Android 10", "Chrome 159", f089),
        visita("12:05:00", "p6", 412, "PL", "Android 16", c158, "/en", "t.co/abc"),
        visita("12:06:00", "p6", 412, "PL", "Android 16", c158, "/en/ukraine"),
        visita(
            "12:07:00", "p7", 1536, "FR", "Windows 10", c158, "/en/methodology", "www.bing.com/"
        ),
        # Quien lee la misma ficha que el robot horas después, o llegando desde un buscador.
        visita("21:00:00", "p8", 390, "GB", "iOS 18.7", s27, f453),
        visita("14:30:00", "p9", 390, "US", "iOS 18.7", s27, f453, "www.google.com/"),
        # Un Chrome algo viejo pero no de hace años (140 con el más nuevo en 158).
        visita("16:00:00", "p10", 1024, "US", "Android 10", "Chrome 140", "/en/alerts"),
    ]
    base = base_goatcounter(tmp_path / "goatcounter.sqlite3", [])
    _con_navegadores(base, robot + personas)
    conexion = visitas.abrir_goatcounter(base)
    sesiones = visitas.sesiones_del_dia(conexion, DIA)
    assert visitas.chrome_mas_nuevo(sesiones) == 158
    v = visitas.visitas_del_dia(conexion, DIA)
    # Las diez del robot fuera; las diez personas, con sus doce páginas, dentro.
    assert v.automaticas == 10
    assert (v.visitas, v.visitantes) == (12, 10)
    assert dict(v.huellas) == {
        f"Safari, {visitas.IMPOSIBLE}": 4,
        f"Chrome, {visitas.IMPOSIBLE}": 2,
        f"Safari, {visitas.MISMA_PAGINA}": 3,
        f"Chrome, {visitas.MISMA_PAGINA}": 1,
    }
    # Por lo que hace, no por de dónde viene: la persona de China sigue contando.
    paises = dict(v.paises)
    assert paises["China"] == 1 and paises["Rumanía"] == 2
    assert "Singapur" not in paises and "Hong Kong" not in paises and "México" not in paises
    conexion.close()


def test_el_navegador_que_no_puede_ser_el_de_ese_sistema() -> None:
    def sesion(
        sistema: str, version: str, navegador: str, paginas: int = 1, ref: str = ""
    ) -> visitas.Sesion:
        return visitas.Sesion("s", paginas, ref, "", "CN", sistema, navegador, 390, True, 1, None,
                              version)  # fmt: skip

    # Safari lleva el número de su iOS: 27 en iOS 11 a 17 no existe.
    for version in ("10.3", "11.0", "12.2", "14.4", "15.0", "16.0", "17.5"):
        assert visitas.navegador_imposible(sesion("iOS", version, "Safari 27"), 158)
    # Desde iOS 26 el agente deja el sistema en 18.x: vale con Safari 26 y 27. Y cada Safari con
    # su iOS, o con el anterior, también.
    posibles = [
        ("18.7", "Safari 27"), ("18.6", "Safari 26"), ("27.2", "Safari 27"), ("11.0", "Safari 11"),
        ("17.5", "Safari 17"), ("16.0", "Safari 17"),
    ]  # fmt: skip
    for version, navegador in posibles:
        assert not visitas.navegador_imposible(sesion("iOS", version, navegador), 158)
    # Un Chrome de hace años frente al más nuevo de la semana; sin saber cuál es, no se juzga.
    assert visitas.navegador_imposible(sesion("Android", "10", "Chrome 89"), 158)
    assert visitas.navegador_imposible(sesion("Windows", "10", "Chrome 117"), 158)
    assert not visitas.navegador_imposible(sesion("Android", "10", "Chrome 140"), 158)
    assert not visitas.navegador_imposible(sesion("Android", "10", "Chrome 89"), None)
    # Un robot no fija la versión más nueva diciendo Chrome 999: hace falta que la tengan varias
    # sesiones que no son de paso.
    personas = [sesion("Windows", "10", "Chrome 158", paginas=3) for _ in range(3)]
    falsas = [sesion("Windows", "10", "Chrome 999") for _ in range(9)]
    assert visitas.chrome_mas_nuevo(personas + falsas) == 158


def test_el_robot_de_ancho_cambiante_que_va_despacio_se_aparta_mirando_la_semana(
    tmp_path: Path,
) -> None:
    """26 y 29 de noviembre de 2026: el robot de ancho cambiante deja solo 6 o 7 sesiones en el día
    (Chrome 148–150 desde China, Hong Kong y Singapur), menos que UMBRAL_ANCHOS_SUELTOS, y contaban
    como personas. Con la semana se apartan; una persona que vuelve varios días con un ancho raro
    (Chrome 145 en macOS a 1.366 px, como mucho 7 en la semana) sigue contando."""
    filas = []
    # Seis días anteriores con el robot (4 al día) y la persona (1 al día).
    for d in range(1, visitas.DIAS_VENTANA):
        dia = DIA - timedelta(days=d)
        for n in range(4):
            filas.append((en_madrid(dia, 10, n), f"r{d}-{n}", 1100 + 10 * d + n, "CN", "Windows",
                          "10", 149, f"/en/EODI-2025-{d:03d}{n}", True, ""))  # fmt: skip
        filas.append(
            (en_madrid(dia, 12), f"h{d}", 1366, "US", "macOS", "10.15", 145, "/", True, "")
        )
    # El día del resumen: 6 del robot (menos que el umbral del día) y la persona.
    for n in range(6):
        filas.append((en_madrid(DIA, 15, n), f"hoy{n}", 1200 + n, "HK", "Windows", "10", 149,
                      f"/en/EODI-2026-0010{n}", True, ""))  # fmt: skip
    filas.append((en_madrid(DIA, 16), "persona", 1366, "SG", "macOS", "10.15", 145, "/", True, ""))
    # Un ancho que tiene una sesión de otra combinación no se aparta (1920 px de otra persona).
    filas.append((en_madrid(DIA, 17), "hoy-1920", 1920, "CN", "Windows", "10", 149, "/", True, ""))
    filas.append(
        (en_madrid(DIA, 17, 5), "otra", 1920, "ES", "Windows", "10", 158, "/", True, "x.es")
    )
    base = base_goatcounter(tmp_path / "goatcounter.sqlite3", [])
    _con_navegador(base, filas)
    conexion = visitas.abrir_goatcounter(base)
    v = visitas.visitas_del_dia(conexion, DIA)
    assert v.automaticas == 6
    assert v.huellas == [(f"Chrome, {visitas.ANCHO_CAMBIANTE}", 6)]
    assert v.visitantes == 3
    assert visitas.totales(conexion, DIA) == (3, 3)
    # Sin la semana (el día solo), las 6 seguirían contando.
    solo_hoy, _ = visitas.de_personas(visitas.sesiones_del_dia(conexion, DIA))
    assert len(solo_hoy) == 9
    conexion.close()


@pytest.mark.parametrize(
    ("ref", "esquema", "nombre"),
    [
        ("", "o", "Directo"),
        ("lnkd.in/abc", "h", "LinkedIn"),
        ("www.google.es/", "h", "Google"),
        ("Google", "g", "Google"),
        ("t.co/xyz", "h", "X"),
        ("boletin", "c", "Campaña boletin"),
        ("www.elpais.com/internacional", "h", "elpais.com"),
    ],
)
def test_procedencia(ref: str, esquema: str, nombre: str) -> None:
    assert visitas.procedencia(ref, esquema) == nombre


def test_contar_recogidas() -> None:
    lineas = [
        "eodi-recogida.service: Deactivated successfully.",
        "eodi-recogida.service: Main process exited, code=exited, status=2/INVALIDARGUMENT",
        "eodi-recogida.service: Failed with result 'exit-code'.",
        "eodi-recogida.service: Main process exited, code=exited, status=1/FAILURE",
        "eodi-recogida.service: Deactivated successfully.",
    ]
    assert visitas.contar_recogidas(lineas) == (2, 1, 1)


def test_suscriptores_del_dia() -> None:
    def muestra(dia: date, h: int, n: int, nav: dict[str, int] | None = None) -> dict[str, Any]:
        momento = datetime(dia.year, dia.month, dia.day, h, tzinfo=visitas.MADRID)
        return {"momento": visitas._iso(momento), "suscriptores": n, "navegador": nav or {}}

    lista = [
        muestra(DIA - timedelta(days=1), 23, 10),
        muestra(DIA, 9, 14),
        muestra(DIA, 23, 12, {"drones-europe": 3, "drones-poland": 1}),
    ]
    s = visitas.suscriptores_del_dia(lista, DIA)
    assert (s.conectados, s.maximo, s.anterior) == (12, 14, 10)
    assert s.navegador_total == 4
    assert s.navegador_temas[0] == ("drones-europe", 3)


def test_incidentes_publicados_por_primera_vez(tmp_path: Path) -> None:
    datos = tmp_path / "datos"
    antes = datetime(2026, 10, 10, 9, tzinfo=UTC)
    anotados = visitas.anotar_publicados(
        datos, {"EODI-1": "Uno"}, antes, lambda ids: {"EODI-1": "2026-10-09T08:00:00Z"}
    )
    # La primera vez, la hora del alta en la base.
    assert anotados["EODI-1"]["desde"] == "2026-10-09T08:00:00Z"
    ahora = datetime(2026, 10, 11, 10, tzinfo=UTC)
    anotados = visitas.anotar_publicados(
        datos, {"EODI-1": "Uno", "EODI-2": "Dos"}, ahora, lambda _ids: {}
    )
    assert visitas.nuevos_del_dia(anotados, DIA) == [("EODI-2", "Dos")]
    assert visitas.nuevos_del_dia(anotados, date(2026, 10, 9)) == [("EODI-1", "Uno")]


def test_avisos_del_dia(tmp_path: Path) -> None:
    ruta = tmp_path / "avisos.sqlite"
    conexion = sqlite3.connect(ruta)
    conexion.execute("create table avisos (id text, tema text, momento text, inicial int)")
    conexion.executemany(
        "insert into avisos values (?, ?, ?, ?)",
        [
            ("EODI-1", "drones-europe", "2026-10-11T08:00:00Z", 0),
            ("EODI-1", "drones-poland", "2026-10-11T08:00:01Z", 0),
            ("EODI-0", "*", "2026-10-11T08:00:00Z", 1),
            ("EODI-2", "drones-europe", "2026-10-10T08:00:00Z", 0),
        ],
    )
    conexion.commit()
    conexion.close()
    assert visitas.avisos_del_dia(ruta, DIA) == (2, 1)


def _datos(goatcounter: Path, tmp_path: Path) -> visitas.Datos:
    conexion = visitas.abrir_goatcounter(goatcounter)
    v = visitas.visitas_del_dia(conexion, DIA)
    conexion.close()
    return visitas.Datos(
        dia=DIA,
        visitas=v,
        anterior=(1, 1),
        media7=(1 / 7, 1 / 7),
        suscriptores=visitas.Suscriptores(12, 14, 10, 4, [("drones-europe", 3)]),
        nuevos=[("EODI-2026-00509", "Dron se estrella en Moldavia")],
        avisos=(2, 1),
        recogidas=(23, 1, 0),
        problemas=[],
    )


def test_texto_del_resumen(goatcounter: Path, tmp_path: Path) -> None:
    texto = visitas.texto_resumen(_datos(goatcounter, tmp_path))
    assert texto.startswith("Datos del domingo 11 de octubre de 2026 (hora de Madrid).")
    assert "Visitas: 5 (día anterior 1, +400 %; media de 7 días 0,1, +3400 %)" in texto
    assert "Visitantes únicos: 3" in texto
    assert "1. /: 3" in texto
    assert "Dispositivos: móvil 33 % (1), ordenador 67 % (2)" in texto
    assert (
        "Suscriptores conectados al cierre: 12 (+2 respecto al día anterior; máximo del día 14)"
        in texto
    )
    assert "EODI-2026-00509: Dron se estrella en Moldavia" in texto
    assert "Recogidas: 24 correctas (1 con avisos), 0 fallidas" in texto
    assert "ningún problema abierto" in texto
    # Sin emoticonos: todo dentro del plano básico multilingüe y sin símbolos gráficos.
    assert not re.search("[\U0001f000-\U0001faff☀-➿]", texto)
    cuerpo = visitas.mensaje(_datos(goatcounter, tmp_path), "lucas-resumen")
    assert cuerpo["title"] == "EODI · Resumen diario"
    assert cuerpo["click"] == "https://stats.droneobservatory.eu/"
    assert len(cuerpo["message"].encode("utf-8")) < 4096


class Copia:
    def __init__(self) -> None:
        self.objetos: dict[str, bytes] = {}

    def subir(self, clave: str, cuerpo: bytes) -> None:
        self.objetos[clave] = cuerpo

    def existe(self, clave: str) -> bool:
        return clave in self.objetos

    def bajar(self, clave: str) -> bytes:
        return self.objetos[clave]


def _rutas(tmp_path: Path, goatcounter: Path) -> visitas.Rutas:
    secretos = tmp_path / "secretos"
    secretos.mkdir(exist_ok=True)
    return visitas.Rutas(
        secretos=secretos,
        datos=tmp_path / "datos",
        goatcounter=goatcounter,
        publicacion=tmp_path / "publicacion",
        base=tmp_path / "base.sqlite",
        avisos=tmp_path / "avisos.sqlite",
    )


def test_pasada_envia_una_vez_a_partir_de_las_8_y_reintenta(
    goatcounter: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("recogida.visitas.time.sleep", lambda _s: None)
    rutas = _rutas(tmp_path, goatcounter)
    enviados: list[dict[str, Any]] = []
    fallar = [True]
    copia = Copia()

    def enviar(cuerpo: dict[str, Any]) -> None:
        if fallar[0]:
            raise OSError("sin red")
        enviados.append(cuerpo)

    def pasar(momento: datetime) -> dict[str, Any]:
        return visitas.pasada(
            rutas, momento, enviar, lambda: {"ntfy_subscribers_total": 7.0}, lambda: copia,
            lambda _orden: "", lambda: [],
        )  # fmt: skip

    # 07:55 de Madrid: todavía no.
    estado = pasar(datetime(2026, 10, 12, 5, 55, tzinfo=UTC))
    assert "resumen" not in estado and enviados == []
    assert set(copia.objetos) == {"visitas/ultima.sqlite.gz", "visitas/diaria/2026-10-12.sqlite.gz"}
    assert gzip.decompress(copia.objetos["visitas/ultima.sqlite.gz"]).startswith(b"SQLite format 3")
    # 08:00: falla tres veces y queda anotado; la vigilancia aún no lo ve como problema.
    estado = pasar(datetime(2026, 10, 12, 6, 0, tzinfo=UTC))
    assert estado["resumen"]["fallos_seguidos"] == 1 and "sin red" in estado["resumen"]["error"]
    assert (
        visitas.problemas_para_vigilancia(estado, datetime(2026, 10, 12, 6, 25, tzinfo=UTC)) == []
    )
    # 08:05: sale el del día 11, al tema privado; después no se repite.
    fallar[0] = False
    estado = pasar(datetime(2026, 10, 12, 6, 5, tzinfo=UTC))
    assert estado["resumen"]["dia"] == "2026-10-11"
    assert [c["topic"] for c in enviados] == ["lucas-resumen"]
    assert "Visitas: 5" in enviados[0]["message"]
    pasar(datetime(2026, 10, 12, 6, 10, tzinfo=UTC))
    assert len(enviados) == 1
    # La copia de la base se repite solo pasada casi una hora.
    assert estado["copia"]["ultima"] == "2026-10-12T05:55:00Z"
    muestras = (rutas.datos / visitas.MUESTRAS).read_text(encoding="utf-8").splitlines()
    assert len(muestras) == 4 and json.loads(muestras[0])["suscriptores"] == 7


def test_si_la_copia_muere_el_resumen_ya_consta_enviado(
    goatcounter: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El 5 de noviembre de 2026 el núcleo mataba la copia por memoria y, con ella, la pasada
    entera antes del resumen: ahora el resumen sale y se guarda antes de la copia."""
    monkeypatch.setattr("recogida.visitas.time.sleep", lambda _s: None)
    rutas = _rutas(tmp_path, goatcounter)
    enviados: list[dict[str, Any]] = []

    def copia_que_muere() -> Any:
        raise MemoryError("sin memoria")

    with pytest.raises(MemoryError):
        visitas.pasada(
            rutas, datetime(2026, 10, 12, 6, 0, tzinfo=UTC), enviados.append,
            lambda: {"ntfy_subscribers_total": 1.0}, copia_que_muere, lambda _orden: "",
            lambda: [],
        )  # fmt: skip
    assert [c["topic"] for c in enviados] == ["lucas-resumen"]
    guardado = json.loads((rutas.secretos / visitas.ESTADO).read_text(encoding="utf-8"))
    assert guardado["resumen"]["dia"] == "2026-10-11"


def test_la_copia_se_comprime_por_bloques_sin_cambiar_la_base(
    goatcounter: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(visitas, "BLOQUE_COPIA", 512)
    copia = gzip.decompress(visitas.instantanea(goatcounter))
    assert copia.startswith(b"SQLite format 3")
    # La misma base da la misma copia: la huella solo cambia si cambia la base.
    assert visitas.instantanea(goatcounter) == visitas.instantanea(goatcounter)


def test_problemas_para_la_vigilancia() -> None:
    # El resumen tiene hasta las 08:30 de Madrid.
    a_las_ocho_y_veinte = datetime(2026, 10, 12, 6, 20, tzinfo=UTC)
    a_las_ocho_y_media = datetime(2026, 10, 12, 6, 30, tzinfo=UTC)
    sin_enviar_hoy = {"resumen": {"dia": "2026-10-10"}, "copia": {"ultima": "2026-10-12T06:00:00Z"}}
    assert visitas.problemas_para_vigilancia(sin_enviar_hoy, a_las_ocho_y_veinte) == []
    assert [
        p["id"] for p in visitas.problemas_para_vigilancia(sin_enviar_hoy, a_las_ocho_y_media)
    ] == ["resumen"]
    a_las_nueve = datetime(2026, 10, 12, 7, 1, tzinfo=UTC)  # 09:01 de Madrid
    sin_enviar = {"resumen": {"dia": "2026-10-10"}, "copia": {"ultima": "2026-10-12T06:30:00Z"}}
    assert [p["id"] for p in visitas.problemas_para_vigilancia(sin_enviar, a_las_nueve)] == [
        "resumen"
    ]
    enviado = {"resumen": {"dia": "2026-10-11"}, "copia": {"ultima": "2026-10-12T03:00:00Z"}}
    assert [p["id"] for p in visitas.problemas_para_vigilancia(enviado, a_las_nueve)] == [
        "copia_visitas"
    ]


def test_la_vigilancia_ve_la_limpieza_de_robots_fallida_o_parada() -> None:
    ahora = datetime(2026, 11, 6, 9, 0, tzinfo=UTC)
    bien = {"resumen": {"dia": "2026-11-05"}, "copia": {"ultima": "2026-11-06T08:30:00Z"}}
    hecha = {"momento": "2026-11-06T01:25:03+00:00", "correcto": True, "borradas": 20000}
    assert visitas.problemas_para_vigilancia(bien, ahora, hecha) == []
    # Sin el estado de la limpieza (no se pasa), nada cambia respecto a antes.
    assert visitas.problemas_para_vigilancia(bien, ahora) == []
    fallida = {"momento": "2026-11-06T01:25:03+00:00", "correcto": False,
               "error": "OperationalError: database is locked"}  # fmt: skip
    problemas = visitas.problemas_para_vigilancia(bien, ahora, fallida)
    assert [p["id"] for p in problemas] == ["purga_bots"]
    assert "database is locked" in problemas[0]["frase"]
    vieja = {"momento": "2026-11-05T06:00:00+00:00", "correcto": True}
    assert [p["id"] for p in visitas.problemas_para_vigilancia(bien, ahora, vieja)] == [
        "purga_bots"
    ]
    # Sin fichero (nunca ha pasado o no se puede leer) también es un problema.
    assert [p["id"] for p in visitas.problemas_para_vigilancia(bien, ahora, {})] == ["purga_bots"]


def test_leer_purga_junto_a_la_base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = tmp_path / "goatcounter.sqlite3"
    monkeypatch.setenv("EODI_GOATCOUNTER_BASE", str(base))
    assert visitas.ruta_purga() == tmp_path / "purga_bots.json"
    assert visitas.leer_purga() == {}
    (tmp_path / "purga_bots.json").write_text('{"correcto": true}', encoding="utf-8")
    assert visitas.leer_purga() == {"correcto": True}


def test_el_resumen_dice_lo_que_ocupa_la_base_de_visitas(goatcounter: Path, tmp_path: Path) -> None:
    sin_dato = visitas.texto_resumen(_datos(goatcounter, tmp_path))
    assert "Base de visitas" not in sin_dato
    datos = _datos(goatcounter, tmp_path)
    datos.base_visitas = 132_620_288 + 4_165_352
    assert "Base de visitas: 137 MB" in visitas.texto_resumen(datos)
    # Lo mide del fichero y su diario WAL.
    wal = goatcounter.with_name(goatcounter.name + "-wal")
    esperado = goatcounter.stat().st_size + (wal.stat().st_size if wal.exists() else 0)
    assert visitas.tamano_base(goatcounter) == esperado
    assert visitas.tamano_base(tmp_path / "no-esta.sqlite3") is None


def test_restaurar_comprueba_la_base(goatcounter: Path, tmp_path: Path) -> None:
    copia = Copia()
    estado: dict[str, Any] = {}
    visitas.copiar(goatcounter, estado, datetime(2026, 10, 12, 6, tzinfo=UTC), copia)
    resultado = visitas.restaurar(copia, tmp_path / "restaurada.sqlite3")
    assert resultado["paginas_vistas"] == 7


def test_el_resumen_de_prueba_nunca_va_a_un_tema_publico_ni_al_privado(
    monkeypatch: pytest.MonkeyPatch, goatcounter: Path, tmp_path: Path
) -> None:
    monkeypatch.setattr(visitas, "rutas_del_entorno", lambda: _rutas(tmp_path, goatcounter))
    monkeypatch.setattr(visitas, "recogidas_del_dia", lambda _dia, _e=None: (0, 0, 0))
    monkeypatch.setattr(visitas, "problemas_abiertos", lambda: [])
    monkeypatch.setattr(visitas, "_enviador", lambda _s: pytest.fail("no debe enviar"))
    for tema in ("drones-europe", "lucas-resumen"):
        assert visitas.principal(["resumen", "--dia", "2026-10-11", "--tema", tema]) == 1


def test_fallos_de_privacidad() -> None:
    cerrado = {visitas.PANEL: 303}
    assert visitas.fallos_de_privacidad(lambda url: cerrado.get(url, 403)) == []
    # Un panel que se abre sin usuario es un fallo; uno que no responde, no (es otro problema).
    abierto = visitas.fallos_de_privacidad(lambda url: 200 if url == visitas.PANEL else 0)
    assert abierto == ["el panel de visitas se abre sin usuario (HTTP 200)"]


def test_el_sistema_cuenta_lo_que_se_arreglo_solo(goatcounter: Path, tmp_path: Path) -> None:
    diario = [
        "eodi-recogida.service: Scheduled restart job, restart counter is at 1.",
        "eodi-recogida.service: Scheduled restart job, restart counter is at 2.",
        "eodi-reserva.service: Scheduled restart job, restart counter is at 1.",
        "WARNING proceso.extraccion: candidato CAND-1 apartado en esta recogida (fallo 1 de 3): x",
        "WARNING proceso.extraccion: candidato CAND-2 retirado: retirado tras fallar en 3",
    ]
    assert visitas.contar_reintentos(diario) == {"eodi-recogida": 2, "eodi-reserva": 1}
    assert visitas.candidatos_del_dia(diario) == (1, 1)
    secretos = tmp_path / "secretos"
    secretos.mkdir()
    (secretos / visitas.VIGILANCIA).write_text(
        json.dumps({
            "resueltos": [
                {"id": "alertas", "frase": "El archivo de alertas está parado.",
                 "hasta": "2026-10-11T10:00:00Z", "incidencia": False},
                {"id": "recogida", "frase": "Las últimas 3 recogidas fallaron.",
                 "hasta": "2026-10-11T12:00:00Z", "incidencia": True},
                {"id": "disco", "frase": "Del día antes.", "hasta": "2026-10-09T12:00:00Z"},
            ]
        }),
        encoding="utf-8",
    )  # fmt: skip
    resueltos = visitas.resueltos_del_dia(secretos / visitas.VIGILANCIA, date(2026, 10, 11))
    assert resueltos == [
        ("El archivo de alertas está parado.", False),
        ("Las últimas 3 recogidas fallaron.", True),
    ]
    datos = dataclasses.replace(
        _datos(goatcounter, tmp_path),
        reintentos={"eodi-recogida": 2, "eodi-reserva": 1},
        resueltos=resueltos,
        candidatos=(1, 1),
    )
    texto = visitas.texto_resumen(datos)
    assert "Reintentos automáticos: 3 (recogida 2, reserva 1)" in texto
    assert "Candidatos apartados por un fallo propio: 1; retirados tras 3 fallos: 1" in texto
    assert "Se arreglaron solos, sin incidencia: 1\n  - El archivo de alertas está parado." in texto
    assert "Con incidencia, ya cerrada: 1" in texto


def test_el_resumen_cuenta_las_fuentes_oficiales_en_pausa(
    goatcounter: Path, tmp_path: Path
) -> None:
    diario = [
        "WARNING recogida.oficiales: oficiales: fuente aesa falló: x; en pausa 6 h",
        "WARNING recogida.oficiales: oficiales: fuente aesa en pausa hasta 2026-10-11T20:00:00Z "
        "(falló 3 recogidas seguidas: x)",
        "WARNING recogida.oficiales: oficiales: fuente mapn falló: código 500 (1 recogidas "
        "seguidas)",
        "WARNING recogida.oficiales: oficiales: fuente lfv en pausa hasta 2026-10-11T22:00:00Z (x)",
        # Desde el 26 de octubre de 2026 cada fallo dice cuántas recogidas seguidas lleva: sale
        # en el resumen desde el segundo, sin esperar a la pausa ni al aviso de los 7 días.
        "WARNING recogida.oficiales: oficiales: fuente mod_md falló: código 523 (2 recogidas "
        "seguidas)",
        "WARNING recogida.oficiales: oficiales: fuente mod_lv en pausa hasta 2026-10-26T19:17:03Z "
        "(falló 22 recogidas seguidas: cortada al agotar su tope de 45 s)",
    ]
    fallidas = {"aesa": 3, "lfv": 0, "mod_lv": 22, "mod_md": 2}
    assert visitas.oficiales_en_pausa_del_dia(diario) == fallidas
    datos = dataclasses.replace(_datos(goatcounter, tmp_path), oficiales_en_pausa=fallidas)
    assert (
        "Fuentes oficiales que fallan en recogidas seguidas (un intento breve desde 3): mod_lv (22 "
        "seguidas), aesa (3 seguidas), mod_md (2 seguidas), lfv" in visitas.texto_resumen(datos)
    )


def test_el_aviso_privado_va_al_tema_del_resumen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("EODI_CASA_AISLADA")
    monkeypatch.delenv("EODI_SIN_AVISOS")
    assert visitas.avisador_privado("t", tmp_path) is None
    (tmp_path / "ntfy_observatorio").write_text("token\n", encoding="utf-8")
    enviados: list[dict[str, object]] = []
    monkeypatch.setattr(visitas, "_enviador", lambda secretos: enviados.append)
    avisar = visitas.avisador_privado("EODI · Fuente oficial en pausa", tmp_path)
    assert avisar is not None
    avisar("texto")
    assert enviados == [{
        "topic": visitas.TEMA_RESUMEN, "title": "EODI · Fuente oficial en pausa",
        "message": "texto", "priority": 4,
    }]  # fmt: skip


def test_el_resumen_cuenta_el_gasto_de_la_api_del_dia_y_del_mes() -> None:
    from almacen.base import Almacen
    from recogida import control_fichas

    almacen = Almacen.abrir()
    for fecha, dolares in (
        ("2026-10-31T23:00:00Z", 5.0),
        ("2026-11-01T10:00:00Z", 0.30),
        ("2026-11-02T10:00:00Z", 0.25),
        ("2026-11-02T20:00:00Z", 0.05),
    ):
        almacen.registrar_llamada({
            "fecha": fecha, "modo": "horario", "candidato": "x", "lote": False, "entrada": 0,
            "salida": 0, "escritura_cache": 0, "lectura_cache": 0, "coste": dolares,
        })  # fmt: skip
    api = control_fichas.gasto_api(almacen, datetime(2026, 11, 2, 21, tzinfo=UTC), {})
    assert api["2026-11-02"] == {"dia": 0.30, "mes": 0.60, "tope": 150.0}
    assert api["2026-11-01"]["mes"] == 0.30
    assert visitas.lineas_api(api["2026-11-02"]) == [
        "  Gasto de la API: 0,30 USD ese día; en el mes, 0,60 de 150,00 USD (0%)"
    ]
    assert visitas.lineas_api(None) == ["  Gasto de la API: sin registro"]
