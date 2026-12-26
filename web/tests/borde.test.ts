// La función del borde (../../api/borde.ts), a la que Vercel solo manda las fichas que no son un
// fichero: un unido redirige en su idioma, una ficha retirada responde con la página de su retirada
// (410), un ataque de la capa de Ucrania que existe abre la
// portada y lo demás da 404; y la comprobación de capacidad de Vercel avisa al pasar del 80 %.

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { afterEach, describe, expect, it, vi } from "vitest";

import { GET, decidirBorde, rutaPedida } from "../../api/borde.ts";
import type { RutasBorde } from "../../api/borde.ts";
import { capacidadesAlLimite, patronDeRuta, usoDeCapacidad } from "../src/seguridad/despliegue.ts";
import type { ConfiguracionDespliegue } from "../src/seguridad/despliegue.ts";

const RUTAS: RutasBorde = {
  redirecciones: { "/EODI-2025-00296": "/EODI-2025-00295", "/en/EODI-2025-00296": "/en/EODI-2025-00295" },
  ataques: ["EODI-UA-2026-1014"],
};
const CON_RETIRADAS: RutasBorde = {
  ...RUTAS,
  retiradas: {
    "/EODI-2026-00765": "/retiradas/EODI-2026-00765",
    "/en/EODI-2026-00765": "/en/withdrawn/EODI-2026-00765",
    // Unido y retirado a la vez: manda la redirección.
    "/EODI-2025-00296": "/retiradas/EODI-2025-00296",
  },
};
const ATAQUES = new Set(RUTAS.ataques);
const vercel = JSON.parse(
  readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "..", "vercel.json"), "utf-8"),
) as ConfiguracionDespliegue;

describe("función del borde", () => {
  it("redirige un unido a la ficha del que lo absorbió, en su idioma", () => {
    expect(decidirBorde("/EODI-2025-00296", RUTAS, ATAQUES)).toEqual({ tipo: "redirigir", destino: "/EODI-2025-00295" });
    expect(decidirBorde("/en/EODI-2025-00296", RUTAS, ATAQUES)).toEqual({
      tipo: "redirigir",
      destino: "/en/EODI-2025-00295",
    });
  });

  it("un ataque que existe abre la portada de su idioma; uno inventado no existe", () => {
    expect(decidirBorde("/EODI-UA-2026-1014", RUTAS, ATAQUES)).toEqual({ tipo: "portada", ruta: "/" });
    expect(decidirBorde("/en/EODI-UA-2026-1014", RUTAS, ATAQUES)).toEqual({ tipo: "portada", ruta: "/en" });
    expect(decidirBorde("/EODI-UA-2026-9999", RUTAS, ATAQUES)).toEqual({ tipo: "no_existe" });
    expect(decidirBorde("/en/EODI-UA-2026-9999", RUTAS, ATAQUES)).toEqual({ tipo: "no_existe" });
  });

  it("un incidente que no es un fichero ni un unido no existe", () => {
    expect(decidirBorde("/EODI-2099-00001", RUTAS, ATAQUES)).toEqual({ tipo: "no_existe" });
  });

  it("una ficha retirada responde con la página de su retirada, en su idioma", () => {
    expect(decidirBorde("/EODI-2026-00765", CON_RETIRADAS, ATAQUES)).toEqual({
      tipo: "retirada",
      ruta: "/retiradas/EODI-2026-00765",
    });
    expect(decidirBorde("/en/EODI-2026-00765", CON_RETIRADAS, ATAQUES)).toEqual({
      tipo: "retirada",
      ruta: "/en/withdrawn/EODI-2026-00765",
    });
    // La redirección de un unido va antes; lo demás sigue igual.
    expect(decidirBorde("/EODI-2025-00296", CON_RETIRADAS, ATAQUES)).toEqual({ tipo: "redirigir", destino: "/EODI-2025-00295" });
    expect(decidirBorde("/EODI-UA-2026-1014", CON_RETIRADAS, ATAQUES)).toEqual({ tipo: "portada", ruta: "/" });
    expect(decidirBorde("/EODI-2099-00001", CON_RETIRADAS, ATAQUES)).toEqual({ tipo: "no_existe" });
    expect(decidirBorde("/toString", CON_RETIRADAS, ATAQUES)).toEqual({ tipo: "no_existe" });
  });

  it("con una lista sin retiradas (la de un despliegue anterior) una retirada no existe", () => {
    expect(decidirBorde("/EODI-2026-00765", RUTAS, ATAQUES)).toEqual({ tipo: "no_existe" });
    expect(decidirBorde("/en/EODI-2026-00765", RUTAS, ATAQUES)).toEqual({ tipo: "no_existe" });
  });

  it("solo llegan las fichas: las reescrituras de vercel.json y la ruta que reconstruye", () => {
    const [es, en] = (vercel.rewrites ?? []).map((r) => patronDeRuta(r.source));
    expect(es?.test("/EODI-UA-2026-1014") === true && en?.test("/en/EODI-2025-00296") === true).toBe(true);
    expect(es?.test("/metodologia") === true || es?.test("/datos/resumen.json") === true).toBe(false);
    expect(rutaPedida(new URL("https://x/api/borde?id=EODI-2025-00296&idioma=en"))).toBe("/en/EODI-2025-00296");
    expect(rutaPedida(new URL("https://x/api/borde?id=EODI-UA-2026-1014"))).toBe("/EODI-UA-2026-1014");
    expect(rutaPedida(new URL("https://x/api/borde?id=../secreto"))).toBeNull();
  });
});

describe("los datos de un unido", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("la dirección de su JSON va a la función, y la de ningún otro fichero de datos", () => {
    const datos = (vercel.rewrites ?? []).find((r) => r.destination.endsWith("datos=json"));
    expect(datos).toBeDefined();
    const patron = patronDeRuta(datos?.source ?? "");
    expect(patron.test("/datos/incidentes/EODI-2026-01095.json")).toBe(true);
    for (const otra of ["/datos/incidentes/EODI-2026-01095xjson", "/datos/resumen.json", "/EODI-2026-01095.json"]) {
      expect(patron.test(otra)).toBe(false);
    }
  });

  it("redirige al JSON del que lo absorbió; la página, a su página", async () => {
    vi.stubGlobal("fetch", (url: URL) =>
      Promise.resolve(url.pathname === "/rutas.json" ? Response.json(RUTAS) : new Response("404", { status: 404 })),
    );
    const pedir = (consulta: string) => GET(new Request(`https://x/api/borde?${consulta}`));
    const datos = await pedir("id=EODI-2025-00296&datos=json");
    expect(datos.status).toBe(308);
    expect(datos.headers.get("Location")).toBe("https://x/datos/incidentes/EODI-2025-00295.json");
    expect((await pedir("id=EODI-2025-00296")).headers.get("Location")).toBe("https://x/EODI-2025-00295");
    expect((await pedir("id=EODI-2025-09999&datos=json")).status).toBe(404);
  });
});

describe("capacidad de Vercel", () => {
  it("el proyecto no gasta redirecciones masivas y queda lejos del aviso", () => {
    expect(vercel.bulkRedirectsPath).toBeUndefined();
    expect(capacidadesAlLimite(usoDeCapacidad(vercel, 0))).toEqual([]);
  });

  it("avisa al pasar del 80 % con un texto claro", () => {
    expect(capacidadesAlLimite(usoDeCapacidad(vercel, 800))).toEqual([]);
    const aviso = capacidadesAlLimite(usoDeCapacidad(vercel, 801));
    expect(aviso).toHaveLength(1);
    expect(aviso[0]).toContain("redirecciones masivas: 801 de 1000");
  });
});
