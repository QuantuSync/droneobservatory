// Comprobación en producción de la revisión del contenido (interno: informe_revision_contenido),
// en el teléfono (360, 390 y 412 px, con tacto) y en escritorio:
// 1. cinco incidentes con el titular cambiado: el titular, el estado y las citas de su ficha dicen
//    lo mismo que los datos publicados, y una cita nombra lo que afirma el titular;
// 2. la capa de Ucrania tiene impactos en Odesa y sus fichas se abren con su fuente;
// 3. Polonia (EODI-2025-00295): punto en el mapa, marcador de atribuido y ficha con el lugar
//    según la fiscalía y los demás lugares.
// Las fichas son las preferidas: si una ya no está o ha cambiado, se prueba con otra que cumpla lo
// mismo, y lo que se espera de cada una se lee de los datos publicados (e2e/publicados.ts).
// Deja las capturas en una carpeta de capturas (CAPTURAS para otra carpeta). Va contra producción por
// defecto; con BASE=http://localhost:4173, contra el servidor local.
import { join } from "node:path";

import { expect, test } from "./base.ts";
import type { BrowserContext, Page } from "@playwright/test";

import { varianteDe } from "../src/banderas.ts";
import { atribucionResumida } from "../src/datos/derivar.ts";
import { localidadEscrita, otroLugarEscrito } from "../src/datos/nombres.ts";
import { elegir, publicados } from "./publicados.ts";

// Sin el service worker de la app (public/sw.js): esta prueba no prueba la app e intercepta peticiones
// con page.route, que no ve las que responde el service worker (límite de Playwright). La app se
// prueba en e2e/app-recorridos.spec.ts.
test.use({ serviceWorkers: "block" });

const CAPTURAS =
  process.env.CAPTURAS ??
  join(import.meta.dirname, "..", "..", "docs", "capturas");
const MAPA_LISTO = "[data-mapa-listo=true]";
const TELEFONOS = [
  { nombre: "360x800", width: 360, height: 800 },
  { nombre: "390x844", width: 390, height: 844 },
  { nombre: "412x915", width: 412, height: 915 },
];
const ESCRITORIO = { nombre: "escritorio", width: 1440, height: 900 };
/** Cinco de los titulares cambiados, con la palabra que tiene que nombrar alguna cita. */
const CAMBIADOS = [
  { id: "EODI-2025-00094", nombra: "Bronojsund" },
  { id: "EODI-2025-00140", nombra: "Arna" },
  { id: "EODI-2025-00059", nombra: "Sandefjord" },
  { id: "EODI-2026-00083", nombra: "Split" },
  { id: "EODI-2026-00166", nombra: "Budapest" },
];
const POLONIA = "EODI-2025-00295";
const ESTADOS: Record<string, string> = {
  notificado: "Notificado",
  confirmado: "Confirmado",
  atribuido: "Confirmado",
  desmentido: "Desmentido",
};

interface Impacto {
  id: string;
  region: string;
  sentido: string;
  parte_diario?: boolean;
  lugar: { nombre: string; punto: { lat: number; lon: number } };
  fuentes: { enlace: string }[];
}
type MapaDePruebas = {
  jumpTo: (o: { center: [number, number]; zoom: number }) => void;
  project: (p: [number, number]) => { x: number; y: number };
  once: (e: string, f: () => void) => void;
};

async function preparar(contexto: BrowserContext, baseURL: string | undefined) {
  if (baseURL?.includes("localhost") !== true) return;
  await contexto.route(
    /your-objectstorage\.com|tiles\.droneobservatory\.eu/,
    async (ruta) => {
      const respuesta = await ruta.fetch();
      await ruta.fulfill({
        response: respuesta,
        headers: { ...respuesta.headers(), "access-control-allow-origin": "*" },
      });
    },
  );
}

async function capturar(pagina: Page, nombre: string) {
  await pagina.waitForTimeout(2500);
  await pagina.screenshot({ path: join(CAPTURAS, `revision-${nombre}.png`) });
}

