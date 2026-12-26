# El ciclo de vida de una ficha

Desde el 10 de noviembre de 2026. En la primera semana de noviembre el mismo tipo de fallo volvió
una y otra vez: fichas mezcladas, separadas mal, unidas al revés, que desaparecían de la web, que
cambiaban y volvían cada hora, o avisos con datos que la web no enseñaba (EODI-2026-00760, 00746,
00773, Otopeni, Leipzig). Cada arreglo tapaba un caso. Este documento dice cómo vive una ficha
para que esos fallos no puedan ocurrir por cómo está hecho el sistema, y qué comprueba que sea
así. Las reglas de qué está protegido no cambian: siguen en [`cerrojo.md`](cerrojo.md).

## Seis reglas

1. **Cerrado por defecto.** Nada se publica ni se avisa sin haber pasado el control de esa ficha
   en esa versión. Si el control no llega a terminar en una pasada, lo publicado no cambia.
2. **Una sola fuente de lo publicado.** La tabla `publicado` de la base. La web, los datos
   abiertos y los avisos salen de ella y de nada más.
3. **Lo revisado a mano con cita no se pierde** por una unión, una separación, una relectura o una
   reconstrucción, y una unión o una separación se deshace dejando todo como estaba.
4. **Ninguna dirección publicada acaba en 404.** Si una ficha se une, su dirección lleva a la que
   queda; si se retira, explica la retirada.
5. **Idempotente.** Dos recogidas seguidas sin noticias nuevas no cambian nada: ni versiones, ni
   motivos, ni avisos.
6. **Cada ficha, aislada.** Si una falla en un paso, se apunta y las demás siguen.

## Los estados

```
              extractor                control + puerta
 candidato ─────────────▶ NUEVA ─────────────────────────▶ PUBLICADA ◀──┐
                            │  (en la base, no en la web)      │  │      │ corrección
                            │                                  │  └──────┘ (versión nueva
                            ▼                                  │            que pasa la puerta)
                    retirada sin salir                         ├────▶ UNIDA     (su dirección redirige)
                    (no tiene dirección)                       └────▶ RETIRADA  (su dirección lo explica)
```

- **Nueva.** Está en la base y no en `publicado`. No sale en la web ni se avisa. El cerrojo solo
  le protege lo revisado a mano: el filtro de entrada puede corregirle el día, el lugar o una
  autoridad sin que nada se lo devuelva.
- **Publicada.** Tiene fila en `publicado`: la entrada pública tal como sale y el documento
  interno de esa misma versión. Desde aquí el cerrojo protege lo decidido con cita. La tabla se
  llena una vez con lo que ya estaba publicado (`puerta.sembrar`), lo primero de la recogida:
  antes de eso ninguna ficha se guarda, para que una ya publicada no parezca nueva. La primera
  publicación (`primera`) es la hora en que se escribe la fila, no la del principio de la
  recogida: lo que el filtro de entrada corrigió antes en esa misma recogida no cuenta como
  hecho con la ficha en la web (desde el 25/11/2026; la bajada de estado de EODI-2026-00997 a
  las 13:34 del 24/11 contaba como posterior a su publicación de las 13:17 y la retenía X).
- **Unida.** Fundida en otra (`fusionado_en`). Su fila pasa a «unida» cuando la ficha que queda
  está publicada; hasta entonces sigue saliendo como estaba. Su dirección lleva siempre a la
  ficha de su unión vigente: la puerta vuelve a mirar las filas unidas en cada publicación y, si
  la ficha cambió de unión (una se deshizo y se unió a otra) o la que quedaba se unió a su vez,
  pone el destino al día. Mientras la ficha de la unión nueva no esté publicada, la dirección
  sigue llevando adonde llevaba (no a un 404) y la invariante I7 lo dice.
- **Retirada.** Con `retirado` en la base por una decisión explícita. Su fila pasa a «retirada»
  con su fecha y su motivo en español y en inglés (el de la retirada si está escrito en los dos
  idiomas; el de una regla interna no se publica: sale un motivo general). Una ficha retirada no
  vuelve al rehacerla una extracción o una reconstrucción: solo por una revisión a mano o, si
  nunca llegó a salir en la web, con un artículo que la retirada no tenía (la nota oficial que
  llega después de que el filtro la retirase por falta de fecha).

