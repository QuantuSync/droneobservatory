// Las autoridades, siempre en el idioma de la página (docs/nombres_lugar.md), como lo ve una
// persona en un Android, un iPhone, una tableta y el escritorio (Chromium y WebKit): la ficha que
// el 14 de octubre de 2026 decía en español «Declaración de Defense Ministry of Romania».
//
// Proyectos android, iphone, tableta, escritorio-chromium y escritorio-webkit. Va contra producción
// por defecto; con BASE, contra otra dirección (y con BYPASS, la clave de las vistas previas).
import { expect, test } from "./base.ts";
import { elegir, publicados } from "./publicados.ts";

const MAPA = "[data-mapa-listo=true]";
const FICHA = process.env.FICHA ?? "EODI-2026-00532";
/** El ministerio como lo escribía aquella fuente: la ficha tiene que traer una declaración suya. */
const EN_OTRO_IDIOMA = "Defense Ministry of Romania";
const PROYECTOS = ["android", "iphone", "tableta", "escritorio-chromium", "escritorio-webkit"];
const ESPERADO = {
  es: { si: "Declaración del Ministerio de Defensa Nacional de Rumanía", no: EN_OTRO_IDIOMA },
  en: { si: "Statement by the Romanian Ministry of National Defence", no: "Ministerul Apărării Naționale (" },
};

if (process.env.BYPASS !== undefined) {
  test.use({ extraHTTPHeaders: { "x-vercel-protection-bypass": process.env.BYPASS, "x-vercel-set-bypass-cookie": "true" } });
}

for (const idioma of ["es", "en"] as const) {
  test(`autoridades de la ficha en el idioma de la página (${idioma})`, async ({ page: pagina }, info) => {
    test.skip(!PROYECTOS.includes(info.project.name), "en los dispositivos de los recorridos");
    test.setTimeout(180_000);
    const errores: string[] = [];
    pagina.on("pageerror", (e) => errores.push(e.message));
    // La ficha que queda si el repaso la unió a otra, o cualquiera con una declaración del ministerio
    // escrita así y sin ese nombre en sus citas (e2e/publicados.ts).
    const id = elegir(
      await publicados(pagina.request),
      FICHA,
      (f) =>
        f.fuentes.some((x) => x.medio.startsWith(`${EN_OTRO_IDIOMA} (declaración oficial`)) &&
        !f.fuentes.some((x) => x.frase_origen.includes(EN_OTRO_IDIOMA)),
    );
    test.skip(id === null, "ninguna ficha con una declaración del ministerio rumano escrita en inglés");
    await pagina.goto(idioma === "en" ? `/en/${id}` : `/${id}`, { waitUntil: "domcontentloaded" });
    await expect(pagina.locator(MAPA)).toBeAttached({ timeout: 60_000 });
    const ficha = pagina.locator("[data-ficha] article").first();
    await expect(ficha).toBeVisible({ timeout: 30_000 });
    const mas = ficha.locator("button[aria-expanded=false]").filter({ hasText: /Ver \d+ más|Show \d+ more/ });
    if ((await mas.count()) > 0) await mas.first().click();
    // Las fuentes, más abajo: se llega desplazando la ficha como lo haría una persona.
    const declaracion = ficha.getByRole("link", { name: ESPERADO[idioma].si }).first();
    await declaracion.scrollIntoViewIfNeeded();
    await expect(declaracion).toBeVisible();
    const texto = (await ficha.textContent()) ?? "";
    expect(texto).not.toContain(ESPERADO[idioma].no);
    expect(errores).toEqual([]);
  });
}
