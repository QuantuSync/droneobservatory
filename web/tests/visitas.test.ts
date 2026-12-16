// El contador de visitas (public/visitas.js) no cuenta un navegador que dice ser otro: el robot que
// recorría las fichas desde China, Singapur y Hong Kong se presentaba como un iPhone con Safari o
// como una tableta Android con un Chrome de 2021 (del 2 al 15 de diciembre de 2026, 92 sesiones que
// GoatCounter contó como personas). El guion se ejecuta entero en un entorno simulado y se mira la
// marca «b» del envío: 0 cuenta, 153 es un navegador manejado por un programa y GoatCounter lo aparta.

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { runInNewContext } from "node:vm";

import { describe, expect, it } from "vitest";

const CODIGO = readFileSync(join(import.meta.dirname, "..", "public", "visitas.js"), "utf8");

interface Navegador {
  userAgent: string;
  webdriver?: boolean;
  maxTouchPoints?: number;
  userAgentData?: { brands: { brand: string; version: string }[] };
  onLine?: boolean;
}

/** La marca «b» con que el guion envía la portada desde ese navegador. */
function marca(navegador: Navegador, tactil = false): string {
  const enviadas: string[] = [];
  const ventana: Record<string, unknown> = {
    location: { hostname: "droneobservatory.eu", pathname: "/", search: "", hash: "" },
    localStorage: { getItem: () => null, setItem: () => undefined, removeItem: () => undefined },
    screen: { width: 390, height: 844 },
    devicePixelRatio: 3,
    matchMedia: () => ({ matches: false }),
    addEventListener: () => undefined,
    setTimeout: (hacer: () => void) => {
      hacer();
      return 0;
    },
  };
  if (tactil) ventana.ontouchstart = null;
  ventana.top = ventana;
  ventana.self = ventana;
  runInNewContext(CODIGO, {
    window: ventana,
    navigator: { onLine: true, ...navegador },
    document: { title: "EODI", referrer: "", visibilityState: "visible" },
    URLSearchParams,
    Math,
    Number,
    String,
    Array,
    fetch: (direccion: string) => {
      enviadas.push(direccion);
      return Promise.resolve();
    },
  });
  expect(enviadas).toHaveLength(1);
  return new URL(String(enviadas[0])).searchParams.get("b") ?? "";
}

const CHROMIUM_150 = {
  brands: [
    { brand: "Chromium", version: "150" },
    { brand: "Google Chrome", version: "150" },
    { brand: "Not/A)Brand", version: "8" },
  ],
};
const IPHONE = (ios: string, safari: string): string =>
  `Mozilla/5.0 (iPhone; CPU iPhone OS ${ios} like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/${safari} Mobile/15E148 Safari/604.1`;

describe("el contador de visitas y los navegadores que dicen ser otro", () => {
  it("un iPhone, un Android, un Mac y un Windows de verdad cuentan", () => {
    // iPhone con Safari: sin userAgentData y con pantalla táctil.
    expect(marca({ userAgent: IPHONE("18_7", "27.2"), maxTouchPoints: 5 }, true)).toBe("0");
    // Un iPhone viejo (iOS 12 no tiene maxTouchPoints) también.
    expect(marca({ userAgent: IPHONE("12_2", "12.1") }, true)).toBe("0");
    // Chrome en el iPhone usa el motor de Safari: tampoco tiene userAgentData.
    const crios = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/158.0.0.0 Mobile/15E148 Safari/604.1";
    expect(marca({ userAgent: crios, maxTouchPoints: 5 }, true)).toBe("0");
    // Chrome en Android: el agente deja «Android 10; K» y su número es el de sus marcas.
    const android = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Mobile Safari/537.36";
    const marcas158 = { brands: [{ brand: "Chromium", version: "158" }, { brand: "Google Chrome", version: "158" }, { brand: "Not_A Brand", version: "24" }] };
    expect(marca({ userAgent: android, maxTouchPoints: 5, userAgentData: marcas158 }, true)).toBe("0");
    // Edge y los demás navegadores sobre Chromium llevan la marca «Chromium» con el mismo número.
    const edge = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0";
    const marcasEdge = { brands: [{ brand: "Chromium", version: "158" }, { brand: "Microsoft Edge", version: "158" }, { brand: "Not_A Brand", version: "24" }] };
    expect(marca({ userAgent: edge, maxTouchPoints: 0, userAgentData: marcasEdge })).toBe("0");
    // Safari en un Mac y Firefox en Windows: sin userAgentData.
    const safari = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.2 Safari/605.1.15";
    expect(marca({ userAgent: safari, maxTouchPoints: 0 })).toBe("0");
    const firefox = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:161.0) Gecko/20100101 Firefox/161.0";
    expect(marca({ userAgent: firefox, maxTouchPoints: 0 })).toBe("0");
  });

  it("un Chromium que dice ser el Safari de un iPhone no cuenta", () => {
    // Lo que dejó el robot: Safari 27.2 en iOS 11.0, 12.2, 14.4, 17.5 y también en iOS 18.7.
    for (const ios of ["11_0", "12_2", "14_4", "17_5", "18_7"]) {
      expect(marca({ userAgent: IPHONE(ios, "27.2"), maxTouchPoints: 0, userAgentData: CHROMIUM_150 })).toBe("153");
    }
    // Aunque emule la pantalla táctil: Safari no tiene userAgentData.
    expect(marca({ userAgent: IPHONE("18_7", "27.2"), maxTouchPoints: 5, userAgentData: CHROMIUM_150 }, true)).toBe("153");
    // Y un «iPhone» sin pantalla táctil, sea cual sea su motor.
    expect(marca({ userAgent: IPHONE("18_7", "27.2"), maxTouchPoints: 0 })).toBe("153");
    // Un Chromium que dice ser el Safari de un Mac.
    const safari = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.2 Safari/605.1.15";
    expect(marca({ userAgent: safari, maxTouchPoints: 0, userAgentData: CHROMIUM_150 })).toBe("153");
  });

  it("un Chrome cuyo número no es el de su motor no cuenta", () => {
    // La «tableta Android con Chrome 89» del robot, en un Chromium 150.
    const tableta = "Mozilla/5.0 (Linux; Android 10; SM-T510) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/89.0.4389.90 Safari/537.36";
    expect(marca({ userAgent: tableta, maxTouchPoints: 0, userAgentData: CHROMIUM_150 })).toBe("153");
    // Una versión de margen: el motor se actualiza antes que el agente que fija una extensión.
    const casi = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36";
    expect(marca({ userAgent: casi, maxTouchPoints: 0, userAgentData: CHROMIUM_150 })).toBe("0");
  });

  it("el navegador automático sigue marcado como antes", () => {
    const chrome = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36";
    expect(marca({ userAgent: chrome, webdriver: true, userAgentData: CHROMIUM_150 })).toBe("153");
    expect(marca({ userAgent: chrome, webdriver: false, userAgentData: CHROMIUM_150 })).toBe("0");
  });
});