## La puerta de la publicación

`exportacion/puerta.py`, en cada recogida, al publicar. De la base sale, como siempre, la versión
candidata de cada ficha activa. Una versión entra en `publicado` solo si se cumple todo esto:

| Condición | Si no se cumple |
|---|---|
| el control de las fichas terminó en esta pasada | ninguna ficha cambia en lo publicado |
| la ficha tiene el pase del control (filtro de entrada, verificación, duplicados) | la nueva no sale; la publicada queda como estaba |
| la auditoría de protección no la marca (P, R, V, W, X), si ya se publicó alguna vez | queda su última versión buena |
| cumple las invariantes de ficha (abajo) | queda su última versión buena |
| su entrada pública se puede generar y valida | queda su última versión buena |
| cada fuente y cada cita de su entrada lleva su traducción al español y al inglés, y cada fuente su copia archivada (desde el 16 de diciembre de 2026) | la versión espera, como mucho 24 horas: el control traduce y el servicio de copias recibe sus enlaces |

«Queda como estaba» es literal: la fila de `publicado` no se toca. Una ficha que nunca salió no
sale, salvo por la auditoría de protección: esas comprobaciones guardan lo publicado y, en una
ficha que nunca ha salido, lo que marcan lo corrige antes la coherencia (abajo, «Fichas que nunca
se han publicado») y la ficha sale. Lo que la puerta no deja pasar queda en el cursor `puerta` (ficha, condición y qué
cambiaba), en `control.json` y en el resumen diario; una invariante rota manda además un aviso
privado.

La puerta sustituye a dos mecanismos anteriores que hacían lo mismo a medias: la lista de
«retenidos» del control (lo que no estaba en la lista se publicaba: si el control fallaba, las
fichas nuevas de esa hora salían sin filtro) y la red de versiones buenas, que guardaba sus
copias en un fichero al lado de la publicación.

Los ficheros públicos (`incidentes.geojson`, `incidentes_sin_ubicacion.json`) se escriben con las
filas publicadas. `unidos` sale de las filas unidas y `retirados` (campo nuevo, opcional) de las
retiradas: identificador, fecha y motivo. La web sirve la dirección de una retirada con esa
explicación.

### Ni sin traducción ni sin copia archivada

Desde el 16 de diciembre de 2026 (EODI-2026-01089, Baia Mare, salió a los veinte minutos de su
alta sin una sola traducción ni copia, y así se quedó cuando la auditoría retuvo sus versiones
siguientes). `puerta.faltas` mira la entrada pública de la versión: las frases de sus fuentes y
las citas de sus datos sin `traduccion` completa (español e inglés), y las fuentes sin
`copia_archivada`. Con alguna, la versión espera (`sin_traduccion`, `sin_copia`): la nueva no
sale y la publicada sigue como estaba. No cuenta lo que la versión publicada ya enseña sin
traducción o sin copia (retener la nueva no se lo daría), ni el enlace ya caído sin copia.

Lo que falta se pide en la misma recogida: las traducciones las hace el control en la pasada
siguiente, y los enlaces sin copia van al servicio de copias (`archivo_web.guardar_pendientes`),
que los comprueba, busca su copia y la pide antes que las de las fichas ya publicadas, y la vuelve
a buscar en la ronda siguiente.

La espera tiene plazo, 24 horas desde la primera vez que la versión esperó (`PLAZO_ESPERA`, cursor
`publicacion_espera`). Internet Archive no archiva algunos medios (el 16 de diciembre de 2026, 263
de las 10.116 fuentes publicadas, en 76 fichas): sin plazo, un suceso contado solo por uno de
ellos no saldría nunca y una rectificación que llegara por uno de ellos no se publicaría. Pasado
el plazo la versión sale y la copia se sigue pidiendo cada semana. La espera solo está activa
donde hay servicio de copias (el servidor y sus ensayos).

La copia que falta no retiene la versión que corrige una publicada que hoy no cumple la regla (el
desmentido o la descartada sin base, o una localidad como objetivo:
`validaciones.errores_negacion` y `errores_objetivo` sobre la versión publicada): esperarla
dejaría el error en la web hasta un día más. EODI-2026-01089 siguió «desmentido» por el alcalde la
tarde del 16 de diciembre de 2026, con la versión corregida y traducida esperando la copia del
comunicado de mapn.ro, que Internet Archive no conseguía guardar. La traducción sí se espera
siempre y la copia se sigue pidiendo (`Espera.publicada_no_cumple`).

