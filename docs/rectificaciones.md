# Rectificaciones oficiales de la presencia del dron

Desde el 16 de octubre de 2026. Código: [`proceso/rectificaciones.py`](../proceso/rectificaciones.py)
(qué cambia y cómo queda), [`recogida/rectificaciones.py`](../recogida/rectificaciones.py) (de dónde
salen y quién decide) y [`modelo/rectificacion.py`](../modelo/rectificacion.py) (la pregunta al
modelo). Pruebas: `tests/test_rectificaciones.py`.

## Principios

- El observatorio registra lo que se notifica y lo que declaran las autoridades, cuando lo
  declaran, con su fuente y su fecha. «Confirmado» significa que una autoridad oficial declaró que
  ocurrió, no que exista una prueba física pública.
- El incidente ocurrió aunque después se rectifique la causa: si un aeropuerto cerró, cerró. Una
  rectificación cambia la **presencia del dron**, nunca el incidente, su estado ni su efecto
  (el cierre, los desvíos, la duración). Nada desaparece del mapa: queda con su historial.
- Solo cambia la presencia una autoridad oficial. Lo que digan periodistas o la comunidad OSINT
  puede quedar como contexto en las fuentes de la ficha, sin cambiar nada.
- No encontrar pruebas no es demostrar que no hubo dron.

## Los valores

| Valor | Cuándo |
|---|---|
| `confirmada` | una autoridad dice que lo que se vio, detectó, derribó o causó el efecto era un dron (una medida suya sin atribuirlo no basta) |
| `no_confirmada` | la autoridad lo deja abierto o solo lo cuentan la prensa o los testigos |
| `no_acreditada` | una autoridad oficial cierra su investigación sin pruebas del dron, o retira su afirmación sin decir que fuera otra cosa |
| `descartada` | una autoridad lo niega o dice que era otra cosa (un avión, un helicóptero), o que los drones eran suyos o estaban autorizados (un entrenamiento, unas maniobras, unas pruebas, su propia vigilancia, un permiso: `proceso/declaraciones.drones_propios`, en la frase original y en su traducción inglesa; desde el 12 de diciembre de 2026, tras EODI-2026-01062) |

Una **corrección parcial** (la autoridad rectifica un episodio o una prueba concreta y mantiene
los demás) se anota en el historial con `parcial: true` y no cambia el valor.

Una **investigación cerrada sin cambiar la presencia** (`cierre_sin_cambio`, desde el 26 de
octubre de 2026) es la autoridad que cierra o archiva su investigación sin retirar lo que se sabía
del dron ni decir que fuera otra cosa: el dron sigue probado, pero, por ejemplo, no puede
determinar su origen ni su autor. Se anota en el historial con `cierre: true`, su fecha, su
fuente, quién lo declara y su motivo, en español y en inglés, y no cambia ni la presencia ni el
estado. La web lo escribe «Investigación cerrada el 23/10/2026 por la Fiscalía de Estonia…, sin
cambio en la presencia del dron» («Investigation closed on … with no change to the drone
presence»), y el CSV, `día:valor:cierre`. Primer caso: Auvere (EODI-2026-00108), que el
experto leía «ninguna» cuando estaba revisada como `parcial`. Si cambia el tipo de una
rectificación revisada a mano, el experto vuelve a leerla (`cambio_revisado`).

## El historial

`presencia_historial` (público, esquema 1.20.0) guarda la secuencia: el primer paso es el valor
que había, con la fuente y la fecha en que se declaró (la autoridad más temprana que lo afirma);
cada rectificación añade un paso con su valor, su fecha (el día en que lo declara la autoridad),
su fuente, quién lo declara y qué dijo, en español y en inglés. La web lo enseña en la ficha:
«Confirmado el 22/09/2025 por la policía de Copenhague · No acreditado el 25/06/2026 por la
policía danesa (Rigspolitiet), al cerrar la investigación…». Solo crece: nada se borra.

El «quién» del primer paso, cuando su fuente es la declaración de una autoridad que está en
`configuracion/autoridades.json`, se escribe al publicar con la tabla de ese día
(`rectificaciones.con_quien_de_hoy`), no con el nombre que daba la tabla al crear el historial:
desde el 28 de octubre de 2026, EODI-2025-00228 dice «el Ala de Transporte Aéreo de Aalborg…»
y no «la unidad de aviones de transporte…». Si la autoridad no está en la tabla, desde el 16 de
noviembre de 2026 se escribe con la traducción guardada de su nombre (la misma que la web enseña
en `autoridades`): antes se quedaba en «una autoridad» (EODI-2026-00847, la autoridad de
aviación civil moldava; EODI-2026-00108, el Servicio de Seguridad Interior de Estonia). El de las
rectificaciones se queda como se revisó.

