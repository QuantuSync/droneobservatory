// Lo que los recorridos esperan de una ficha, leído de los datos publicados y no escrito a mano.
//
// El repaso une fichas (el enlace antiguo lleva a la que queda), retira otras y cambia titulares:
// el 29 de octubre de 2026 el recorrido del mar Negro esperaba que la 00538 llevara a sí misma y el
// repaso la había unido en la 00541 (incidencia «Los recorridos fallan en producción»). Con estas
// funciones el recorrido pregunta a los datos de la propia web adónde lleva cada identificador y
// qué fichas cumplen lo que quiere probar.
//
// Desde el 28 de diciembre de 2026 es la regla de todos los recorridos: ninguno espera una lista ni
// una cifra de fichas escrita a mano (la de atribuidos se quedó en ocho con catorce publicados,
// incidencia 553). Un identificador escrito en una prueba es solo la ficha preferida (elegir). La
// excepción son los casos que nunca deben salir atribuidos (atribuciones-oficiales.spec.ts).

import type { APIRequestContext } from "@playwright/test";

import type {
  ColeccionIncidentes,
  Fuente,
  PropiedadesIncidente,
  PropiedadesSinUbicacion,
  PublicacionSinUbicacion,
} from "../src/datos/tipos.ts";
import { anadirAutoridades, autoridadConocida } from "../src/i18n/autoridades.ts";

export type Ficha = PropiedadesIncidente | PropiedadesSinUbicacion;

export interface Publicados {
  /** Fichas publicadas (con lugar y sin él), por identificador. */
  fichas: Map<string, Ficha>;
  /** Identificador unido -> el que queda. */
  unidos: Record<string, string>;
  /** El punto del mapa de las fichas con lugar ([lon, lat]). */
  puntos: Map<string, [number, number]>;
}

let guardados: Promise<Publicados> | null = null;

/** Los datos publicados de la web a la que va el recorrido (una vez por proceso). */
export function publicados(peticiones: APIRequestContext): Promise<Publicados> {
  guardados ??= (async () => {
    const coleccion = (await (await peticiones.get("/datos/incidentes.geojson")).json()) as ColeccionIncidentes;
    const sinLugar = (await (await peticiones.get("/datos/incidentes_sin_ubicacion.json")).json()) as PublicacionSinUbicacion;
    const fichas = new Map<string, Ficha>();
    const puntos = new Map<string, [number, number]>();
    for (const f of coleccion.features) {
      fichas.set(f.properties.id, f.properties);
      puntos.set(f.properties.id, f.geometry.coordinates);
    }
    for (const f of sinLugar.incidentes) fichas.set(f.id, f);
    // Como la web al validar los datos: las autoridades que no están en la tabla llegan traducidas.
    for (const f of fichas.values()) if (f.autoridades !== undefined) anadirAutoridades(f.autoridades);
    return { fichas, unidos: coleccion.unidos ?? {}, puntos };
  })();
  return guardados;
}

/**
 * Adónde lleva la dirección de un identificador: a su propia ficha si está publicada, a la que
 * queda si se unió (siguiendo uniones encadenadas) o null si no está (retirada: responde 404).
 */
export function destino(datos: Publicados, id: string): string | null {
  let actual = id;
  for (let saltos = 0; saltos < 20; saltos += 1) {
    if (datos.fichas.has(actual)) return actual;
    const siguiente = datos.unidos[actual];
    if (siguiente === undefined) return null;
    actual = siguiente;
  }
  return null;
}

/**
 * La ficha con la que probar algo: la preferida (o la que queda si se unió) si aún cumple lo que se
 * quiere probar; si no, la primera de los datos que lo cumpla, por identificador; null si ninguna
 * (la prueba se salta con su motivo: los datos ya no tienen ese caso).
 */
export function elegir(datos: Publicados, preferido: string, cumple: (f: Ficha) => boolean): string | null {
  const queda = destino(datos, preferido);
  const suya = queda === null ? undefined : datos.fichas.get(queda);
  if (queda !== null && suya !== undefined && cumple(suya)) return queda;
  return [...datos.fichas.keys()].sort().find((id) => cumple(datos.fichas.get(id) as Ficha)) ?? null;
}

/** Las fichas publicadas como atribuidas, por identificador. */
export function atribuidas(datos: Pick<Publicados, "fichas">): Ficha[] {
  return [...datos.fichas.values()].filter((f) => f.estado.actual === "atribuido").sort((a, b) => a.id.localeCompare(b.id));
}

/** La declaración que atribuye una ficha: la fuente del último paso a «atribuido» del historial. */
export function declaracion(f: Ficha): Fuente | undefined {
  const paso = f.estado.historial.findLast((p) => p.estado === "atribuido");
  return paso?.fuente_id === undefined ? undefined : f.fuentes.find((fuente) => fuente.id === paso.fuente_id);
}

/**
 * Lo que le falta a una ficha para poder salir como atribuida (la regla de proceso/atribucion.py,
 * vista desde lo publicado): actor, tipo, país, autoridad que se sepa escribir, fecha, y la
 * declaración con su cita literal, su traducción al español y al inglés y su enlace. El país solo
 * puede faltar en una persona: la regla lo publica si la autoridad dice su nacionalidad.
 */
export function faltaEnAtribucion(f: Ficha): string[] {
  const falta: string[] = [];
  const texto = (valor: string | undefined) => (valor ?? "").trim() !== "";
  const a = f.atribucion;
  if (!texto(a?.actor)) falta.push("actor");
  if (a?.tipo !== "estado" && a?.tipo !== "persona") falta.push("tipo");
  if (a?.pais === undefined ? a?.tipo !== "persona" : !/^[A-Z]{2}$/.test(a.pais)) falta.push("país");
  if (a === undefined || !texto(a.autoridad) || !autoridadConocida(a.autoridad)) falta.push("autoridad");
  if (a === undefined || Number.isNaN(Date.parse(a.fecha.valor))) falta.push("fecha");
  const fuente = declaracion(f);
  if (!texto(fuente?.frase_origen)) falta.push("cita");
  if (!texto(fuente?.traduccion?.es)) falta.push("traducción es");
  if (!texto(fuente?.traduccion?.en)) falta.push("traducción en");
  if (!/^https?:\/\/[^/\s]+/.test(fuente?.enlace ?? "")) falta.push("enlace");
  return falta;
}