Un enlace que cierra el paso a nuestro servidor (403) también se pide a Internet Archive, que lo lee
desde los suyos: una vez por semana, detrás de los vivos, y como los demás si una ficha lo espera.
Hasta el 26 de diciembre de 2026 no se pedía nunca (152 de los 254 enlaces publicados sin copia).
Si el sitio tampoco responde a Internet Archive (códigos 520 a 527), falla ese enlace y la ronda
sigue. No hay un segundo archivo: ese día archive.today no tenía copia de ninguno de 40 de esos
enlaces y pide un CAPTCHA para guardar.

### Ningún paso publicado se pierde

El historial del estado que ya salió en la web solo crece (`proceso/historial_publicado.py`, desde
el 26 de diciembre de 2026). Si la base quita un paso erróneo, la publicación lo conserva y añade
otro que lo corrige, con su fecha, su motivo y su fuente. EODI-2026-01089 salió «desmentido» el 15
de diciembre y el paso desapareció el 16. Los tres casos anteriores a la regla (01089, 00316 y
00898) están en `configuracion/incidentes_revisados.json`, «historial_publicado». El historial de la
presencia sale de una tabla que solo admite altas.

### Ninguna ficha retenida más de una recogida

Desde el 19 de noviembre de 2026 (EODI-2026-00844 llevaba 87 horas retenida), lo que el filtro de
entrada retiene sale de la retención en la recogida siguiente (`control_fichas.salida_tras_una_recogida`):
se une a la ficha activa que la definición da por su mismo suceso si es una sola; una noticia
retrospectiva toma la fecha que da su fuente o se retira; si el filtro dio otro día que no aplicó,
lo toma; la que es el mismo suceso que otra sin poder unirse se retira como duplicada (también,
desde el 30 de noviembre de 2026, la que el filtro dio por el mismo suceso que otra con «fechas
firmes distintas» si su fecha queda más de 2 días antes de su propia noticia: es una nota tardía o
una fecha mal leída, como el pie de foto de 2020 de EODI-2026-01052, que salió así con lo que
tenía); la que ninguna frase fecha se retira como no verificable; lo demás sale con lo que tiene
y lo corrige la coherencia de la puerta. Nunca se retira por un fallo (sin servicio, sin respuesta del experto).
Cada retirada lleva su motivo en su página y se avisa una vez por el tema privado («Retirada tras
una recogida retenida»), nunca desde un ensayo.

### Alertas por objetivos aéreos

Desde el 19 de noviembre de 2026, lo que un radar militar da como «objetivos aéreos» sin decir que
sean drones («ținte aeriene» del MApN) deja entrar el titular, la nota oficial y el pasaje que lo
cuenta (`objetivos_aereos` de `configuracion/gdelt.json`), pero no nombra un dron: las
declaraciones y la presencia del dron miran solo `palabras_dron` (`noticias.solo_dron`). El
extractor da por incidente la alerta a la población o la salida de cazas por drones u objetivos
aéreos junto a la frontera aunque no entren, con el dron «no confirmado» si ninguna autoridad dice
que lo fuera. Y una nota oficial que no nombra un dron no se enlaza a una ficha solo por ser del
mismo día o por tener ya otra nota de la misma autoridad: tiene que nombrar su localidad o encajar
con su sitio; si no, entra como nota sin ficha y la decide el filtro de entrada. La alerta rumana
de la noche del 16 al 17 de noviembre de 2026 (11 objetivos junto a Vâlcove e Ismail, RO-Alert en
el norte de Tulcea) no entró porque ningún titular ni la nota del MApN decían «dronă».

### Coherencia en la puerta

Desde el 14 de noviembre de 2026, cada hora, dentro del control de las fichas (después del filtro
de entrada), cada ficha activa pasa por las comprobaciones de `proceso/correccion.py`. Lo que sus
frases no sostienen **se corrige, no se retiene** (`recogida/correccion.py`):