Lo rectificado no lo deshace la recogida. `Almacen.guardar_incidente` llama a
`rectificaciones.mantener` con la versión guardada: si una extracción nueva o una regla traen la
ficha sin historial, con otra presencia o sin la fuente oficial, se conservan el historial, sus
fuentes y el valor vigente (con su afirmación y el titular coherente). Para volver a cambiarla
hace falta otra rectificación. La validación (`rectificaciones.errores`) exige que cada paso cite
una fuente del incidente, que una nota (parcial o cierre) no cambie el valor y que el último paso
que no es una nota sea la presencia del incidente.

Si llega otra fuente que dice lo mismo que el valor vigente (la declaración oficial después de
la noticia que la contaba), no es un paso nuevo: la fuente entra en la ficha con su afirmación.
La frase de una fuente revisada tiene como mucho 25 palabras, como todas; el resto del documento
va en `contexto`, para el experto.

El titular de una presencia no acreditada da el dron como posible, como el de una no confirmada
(`proceso/titulares.py`). Los contadores de «confirmados por una autoridad» de la web no la
cuentan; el incidente sigue contando como incidente. El cambio no genera aviso
(`recogida/avisos.clasificar`).

## Los cambios de la presencia (presencia_cambios)

Desde el 27 de noviembre de 2026 (esquema 1.21.0, `proceso/cambios_presencia.py`) cada ficha
publica también **todos** los cambios de su presencia del dron, no solo las rectificaciones
oficiales: `presencia_cambios`, una lista con la fecha y la hora (UTC, al minuto), el valor de
antes (`de`) y el de después (`a`), el motivo en español y en inglés y, si la hay, la frase de
origen de una fuente pública que lo sostiene (recortada a 300 letras) con su medio, su enlace y su
`fuente_id`. En una bajada sin frase propia, la frase es la que sostenía la confirmación y el
motivo lo dice («antes se apoyaba en esta frase»). Caso que lo pidió: EODI-2026-01008 (Ludza), que
pasó de «no confirmada» a «confirmada» a las 07:32 UTC del 27/11 con la nota ampliada del ejército
letón; la web solo enseñaba el historial del estado.

- **De dónde sale.** `Almacen.guardar_incidente` guarda cada cambio de la presencia en la tabla
  `presencia_cambios` (solo crece), con la regla de `proceso/decidir.py` que lo decide y la fuente
  en que se apoya. Los cambios anteriores a la tabla se rellenan una vez desde el historial de la
  base (`cambios_presencia.rellenar`, cursor `presencia_cambios:relleno`): la versión de antes y
  la de después están guardadas; la regla sale de las reglas de hoy si dan ese valor y, si no, del
  motivo que guardó la base en ese minuto (la regla de entonces). Sin ninguno de los dos, el paso
  dice «motivo no guardado»: no se inventa.
- **Qué se publica.** Los cambios desde que la ficha salió en la web (`publicado.primera`; las que
  ya estaban al sembrar la tabla, desde siempre) y, dentro de cada hora, solo el resultado: lo que
  va y vuelve en la misma recogida nunca se vio. Solo lo que ya es público: el motivo escrito para
  la web (nunca el motivo interno), la frase de una fuente pública, su medio y su enlace. Un cambio
  que ya cuenta una rectificación oficial (`presencia_historial`, con quién lo declara) la web no
  lo repite.
- **El paso que da una revisión a mano cita la frase de esa revisión** (desde el 16 de diciembre
  de 2026). Si la presencia cambió en un guardado anterior al que añadió la fuente revisada, el
  paso quedaba con la frase que había entonces: en EODI-2026-01057 (Roskilde), el paso del 12 de
  diciembre citaba la frase de la denuncia y no la del parte de la policía, «De to var i
  besiddelse af drone.» («Los dos tenían un dron.»). Al publicar, el paso cuya regla es la
  revisión toma la fuente de la cita revisada que afirma ese valor, con su frase, su traducción y
  su enlace (`cambios_presencia.con_su_revision`, `decidir.presencia_revisada_con_cita`). Solo
  cambia la cita: ni la fecha ni el valor del paso.
- **Compatibilidad.** Solo se añade un campo: ningún campo de los JSON, el GeoJSON ni el CSV
  cambia de nombre ni desaparece (`tests/test_cambios_presencia.py` compara la lista de campos
  públicos con la del esquema 1.20.0, `tests/fixtures/campos_publicos_1_20_0.json`). El CSV no
  cambia.

## Correcciones de avisos ya enviados

Un aviso de ntfy no se puede retirar del teléfono de quien lo recibió. Cuando un aviso dijo del
dron algo que su ficha publicada no sostiene (lo daba por confirmado y ninguna autoridad lo ha
confirmado, o era un dron propio o autorizado), se envía una corrección aparte
(`recogida/correcciones.py`):

- La decide una persona tras comprobar el caso contra la ficha publicada y sus fuentes; el
  programa solo la envía. Si la ficha se confirmó después con una declaración oficial, el aviso
  ya no es falso y no se corrige.
- Va a los mismos temas que el aviso original (drones-europe y el del país), una por ficha y
  tema, con prioridad baja (sin sonido), en el orden de los avisos y con al menos un minuto
  entre mensajes.
