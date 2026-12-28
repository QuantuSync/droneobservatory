// Las atribuciones aplicadas con la declaración oficial literal (recogida/declaraciones_oficiales.py),
// en un navegador real, en el teléfono (360, 390 y 412 px, con tacto) y en escritorio. Cuáles son y
// cuántas se lee de los datos publicados (e2e/publicados.ts), nunca de una lista: cada atribuida
// lleva actor, país, tipo, autoridad, fecha, cita literal con su traducción y enlace, en los datos y
// en la ficha; el mapa, la cifra de la cabecera y del menú y el filtro dan esas y ninguna más; la
// leyenda; y los que no se atribuyen, sin atribuir y con titulares que no señalan a nadie. Deja las capturas en una carpeta de capturas (CAPTURAS para otra
// carpeta). Va contra producción por defecto; con BASE=http://localhost:4173, contra el servidor
// local, reenviando el almacén público, que solo admite el dominio propio.
import { join } from "node:path";

import { expect, test } from "./base.ts";
import type { BrowserContext, Page } from "@playwright/test";
import type { Map as MapaGL } from "maplibre-gl";

import { varianteDe } from "../src/banderas.ts";
import { traduccionParaMostrar } from "../src/datos/citas.ts";
import { ACTOR_SIN_NOMBRE, atribucionResumida } from "../src/datos/derivar.ts";
import { marcaDe } from "../src/datos/presencia.ts";
import type { Atribucion, Resumen } from "../src/datos/tipos.ts";
import { autoridadEscrita } from "../src/i18n/autoridades.ts";
import { instante, numero, pais, textos } from "../src/i18n/index.ts";
import { puntoEnMapa } from "../src/mapa/geometria.ts";
import type { Idioma } from "../src/sitio.ts";
import { atribuidas, declaracion, faltaEnAtribucion, publicados } from "./publicados.ts";

const CAPTURAS = process.env.CAPTURAS ?? join(import.meta.dirname, "..", "..", "docs", "capturas");
const MAPA_LISTO = "[data-mapa-listo=true]";
const MS_DE_ASENTAMIENTO = 2500;
const TELEFONOS = [
  { nombre: "360x800", width: 360, height: 800 },
  { nombre: "390x844", width: 390, height: 844 },
  { nombre: "412x915", width: 412, height: 915 },
];
const ESCRITORIO = { nombre: "escritorio", width: 1440, height: 900 };
const ES = textos("es");
/** Lo que puede tardar abrir y leer una ficha en un ejecutor lento. */
const MS_POR_FICHA = 20_000;
/** Las fuentes del mapa con los atribuidos y con todos los demás (src/mapa/estilo.ts, que fuera de Vite no carga). */
const FUENTE_ATRIBUIDOS = "atribuidos";
const FUENTE_PUNTOS = "incidentes";

/** Buzău, Lituania y Wunstorf: sin atribuir. */
const SIN_ATRIBUIR = ["EODI-2026-00125", "EODI-2026-00090", "EODI-2026-00276"];
const SENALA = /\b(rus[oa]s?|russian|ucranian[oa]s?|ukrainian|controlad[oa]|controlled|respaldad[oa]|backed)\b/i;

async function preparar(contexto: BrowserContext, baseURL: string | undefined) {
  if (baseURL?.includes("localhost") !== true) return;
  await contexto.route(/your-objectstorage\.com|tiles\.droneobservatory\.eu/, async (ruta) => {
    const respuesta = await ruta.fetch();
    await ruta.fulfill({ response: respuesta, headers: { ...respuesta.headers(), "access-control-allow-origin": "*" } });
  });
}

async function capturar(pagina: Page, nombre: string) {
  await pagina.waitForTimeout(MS_DE_ASENTAMIENTO);
  await pagina.screenshot({ path: join(CAPTURAS, `atribuciones-${nombre}.png`) });
}

async function entrar(pagina: Page, ruta: string) {
  await pagina.addInitScript(() => window.localStorage.removeItem("eodi.ultima-visita"));
  await pagina.goto(ruta);
  await pagina.waitForSelector(MAPA_LISTO);
}

async function resumen(pagina: Page): Promise<Resumen> {
  return (await (await pagina.request.get("/datos/resumen.json")).json()) as Resumen;
}

/** A quién se atribuye, como lo escribe la ficha: el Estado por su código, la persona por su nombre. */
function actorEscrito(a: Atribucion, idioma: Idioma): string {
  if (a.tipo === "estado" && a.pais !== undefined) return pais(a.pais, idioma);
  return a.actor === ACTOR_SIN_NOMBRE ? textos(idioma).atribucion.unaPersona : a.actor;
}