| Comprobación | Hallazgo | Corrección |
|---|---|---|
| a) un suceso | una frase da dos días (`suceso.dos_dias_sin_revisar`) | la relectura dice qué fuentes son de cada día: revisión automática `separar` (en la base), que hace en la recogida siguiente el mismo paso que las revisadas a mano; si es una sola jornada, revisión automática `una_jornada` |
| b) fecha | a más de un día de la noche de su episodio | el día que da una frase literal |
| c) lugar | punto fuera del país, o ninguna frase nombra el sitio (ni el nomenclátor junto al punto ni una palabra propia del nombre) | el sitio si una frase lo da; si no, la región que nombra una frase o el país, con el titular a ese nivel |
| d) drones | el número no lo da ninguna fuente pública (sin afirmación) | el que da una frase con la palabra dron; si no, «sin dato» |
| f) titular | nombra otro país del alcance y no el suyo, o una localidad de otro país que no nombra ninguna frase de sus fuentes | se rehace con los datos de la ficha |

La relectura la hace el experto con el texto de las fuentes (`modelo/coherencia.py`), con cupo
propio (modo `coherencia`, 1 USD al día), como mucho 40 fichas y 5 minutos por pasada. Solo vale
lo que sostiene una frase copiada literalmente de una fuente. Sin relectura (sin servicio, sin
cupo) se corrige lo seguro: el lugar baja al país y los drones quedan «sin dato». La fecha y las
dos jornadas esperan a la relectura: la ficha nueva con dos días sigue retenida por el filtro de
entrada como mucho una recogida, y si pasa más de una sin relectura sale un aviso privado
(«Coherencia sin relectura», una vez por ficha). Cada decisión se guarda (`coherencia:<id>`) con
la huella de lo que miró: una ficha que no cambia no se relee.

Lo publicado con su cita manda: antes de guardar se pregunta al cerrojo (`proceso/protegido.py`),
y la comprobación que cambiaría un dato que el cerrojo protege no se aplica; las demás, sí. Una
corrección no queda a medias (el titular no baja al país si el lugar se queda en su región).

#### Fichas que nunca se han publicado

Desde el 16 de noviembre de 2026 (`recogida/correccion.sin_publicar`, antes de las comprobaciones
de arriba). La auditoría de protección (P, R, V, W, X) guarda lo publicado: en una ficha publicada,
la puerta deja su última versión buena. Una ficha que nunca ha salido no tiene versión que guardar,
y frenarla dejaba un suceso fuera de la web: EODI-2026-00847 (Chișinău, 15 de noviembre de 2026,
«Alertă falsă cu drone deasupra Chișinăului!», descartada por la autoridad de aviación civil
moldava) estuvo 11 recogidas sin salir por la P. Ahora la puerta no la frena por esas letras y la
coherencia corrige lo que marcan:

| Letra | En una ficha que nunca se ha publicado |
|---|---|
| P, presencia rebajada sin quién ni cuándo | si una autoridad de la ficha la declara (fuente de autoridad que respalda la presencia, con su frase literal en lo guardado del artículo), el historial empieza con ese paso: valor, fecha, fuente y quién; si no, la presencia queda «no confirmada» y el titular la sigue (`proceso/correccion.presencia_sin_quien`) |
| V, unión de fichas que una revisión o el experto dieron por distintas | la unión se deshace (`incidentes.revertir`, como el candado con I6) y cada suceso pasa por el control con su ficha |
| W, dato decidido perdido al volver a extraer | el lugar, los drones y el día los mira la coherencia de arriba con sus frases |
| X y R, lo que fija una revisión a mano o la referencia | la revisión manda: la invariante I3 sigue frenando la versión que se aparta de ella |

Lo que fija una revisión a mano no se corrige. El control, el pase, la auditoría que no se pudo
hacer, las invariantes y el candado siguen frenando también a estas fichas. La vigilancia sigue
avisando si una ficha queda en una comprobación de protección.

Las revisiones automáticas viven en la base (cursor `revisados:automaticas`) y no en
`configuracion/incidentes_revisados.json`: todos los lectores de revisiones
(`proceso/suceso.revisiones`, `recogida/revisados.cargar`) las suman a las del archivo.

## Los avisos

`recogida/avisos.py` compone cada aviso con el documento interno que guarda la fila de `publicado`,
no con el de la base: lleva los mismos datos que la ficha que el enlace enseña. Un aviso pendiente
de que la web sirva su ficha caduca cuando su suceso sale de la ventana de avisos. Cada mensaje se
compone y se envía por separado: un fallo en uno no corta los demás.