- Título «Corrección · PAÍS · lugar, día del suceso», el texto en español y en inglés y, al
  final, el enlace a la ficha publicada (la que queda, si se unió). Antes de enviarla se
  comprueba que esa dirección da 200.
- Cada envío queda en la tabla `correcciones` de avisos.sqlite con su tema, hora, título y
  texto: la misma corrección no sale dos veces.

## De dónde salen y quién decide

Todo pasa por el **experto** antes de cambiar nada (`docs/modelos.md`: nada publicado se rebaja
sin el experto). Sin experto configurado, o con su tope del día agotado, se espera a la recogida
siguiente y la ficha sigue como estaba. Las rectificaciones no usan la reserva crítica: pueden
esperar y no quitan sitio a lo urgente. La respuesta del experto solo vale si es el mismo suceso,
la declaración es de una autoridad oficial, su frase está literal en el texto que se le mandó, su
seguridad llega a 0,7 y, si la rectificación estaba revisada a mano, el tipo coincide
(`rectificaciones.decision_valida`). La decisión queda guardada (control de las fichas, clave
`rectificacion:…`) y no se repite.

1. **Revisadas a mano**: [`configuracion/rectificaciones_oficiales.json`](../configuracion/rectificaciones_oficiales.json).
   Cada entrada lleva la declaración literal de la autoridad con su enlace y su fecha, el tipo,
   quién y qué dijo en los dos idiomas y, si hace falta, quién declaró el valor de antes
   (`anterior.quien`) y cuál era (`anterior.valor`, desde el 27 de octubre de 2026: la ficha que ya
   estaba rebajada sin historial, como Aalborg, EODI-2025-00228, que una revisión a mano dejó «no
   acreditada» sin decir quién ni cuándo; sin él, el primer paso repetiría el valor rebajado). Se
   aplican en cada recogida horaria, la primera vez con la decisión del experto. La declaración
   se lee en la página de la autoridad (`oficial`) o, si la autoridad no la publica, en un medio
   de fiabilidad A o B (B desde el 27 de octubre de 2026) que la cita con el nombre de quien
   habla (`citada_en`, con el medio y su
   fiabilidad): es una declaración oficial citada, como las que encuentra el extractor (el
   cierre de la investigación de Auvere, EODI-2026-00108, que solo cuenta ERR citando al fiscal
   estatal Gardi Anderson).
2. **En cada recogida horaria**: las fuentes de los incidentes publicados (confirmados, no
   confirmados o no acreditados) que suenan a retractación o a cierre oficial de una
   investigación, en cualquier idioma, y son al menos de un día después del suceso. Las
   expresiones están en
   [`configuracion/senales_rectificacion.json`](../configuracion/senales_rectificacion.json)
   («no evidence», «cannot confirm», «investigation closed», «was a helicopter», «hverken
   kunnet bevise eller afvise», «Ermittlungen eingestellt», «classée sans suite»…): solo deciden
   qué se manda al experto. Como mucho cuatro preguntas nuevas por recogida (`MAX_POR_PASADA`),
   con las primeras frases de la página de cada fuente. Lo anterior a la última rectificación de
   un incidente (y de su mismo día) no se vuelve a mandar.
3. **Una vez al mes**: para cada incidente con la presencia confirmada de más de un mes, los
   titulares guardados posteriores al suceso que nombran su lugar (el objetivo, su código OACI o la
   localidad, en sus idiomas) y suenan a rectificación. El modelo base dice cuáles merecen la
   pregunta; lo elegido lo decide el experto en las recogidas siguientes. Tope: **0,30 USD por
   pasada** con el modelo base (modo `rectificaciones` de `modelo/coste.py`); la pasada que no
   termina por el tope o por el tiempo se repite en la recogida siguiente.

Del 18 de octubre al 28 de noviembre de 2026 la segunda lectura (retirada,
[`docs/segunda_lectura.md`](segunda_lectura.md)) añadía cada día a la misma cola lo que elegía; lo
que dejó en ella (origen «segunda_lectura») lo decide el experto igual, con el modo
`segunda_lectura` (0,30 USD al día como mucho, nunca de la reserva crítica).

Nada de esto impide publicar ni retirar incidentes: el paso va aislado en la recogida horaria
(un fallo queda en el registro y la recogida sigue), con su propio tope de tiempo (150 s).

Para ver lo que se mandaría al experto sin llamar a nada:
`python -m recogida.rectificaciones senales --base <eodi.sqlite>`.

## Coste

- Revisadas a mano: una pregunta al experto por entrada, una sola vez (unos 0,02 USD cada una).
- Recogida horaria: solo cuando una fuente nueva suena a rectificación; como mucho cuatro
  preguntas por hora, dentro del tope diario del experto (1 USD, compartido con el resto).
- Búsqueda mensual: como mucho 0,30 USD al mes con el modelo base (unas 0,002 USD por incidente
  con titulares candidatos); el experto, solo para lo que elige.