for (const tamano of [...TELEFONOS, ESCRITORIO]) {
  const telefono = tamano !== ESCRITORIO;
  const nombre = tamano.nombre;

  test.describe(nombre, () => {
    test.use({
      viewport: { width: tamano.width, height: tamano.height },
      isMobile: telefono,
      hasTouch: telefono,
      deviceScaleFactor: telefono ? 2 : 1,
    });
    test.beforeEach(({ browserName }, info) => {
      test.skip(
        browserName !== "chromium" ||
          info.project.name !== (telefono ? "movil" : "escritorio"),
      );
    });

    test(`${nombre}: titulares cambiados, con su estado y su cita`, async ({
      page,
      context,
      baseURL,
    }) => {
      await preparar(context, baseURL);
      const datos = await publicados(page.request);
      for (const { id: preferida, nombra } of CAMBIADOS) {
        // La ficha con una cita que nombra el sitio; sin ninguna, los datos ya no tienen ese caso.
        const id = elegir(datos, preferida, (i) =>
          i.fuentes.some((f) =>
            f.frase_origen.toLowerCase().includes(nombra.toLowerCase()),
          ),
        );
        const incidente = datos.fichas.get(id ?? "");
        if (id === null || incidente === undefined) continue;
        await page.goto(`/${id}`);
        await page.waitForSelector(MAPA_LISTO);
        const ficha = page.getByRole("complementary", { name: new RegExp(id) });
        await expect(ficha).toBeVisible();
        await expect(ficha).toContainText(incidente.titulo.es);
        await expect(ficha).toContainText(
          ESTADOS[incidente.estado.actual] ?? "",
        );
        const cita = incidente.fuentes.find((f) =>
          f.frase_origen.toLowerCase().includes(nombra.toLowerCase()),
        );
        const mas = ficha
          .locator("button[aria-expanded=false]")
          .filter({ hasText: /Ver \d+ más/ });
        if ((await mas.count()) > 0) await mas.first().click();
        if (cita !== undefined) {
          await expect(ficha).toContainText(cita.frase_origen.slice(0, 40));
          await ficha
            .getByText(cita.frase_origen.slice(0, 40))
            .first()
            .scrollIntoViewIfNeeded();
        }
        await capturar(page, `titular-${id}-${nombre}`);
      }
    });

    test(`${nombre}: Odesa tiene impactos y su ficha se abre con su fuente`, async ({
      page,
      context,
      baseURL,
    }) => {
      await preparar(context, baseURL);
      const ucrania = (await (
        await page.request.get("/datos/ucrania.json")
      ).json()) as { impactos: Impacto[] };
      const odesa = ucrania.impactos.filter(
        (i) =>
          i.region === "UA-51" &&
          i.sentido === "RU_UA" &&
          i.parte_diario !== true,
      );
      expect(odesa.length).toBeGreaterThan(0);
      const impacto = odesa.toSorted((a, b) => a.id.localeCompare(b.id)).at(-1);
      if (impacto === undefined) return;
      await page.goto("/");
      await page.waitForSelector(MAPA_LISTO);
      await page.locator(".maplibregl-canvas").focus();
      await page.keyboard.press("2");
      const { lat, lon } = impacto.lugar.punto;
      await page.evaluate(
        ([la, lo]) =>
          new Promise<void>((listo) => {
            const elemento = document.querySelector(
              ".maplibregl-map",
            ) as HTMLElement & { mapaDePruebas?: MapaDePruebas };
            const mapa = elemento.mapaDePruebas;
            if (mapa === undefined) throw new Error("sin mapa de pruebas");
            mapa.once("idle", () => listo());
            mapa.jumpTo({ center: [lo, la], zoom: 12 });
          }),
        [lat, lon] as const,
      );
      await page.waitForTimeout(1500);
      await capturar(page, `odesa-mapa-${nombre}`);
      const punto = await page.evaluate(
        ([la, lo]) => {
          const elemento = document.querySelector(
            ".maplibregl-map",
          ) as HTMLElement & { mapaDePruebas?: MapaDePruebas };
          const caja = elemento.getBoundingClientRect();
          const p = elemento.mapaDePruebas?.project([lo, la]) ?? { x: 0, y: 0 };
          return { x: caja.left + p.x, y: caja.top + p.y };
        },
        [lat, lon] as const,
      );
      if (telefono) await page.touchscreen.tap(punto.x, punto.y);
      else await page.mouse.click(punto.x, punto.y);
      await page.waitForTimeout(1500);
      // Un punto puede tener varios impactos: se abre la lista o la ficha; se busca la de Odesa.
      const lista = page
        .getByRole("button", { name: new RegExp(impacto.lugar.nombre) })
        .first();
      if (await lista.isVisible().catch(() => false)) await lista.click();
      await expect(page.getByText(/EODI-IG-\d{4}-\d{5}/).first()).toBeVisible();
      // La ficha del impacto lleva su fuente: el enlace a la publicación del canal oficial de Odesa.
      await expect(
        page
          .locator(
            'a[href*="t.me/odesaoda/"], a[href*="t.me/odeskaODA/"], a[href*="t.me/odesaMVA/"]',
          )
          .first(),
      ).toBeAttached();
      await capturar(page, `odesa-ficha-${nombre}`);
    });

    test(`${nombre}: Polonia en el mapa con su marcador y su ficha`, async ({
      page,
      context,
      baseURL,
    }) => {
      await preparar(context, baseURL);
      const datos = await publicados(page.request);
      const id = elegir(
        datos,
        POLONIA,
        (f) =>
          f.estado.actual === "atribuido" &&
          f.lugar.fuente_punto !== undefined &&
          (f.lugar.otros_lugares ?? []).length > 0 &&
          datos.puntos.has(f.id),
      );
      const polonia = datos.fichas.get(id ?? "");
      test.skip(
        polonia === undefined,
        "ninguna atribuida con el lugar según una fuente y otros lugares",
      );
      if (id === null || polonia === undefined) return;
      await page.goto(`/${id}`);
      await page.waitForSelector(MAPA_LISTO);
      const ficha = page.getByRole("complementary", {
        name: new RegExp(id),
      });
      await expect(ficha).toBeVisible();
      await expect(
        ficha.locator("[data-estado-atribuido] svg[data-atribuido]"),
      ).toHaveAttribute(
        "data-atribuido",
        varianteDe(atribucionResumida(polonia)).bandera ?? "liso",
      );
      // El lugar según la fuente del punto y los demás lugares, los de los datos.
      await expect(ficha.locator("[data-lugar-segun]")).toBeAttached();
      await expect(ficha.locator("[data-lugar]")).toContainText(
        localidadEscrita(polonia, "es") ?? "",
      );
      for (const i of (polonia.lugar.otros_lugares ?? []).keys()) {
        await expect(ficha).toContainText(
          otroLugarEscrito(polonia, i, "es") ?? "",
        );
      }
      await capturar(page, `polonia-ficha-${nombre}`);
      if (telefono) {
        await page
          .getByRole("button", { name: "Cerrar la ficha" })
          .first()
          .click();
      }
      await capturar(page, `polonia-mapa-${nombre}`);
    });
    test(`${nombre}: primera carga con caché vacía y red lenta, y Alemania alejada`, async ({
      page,
      context,
      baseURL,
    }) => {
      await preparar(context, baseURL);
      // Caché vacía y banderas que tardan 3 s: el primer dibujado de los atribuidos ya lleva la
      // bandera (lo comprueba píxel a píxel e2e/bandera-primer-dibujado.spec.ts; aquí, la captura).
      const cdp = await context.newCDPSession(page);
      await cdp.send("Network.setCacheDisabled", { cacheDisabled: true });
      await page.route(/\/banderas\//, async (ruta) => {
        await new Promise((listo) => setTimeout(listo, 3000));
        await ruta.continue();
      });
      await page.goto("/");
      await page.waitForSelector(MAPA_LISTO);
      await page.screenshot({
        path: join(CAPTURAS, `revision-primera-carga-${nombre}.png`),
      });
      await page.waitForTimeout(4000);
      await page.screenshot({
        path: join(CAPTURAS, `revision-primera-carga-4s-${nombre}.png`),
      });
      for (const zoom of [4, 5, 6]) {
        await page.evaluate(
          (z) =>
            new Promise<void>((listo) => {
              const elemento = document.querySelector(
                ".maplibregl-map",
              ) as HTMLElement & { mapaDePruebas?: MapaDePruebas };
              const mapa = elemento.mapaDePruebas;
              if (mapa === undefined) throw new Error("sin mapa de pruebas");
              mapa.once("idle", () => listo());
              mapa.jumpTo({ center: [11.5, 51.3], zoom: z });
            }),
          zoom,
        );
        await capturar(page, `alemania-z${zoom}-${nombre}`);
      }
    });
  });
}