## Escribir una ficha

Toda escritura pasa por `Almacen.guardar_incidente`, que decide (revisiones a mano,
rectificaciones, reglas), aplica el cerrojo y valida. Desde ahora, además:

- **no escribe una versión que solo cambia la fecha de actualización**, y devuelve si escribió.
  Los motivos del historial y los recuentos («corregidos», «unidos») se apuntan solo si escribió.
  Lo que el control propone cada hora y el cerrojo retiene cada hora ya no deja nada;
- **el cerrojo del nivel «con cita» mira si la ficha está publicada** (fila en `publicado`), no
  si está activa;
- **quien corrige comprueba que el cambio quedó**: si el cerrojo lo retuvo, la decisión lo dice
  («retenido») en vez de darlo por hecho.

## Unir, separar y deshacer

- **Unir.** Qué fichas son el mismo suceso, cuál queda y de dónde sale su fecha lo dice la
  definición de suceso ([`definicion_suceso.md`](definicion_suceso.md), `proceso/suceso.py`). La
  unión guarda la instantánea de las dos fichas antes de unirse y la de la que queda
  justo después (tabla `fusiones`). Antes de intentarla se pregunta al cerrojo si la retendría
  (también en `revisar_fusiones` y en las uniones del control): lo que no va a pasar no se intenta.
  La regla de fusión no une sola dos fichas que ya tienen su página en la web: eso lo decide
  quien lee las fuentes.
- **Deshacer una unión.** La absorbida vuelve con sus fuentes. La que queda pierde las fuentes y
  afirmaciones que la unión le trajo, y cada dato que la unión le copió (el día, el fin, la
  respuesta, la presencia, las pruebas, el cierre, los pasos del estado) vuelve a su valor de
  antes si sigue siendo el que la unión puso; lo que cambió después por otra vía se respeta. El
  cerrojo no retiene esos cambios: son lo que la unión trajo. Las uniones anteriores al 10 de
  noviembre de 2026 no guardaron su instantánea: se saca del historial de la ficha.
- **Separar.** Cada revisión de `separar` se aplica aislada: la que falla queda en el registro y
  no corta las demás.
- **La parte de una separación** se vuelve a extraer con su día y su descripción y **no está atada
  a lo que decidía la ficha mezclada**: las frases compartidas ya no «contradicen» los datos de su
  suceso. Lo revisado a mano sí manda.
- **Un candidato con parte está cerrado**: los artículos nuevos del mismo sitio no entran en él.
  Forman un candidato normal, cuya ficha pasa por el filtro de entrada, que la une a la parte que
  le corresponde.
- **Deshacer una separación** sigue siendo una revisión a mano (unir las partes con `unir`, que sí
  se deshace entera). El reparto de una separación no es atómico ni guarda su instantánea: cada
  escritura del almacén se confirma por separado. Queda pendiente; no se ha hecho a medias.

## Invariantes

`proceso/invariantes.py`. Las mismas funciones corren en la puerta (cada recogida), en el ensayo y
en la CI (sobre la base de prueba y sobre los casos reales de `tests/`).

| | Invariante | Si se rompe en producción |
|---|---|---|
| I1 | ninguna ficha publicada sin pase del control | la ficha no entra; queda la versión anterior |
| I2 | ninguna dirección publicada en 404: toda fila es publicada, unida a una publicada o retirada con motivo | la fila no cambia de estado |
| I3 | ningún dato revisado a mano distinto de su revisión | queda la última versión buena |
| I4 | ninguna versión nueva igual a la anterior salvo la fecha | se cuenta (no se puede publicar mal por esto) |
| I5 | ningún aviso con datos distintos de lo publicado | el aviso no sale |
| I6 | ninguna unión vigente entre fichas que la definición de suceso da por distintos ([`definicion_suceso.md`](definicion_suceso.md)) | el candado de la publicación la deshace (cada suceso vuelve a su ficha); si no puede, se cuenta y se avisa |
| I7 | ninguna dirección publicada lleva a una ficha de otro suceso: la de una ficha unida lleva a una ficha de su unión vigente, que no es de otro país (con una autoridad del suyo) ni la separó de ella una revisión | se cuenta y se avisa: la puerta tenía que haber puesto la fila al día |
| I8 | ningún suceso en dos fichas: ninguna ficha se publica si hay otra publicada del mismo suceso según la definición (`suceso.del_mismo_suceso`) | el candado la une a la publicada, con su cita (su dirección redirige a la que queda); si no puede unirse sola (varias candidatas, el cerrojo), la puerta no la publica y se avisa |
| I9 | ningún titular con una palabra repetida seguida ni con la localidad de la ficha dos veces, en ninguno de los dos idiomas (`nombres_lugar.titulo_repetido`) | la versión no entra; queda la anterior |