/** Los incidentes que el mapa tiene en una de sus fuentes, juntos o sueltos, estén o no a la vista. */
async function marcados(pagina: Page, fuente: string): Promise<string[]> {
  const ids = await pagina.evaluate(async (nombre) => {
    const mapa = document.querySelector<HTMLElement & { mapaDePruebas?: MapaGL }>(".maplibregl-map")?.mapaDePruebas;
    const origen = mapa?.getSource(nombre) as { getData: () => Promise<{ features?: { properties: { ids: string } }[] }> } | undefined;
    const datos = await origen?.getData();
    return (datos?.features ?? []).flatMap((f) => f.properties.ids.split(","));
  }, fuente);
  return ids.toSorted();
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
      test.skip(browserName !== "chromium" || info.project.name !== (telefono ? "movil" : "escritorio"));
    });
    test.afterEach(async ({ context }) => {
      await context.unrouteAll({ behavior: "ignoreErrors" });
    });

    test(`${nombre}: cada atribuido, con su declaración completa en los datos y en la ficha`, async ({
      page,
      context,
      baseURL,
    }) => {
      await preparar(context, baseURL);
      const datos = await publicados(page.request);
      const lista = atribuidas(datos);
      const idiomas = telefono ? (["es"] as const) : (["es", "en"] as const);
      // Una ficha por atribuido e idioma: el tiempo crece con los que haya publicados.
      test.setTimeout(90_000 + lista.length * idiomas.length * MS_POR_FICHA);
      // La regla, sobre los datos: ninguna atribuida a la que le falte algo, y ninguna atribución
      // en una ficha que no está atribuida.
      const incompletas = lista.map((f) => ({ id: f.id, falta: faltaEnAtribucion(f) })).filter((f) => f.falta.length > 0);
      expect(incompletas, "atribuidos sin su declaración completa").toEqual([]);
      const sueltas = [...datos.fichas.values()].filter((f) => f.estado.actual !== "atribuido" && f.atribucion !== undefined);
      expect(sueltas.map((f) => f.id), "con atribución y sin estar atribuidos").toEqual([]);
      // Lo que dibuja la web (el resumen) son esas mismas fichas.
      const dibujadas = (await resumen(page)).incidentes.filter((i) => i.estado === "atribuido").map((i) => i.id);
      expect(dibujadas.toSorted()).toEqual(lista.map((f) => f.id));
      for (const idioma of idiomas) {
        const t = textos(idioma);
        for (const f of lista) {
          const fuente = declaracion(f);
          if (f.atribucion === undefined || fuente === undefined) throw new Error(`${f.id} sin declaración`);
          await entrar(page, idioma === "en" ? `/en/${f.id}` : `/${f.id}`);
          const ficha = page.getByRole("complementary", { name: new RegExp(f.id) });
          await expect(ficha).toBeVisible();
          // Junto al estado, el marcador con la bandera del país y a quién se atribuye.
          const marcador = atribucionResumida(f);
          const actor = actorEscrito(f.atribucion, idioma);
          const estado = ficha.locator("[data-estado-atribuido]");
          await expect(estado.locator("svg[data-atribuido]"), f.id).toHaveAttribute(
            "data-atribuido",
            varianteDe(marcador).bandera ?? "liso",
          );
          await expect(estado).toContainText(actor);
          // A quién y según quién, la fecha, la cita (traducida, con el original en «Ver original»)
          // y su enlace.
          await expect(ficha).toContainText(t.ficha.atribuidoA(actor, autoridadEscrita(f.atribucion.autoridad, idioma)));
          const cita = ficha.locator("[data-cita-atribucion]").first();
          const atribucion = cita.locator("xpath=ancestor::dd[1]");
          const traducida = traduccionParaMostrar(idioma, fuente.frase_origen, fuente.idioma, fuente.traduccion);
          await expect(cita).toHaveText(`«${traducida ?? fuente.frase_origen}»`);
          if (traducida !== null) {
            await expect(atribucion.locator("[data-cita-original]").first()).toHaveText(`«${fuente.frase_origen}»`);
          }
          await expect(atribucion).toContainText(instante(f.atribucion.fecha));
          const enlaces = await atribucion.locator("a[href]").evaluateAll((as) => as.map((a) => a.getAttribute("href")));
          expect(enlaces, f.id).toContain(fuente.enlace);
          // Lo que la autoridad investiga, si los datos lo traen.
          if ((f.investigacion ?? []).length > 0) await expect(ficha.locator("[data-investigacion]")).toBeAttached();
          await cita.scrollIntoViewIfNeeded();
          await page.screenshot({ path: join(CAPTURAS, `atribuciones-ficha-${f.id}-${idioma}-${nombre}.png`) });
        }
      }
    });

    test(`${nombre}: marcadores en el mapa, cifra, leyenda y filtro`, async ({ page, context, baseURL }) => {
      test.slow();
      await preparar(context, baseURL);
      // Lo que tiene que salir, de los datos publicados. Una atribuida con la presencia de dron
      // rectificada llevaría su círculo (no acreditado o descartado) y no cuenta: marcaDe.
      const deLosDatos = atribuidas(await publicados(page.request))
        .filter((f) => marcaDe({ estado: f.estado.actual, presencia: f.presencia_dron ?? null }) === "atribuido")
        .map((f) => f.id);
      const { incidentes } = await resumen(page);
      const enElMapa = incidentes
        .filter((i) => deLosDatos.includes(i.id) && puntoEnMapa(i) !== null)
        .map((i) => i.id)
        .toSorted();
      await entrar(page, "/");
      // El marcador de los atribuidos está registrado en el mapa (la bandera se le pone al llegar).
      await expect(page.locator(MAPA_LISTO)).toHaveAttribute("data-iconos", /atribuido-/);
      // El mapa dibuja un marcador para cada atribuido y para nadie más.
      await expect.poll(() => marcados(page, FUENTE_ATRIBUIDOS), { timeout: 30_000 }).toEqual(enElMapa);
      // La bandera llega unos segundos después del mapa en la primera visita; hasta entonces el
      // marcador va liso.
      await page.waitForTimeout(6000);
      await capturar(page, `mapa-${nombre}`);
      // Lejos, los que se pisan son un solo marcador con su número.
      await page.locator(".maplibregl-canvas").focus();
      for (let i = 0; i < 2; i += 1) {
        await page.keyboard.press("Minus");
        await page.waitForTimeout(700);
      }
      await capturar(page, `mapa-lejos-${nombre}`);
      // La cifra de atribuidos, en la cabecera o en el menú: los de los datos (sin ninguno, no sale).
      if (telefono) await page.getByRole("banner").getByRole("button", { name: "Menú" }).click();
      const cifra = page.locator("[data-contador=atribuidos]").filter({ visible: true });
      if (deLosDatos.length === 0) {
        await expect(cifra).toHaveCount(0);
      } else {
        await expect(cifra).toHaveAttribute("data-valor", String(deLosDatos.length));
        await expect(cifra.locator("dd")).toHaveText(numero(deLosDatos.length, "es"));
      }
      await capturar(page, `cifras-${nombre}`);
      // Leyenda (en el teléfono, desde el menú).
      await page.getByRole("button", { name: "Ayuda", exact: true }).click();
      const ayuda = page.getByRole("dialog", { name: "Cómo leer el mapa" });
      await expect(ayuda.locator("[data-leyenda-atribuido=estado]")).toHaveText(ES.atribucion.leyendaEstado);
      await ayuda.locator("[data-leyenda-estados]").scrollIntoViewIfNeeded();
      await capturar(page, `leyenda-${nombre}`);
      await ayuda.getByRole("button", { name: "Cerrar la ayuda" }).click();
      if (telefono && (await page.getByRole("dialog", { name: "Menú" }).isVisible())) {
        await page.getByRole("dialog", { name: "Menú" }).getByRole("button", { name: "Cerrar el menú" }).click();
      }
      // Filtro por estado: con «Atribuido» quedan los atribuidos de los datos y ningún otro.
      await page.getByRole("button", { name: /^Abrir los filtros/ }).filter({ visible: true }).click();
      const filtros = page.getByRole("group", { name: "Filtros" }).filter({ visible: true });
      const opcion = filtros.getByRole("button", { name: "Atribuido" });
      await expect(opcion.locator("svg[data-atribuido]")).toBeVisible();
      await capturar(page, `filtros-${nombre}`);
      await opcion.click();
      await expect(opcion).toHaveAttribute("aria-pressed", "true");
      await page.locator("[data-aplicar]").filter({ visible: true }).click();
      await expect(page).toHaveURL(/[?&]estado=atribuido(&|$)/);
      await expect.poll(() => marcados(page, FUENTE_ATRIBUIDOS), { timeout: 30_000 }).toEqual(enElMapa);
      await expect.poll(() => marcados(page, FUENTE_PUNTOS), { timeout: 30_000 }).toEqual([]);
      if (telefono) await page.getByRole("banner").getByRole("button", { name: "Menú" }).click();
      await expect(page.locator("[data-contador=incidentes]").filter({ visible: true })).toHaveAttribute(
        "data-valor",
        String(deLosDatos.length),
      );
    });

    test(`${nombre}: Buzău, Lituania y Wunstorf, sin atribuir y sin señalar a nadie`, async ({
      page,
      context,
      baseURL,
    }) => {
      await preparar(context, baseURL);
      const datos = await resumen(page);
      for (const id of SIN_ATRIBUIR) {
        const incidente = datos.incidentes.find((i) => i.id === id);
        if (incidente === undefined) continue;
        expect(incidente.estado).not.toBe("atribuido");
        expect(incidente.titulo.es).not.toMatch(SENALA);
        expect(incidente.titulo.en).not.toMatch(SENALA);
      }
      // Wunstorf, con la investigación de la fiscalía federal.
      await entrar(page, "/EODI-2026-00276");
      const ficha = page.getByRole("complementary", { name: /EODI-2026-00276/ });
      await expect(ficha.locator("[data-estado-atribuido]")).toHaveCount(0);
      await expect(ficha.locator("[data-investigacion]")).toContainText("Bundesanwaltschaft");
      await capturar(page, `wunstorf-${nombre}`);
    });
  });
}
