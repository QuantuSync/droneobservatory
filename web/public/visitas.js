// Contador de visitas (interno: visitas). Envía cada página vista al contador propio del
// observatorio, GoatCounter en https://stats.droneobservatory.eu (servidor en la UE), con lo mismo
// que su script oficial count.js: la dirección de la página sin la búsqueda (los filtros nunca
// cuentan), su título, la web de procedencia, el tamaño de pantalla y si el navegador lo maneja un
// programa. Sin cookies (credentials: "omit") y sin nada guardado en el navegador. GoatCounter no
// guarda la dirección IP.
//
// - Solo en producción (droneobservatory.eu): ni en las vistas previas de Vercel ni en local.
// - En el mapa, que es una sola página, cada dirección nueva cuenta una vez por carga: abrir la
//   ficha de un incidente cuenta como vista de /EODI-…; volver al mapa o cambiar filtros, no.
// - Excluir un navegador: abrir https://droneobservatory.eu/#toggle-goatcounter (el mecanismo de
//   GoatCounter: guarda «skipgc» = «t» en el almacenamiento local y deja de contar; otra vez, vuelve).
// - Si el contador no responde, la web no se entera: el envío no se espera y los errores se callan.
// - Sin conexión no se cuenta nada (la app abierta sin red no guarda visitas para después).
// - Un navegador que dice ser otro no cuenta (desde el 16 de diciembre de 2026): el robot que
//   recorría las fichas desde China, Singapur y Hong Kong se presentaba como un iPhone con Safari
//   o como una tableta Android con un Chrome de 2021, y GoatCounter lo contaba como una persona.
//   Un Chromium que dice ser Safari o un iPhone, un iPhone sin pantalla táctil o un Chrome cuyo
//   número no es el de su propio motor lo maneja un programa: se envía con la misma marca que el
//   navegador automático (153) y GoatCounter lo aparta. Solo se mira lo que el navegador dice de
//   sí mismo, nunca de dónde viene.
// - La app instalada (abierta desde su icono: display-mode standalone, o navigator.standalone en el
//   iPhone) se distingue con la campaña «utm_source=app» en la primera página de cada apertura: en
//   GoatCounter sale como procedencia «app». No es un dato nuevo de la persona ni una cookie.
(() => {
  const CONTADOR = "https://stats.droneobservatory.eu/count";
  const PRODUCCION = ["droneobservatory.eu", "www.droneobservatory.eu"];
  const EXCLUIR = "skipgc";
  // Solo para las pruebas automáticas: cuenta fuera de producción (el envío se intercepta).
  const PRUEBA = "eodi.visitas.prueba";
  const contadas = new Set();
  let primera = true;

  const leer = (clave) => {
    try {
      return window.localStorage.getItem(clave);
    } catch {
      return null;
    }
  };

  // El mismo enlace que GoatCounter: #toggle-goatcounter activa o desactiva este navegador.
  if (window.location.hash === "#toggle-goatcounter") {
    try {
      const fuera = leer(EXCLUIR) === "t";
      if (fuera) window.localStorage.removeItem(EXCLUIR);
      else window.localStorage.setItem(EXCLUIR, "t");
      window.alert(
        fuera
          ? "Este navegador vuelve a contar en las visitas. / This browser is counted again."
          : "Este navegador ya no cuenta en las visitas. / This browser is no longer counted.",
      );
    } catch {
      // Sin almacenamiento local no se puede excluir: no pasa nada más.
    }
  }

  // El navegador dice ser otro del que es (cabecera). Solo contradicciones seguras:
  // - Safari y todos los navegadores del iPhone y del iPad (que usan su motor) no tienen
  //   navigator.userAgentData: lo tiene Chromium;
  // - un iPhone o un iPad tienen pantalla táctil;
  // - el número de Chrome del agente es el de las marcas de su motor (userAgentData.brands), con
  //   una versión de margen.
  const disfrazado = () => {
    try {
      const agente = navigator.userAgent || "";
      const datos = navigator.userAgentData;
      const marcas = datos && Array.isArray(datos.brands) ? datos.brands : null;
      const diceIos = /\b(?:iPhone|iPad|iPod)\b/.test(agente);
      const diceSafari =
        /Safari\//.test(agente) && !/(?:Chrome|Chromium|CriOS|FxiOS|EdgiOS|Edg|OPR|Android)/.test(agente);
      if ((diceIos || diceSafari) && marcas) return true;
      if (diceIos && navigator.maxTouchPoints === 0 && !("ontouchstart" in window)) return true;
      const dicho = /(?:Chrome|Chromium)\/(\d+)/.exec(agente);
      if (dicho && marcas) {
        const reales = marcas
          .filter((marca) => /Chrom/.test(String(marca.brand)))
          .map((marca) => Number.parseInt(String(marca.version), 10))
          .filter((numero) => numero > 0);
        if (reales.length > 0 && reales.every((numero) => Math.abs(numero - Number(dicho[1])) > 1))
          return true;
      }
    } catch {
      // Un navegador que no deja mirar: no se juzga.
    }
    return false;
  };

  // Los mismos indicios de navegador automático que count.js (GoatCounter los descarta), y el
  // navegador disfrazado.
  const automatico = () => {
    const w = window;
    if (w.callPhantom || w._phantom || w.phantom) return 150;
    if (w.__nightmare) return 151;
    if (document.__selenium_unwrapped || document.__webdriver_evaluate || document.__driver_evaluate)
      return 152;
    if (navigator.webdriver) return 153;
    if (disfrazado()) return 153;
    return 0;
  };

  const comoApp = () => {
    try {
      return navigator.standalone === true || window.matchMedia("(display-mode: standalone)").matches;
    } catch {
      return false;
    }
  };

  const sePuede = () => {
    if (leer(EXCLUIR) === "t") return false;
    if (navigator.onLine === false) return false;
    if (document.visibilityState === "prerender") return false;
    if (window.top !== window.self) return false;
    return PRODUCCION.includes(window.location.hostname) || leer(PRUEBA) === "1";
  };

  // De la búsqueda solo las campañas (utm_*, ref): nunca los filtros del mapa.
  const campana = () => {
    const parametros = new URLSearchParams(window.location.search);
    const quedan = new URLSearchParams();
    for (const [clave, valor] of parametros) {
      if (clave.startsWith("utm_") || clave === "ref") quedan.append(clave, valor);
    }
    if (comoApp() && !quedan.has("utm_source")) quedan.append("utm_source", "app");
    const texto = quedan.toString();
    return texto ? `?${texto}` : "";
  };

  const enviar = (ruta) => {
    const datos = new URLSearchParams({
      p: ruta,
      t: document.title,
      // La procedencia solo con la primera página de la carga: las siguientes son de la propia web.
      r: primera ? document.referrer : "",
      s: [window.screen.width, window.screen.height, window.devicePixelRatio || 1].join(","),
      b: String(automatico()),
      q: primera ? campana() : "",
      rnd: Math.random().toString(36).slice(2),
    });
    primera = false;
    try {
      fetch(`${CONTADOR}?${datos}`, {
        method: "POST",
        mode: "no-cors",
        credentials: "omit",
        keepalive: true,
      }).catch(() => {});
    } catch {
      // Un navegador sin fetch: la visita no cuenta y la página sigue igual.
    }
  };

  const contar = () => {
    try {
      if (!sePuede()) return;
      const ruta = window.location.pathname;
      if (contadas.has(ruta)) return;
      contadas.add(ruta);
      // Un momento para que el mapa ponga el título de la ficha.
      window.setTimeout(() => enviar(ruta), primera ? 0 : 400);
    } catch {
      // Nada de esto puede romper la página.
    }
  };

  // El mapa avisa de cada cambio de dirección (src/visitas.ts); el botón «atrás» también.
  window.eodiVisitas = { contar };
  window.addEventListener("popstate", contar);
  contar();
})();
