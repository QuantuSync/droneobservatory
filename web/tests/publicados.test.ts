// Lo que los recorridos esperan de los datos publicados (e2e/publicados.ts): qué le falta a una
// ficha para poder salir como atribuida, qué ficha se elige, y que ningún recorrido vuelva a llevar
// una lista fija de fichas atribuidas.

import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { atribuidas, declaracion, elegir, faltaEnAtribucion } from "../e2e/publicados.ts";
import type { Ficha, Publicados } from "../e2e/publicados.ts";

const DIA = { valor: "2026-12-19T00:00Z", precision: "dia" } as const;

function ficha(cambios: object = {}): Ficha {
  return {
    id: "EODI-2026-09001",
    tipo: "incursion",
    estado: {
      actual: "atribuido",
      historial: [
        { estado: "confirmado", fecha: DIA, fuente_id: "prensa" },
        { estado: "atribuido", fecha: DIA, fuente_id: "oficial" },
      ],
    },
    titulo: { es: "Un dron", en: "A drone" },
    lugar: { radio_km: 5, pais: "RO" },
    atribucion: { actor: "Rusia", autoridad: "Președintele României", fecha: DIA, tipo: "estado", pais: "RU" },
    fuentes: [
      {
        id: "oficial",
        enlace: "https://www.presidency.ro/ro/media",
        medio: "Președintele României",
        fecha: DIA,
        idioma: "ro",
        frase_origen: "dronele sunt drone rusești",
        traduccion: { es: "los drones son drones rusos", en: "the drones are Russian drones" },
      },
    ],
    ...cambios,
  } as unknown as Ficha;
}

function publicados(fichas: Ficha[], unidos: Record<string, string> = {}): Publicados {
  return { fichas: new Map(fichas.map((f) => [f.id, f])), unidos, puntos: new Map() };
}

describe("faltaEnAtribucion", () => {
  it("una atribución completa no echa nada en falta", () => {
    expect(faltaEnAtribucion(ficha())).toEqual([]);
    expect(declaracion(ficha())?.id).toBe("oficial");
  });

  it("dice lo que falta, dato a dato", () => {
    const base = ficha();
    const con = (atribucion: object) => ficha({ atribucion: { ...base.atribucion, ...atribucion } });
    expect(faltaEnAtribucion(con({ actor: " " }))).toEqual(["actor"]);
    expect(faltaEnAtribucion(con({ tipo: "otro" }))).toEqual(["tipo"]);
    expect(faltaEnAtribucion(con({ pais: undefined }))).toEqual(["país"]);
    expect(faltaEnAtribucion(con({ autoridad: "Autoridad que nadie conoce" }))).toEqual(["autoridad"]);
    expect(faltaEnAtribucion(con({ fecha: { valor: "", precision: "dia" } }))).toEqual(["fecha"]);
    const fuente = (cambio: object) => ficha({ fuentes: base.fuentes.map((f) => ({ ...f, ...cambio })) });
    expect(faltaEnAtribucion(fuente({ frase_origen: "" }))).toEqual(["cita"]);
    expect(faltaEnAtribucion(fuente({ traduccion: { es: "", en: "x" } }))).toEqual(["traducción es"]);
    expect(faltaEnAtribucion(fuente({ traduccion: undefined }))).toEqual(["traducción es", "traducción en"]);
    expect(faltaEnAtribucion(fuente({ enlace: "" }))).toEqual(["enlace"]);
  });

  it("sin atribución o con la declaración fuera de las fuentes, no puede salir atribuida", () => {
    expect(faltaEnAtribucion(ficha({ atribucion: undefined }))).toEqual(["actor", "tipo", "país", "autoridad", "fecha"]);
    expect(faltaEnAtribucion(ficha({ fuentes: [] }))).toEqual(["cita", "traducción es", "traducción en", "enlace"]);
  });

  it("a una persona le puede faltar el país: solo se publica si la autoridad lo dice", () => {
    const atribucion = { actor: "una persona", autoridad: "Președintele României", fecha: DIA, tipo: "persona" };
    expect(faltaEnAtribucion(ficha({ atribucion }))).toEqual([]);
  });
});

describe("las fichas que se prueban", () => {
  const confirmada = ficha({ id: "EODI-2026-09000", estado: { actual: "confirmado", historial: [] } });

  it("las atribuidas salen de los datos, por identificador", () => {
    const datos = publicados([ficha({ id: "EODI-2026-09003" }), confirmada, ficha()]);
    expect(atribuidas(datos).map((f) => f.id)).toEqual(["EODI-2026-09001", "EODI-2026-09003"]);
  });

  it("la preferida, la que queda si se unió, otra que cumpla o ninguna", () => {
    const datos = publicados([confirmada, ficha()], { "EODI-2026-00001": "EODI-2026-09001" });
    const esAtribuida = (f: Ficha) => f.estado.actual === "atribuido";
    expect(elegir(datos, "EODI-2026-00001", esAtribuida)).toBe("EODI-2026-09001");
    expect(elegir(datos, "EODI-2026-09000", esAtribuida)).toBe("EODI-2026-09001");
    expect(elegir(datos, "EODI-2026-09000", () => true)).toBe("EODI-2026-09000");
    expect(elegir(datos, "EODI-2026-00002", () => false)).toBeNull();
  });
});

describe("los recorridos no llevan fichas fijas", () => {
  // Las que nunca deben salir atribuidas: la única lista que se escribe a mano.
  const FIJAS = ["EODI-2026-00125", "EODI-2026-00090", "EODI-2026-00276"];
  const CARPETA = join(import.meta.dirname, "..", "e2e");

  it("las atribuciones solo nombran los casos que no se atribuyen", () => {
    const texto = readFileSync(join(CARPETA, "atribuciones-oficiales.spec.ts"), "utf8");
    expect(new Set(texto.match(/EODI-20\d{2}-\d{5}/g))).toEqual(new Set(FIJAS));
  });

  it("quien nombra una ficha la busca en los datos publicados", () => {
    for (const nombre of readdirSync(CARPETA).filter((n) => n.endsWith(".spec.ts"))) {
      const codigo = readFileSync(join(CARPETA, nombre), "utf8").replace(/^\s*(\/\/|\/?\*).*$/gm, "");
      // La 2099-99999 no existe: es la prueba del 404.
      if (!/EODI-20(?!99)\d{2}-\d{5}/.test(codigo)) continue;
      expect(codigo, nombre).toMatch(/from "\.\/publicados\.ts"/);
    }
  });
});