Cada rotura queda en el cursor `invariantes` y llega como aviso privado, una vez por ficha e
invariante.

**El candado** (`exportacion/puerta.candado`, desde el 14 de noviembre de 2026) corre en cada
publicación antes de generar nada: deshace las uniones que I6 aún ve y une cada ficha activa a la
publicada de su mismo suceso por el camino de las uniones del control (queda la publicada; si lo
están las dos, la más antigua). Después, la puerta comprueba lo mismo por su cuenta: una ficha
sin publicar del mismo suceso que una publicada no entra.

El inicio que dice un aviso es el de la entrada publicada: la exportación lo pone de acuerdo con
el primer aviso (`proceso/coherencia.py`) y puede no ser el de la base. I5 compara después de
ese mismo paso.

## Qué fallo de la semana cierra cada regla

| Fallo | Regla |
|---|---|
| fichas nuevas publicadas sin filtro si el control no corría | la puerta: sin pase no hay fila |
| aviso con la versión que la red no dejó salir (00773) | avisos desde `publicado` |
| el cerrojo devolvía el día o el lugar que el filtro corregía | cerrojo «con cita» solo sobre lo publicado |
| una versión, un motivo y un «corregido» cada hora (00773, 00747 en 00743) | escritura idempotente; no se intenta lo que el cerrojo retiene |
| deshacer una unión dejaba el día del otro suceso | instantáneas de la unión |
| la parte que conserva el número no podía cambiar (00770) | la parte no está atada a lo mezclado |
| una ficha fallaba y cortaba a las de detrás | cada elemento, aislado |
| una ficha retirada volvía al reextraerse | retirada firme |
| dirección de una ficha unida a otra no publicada, o retirada, en 404 | estados de `publicado` |
| dirección de una ficha que cambió de unión y seguía llevando a la ficha anterior, de otro suceso (00218, 00522) | las filas unidas se ponen al día con su unión vigente; I7 |
| el mismo suceso publicado dos veces porque el experto lo dio por distinto (00817 y 00814) o por una fecha mal leída (00818 y 00792) | la definición manda sobre el experto (la misma incursión del país); el candado y I8 |
| una ficha con algo que sus frases no sostienen (el lugar, los drones, dos días, otro país en el titular) se retenía o se publicaba igual | la coherencia en la puerta la corrige con la relectura |

## Cómo se prueba

- Las pruebas corren con el cerrojo en «aplicar», como producción (`tests/conftest.py`). Las que
  montan su caso con una ficha del nivel manual, o con un estado que el cerrojo ya no deja crear,
  piden «observar» con `cerrojo_en_observar`. Al pasar la batería a «aplicar» salieron tres fallos
  que en «observar» no se podían ver (están en `tests/test_ciclo_de_vida.py`).
- `tests/test_puerta.py` (la puerta y las invariantes), `tests/test_ciclo_de_vida.py` (la
  escritura, las uniones y la retirada), `tests/test_partes_cerradas.py` (las partes de una
  separación) y `tests/test_semana_noviembre.py` (los casos reales de la primera semana de
  noviembre de 2026).
- En el servidor, el ensayo de varias recogidas seguidas sobre la misma copia (`ENSAYO_RECOGIDAS`
  del guion de ensayo, con `recogida.horaria --conservar`) hace una foto de la base antes y
  después de cada una (`recogida/ensayo.py`) y escribe sus diferencias: fichas nuevas,
  desaparecidas, uniones, separaciones, cambios por campo, versiones nuevas, lo que entra o sale
  de lo publicado y los avisos que habrían salido. La segunda y las siguientes, sin noticias
  nuevas, no cambian nada.

## Lo que queda fuera

- El reparto atómico de una separación y deshacerla con su instantánea (arriba).
- La exportación semanal sigue saliendo de la base entera, no de la tabla `publicado`.
