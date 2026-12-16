"""Declaraciones oficiales citadas por la prensa: cómo cambian el incidente.

Las autoridades confirman los incidentes en declaraciones a la prensa, no en sus
webs. Cada declaración que el extractor encuentra en una noticia (con su frase
literal, que tiene que estar en el texto enviado) se registra como fuente
«declaración oficial citada», de fiabilidad B, con el enlace a la noticia. Reglas:

- incidente o drones: pasa a confirmado (la autoridad dice que ocurrió), si la frase reconoce el
  suceso (`reconoce`, desde el 22 de noviembre de 2026): no la que solo cuenta que la autoridad
  lo investiga o que la avisaron, ni la de un artículo que dice que no está confirmado
  oficialmente.
- Presencia del dron: si la autoridad competente lo da por hecho, está confirmada: su frase
  afirma el dron (un cierre por un dron, un dron que entró, se vio, se detectó, se derribó o se
  recuperó): drones, incidente o autoria de un gobierno, ministerio, fuerzas armadas, policía,
  fiscalía, autoridad de aviación civil, gestor de navegación aérea o gestor aeroportuario
  confirman la presencia. No se piden restos, grabación ni detección por sensor. Queda sin
  confirmar si la propia autoridad lo deja abierto («posible dron», «objeto no identificado», «se
  investiga si era un dron») o si solo habla de avisos, de una sospecha o de su respuesta a ellos
  («responded to reports of unauthorised drone activity», `drones_afirmados`, desde el 22 de
  noviembre de 2026). Cada confirmación deja una afirmación de presencia_dron con la fuente que
  la provoca.
- sin_drones: presencia_dron descartada. niega_incidente: desmentido, salvo que lo niegue una
  autoridad que no es competente sobre el espacio aéreo ni la investigación (el gestor del
  aeropuerto) y lo haya confirmado una que sí lo es (el control aéreo): entonces prevalece la
  competente y la negación queda en el historial (proceso/competencia.py). Ninguna de las dos
  vale con una frase provisional («hasta este momento») ni de quien no es la autoridad competente
  o el gestor de la instalación afectada (un alcalde, un político): proceso/negacion.py, desde
  el 16 de diciembre de 2026 (EODI-2026-01089, Baia Mare).
- autoria: atribuido, solo si una autoridad competente (gobierno, ministerio, fuerzas armadas,
  fiscalía o policía) lo afirma con sus propias palabras, sin duda ni investigación, y nombra a
  quien se atribuye (un Estado o una persona; proceso/atribucion.py), con su tipo y su país.
- Lo que una autoridad dice que investiga, examina o comprueba va a la ficha como
  investigación en curso, sin cambiar el estado.

Un colectivo profesional, un sindicato o una asociación no es una autoridad aunque la noticia lo
cite como tal (configuracion/no_son_autoridades.json, `no_es_autoridad`): su declaración no se
aplica.

Una autoridad habla de su país: una declaración de una autoridad de otro país no
cambia el incidente (el gobierno letón que dice que en Letonia no entró ningún dron
no desmiente el derribo en Estonia). Las fichas anteriores no traen el país de la
autoridad: sus declaraciones valen como antes. Salvo quien gestiona la instalación
afectada (`negacion.gestiona`, desde el 16 de diciembre de 2026): la Marina de EE. UU.
habla de su base de Sigonella aunque esté en Italia (EODI-2026-00937), y la USAF de la
suya de Lakenheath (EODI-2026-00821).
"""

import contextlib
import copy
import hashlib
import json
import re
from collections.abc import Callable, Sequence
from functools import cache
from pathlib import Path
from typing import Any

from esquema import Documento
from proceso import atribucion, competencia, negacion
from proceso.credibilidad import Credibilidad
from proceso.estados import Estado, TransicionNoPermitida, transitar
from proceso.noticias import normalizar, solo_dron

MAX_PALABRAS_FRASE = 25
RUTA_NO_AUTORIDADES = (
    Path(__file__).resolve().parent.parent / "configuracion" / ("no_son_autoridades.json")
)
FIABILIDAD = "B"
# Lo que lleva el identificador de la fuente de una declaración citada (`fuente`).
MARCA_DECLARACION = "-declaracion-"
# Autoridades competentes: si atribuyen el suceso a un dron, la presencia está confirmada.
AUTORIDADES_DEL_DRON = frozenset(
    {
        "gobierno", "ministerio", "fuerzas_armadas", "policia", "navegacion_aerea",
        "aeropuerto", "fiscalia", "aviacion_civil",
    }
)  # fmt: skip
# Declaraciones que, de una autoridad competente, atribuyen el suceso (un dron) a lo que pasó.
_CON_DRONES = frozenset({"incidente", "autoria"})
# El dron dicho como aeronave, aparato, vehículo u objeto volador sin piloto o no tripulado:
# siempre el nombre con su «sin piloto», nunca «sin piloto» suelto. Las siglas UAS y RPAS van
# enteras.
_SIN_PILOTO = (
    # inglés
    r"un(?:manned|crewed)\s+(?:aerial\s+|air\s+|flying\s+)?(?:vehicle|aircraft|system|object|"
    r"craft|device)s?|remotely[\s-]piloted\s+aircraft\w*|"
    # Las siglas, no el sistema contra ellas («counter-UAS»).
    r"(?<!counter-)(?<!counter )(?<!anti-)(?:uas|rpas)(?!\w)|"
    # español y portugués
    r"(?:aeronaves?|aparatos?|veh[ií]culos?\s+a[ée]reos?|objetos?\s+(?:volador(?:es)?|"
    r"voadore?s?|a[ée]reos?))\s+(?:n(?:o|ão)\s+tripulad\w*|sin\s+piloto|sem\s+piloto)|"
    # rumano
    r"(?:aparat\w*|obiect\w*|aeronav\w*|vehicul\w*)\s+(?:de\s+zbor\s+|aerian\w*\s+)?"
    r"f[ăa]r[ăa]\s+pilot|"
    # francés e italiano
    r"(?:a[ée]ronefs?|appareils?|engins?|v[ée]hicules?\s+a[ée]riens?)\s+(?:sans\s+(?:pilote|"
    r"[ée]quipage)|t[ée]l[ée]pilot[ée]\w*)|"
    r"(?:aeromobil\w*|velivol\w*|apparecch\w*|veicol\w*\s+aere\w*)\s+(?:a\s+pilotaggio\s+"
    r"remoto|senza\s+pilota)|"
    # alemán, neerlandés, danés, noruego, sueco, finés, estonio y húngaro
    r"unbemannte\w*\s+(?:luftfahrzeug\w*|flugger[äa]t\w*|flugobjekt\w*|flugk[öo]rper\w*|"
    r"luftfahrtsystem\w*)|onbemand\w*\s+(?:luchtvaartuig\w*|vliegtuig\w*|toestel\w*)|"
    r"ubemand\w*\s+(?:luftfart\w*|fly\w*)|ubemann\w*\s+(?:luftfart\w*|fly\w*)|"
    r"obemann\w*\s+(?:luftfar\w*|flyg\w*)|miehittämät\w*\s+(?:ilma-alu\w*|lento\w*)|"
    r"mehitamata\s+(?:õhusõiduk\w*|lennu\w*)|pil[óo]ta\s+n[ée]lk[üu]li\s+(?:l[ée]gi\s*)?"
    r"(?:j[áa]rm[űu]\w*|rep[üu]l[őo]\w*)|"
    # croata, serbio y bosnio en latino, y búlgaro, serbio y macedonio en cirílico
    r"bespilot\w*|безпилот\w*"
)
# Formas que el filtro de noticias no recoge por la declinación (genitivo griego) o por ser
# el adjetivo y no el nombre («bezpilotní letoun»).
_DRONES_DECLINADOS = re.compile(
    r"(?<!\w)(μη επανδρωμέν\w*|bezpilot\w*|беспилот\w*|безпілот\w*|bepilo[tč]\w*|"
    # El modelo del dron de la guerra: «Un obiect zburător de tip Shahed 138 (Geran 2)»
    # (EODI-2026-00171); el lituano «bepiločio orlaivio» (EODI-2026-00037).
    r"shahed\w*|geran\w*|gerbera\w*|"
    # «dos aeronaves no tripuladas» (EODI-2026-00488): el dron sin la palabra dron.
    # Y la aeronave, el aparato o el objeto volador sin piloto o no tripulado (_SIN_PILOTO).
    r"aeronaves? n(?:o|ão) tripulad\w*|" + _SIN_PILOTO + r")",
    re.IGNORECASE,
)
# La autoridad lo deja abierto: posible, presunto o sospechoso; objeto no identificado; se
# investiga si era un dron; no confirma que lo fuera.
ABIERTO = re.compile(
    r"(?<!\w)(?:possibl\w*|posibl\w*|posibil\w*|possív\w*|mogelijk\w*|möglich\w*|eventuel\w*|"
    r"potenziel\w*|potential\w*|potencial\w*|potentiel\w*|"
    r"mulig\w*|möjlig\w*|mahdollis\w*|możliw\w*|ewentualn\w*|pravděpodob\w*|prawdopodobn\w*|tikėtin\w*|"
    r"galim\w*|iespējam\w*|võimalik\w*|πιθαν\w*|можлив\w*|возможн\w*|"
    r"mutma\w*|vermut\w*|vermoed\w*|presunt\w*|présum\w*|supuest\w*|alleged\w*|"
    r"suspect\w*|sospech\w*|verdacht\w*|podejrzan\w*|misstänk\w*|mistænk\w*|mistenk\w*|"
    r"formod\w*|mistank\w*|misstank\w*|afkræft\w*|hverken|denken|denkt|resembl\w*|parecid\w*|przypominaj\w*|unidentified|"
    r"no identificad\w*|non identifi\w*|niet[- ]ge(?:ï|i)dentificeerd\w*|"
    r"nicht identifiziert\w*|unbekannte[snm]? (?:flug)?objekt\w*|onbekend\w* object\w*|"
    r"niezidentyfikowan\w*|oidentifier\w*|uidentificer\w*|uidentifiser\w*|"
    r"investigat\w* whether|se investiga si|investiga si|onderzo\w* of|ermittel\w* ob|"
    r"unclear|no está claro|nicht klar|niet duidelijk|pas clair|"
    r"(?:no|not|nicht|niet|pas|ikke|inte|nie)\s+(?:\w+\s+){0,3}"
    r"(?:confirm|bestätig|bevestig|bekræft|bekräft|potwierdz|confirmar)\w*)(?!\w)",
    re.IGNORECASE,
)
# Confianza de la afirmación de presencia que deja la regla: la frase es literal, comprobada
# en el texto de la noticia (validas), y la regla no interpreta nada más.
CONFIANZA_REGLA = 1.0
CONFIRMAN = frozenset({"incidente", "drones"})


def _normal(texto: str) -> str:
    return " ".join(texto.lower().split())


@cache
def _no_autoridades() -> re.Pattern[str]:
    datos = json.loads(RUTA_NO_AUTORIDADES.read_text(encoding="utf-8"))
    partes = [
        re.escape(normalizar(e.rstrip("*"))) + (r"\w*" if e.endswith("*") else "")
        for e in datos["expresiones"]
    ]
    return re.compile(r"\b(?:" + "|".join(partes) + r")\b")


def no_es_autoridad(nombre: str) -> bool:
    """Un colectivo profesional, un sindicato o una asociación: no es una autoridad."""
    return bool(_no_autoridades().search(normalizar(nombre)))


_CITADA = re.compile(r"^(?P<autoridad>.+) \(declaración oficial citada en .+\)$")


def de_autoridad(fuente: Documento) -> bool:
    """La fuente es la palabra de una autoridad: no la de un colectivo que se guardó como tal antes
    de la regla (EODI-2025-00190, «Controladores Aéreos de España (declaración oficial citada en
    abc.es)»)."""
    medio = str(fuente.get("medio", ""))
    citada = _CITADA.match(medio)
    return (
        bool(fuente.get("es_autoridad"))
        and not no_es_autoridad(citada["autoridad"] if citada else medio)
        and not cita_vacia(fuente)
    )


def validas_de_noticia(
    declaraciones: Sequence[dict[str, Any]], textos: Sequence[str]
) -> list[dict[str, Any]]:
    """Las declaraciones que el extractor saca de las noticias: las `validas`, sin las que ponen en
    boca de la autoridad una frase del periódico que solo cuenta que la avisaron, le entregaron el
    caso o investiga (`no_es_quien_habla`: «O sprawie poinformowano prokuraturę oraz Ministerstwo
    Obrony Narodowej», EODI-2026-00362). Las declaraciones oficiales revisadas a mano
    (recogida/declaraciones_oficiales.py) solo pasan por `validas`."""
    return [
        d
        for d in validas(declaraciones, textos)
        if not no_es_quien_habla(str(d.get("frase", "")), str(d.get("autoridad") or ""))
    ]


def cita_vacia(fuente: Documento) -> bool:
    """Una fuente de autoridad cuya cita no dice nada: solo quién habla y el verbo de decir
    (EODI-2026-00648). No vale como declaración: ni confirma el estado ni la presencia."""
    return bool(fuente.get("es_autoridad")) and sin_afirmacion(
        str(fuente.get("frase_origen") or "")
    )


def validas(declaraciones: Sequence[dict[str, Any]], textos: Sequence[str]) -> list[dict[str, Any]]:
    """Las declaraciones cuya frase está en el texto de su fuente, con la frase recortada. Una
    frase que solo dice quién habla («… przekazała») se cambia por lo que dijo, si el texto lo
    trae detrás, o la declaración no vale. Tampoco vale la que confirmaría el suceso en un texto
    que dice que no está confirmado oficialmente (`no_confirmado_oficialmente`: «Incydent nie
    został oficjalnie potwierdzony przez władze bazy.», EODI-2026-00937): el propio artículo dice
    que ninguna autoridad lo ha confirmado."""
    resultado = []
    for declaracion in declaraciones:
        numero = declaracion.get("fuente")
        frase = str(declaracion.get("frase", ""))
        if not isinstance(numero, int) or not 1 <= numero <= len(textos) or not frase.strip():
            continue
        if _normal(frase) not in _normal(textos[numero - 1]):
            continue
        if declaracion.get("afirma") in CONFIRMAN and no_confirmado_oficialmente(
            textos[numero - 1]
        ):
            continue
        palabras = frase.split()[:MAX_PALABRAS_FRASE]
        if remite(" ".join(palabras)) and not habla_de_drones(" ".join(palabras)):
            # «Das teilte die Polizei Offenburg mit.»: lo que dijo es la oración de antes.
            anterior = _con_lo_anterior(" ".join(palabras), textos[numero - 1])
            if anterior is not None:
                palabras = anterior.split()
        if sin_afirmacion(" ".join(palabras)):
            # Solo quién habla: vale lo que dijo, si el texto lo trae detrás; si no, nada.
            contenido = _con_contenido(" ".join(palabras), textos[numero - 1])
            if contenido is None:
                continue
            palabras = contenido.split()
        autoridad = str(declaracion.get("autoridad") or "")
        if declaracion.get("afirma") in CONFIRMAN and not reconoce_suceso(
            " ".join(palabras), autoridad
        ):
            # La frase débil: si el artículo trae otra de esa autoridad que reconoce el suceso,
            # vale esa (EODI-2026-00362).
            mejor = next(
                (o for o in frases_que_reconocen(textos[numero - 1]) if _nombra(o, autoridad)),
                None,
            )
            if mejor is not None:
                palabras = mejor.split()[:MAX_PALABRAS_FRASE]
        resultado.append({**declaracion, "frase": " ".join(palabras)})
    return resultado


# Verbos de decir (y de confirmar) con que acaba una cita que no dice nada: solo quién habla
# («Podinsp. Marta Sulowska z Komendy Stołecznej Policji przekazała», EODI-2026-00648).
_DECIR = (
    r"dijo|declaró|afirmó|explicó|informó|señaló|indicó|aseguró|confirmó|añadió|precisó|detalló|"
    r"comunicó|manifestó|apuntó|said|says|stated|states|told|explained|reported|added|"
    r"confirmed|announced|noted|declared|sagte|sagt|erklärte|erklärt|teilte mit|bestätigte|"
    r"berichtete|betonte|sagte am \w+|a déclaré|a dit|a indiqué|a précisé|a expliqué|"
    r"a confirmé|a affirmé|déclare|indique|précise|explique|ha dichiarato|ha detto|ha spiegato|"
    r"ha confermato|ha riferito|ha affermato|dichiara|spiega|przekazała|przekazał|oznajmiła|"
    r"oznajmił|powiedziała|powiedział|poinformowała|poinformował|potwierdziła|potwierdził|"
    r"wyjaśniła|wyjaśnił|dodała|dodał|przekazuje|mówi|zei|zegt|verklaarde|meldde|liet weten|"
    r"bevestigde|sagde|siger|oplyste|oplyser|udtalte|bekræfter|bekræftede|sa|sier|opplyser|"
    r"opplyste|säger|uppgav|uppger|bekräftade|disse|afirmou|declarou|explicou|informou|"
    r"confirmou|a declarat|a spus|a precizat|a explicat|a confirmat|a transmis|sakė|teigė|"
    r"pranešė|patvirtino|sacīja|paziņoja|ütles|teatas|sanoi|kertoi|řekl|řekla|uvedl|uvedla|"
    r"sdělil|sdělila|povedal|povedala|uviedol|uviedla|заявив|заявила|повідомив|повідомила|"
    r"сказав|сказала|заявил|сообщил|сообщила|сказал|δήλωσε|ανέφερε|mondta|közölte|заяви|"
    r"каза|съобщи"
)
_SIN_AFIRMACION = re.compile(
    rf"^[^,;:\"«»“”„]{{0,160}}?(?<!\w)(?:{_DECIR})(?!\w)"
    r"(?:\s+(?:[\"„“«][^\"”»]{0,40}[\"”»]|w rozmowie z \S+|to \S+|a \S+|à \S+))?"
    r"[\s:,.…\"»”–—-]*$",
    re.IGNORECASE,
)


def sin_afirmacion(frase: str) -> bool:
    """La cita no afirma nada: solo quién habla y el verbo de decir, sin lo que dijo («… z Komendy
    Stołecznej Policji przekazała», «The police said:»). Una declaración así no confirma el
    estado ni la presencia hasta tener una cita con contenido."""
    return bool(_SIN_AFIRMACION.match(frase.strip()))


# Una cita que remite a la oración anterior: «Das teilte die Polizei Offenburg mit.»
# (EODI-2025-00027), «Dies bestätigte die Innenministerin», «This was confirmed by the police».
_REMITE = re.compile(
    rf"^\W*(?:das|dies|dieses|this|that|esto|eso|ello|dat|dit|det|cela|ceci|questo|ciò|to|"
    rf"acest\w*)(?!\w).{{0,80}}?(?<!\w)(?:{_DECIR}|teilte|bestätigt\w*|meldet\w*|mitteilt\w*)"
    rf"(?!\w)",
    re.IGNORECASE,
)
MAX_PALABRAS_REMITE = 12


def remite(frase: str) -> bool:
    """La cita solo dice quién lo dijo de lo que cuenta la oración anterior."""
    return len(frase.split()) <= MAX_PALABRAS_REMITE and bool(_REMITE.match(frase.strip()))


def _con_lo_anterior(frase: str, texto: str) -> str | None:
    """La oración anterior seguida de la cita que remite a ella, literal y con como mucho
    MAX_PALABRAS_FRASE palabras (las primeras de la anterior se quitan si no caben). None si el
    texto no trae la oración anterior o si no nombra drones."""
    patron = r"\s+".join(re.escape(p) for p in frase.split())
    encontrada = re.search(patron, texto, re.IGNORECASE)
    if encontrada is None:
        return None
    antes = re.split(r"(?<=[.!?])\s+", texto[: encontrada.start()].strip())[-1]
    if not habla_de_drones(antes):
        return None
    caben = MAX_PALABRAS_FRASE - len(frase.split())
    union = " ".join([*antes.split()[-caben:], *frase.split()])
    if not habla_de_drones(union) or _normal(union) not in _normal(texto):
        return None
    return union


def _con_contenido(frase: str, texto: str) -> str | None:
    """Lo que dijo quien habla en una cita partida: la frase del texto que sigue al verbo de decir
    (hasta el final de la oración, como mucho MAX_PALABRAS_FRASE palabras), literal. None si el
    texto no lo trae."""
    patron = r"\s+".join(re.escape(p) for p in frase.split())
    encontrada = re.search(patron, texto, re.IGNORECASE)
    if encontrada is None:
        return None
    resto = texto[encontrada.end() :]
    # Lo que sigue al verbo: el destinatario entre comillas y «że», «que», «that», «dass»…
    inicio = re.match(r"[\s:,]*(?:[\"„“«][^\"”»]{0,40}[\"”»][\s,]*)?"
                      r"(?:(?:że|ze|que|that|dass|che|dat|at|att|kad|jog)(?!\w)|qu')?\s*",
                      resto)  # fmt: skip
    resto = resto[inicio.end() if inicio else 0 :]
    oracion = re.split(r"(?<=[.!?])\s|\n", resto, maxsplit=1)[0].strip(' "”»')
    contenido = " ".join(oracion.split()[:MAX_PALABRAS_FRASE]).rstrip(",;:")
    if len(contenido.split()) < 3:
        return None
    return contenido if _normal(contenido) in _normal(texto) else None


def habla_de_drones(frase: str) -> bool:
    return bool(solo_dron().search(frase) or _DRONES_DECLINADOS.search(frase))


# La sospecha de una infracción («mistanke om ulovlig droneflyvning», «suspected of illegally
# flying a drone») no deja abierto que fuera un dron: lo que se sospecha es que fuera ilegal.
_INFRACCION = re.compile(
    r"^\W*(?:\w+\W+){0,2}(?:ulovlig\w*|olaglig\w*|ulovlig|illegal\w*|ilegal\w*|"
    r"unerlaubt\w*|verboten\w*|illegaal|nielegaln\w*|unlawful\w*|unauthori[sz]ed)",
    re.IGNORECASE,
)


# La sospecha sobre quién está detrás («Bulgaria said it suspected Russia was behind a series of
# devastating drone attacks», EODI-2026-00559) no deja abierto que fueran drones: lo abierto es
# el autor (la atribución tiene su propio estado).
_AUTOR = re.compile(
    r"^\W*(?:\w+\W+){0,3}(?:was|were|is|are|of\s+being|to\s+be|estaba|estaban|está|steck\w*)"
    r"\s+(?:behind|responsible|dahinter|verantwortlich|detrás|responsable\w*)",
    re.IGNORECASE,
)
# Tampoco la duda sobre su procedencia: «aparatul ar fi posibil de proveniență rusească»
# (EODI-2026-00238): lo abierto es de dónde venía, no que fuera un dron.
_PROCEDENCIA = re.compile(
    r"^\W*(?:\w+\W+){0,2}(?:de\s+proveniență|de\s+proveniența|of\s+\w+\s+origin|"
    r"russischer\s+herkunft|de\s+origen|di\s+provenienza|d['’]origine|"
    r"rosyjskiego\s+pochodzenia|from\s+russia|russian-made|rusesc\w*|rusească)",
    re.IGNORECASE,
)


# El dron sin identificar es un dron (criterio aprobado el 2 de diciembre de 2026, igual en todas
# las lenguas): lo que no se sabe es de quién es o de dónde viene, no si era un dron. Hasta
# entonces confirmaba en rumano («dronă neidentificată», que la lista no tenía) y dejaba abierto
# en inglés, polaco, alemán... El objeto sin identificar («unidentified flying object», «objetos no
# identificados») sigue abierto: no dice que fuera un dron.
SIN_IDENTIFICAR = re.compile(
    r"^(?:unidentified|no identificad\w*|non identifi\w*|niet[- ]ge(?:ï|i)dentificeerd\w*|"
    r"nicht identifiziert\w*|niezidentyfikowan\w*|oidentifier\w*|uidentificer\w*|"
    r"uidentifiser\w*)$",
    re.IGNORECASE,
)
_DRON_PEGADO_DETRAS = re.compile(r"^[\s-]+(?:\w+\s+)?$")
_DRON_PEGADO_DELANTE = re.compile(r"^\s+$")


def dron_sin_identificar(texto: str, duda: re.Match[str]) -> bool:
    """La duda es «sin identificar» y va pegada al dron: delante («unidentified drone»,
    «niezidentyfikowany dron», con como mucho una palabra en medio) o detrás («un dron no
    identificado», «drone non identifié»)."""
    if not SIN_IDENTIFICAR.match(duda.group(0)):
        return False
    for dron in (*solo_dron().finditer(texto), *_DRONES_DECLINADOS.finditer(texto)):
        if dron.start() >= duda.end() and _DRON_PEGADO_DETRAS.match(
            texto[duda.end() : dron.start()]
        ):
            return True
        if dron.end() <= duda.start() and _DRON_PEGADO_DELANTE.match(
            texto[dron.end() : duda.start()]
        ):
            return True
    return False


def abierto(*textos: str) -> bool:
    """Si alguno de los textos deja abierto que fuera un dron. El dron sin identificar no lo deja
    abierto (`dron_sin_identificar`)."""
    for texto in textos:
        for duda in ABIERTO.finditer(texto or ""):
            if dron_sin_identificar(texto, duda):
                continue
            despues = texto[duda.end() : duda.end() + 40]
            if not any(r.search(despues) for r in (_INFRACCION, _AUTOR, _PROCEDENCIA)):
                return True
    return False


# El dron negado: «no drone was detected on radar» (EODI-2025-00203), «n'avaient permis de
# retrouver aucun drone» (EODI-2025-00357). Nombrarlo así no lo atribuye a un dron.
_DRON_NEGADO = re.compile(
    r"(?<!\w)(?:no|not\s+a|kein\w*|aucun\w*|ingen|geen|żadn\w*|nessun\w*|ningún|ninguna?|"
    r"nici\s+o|nicio)\s+(?:\w+\s+)?(?:drones?|drohne\w*|dron\w*|droner?|droon\w*|drony)(?!\w)",
    re.IGNORECASE,
)


# Lo que niega una autoridad: una negación seguida, en pocas palabras, de lo negado.
_NEGACION = re.compile(
    r"(?<!\w)(?:no|not|nothing|none|never|kein\w*|nicht|nichts|niet|geen|ingen|inte|ikke|"
    r"aucun\w*|pas|rien|non|nessun\w*|niente|nie|żadn\w*|brak|nu|nici\w*|ningún|ninguna?|"
    r"nada|nunca|não|nenhum\w*|няма|не|нет|δεν|καμία|nėra|nav|ei|nincs|není|nema)(?!\w)",
    re.IGNORECASE,
)
# Negar el peligro o el problema de seguridad no es negar el dron: «няма проблем» (el director
# del aeropuerto de Sofía, EODI-2025-00124), «no danger to the public».
_PELIGRO = re.compile(
    r"^\W*(?:(?:hay|había|existe|existía|is|was|there|any|ein\w*|une?|any|hubo|ha|"
    r"habido|of|a|de|di|za|ani|e|există|a\s+fost|niciun\w*|real|immediate|immediata|"
    r"inmediato|unmittelbar\w*|größer\w*|grave|serio|serious)\W+){0,3}"
    r"(?:peligro\w*|riesgo\w*|amenaza\w*|problema\w*|danger\w*|threat\w*|risk\w*|"
    r"problem\w*|safety|security|gefahr\w*|bedrohung\w*|risiko\w*|gevaar\w*|dreiging\w*|"
    r"fare\w*|trussel\w*|fara\w*|hot\w*|risque\w*|menace\w*|pericol\w*|minacci\w*|"
    r"rischi\w*|zagrożeni\w*|niebezpiecz\w*|amenințar\w*|опасност\w*|заплах\w*|"
    r"проблем\w*|κίνδυν\w*|απειλ\w*)",
    re.IGNORECASE,
)


def niega(frase: str) -> bool:
    """La frase niega algo que no es solo el peligro: «no hay peligro», «няма проблем», «no
    safety issue» no niegan el dron ni el suceso; «è prematuro correlare l'episodio a una azione
    di Mosca» (EODI-2025-00206) no niega nada. Que el dron no se encontrara después tampoco lo
    niega (presencia.NO_HALLADO: «n'avaient permis de retrouver aucun drone», EODI-2025-00357)."""
    from proceso.presencia import NO_HALLADO

    if NO_HALLADO.search(frase):
        return False
    return any(not _PELIGRO.match(frase[m.end() : m.end() + 60]) for m in _NEGACION.finditer(frase))


# El dron que la autoridad no afirma: lo nombra como aviso que recibió («reports of unauthorised
# drone activity», «signalements de drones», «melding om droneflyvning»), como sospecha
# («suspected unauthorised drone activity») o como aquello a lo que respondió («responded to
# drone activity»). EODI-2026-00821 (RAF Lakenheath, 13/11/2026) quedó confirmada con esas dos
# frases: ni la Fuerza Aérea de EE. UU. ni el Ministerio de Defensa dicen que hubiera un dron.
# Los avisos son el nombre («reports», «Meldungen»), no el verbo pasivo («die Drohne wurde
# gemeldet», «a fost semnalată o dronă»), que ya da el dron por visto.
_AVISO = (
    r"reports?|informes?|avisos?|denuncias?|llamadas?|alertas?\s+(?:de|sobre)|"
    r"signalements?|appels?|segnalazion\w*|"
    r"meldung\w*|hinweis\w*|melding\w*|meldinger\w*|anmeldels\w*|"
    r"rapport\w*|uppgift\w*|oplysning\w*|opplysning\w*|"
    r"zgłosze\w*|sygnał\w*|doniesie\w*|"
    r"sesizăr\w*|sesizar\w*|semnalăr\w*|semnalar\w*|apeluri|"
    r"pranešim\w*|ziņojum\w*|teated|teadet\w*|teade|"
    r"сообщени\w*|повідомлен\w*|сигнал\w*|"
    # Las lenguas que faltaban (28/11/2026, EODI-2026-00821: «αναφορές για … drones»; EODI-2025-
    # 00094: «Primili smo prijave o dronu»): griego, serbio, croata y bosnio, checo y eslovaco,
    # esloveno, húngaro, finés, búlgaro, portugués, albanés y catalán.
    r"αναφορ\w*|καταγγελ\w*|ειδοποιήσ\w*|"
    r"prijav\w*|dojav\w*|hlášen\w*|hlásen\w*|oznámen\w*|ohlásen\w*|"
    r"bejelentés\w*|jelentés\w*|ilmoitu\w*|ilmoituks\w*|"
    r"съобщени\w*|relatos?|denúnci\w*|njoftim\w*|raportim\w*|"
    r"trucades|avís"
)
_SOSPECHA = (
    r"suspected|suspicious|alleged|sospechos\w*|presunt\w*|supuest\w*|présum\w*|suspect\w*|"
    r"verdächtig\w*|mutmaßlich\w*|vermeintlich\w*|verdacht\w*|vermoedelijk\w*|verdacht|"
    r"podejrzan\w*|įtartin\w*|įtariam\w*|aizdomīg\w*|kahtlas\w*|kahtlust\w*|"
    r"mistænkelig\w*|misstänkt\w*|mistenkelig\w*|sospett\w*|suspicioas\w*|suspect\w*|"
    r"possible|posible|possibile|possível|possibil\w*|posibil\w*|"
    r"подозрит\w*|предполож\w*|підозріл\w*|ймовірн\w*|"
    r"ύποπτ\w*|υποπτ\w*|φερόμεν\w*|sumnjiv\w*|navodn\w*|moguć\w*|mogoč\w*|"
    r"podezřel\w*|podozriv\w*|údajn\w*|možn\w*|domnevn\w*|sumljiv\w*|"
    r"gyanús\w*|feltételez\w*|lehetséges|epäil\w*|предполага\w*|възможн\w*|"
    r"suspeit\w*|dyshim\w*|dyshuar|sospitós\w*|sospitos\w*|presumpt\w*"
)
_RESPUESTA = (
    r"respond\w*\s+to|response\s+to|respondi\w*\s+a|"
    r"reagi\w*\s+(?:auf|på|op|à|a|na|la|į|uz)|reageer\w*\s+op|réagi\w*\s+à|"
    r"rispo\w*\s+a|zareagowa\w*\s+na|reacțion\w*\s+la|a\s+reacționat\s+la|"
    r"reagavo\s+į|reaģēja\s+uz|reageeris\w*|"
    r"ανταποκρί\w*\s+σε|αντέδρασ\w*\s+σε|απάντησ\w*\s+σε|"
    r"reagova\w*\s+na|reagira\w*\s+na|odgovori\w*\s+na|odreagova\w*\s+na|"
    r"reagál\w*|reagoi\w*\s+|отговори\w*\s+на|реагира\w*\s+на|"
    r"respondeu\s+a|reagiu\s+a|reagoi\s+ndaj|va\s+respondre\s+a"
)
# El dron que sigue a la reserva: como mucho tres palabras en medio, sin pasar a otra oración
# ni a lo que se dijo («a report that a drone was seen» cuenta lo que se vio: no es reserva).
_MARCA = re.compile(
    rf"(?<!\w)(?:(?P<aviso>{_AVISO})|(?P<sospecha>{_SOSPECHA})|(?P<respuesta>{_RESPUESTA}))(?!\w)",
    re.IGNORECASE,
)
_HASTA_EL_DRON = re.compile(
    r"(?P<medio>(?:[\s\"'„“”«»‘’‌-]+(?!(?:that|que|că|ca|dass|daß|że|at|att|kad|ka|et|dat|"
    r"che|of\s+being|om\s+at)(?!\w))[\w’'-]+){0,3})[\s\"'„“”«»‘’‌-]+",
    re.IGNORECASE,
)
# Las lenguas que ponen la actividad delante del dron («αναφορές για μη εξουσιοδοτημένη
# δραστηριότητα drones», «hlášení o neoprávněné činnosti dronů», «prijave o aktivnosti
# dronova»): la reserva llega al dron a través de la actividad, con como mucho tres palabras
# entre la reserva y la actividad.
_ACTIVIDAD_DELANTE = (
    r"δραστηριότητ\w*|δραστηριοτήτ\w*|πτήσ\w*|činnost\w*|aktivit\w*|aktivnost\w*|"
    r"tevékenység\w*|toimin\w*|дейност\w*|діяльн\w*|деятельн\w*|активност\w*|"
    r"activit\w*|activid\w*|attivit\w*|actividad\w*|atividad\w*|activitat\w*|aktywno\w*|"
    r"veikl\w*|darbīb\w*|tegevus\w*|veprimtari\w*|prelet\w*|přelet\w*"
)
_ACTIVIDAD_AL_FINAL = re.compile(
    rf"(?:{_ACTIVIDAD_DELANTE})(?:\s+(?:de|of|di|des|du|von|z|ze|od|o|na))?$", re.IGNORECASE
)
_HASTA_LA_ACTIVIDAD = re.compile(
    r"(?P<medio>(?:[\s\"'„“”«»‘’‌-]+(?!(?:that|que|că|ca|dass|daß|že|at|att|kad|ka|et|dat|"
    r"che|ότι|πως|da|hogy|että|че|що|что|of\s+being|om\s+at)(?!\w))[\w’'-]+){0,3})"
    rf"[\s\"'„“”«»‘’‌-]+(?:{_ACTIVIDAD_DELANTE})(?:\s+(?:de|of|di|des|du|von|z|ze|od|o|na))?"
    r"[\s\"'„“”«»‘’‌-]+",
    re.IGNORECASE,
)
# La sospecha sobre una persona («suspected of illegally flying a drone», «mistanke om ulovlig
# droneflyvning»): lo sospechoso es quién o si era legal, no el dron.
_SOBRE_PERSONA = re.compile(
    r"^[\s\"'„“”«»‘’‌-]+(?:of|for|om|af|på|wegen|o|z|de|di|du)(?!\w)", re.IGNORECASE
)
_ANTES = 80
# El aviso contado con «que» (criterio aprobado el 2 de diciembre de 2026, igual en todas las
# lenguas): «buvo gauta informacija, kad yra pastebėtas dronas» («se recibió información de que
# se vio un dron», EODI-2025-00073), «received reports that a drone was seen». La autoridad cuenta
# lo que le avisaron, no que hubiera un dron. Hasta entonces el aviso solo era reserva pegado al
# dron («reports of a drone»), y el que se contaba con «que» confirmaba. La información sin «que»
# no es aviso: «naujos informacijos apie droną neturima» (EODI-2025-00034, «no hay información
# nueva sobre el dron») da el dron por existente.
_INFORMACION = (
    r"information\w*|informaci\w*|informaç\w*|informazion\w*|informatie\w*|informatio\w*|"
    r"informasjon\w*|informati\w*|informacj\w*|informacij\w*|informācij\w*|informatsioon\w*|"
    r"информаци\w*|інформаці\w*|πληροφορ\w*|információ\w*|tieto\w*|tiedo\w*|"
    r"oplysning\w*|opplysning\w*|uppgift\w*|hinweis\w*|nachricht\w*|"
    r"žini\w*|ziņ\w*|wiadomoś\w*|zpráv\w*|správ\w*|vijest\w*|vest\w*"
)
_QUE = (
    r"that|que|de\s+que|că|ca|dass|daß|że|o\s+tym,?\s+że|at|att|om\s+at|kad|ka|et|dat|che|"
    r"ότι|πως|da|hogy|että|че|що|что|kur|jog|ze|že"
)
_AVISO_CON_QUE = re.compile(
    rf"(?<!\w)(?:{_AVISO}|{_INFORMACION})(?!\w)"
    r"(?:[\s,\"'„“”«»‘’-]+[\w’'-]+){0,3}?"
    rf"[\s,]+(?:{_QUE})(?!\w)"
    r"(?:[\s\"'„“”«»‘’-]+[\w’'-]+){0,4}?[\s\"'„“”«»‘’-]+$",
    re.IGNORECASE,
)
_ANTES_AVISO_CON_QUE = 140
# El aviso es lo que se recibió: «buvo gauta informacija», «received reports», «mottok politiet
# melding», «se recibió información». Sin recibirlo, el nombre es el verbo de la autoridad que
# cuenta lo que pasó («It reports that the police seized the drone», la traducción de «Hun
# opplyser at politiet tok beslag i dronen», EODI-2025-00071; «Polonia denuncia que drones
# violaron su espacio aéreo», EODI-2025-00295; «informează că, astăzi, o dronă», EODI-2026-00943)
# o la información que sugiere algo del dron («the available information suggests that it was a
# drone of Ukrainian origin», EODI-2026-00593).
_RECIBIR = re.compile(
    r"(?<!\w)(?:receiv\w*|got|recib\w*|receb\w*|ricev\w*|reçu\w*|recev\w*|erhalt\w*|"
    r"erhielt\w*|bekam\w*|bekommen|eingegangen\w*|ontv(?:a|i)ng\w*|kreeg|kregen|modtog\w*|"
    r"modtaget|mottok|mottatt|mottog|mottagit|fick|fått|otrzyma\w*|dostal\w*|dostał\w*|"
    r"wpłynęł\w*|gaut\w*|gavo|gavome|saņēm\w*|saņemt\w*|sai|saivat|saatiin|saapui|primi\w*|"
    r"получ\w*|отрима\w*|έλαβ\w*|λήφθηκ\w*|ελήφθη\w*|dobi\w*|primil\w*|kapott|kaptunk|"
    r"obdrž\w*|dostal\w*|получи\w*)(?!\w)",
    re.IGNORECASE,
)
_ANTES_DEL_AVISO = 40


def _aviso_con_que(frase: str, inicio: int) -> bool:
    """El dron que empieza en `inicio` es lo que se avisó: un aviso o una información que se
    recibió (`_RECIBIR`, delante o entre el aviso y el «que»), como mucho tres palabras, «que» y
    como mucho cuatro palabras hasta el dron, en la misma oración."""
    tramo = frase[max(0, inicio - _ANTES_AVISO_CON_QUE) : inicio]
    tramo = tramo[max(tramo.rfind("."), tramo.rfind("!"), tramo.rfind("?")) + 1 :]
    for m in re.finditer(rf"(?<!\w)(?:{_AVISO}|{_INFORMACION})(?!\w)", tramo, re.IGNORECASE):
        if _AVISO_CON_QUE.fullmatch(tramo, m.start()) is None:
            continue
        hasta_que = re.search(rf"[\s,]+(?:{_QUE})(?!\w)", tramo[m.end() :], re.IGNORECASE)
        fin = m.end() + (hasta_que.start() if hasta_que else 0)
        if _RECIBIR.search(tramo[max(0, m.start() - _ANTES_DEL_AVISO) : fin]):
            return True
    return False


# El dron como amenaza: la autoridad avisa de un peligro, no dice que hubiera un dron («NATO
# allied fighter aircraft were also scrambled in response to the reported drone threat», el
# ejército de Estonia, EODI-2026-01014; «alerta por amenaza de drones»). Delante del dron, como
# las demás reservas, o pegada detrás («drone threat»).
_AMENAZA = (
    r"threats?|amenazas?|minacc\w*|menaces?|bedrohung\w*|gefahr\w*|zagrożeni\w*|"
    r"amenințar\w*|ameninţar\w*|amenintar\w*|grėsm\w*|draudi|draudiem|draudu|ohu|oht|trussel\w*|"
    r"загроз\w*|угроз\w*|заплах\w*|απειλ\w*|fenyeget\w*|uhka\w*"
)
_AMENAZA_DETRAS = re.compile(rf"^[\w-]*\s+(?:{_AMENAZA})(?!\w)", re.IGNORECASE)
_AMENAZA_DELANTE = re.compile(rf"(?<!\w)(?:{_AMENAZA})(?!\w)", re.IGNORECASE)
# El dron de una capacidad: lo que el país puede o no puede hacer con los drones, no un dron que
# hubo («Bulgaria nu dispune în prezent de capacitatea tehnică și militară necesară pentru a detecta
# eficient și a doborî dronele», EODI-2026-00862: el Gobierno búlgaro, sin decir que un dron
# alcanzara al GAS HUSKY). En la misma oración y hasta `_ANTES_CAPACIDAD` caracteres antes.
_CAPACIDAD = re.compile(
    r"(?<!\w)(?:capacit\w*|capabilit\w*|capacidad\w*|capacità|capacidade\w*|fähigkeit\w*|"
    r"kapazität\w*|zdolnoś\w*|możliwoś\w*|spējas?|võimekus\w*|gebėjim\w*|evne\w*|förmåga\w*|"
    r"способност\w*|можливост\w*|възможност\w*|képesség\w*)(?!\w)",
    re.IGNORECASE,
)
_ANTES_CAPACIDAD = 140


def _reserva_de_amenaza_o_capacidad(frase: str, inicio: int) -> bool:
    """El dron que empieza en `inicio` es una amenaza o lo que se puede hacer contra los drones
    (`_AMENAZA`, `_CAPACIDAD`), no un dron que hubo."""
    if _AMENAZA_DETRAS.match(frase[inicio:]):
        return True
    oracion = frase[:inicio]
    oracion = oracion[max(oracion.rfind("."), oracion.rfind("!"), oracion.rfind("?")) + 1 :]
    if _CAPACIDAD.search(oracion[-_ANTES_CAPACIDAD:]):
        return True
    for marca in _AMENAZA_DELANTE.finditer(frase, max(0, inicio - _ANTES), inicio):
        tramo = _HASTA_EL_DRON.fullmatch(frase, marca.end(), inicio)
        if tramo is not None:
            return True
    return False


# Lo que sigue al dron cuando la autoridad solo cuenta que respondió: una actividad o unos
# avistamientos («responded to drone activity») no dicen que hubiera un dron; «in risposta a un
# drone nello spazio aereo lituano» (EODI-2026-00593, la OTAN) sí lo dice.
_ACTIVIDAD = re.compile(
    r"^[\w-]*(?:activit\w*|aktivit\w*|activid\w*|attivit\w*|activitat\w*|aktywno\w*|"
    r"sighting\w*|sichtung\w*|alarm\w*|alert\w*|scare\w*)"
    r"|^[\w-]*\s+(?:activit\w*|aktivit\w*|activid\w*|attivit\w*|activitat\w*|aktywno\w*|"
    r"veikl\w*|darbīb\w*|tegevus\w*|sighting\w*|sichtung\w*|alarm\w*|alert\w*|scare\w*)",
    re.IGNORECASE,
)


def _con_reserva(frase: str, inicio: int) -> bool:
    """El dron que empieza en `inicio` lo nombra la frase como aviso, sospecha o respuesta: una
    marca (`_MARCA`) seguida del dron con como mucho tres palabras en medio (`_HASTA_EL_DRON`). O
    como amenaza o capacidad (`_reserva_de_amenaza_o_capacidad`)."""
    if _reserva_de_amenaza_o_capacidad(frase, inicio) or _aviso_con_que(frase, inicio):
        return True
    desde = max(0, inicio - _ANTES)
    for marca in _MARCA.finditer(frase, desde, inicio):
        tramo = _HASTA_EL_DRON.fullmatch(frase, marca.end(), inicio)
        if tramo is None:
            # La actividad delante del dron: «αναφορές για … δραστηριότητα drones».
            if _HASTA_LA_ACTIVIDAD.fullmatch(frase, marca.end(), inicio) is not None:
                return True
            continue
        if marca["sospecha"] and _SOBRE_PERSONA.match(tramo["medio"]):
            continue
        # La actividad delante del dron cuenta como detrás: «ανταποκρίθηκε σε δραστηριότητα
        # drones», «reagovala na aktivnost dronova».
        if marca["respuesta"] and not (
            _ACTIVIDAD.match(frase[inicio:]) or _ACTIVIDAD_AL_FINAL.search(tramo["medio"])
        ):
            continue
        return True
    return False


# El operador o el dueño del dron detenido, identificado o localizado (12 de diciembre de 2026,
# igual en todas las lenguas): la autoridad que lo cuenta da el dron por hecho aunque no lo nombre.
# «wysłani na miejsce funkcjonariusze bez trudu namierzyli operatora» (el portavoz de la Policía
# de Gdynia, EODI-2026-00889, que quedó en «posible dron» con un operador detenido y acusado). El
# operador solo cuenta con un verbo de detención, identificación o hallazgo en la misma oración,
# y no el de otra cosa («el operador del aeropuerto», «operatorul rețelei»). El dron intervenido,
# incautado o encontrado ya lo afirma la regla: lo nombra sin reserva («tok beslag i dronen»).
_OPERADOR = re.compile(
    r"(?<!\w)(?:operators?|operador(?:es|a|as)?|operator(?:e|i|a|em|ul|ului|ii|ius|iai|s)?|"
    r"opérat(?:eur|rice)s?|télépilotes?|operatør\w*|operaator\w*|operátor\w*|lennättäjä\w*|"
    # Su dueño: «el aparato fue detectado … y su dueño fue localizado» (la Guardia Civil,
    # EODI-2026-00734, Urda).
    r"owners?|dueñ[oa]s?|propietari[oa]s?|proprietari[oa]?|propriétaires?|besitzer\w*|"
    r"eigena(?:a|ren)r\w*|eier(?:en|ne)?|ejer(?:en|ne)?|ägaren?|właściciel\w*|proprietar\w*|"
    r"omistaja\w*|savinink\w*|īpašniek\w*|omanik\w*)"
    r"(?!\w)",
    re.IGNORECASE,
)
_OPERADOR_DE_OTRA_COSA = re.compile(
    r"^\s+(?:(?:of|de|del|da|do|des|du|di|della|dello|van|von|af|av)\s+(?:the\s+|la\s+|el\s+|l['’]\s*)?)?"
    r"(?:airport|aeropuert\w*|aéroport\w*|aeroport\w*|flughafen\w*|lotnisk\w*|lufthavn\w*|"
    r"flygplats\w*|lentoasem\w*|port\w*|terminal\w*|network\w*|red(?:es)?|rețel\w*|retel\w*|"
    r"sieci|netz\w*|infrastru\w*|central\w*|plant|elektrowni\w*|kraftwerk\w*|rail\w*|"
    r"ferrocarril\w*|kolej\w*|tele\w*|system\w*|sistem\w*|energ\w*|gas\w*|"
    r"aéroportuaire|aeroportual\w*|aeroportuar\w*)(?!\w)",
    re.IGNORECASE,
)
_OPERADOR_DETENIDO = re.compile(
    r"(?<!\w)(?:arrest\w*|detain\w*|identified|located|traced|apprehend\w*|charged|caught|"
    r"tracked\s+down|detenid\w*|detuv\w*|identific\w*|localiz\w*|imputad\w*|detid\w*|"
    r"arrestat\w*|fermat\w*|individuat\w*|denunciat\w*|rintracciat\w*|interpell\w*|arrêté\w*|"
    r"localis\w*|zatrzyma\w*|namierz\w*|ujęt\w*|ujęl\w*|zarzut\w*|wylegitymowa\w*|"
    r"zidentyfikowa\w*|odnalezion\w*|reținut\w*|retinut\w*|reţinut\w*|identificat\w*|"
    r"depistat\w*|prins\w*|găsit\w*|localizat\w*|festgenommen|identifiziert\w*|ermittelt|"
    r"gestellt|ausfindig|aangehouden|opgepakt|geïdentificeerd|anholdt|sigtet|tilbageholdt|"
    r"identificeret|pågrepet|siktet|identifisert|gripen|gripits|anhållen|identifierad\w*|"
    r"kiinni|tunnistett\w*|tavoitett\w*|puhutett\w*|löydettiin|löysi|sulaikyt\w*|surast\w*|"
    r"aizturēt\w*|kinni\s+peet\w*|tuvastat\w*|zadržen\w*|zadrželi|dopaden\w*)(?!\w)",
    re.IGNORECASE,
)
# El operador de otra cosa nombrada delante («airport operator», «network operator»).
_OTRA_COSA_DELANTE = re.compile(
    r"(?:airport|port|network|grid|rail\w*|train|telecom\w*|mobile|phone|crane|radar|tour|"
    r"system|plant|terminal|energy|power|gas|tower|lotniska|portu|sieci)\W*$",
    re.IGNORECASE,
)
# El operador sujeto del verbo, en activa: «the operator identified a fault», «operatorul a
# identificat», «operator zidentyfikował». Lo detenido o identificado es el operador, en pasiva
# («was arrested», «a fost reținut», «został zatrzymany») o como objeto («detained the operator»).
_OPERADOR_SUJETO = re.compile(
    r"^\s*,?\s*(?:has\s+|had\s+|hat\s+|heeft\s+|har\s+|a\s+|ha\s+)?"
    r"(?:identified|located|traced|detained|arrested|charged|caught|identificó|localizó|"
    r"identific[oò]u|identificat|depistat|găsit|localizat|reținut|zidentyfikował\w*|"
    r"namierzył\w*|ustalił\w*|zatrzymał\w*|ermittelt|identifiziert|identifierade|"
    r"identificerede|identifiserte|tunnisti|individuato|localisé)(?!\w)",
    re.IGNORECASE,
)
# De qué es el operador o el dueño, si lo dice: «the owner of the house», «el dueño de la finca»
# son de otra cosa; «el dueño de un dron», «operatorul dronei» no.
_DE_QUE = re.compile(
    r"^\s+(?:of|del?|da|do|des|du|di|della|dello|van|von|af|av|z|ze)\s+"
    r"(?:(?:the|a|an|la|el|los|las|le|les|l['’]|un|una|une|het|de|den|det|der|die|das)\s+)?"
    r"(?P<cosa>[\w’'-]+(?:\s+[\w’'-]+)?)",
    re.IGNORECASE,
)
_OPERADOR_HASTA_EL_VERBO = 90
_NEGADO_ANTES = 25


def operadores_detenidos(frase: str) -> list[str]:
    """El operador del dron que la frase cuenta detenido, identificado o localizado
    (`_OPERADOR`, `_OPERADOR_DETENIDO`), en la misma oración y a como mucho
    `_OPERADOR_HASTA_EL_VERBO` caracteres, sin que sea el operador de otra cosa
    (`_OPERADOR_DE_OTRA_COSA`) ni lo cuente como aviso o sospecha (`_con_reserva`)."""
    resultado = []
    for operador in _OPERADOR.finditer(frase):
        de_que = _DE_QUE.match(frase[operador.end() :])
        if (
            (de_que is not None and not habla_de_drones(de_que.group("cosa")))
            or _OPERADOR_DE_OTRA_COSA.match(frase[operador.end() :])
            or _OTRA_COSA_DELANTE.search(frase[max(0, operador.start() - 20) : operador.start()])
            or _OPERADOR_SUJETO.match(frase[operador.end() :])
        ):
            continue
        desde = max(0, operador.start() - _OPERADOR_HASTA_EL_VERBO)
        cerca = frase[desde : operador.end() + _OPERADOR_HASTA_EL_VERBO]
        antes, despues = cerca[: operador.start() - desde], cerca[operador.end() - desde :]
        antes = antes[max(antes.rfind("."), antes.rfind("!"), antes.rfind("?")) + 1 :]
        fin = min((i for i in (despues.find("."), despues.find("!"), despues.find("?")) if i >= 0),
                  default=len(despues))  # fmt: skip
        oracion = antes + " " + despues[:fin]
        # Sin negar el verbo: «the operator has not been identified», «operatorul nu a fost
        # identificat» (la negación en las `_NEGADO_ANTES` letras de delante del verbo).
        if not any(
            not _NEGACION.search(oracion[max(0, v.start() - _NEGADO_ANTES) : v.start()])
            for v in _OPERADOR_DETENIDO.finditer(oracion)
        ):
            continue
        if not _con_reserva(frase, operador.start()):
            resultado.append(operador.group(0))
    return resultado


def drones_afirmados(frase: str) -> list[str]:
    """Los drones que la frase afirma: los que nombra sin negarlos ni darlos como aviso, sospecha
    o respuesta de la autoridad (`_con_reserva`), y el operador del dron detenido o identificado
    (`operadores_detenidos`)."""
    limpia = _DRON_NEGADO.sub(" ", frase)
    resultado = []
    for patron in (solo_dron(), _DRONES_DECLINADOS):
        for dron in patron.finditer(limpia):
            if not _con_reserva(limpia, dron.start()):
                resultado.append(dron.group(0))
    return resultado + operadores_detenidos(limpia)


def habla_del_suceso(frase: str) -> bool:
    """La frase de una autoridad cuenta el suceso del dron: lo nombra sin negarlo y sin dejarlo
    abierto, aunque sea como aviso o como aquello a lo que respondió. Sostiene el estado
    «confirmado» (una autoridad que reconoce el suceso lo confirma), no la presencia del dron
    (`atribuye_dron`)."""
    return habla_de_drones(_DRON_NEGADO.sub(" ", frase)) and not abierto(frase)


# --- El suceso reconocido (el estado) -------------------------------------------------------
#
# Una autoridad confirma el suceso si su frase lo reconoce: cuenta la alerta, el cierre, la
# detección o lo ocurrido, aunque no nombre el dron o diga que era otra cosa. No lo reconoce la
# frase que solo cuenta que la autoridad lo investiga, lo examina o lo comprueba, ni la que la
# pone como quien recibe el aviso. EODI-2026-00937 (Sigonella, 20/11/2026) pasó a «confirmado»
# con «Zdarzenie bada włoska żandarmeria wojskowa.» («el suceso lo investiga la policía militar
# italiana»), una frase del periódico, que además decía «Incydent nie został oficjalnie
# potwierdzony przez władze bazy.»
_INVESTIGA = re.compile(
    r"(?<!\w)(?:investigat\w*|inquir\w*|inquiry|probing|looking\s+into|investig\w*|indag\w*|"
    r"averigu\w*|bada|badają|badał\w*|badani\w*|śledztw\w*|dochodzeni\w*|wyjaśnia\w*|"
    r"sprawdza\w*|ermittel\w*|ermittlung\w*|untersuch\w*|überprüf\w*|prüft|prüfen|"
    r"enquête\w*|enquêt\w*|accertament\w*|onderzo\w*|undersøg\w*|efterforsk\w*|etterforsk\w*|"
    r"utred\w*|undersök\w*|anchet\w*|cercet\w*|tyri\w*|tiria\w*|izmeklē\w*|uurib\w*|"
    r"uurimi\w*|разслед\w*|розслід\w*|расслед\w*|vizsgál\w*|nyomoz\w*|ερευν\w*|tutki\w*|"
    r"vyšetř\w*)(?!\w)",
    re.IGNORECASE,
)
# Lo que se sabe por la investigación sí lo reconoce: «an investigation showed no drone was
# detected on radar and that the object was likely a balloon» (EODI-2025-00203), «A vizsgálatok
# szerint a gép … robbanószerkezetet szállított» (EODI-2025-00246).
_RESULTADO = re.compile(
    r"(?<!\w)(?:showed|shows|found|revealed|concluded|determined|established|according\s+to|"
    r"szerint|ergab\w*|zeigt\w*|wykazał\w*|ustalił\w*|ustalono|a\s+arătat|a\s+stabilit|"
    r"au\s+stabilit|nustatė|nustatyta|konklusion\w*|konkluder\w*|bleek|blijkt|viste|visade|"
    r"selon|según|potrivit|conform|laut|zufolge|demnach)(?!\w)",
    re.IGNORECASE,
)
# La autoridad que recibe el aviso: «O sprawie poinformowano prokuraturę oraz Ministerstwo
# Obrony Narodowej» (EODI-2026-00362). Solo si la frase nombra a quien declara: la autoridad que
# cuenta que avisó a otras sí lo reconoce («Apie įvykį nedelsiant informuotos atsakingos
# tarnybos», la VST en EODI-2026-00032).
_RECEPTOR = re.compile(
    r"(?<!\w)(?:poinformowano|powiadomiono|zawiadomiono|informuot\w*|"
    r"(?:został|została|zostało|zostały|zostali)\s+(?:\w+\s+)?"
    r"(?:poinformowan|powiadomion|zawiadomion)\w*|"
    r"(?:were|was|been)\s+(?:\w+\s+)?(?:informed|notified|alerted|called)|"
    r"fue(?:ron)?\s+(?:alertad|avisad|informad|notificad)\w*|"
    r"se\s+(?:informó|avisó|alertó|notificó)\s+(?:a|al)|"
    r"(?:wurde|wurden)\s+(?:\w+\s+)?(?:informiert|alarmiert|verständigt|benachrichtigt)|"
    r"(?:werd|werden)\s+(?:\w+\s+)?(?:ingelicht|geïnformeerd|gewaarschuwd|gealarmeerd)|"
    r"a(?:u)?\s+fost\s+(?:anunțat|anunţat|anuntat|sesizat|informat|alertat|notificat|"
    r"înștiințat|înştiinţat)\w*|"
    r"(?:ont|a)\s+été\s+(?:alerté|prévenu|informé|avisé)\w*|"
    r"(?:è|sono)\s+stat[aoie]\s+(?:avvisat|allertat|informat)\w*)(?!\w)",
    re.IGNORECASE,
)
# La fuente dice que el suceso no está confirmado oficialmente. No la causa («Cauza
# incidentului nu a fost confirmată oficial», EODI-2026-00669) ni el dron («unconfirmed drone
# sightings»): eso es la presencia.
_NO_CONFIRMADO = re.compile(
    r"(?<!\w)(?:not\s+(?:been\s+|yet\s+)?officially\s+confirmed|"
    r"not\s+(?:been\s+|yet\s+)?confirmed\s+(?:officially|by\s+(?:the\s+)?(?:authorit|official|"
    r"militar|police|base))|no\s+official\s+confirmation|"
    r"nie\s+został\w*\s+(?:jeszcze\s+)?oficjalnie\s+potwierdzon\w*|"
    r"nie\s+potwierdzi\w*\s+oficjalnie|brak\s+oficjalnego\s+potwierdzenia|"
    r"no\s+(?:ha\s+sido\s+|fue\s+|se\s+ha\s+)?confirmad\w*\s+oficialmente|"
    r"sin\s+confirmación\s+oficial|"
    r"non\s+(?:è\s+stat[oa]\s+)?(?:ancora\s+)?confermat\w*\s+ufficialmente|"
    r"nessuna\s+conferma\s+ufficiale|nicht\s+offiziell\s+bestätigt|"
    r"keine\s+offizielle\s+bestätigung|niet\s+officieel\s+bevestigd|"
    r"pas\s+(?:été\s+)?confirmé\w*\s+officiellement|aucune\s+confirmation\s+officielle|"
    r"ikke\s+officielt\s+bekræftet|ikke\s+offisielt\s+bekreftet|inte\s+officiellt\s+bekräftat|"
    r"nu\s+(?:a\s+fost\s+)?confirmat\w*\s+oficial|nu\s+confirmă\s+incidentul|"
    r"oficialiai\s+nepatvirtint\w*|nav\s+oficiāli\s+apstiprināt\w*)(?!\w)",
    re.IGNORECASE,
)
_CAUSA = re.compile(
    r"(?<!\w)(?:cauz\w*|caus\w*|ursache\w*|przyczyn\w*|oorzaak|årsag\w*|orsak\w*|origen|"
    r"origin\w*|motiv\w*)(?!\w)",
    re.IGNORECASE,
)
_PALABRA_NOMBRE = re.compile(r"[^\W\d_]{4,}")
_NO_NOMBRE = frozenset({"declaración", "oficial", "citada"})
# Una nota general de una autoridad: trata los drones como tema (cooperación, una cumbre, un
# ejercicio, una compra, un programa, el «muro de drones») y no cuenta ningún hecho. No confirma
# el suceso ni el dron. Desde el 2 de diciembre de 2026: la nota de forsvaret.dk «Danmark var
# vært, da Europa tog endnu et skridt i det fælles samarbejde om droner» confirmó la presencia en
# EODI-2026-01057 (Roskilde). Medido ese día en las fuentes de autoridad de las fichas vigentes:
# solo dos frases nombran uno de estos temas, y las dos cuentan un hecho («detected»,
# «provocación»).
_TEMA_GENERAL = re.compile(
    r"samarbejd|samarbeid|samarbet|cooperation|co-operation|cooperación|cooperazione|"
    r"coopération|cooperare|współprac|zusammenarbeit|samenwerking|yhteistyö|koostöö|"
    r"bendradarbiav|sadarbīb|summit|cumbre|sommet|szczyt|gipfel|topmøde|toppmøte|"
    r"øvelse|övning|exercise|ejercicio|ćwiczen|exercițiu|übung|oefening|"
    r"indkøb|anskaff|upphandl|procurement|purchase|zakup|achiziți|beschaff|aanschaf|"
    r"strategi|strategy|estrategia|programme|initiative|initiativ|"
    r"drone wall|muro de drones|mur de drones|ściana dronów|zid de drone|drohnenwall|dronemur",
    re.IGNORECASE,
)
_HECHO = re.compile(
    r"detect|observ|sight|spott|s[ae]tt|set|clos|lukk|stäng|stängd|suljet|zamkni|închis|"
    r"geschlossen|gesperrt|crash|abattu|shot down|derrib|zestrzel|doborât|abgeschossen|"
    r"entered|pătruns|survol|overfl|violat|încălc|naruszen|incursion|intrus|provoca|incident|"
    r"hændelse|händelse|hendelse|vorfall|incydent|suceso|avistad|fløj|flög|flew|lande[td]|"
    r"faldt|fell|found|fundet|hittad|gefunden|znalezion|găsit",
    re.IGNORECASE,
)


def general(frase: str) -> bool:
    """La frase trata los drones como tema y no cuenta ningún hecho (una nota general)."""
    return _TEMA_GENERAL.search(frase) is not None and _HECHO.search(frase) is None


MOTIVOS_NO_RECONOCE = {
    "general": "habla de drones como tema (cooperación, una cumbre, un ejercicio), no de un hecho",
    "investiga": "solo cuenta que la autoridad lo investiga, lo examina o lo comprueba",
    "receptor": "la autoridad es quien recibe el aviso",
    "no_oficial": "la fuente dice que no está confirmado oficialmente",
}


def no_confirmado_oficialmente(texto: str) -> str | None:
    """La oración del texto que dice que el suceso no está confirmado oficialmente, o None."""
    for oracion in re.split(r"(?<=[.!?])\s+|\n", texto or ""):
        negacion = _NO_CONFIRMADO.search(oracion)
        if negacion and not _CAUSA.search(oracion[: negacion.start()]):
            return oracion.strip()
    return None


def _nombra(frase: str, autoridad: str) -> bool:
    nombre = {p.casefold() for p in _PALABRA_NOMBRE.findall(autoridad)} - _NO_NOMBRE
    return bool(nombre & {p.casefold() for p in _PALABRA_NOMBRE.findall(frase)})


def no_reconoce(frase: str, autoridad: str = "") -> str | None:
    """Por qué la frase de una autoridad no reconoce el suceso (una clave de
    `MOTIVOS_NO_RECONOCE`), o None si lo reconoce. `autoridad`: quien declara."""
    if no_confirmado_oficialmente(frase):
        return "no_oficial"
    if general(frase):
        return "general"
    if habla_del_suceso(frase) or remite(frase):
        return None
    if _INVESTIGA.search(frase) and not _RESULTADO.search(frase):
        return "investiga"
    if _RECEPTOR.search(frase) and (not autoridad or _nombra(frase, autoridad)):
        return "receptor"
    return None


def reconoce_suceso(frase: str, autoridad: str = "") -> bool:
    """La frase de una autoridad reconoce el suceso: sostiene el estado «confirmado»."""
    return no_reconoce(frase, autoridad) is None


def autoridad_de(fuente: Documento) -> str:
    """Quien declara: el nombre antes de «(declaración oficial citada en …)», o el medio."""
    medio = str(fuente.get("medio", ""))
    citada = _CITADA.match(medio)
    return citada["autoridad"] if citada else medio


def por_que_no_reconoce(fuente: Documento, incidente: Documento | None = None) -> str | None:
    """Por qué una fuente de autoridad no sostiene el estado (`MOTIVOS_NO_RECONOCE`), o None si
    lo sostiene. Con `incidente`, tampoco lo sostiene la declaración citada en un artículo que dice
    que el suceso no está confirmado oficialmente (la frase de otra fuente del mismo enlace)."""
    motivo = no_reconoce(str(fuente.get("frase_origen") or ""), autoridad_de(fuente))
    if motivo is not None or incidente is None or MARCA_DECLARACION not in str(fuente.get("id")):
        return motivo
    for otra in incidente.get("fuentes", []):
        if otra.get("enlace") == fuente.get("enlace") and no_confirmado_oficialmente(
            str(otra.get("frase_origen") or "")
        ):
            return "no_oficial"
    return None


# Una oración del artículo que atribuye a una autoridad lo que cuenta: la nombra y dice que lo dijo,
# lo informó o lo confirmó, o lo cuenta «según» ella. Las palabras de una autoridad que cuenta el
# periódico valen («W czwartek, 12 marca Wielkopolska Policja poinformowała o odnalezieniu na
# terenie kopalni w miejscowości Galczyce (pow. koniński) drona», EODI-2026-00362); las de
# fuentes sin nombre, no («Garda sources said», «fonti informate»).
_AUTORIDAD_EN_TEXTO = re.compile(
    r"(?<!\w)(?:polic\w*|politi\w*|polizei\w*|LKA|landeskriminalamt\w*|bundespolizei|"
    r"garda(?:í)?|gendarm\w*|żandarm\w*|carabinier\w*|karabinier\w*|guardia\s+civil|"
    r"guardia\s+di\s+finanza|marechaussee|ministr\w*|minister\w*|ministère|ministerio|"
    r"ministero|ministerul|ministerie|ministerstw\w*|ministeri\w*|defensie|bundeswehr|"
    r"armée|army|armia|wojsk\w*|armed\s+forces|forces?\s+armées|streitkräfte|"
    r"försvarsmakten|forsvaret|prokurat\w*|staatsanwalt\w*|generalstaatsanwalt\w*|parquet|"
    r"parket|fiscal\w*|procura|prosecutor\w*|airnav|skeyes|enaire|enav|nats|"
    r"flugsicherung|luchtverkeersleid\w*|air\s+traffic\s+control\w*|"
    r"kontrol\w*\s+ruchu\s+lotniczego|pażp|straż\s+graniczn\w*|grenzschutz|"
    r"coast\s+guard|kustwacht|nato|otan)(?!\w)",
    re.IGNORECASE,
)
# Sin las formas que son otras palabras («sa», el «said» noruego, es el
# posesivo francés: «sa course», EODI-2025-00371; «reported» es casi siempre «reported sighting»).
_DECIR_LARGOS = "|".join(v for v in _DECIR.split("|") if v not in {"sa", "reported"})
_ATRIBUYE = re.compile(
    rf"(?<!\w)(?:{_DECIR_LARGOS}|informed|informs|announced|poinformował\w*|przekazal\w*|"
    r"przekazał\w*|podał\w*|podaje|podali|zaznaczy\w*|czytamy|teil\w*\s+(?:\S+\s+){0,6}?mit|"
    r"mitgeteilt|heißt\s+es|indiqu\w*|communiqu\w*|zeg\w*|meld\w*|berichtet\w*|"
    r"according\s+to|według|laut|volgens|selon|según|secondo|potrivit|szerint|zufolge)(?!\w)",
    re.IGNORECASE,
)
_ANONIMA = re.compile(
    r"(?<!\w)(?:sources?|źródł\w*|fonti|fonte|bronnen|quellen?|fuentes|surse|nieoficjalnie|"
    r"anonym\w*|anonim\w*|unofficial\w*)(?!\w)",
    re.IGNORECASE,
)
MAX_PALABRAS_ORACION = 60


def frase_que_reconoce(texto: str) -> str | None:
    """La primera oración del texto en que el periódico atribuye a una autoridad con nombre algo
    que reconoce el suceso del dron (`habla_del_suceso` y `reconoce_suceso`), o None. Nada si el
    texto dice que el suceso no está confirmado oficialmente."""
    return next(iter(frases_que_reconocen(texto)), None)


def frases_que_reconocen(texto: str) -> list[str]:
    """Todas las oraciones de `frase_que_reconoce`, en orden."""
    resultado: list[str] = []
    if not texto or no_confirmado_oficialmente(texto):
        return resultado
    for oracion in re.split(r"(?<=[.!?])\s+(?=[^a-z])|\n", texto):
        oracion = " ".join(oracion.split())
        if not oracion or len(oracion.split()) > MAX_PALABRAS_ORACION:
            continue
        if not (_AUTORIDAD_EN_TEXTO.search(oracion) and _ATRIBUYE.search(oracion)):
            continue
        if _ANONIMA.search(oracion):
            continue
        if habla_del_suceso(oracion) and reconoce_suceso(oracion):
            resultado.append(oracion)
    return resultado


def reconoce(fuente: Documento, incidente: Documento | None = None) -> bool:
    """La fuente es de una autoridad y su frase reconoce el suceso (`no_reconoce`)."""
    return de_autoridad(fuente) and por_que_no_reconoce(fuente, incidente) is None


# A la autoridad le entregan el caso o el aparato: «Der Fall sei an die Euskirchener Polizei
# übergeben worden» (EODI-2026-00144), «L'appareil endommagé a été remis à la police»
# (EODI-2025-00371).
_ENTREGA = re.compile(
    r"(?<!\w)(?:übergeben\s+(?:worden|wurde|wurden)|an\s+die\s+(?:\w+\s+){1,3}übergeben|"
    r"remis\w*\s+(?:à|aux)|handed\s+(?:over\s+)?to|turned\s+over\s+to|"
    r"entregad\w*\s+(?:a|al)|consegnat\w*\s+(?:a(?:i)?|al(?:la|le)?))(?!\w)",
    re.IGNORECASE,
)
# La frase da la palabra a alguien: un verbo de decir, «según», unas comillas o la primera persona
# («Poliția spune că a fost sesizată», EODI-2026-00263; «Ministerul Apărării Naționale a transmis
# că a fost informat», EODI-2026-00118; «hat die Einleitung einer Untersuchung angekündigt»,
# EODI-2025-00287).
_DA_LA_PALABRA = re.compile(
    r"(?<!\w)(?:spune|spun|transmite|a\s+transmis|anun[țţ]\w*|comunic\w*|angekündigt|"
    r"kündigt\w*\s+an|announc\w*|quoting|citing|cytując|citând|we|wir|nous|noi|wij|"
    r"nosotros)(?!\w)|[\"“”„«»]",
    re.IGNORECASE,
)
# La policía nombrada con otra palabra en otra lengua («La policía fue alertada», con la
# Bundespolizei, EODI-2026-00131). No «política», «politique», «Politik» ni «politisk».
_POLICIA = re.compile(r"poli(?:zei|ce|c[ií]a|cj|cie|[țţ]i|sen|ti(?![cksq])|tie)", re.IGNORECASE)
MOTIVOS_NO_HABLA = {
    "receptor": "le avisan, le notifican o le entregan el caso",
    "investiga": "solo se cuenta que investiga",
}
_REVISADA = "revisada-"


def no_es_quien_habla(frase: str, autoridad: str) -> str | None:
    """Por qué la autoridad nombrada en la frase no es quien la dice (una clave de
    `MOTIVOS_NO_HABLA`), o None. Es el periódico quien cuenta que a la autoridad la avisaron, le
    notificaron o le entregaron el caso («O sprawie poinformowano prokuraturę oraz Ministerstwo
    Obrony Narodowej», EODI-2026-00362; «Poliția de Frontieră și Forțele Navale Române au fost
    notificate oficial.», EODI-2026-00418), o solo que investiga («Das Bayerische
    Landeskriminalamt (LKA) ermittelt.», EODI-2025-00192), sin darle la palabra. Solo si la frase
    nombra a esa autoridad (o a la policía, si lo es): la autoridad que cuenta que avisó a otras sí
    habla («Apie įvykį nedelsiant informuotos atsakingos tarnybos», la VST en EODI-2026-00032)."""
    if not frase.strip() or _ATRIBUYE.search(frase) or _DA_LA_PALABRA.search(frase):
        return None
    if _RECEPTOR.search(frase) or _ENTREGA.search(frase):
        motivo = "receptor"
    elif _INVESTIGA.search(frase) and not _RESULTADO.search(frase) and not habla_del_suceso(frase):
        motivo = "investiga"
    else:
        return None
    if _nombra(frase, autoridad) or (_POLICIA.search(autoridad) and _POLICIA.search(frase)):
        return motivo
    return None


def atribuida_a_quien_no_habla(fuente: Documento) -> str | None:
    """La declaración citada en una noticia que pone en boca de una autoridad una frase que no es
    suya (`no_es_quien_habla`), o None. No el documento propio de la autoridad ni la cita revisada
    a mano."""
    id_ = str(fuente.get("id") or "")
    if (
        MARCA_DECLARACION not in id_
        or id_.startswith(("oficial-", _REVISADA))
        or fuente.get("documento_oficial")
    ):
        return None
    return no_es_quien_habla(str(fuente.get("frase_origen") or ""), autoridad_de(fuente))


def atribuye_dron(frase: str) -> bool:
    """La frase de una autoridad atribuye lo que pasó a un dron: lo afirma (lo nombra sin negarlo
    y no como aviso, sospecha o respuesta: `drones_afirmados`) y no lo deja abierto. Una medida
    que no lo nombra («au fost suspendate temporar aterizările», EODI-2025-00049), una
    confirmación sin contenido («bestätigte den Vorfall») o una actuación ante avisos o una
    sospecha («responded to "suspected unauthorised drone activity"», EODI-2026-00821) no
    basta. Ni una nota general sobre drones (`general`, EODI-2026-01057), ni la que dice que los
    drones eran suyos o estaban autorizados (`drones_propios`, EODI-2026-01062)."""
    return (
        bool(drones_afirmados(frase))
        and not abierto(frase)
        and not general(frase)
        and not drones_propios(frase)
    )


# --- Drones propios o autorizados ------------------------------------------------------------
#
# Una autoridad que dice que los drones eran suyos o estaban autorizados (un entrenamiento, unas
# maniobras, unas pruebas, su propia vigilancia, un permiso) no confirma un suceso: lo descarta,
# con ese motivo, en todas las lenguas. EODI-2026-01062 (Lillehammer, 3/12/2026) salió con el dron
# confirmado por «Ja, politiet holder på med dronetrening på Lillehammer, med utgangspunkt i
# området ved Håkons Hall.» («Sí, la policía está haciendo un entrenamiento con drones en
# Lillehammer»): los drones que vieron los vecinos eran los de la policía. Lo mismo un dron de
# pruebas de una empresa (EODI-2026-00556, Norrköping), el de un instituto militar que hacía
# prácticas (EODI-2026-00648, Józefów) o el de unas pruebas del ejército (EODI-2026-00690,
# Ustka). No el dron extranjero que entra durante unas maniobras («unauthorised drones during the
# exercise», EODI-2026-00649) ni el que vuela sin permiso («neautorizat», «unauthorised»,
# «ohne Genehmigung»): ese es justo el suceso. Se mira en la frase original y en su traducción
# inglesa (`propios_de`).
_PROPIOS = re.compile(
    r"(?<!\w)(?:"
    # El entrenamiento, las prácticas o las pruebas con drones, en una palabra o pegados al dron.
    r"(?:dron\w*|drohne\w*|droon\w*|drönar\w*|drooni\w*)[- ]?(?:trening\w*|træning\w*|"
    r"träning\w*|training\w*|øvelse\w*|övning\w*|übung\w*|oefen\w*|"
    r"(?:test|prov)(?:s|et|en|er|ing|flyg\w*|flyv\w*|flug\w*|vlucht\w*)?(?!\w))|"
    r"(?:trening\w*|træning\w*|träning\w*|øvelses\w*|övnings\w*|übungs\w*|test|prov|"
    r"oefen)[- ]?(?:dron\w*|drohne\w*|flyg\w*|flyv\w*|flug\w*|flight\w*|vlucht\w*)|"
    r"(?:training|test|trial|practice|exercise)\s+(?:flights?|drones?|machines?|aircraft|uavs?|"
    r"(?:\w+\s+)?with\s+(?:\w+\s+)?drones?)|"
    r"drones?\s+(?:training|tests?|testing|trials?|exercise)(?!\w)|"
    r"(?:test|trial|training)\s+(?:of|with)\s+(?:a|an|the|its|their)?\s*(?:\w+\s+)?drones?|"
    r"dron\w*\s+(?:de|para)\s+(?:pruebas|entrenamiento|ensayo|prácticas)|"
    r"(?:pruebas|entrenamiento|ensayos?|prácticas)\s+(?:\w+\s+)?con\s+(?:\w+\s+)?drones?|"
    r"(?:vuelos?|vols?|voli|volo)\s+(?:de|d['’]|di)\s*(?:prueba|essai|prova|entrenamiento|"
    r"entraînement|addestramento)|"
    r"(?:dron\w*|drone\w*)\s+(?:d['’]|di\s+)(?:essai|entraînement|addestramento|prova)|"
    r"(?:zbor\w*|drone?\w*)\s+de\s+(?:testare|test|antrenament|instruire)|"
    r"(?:maszyn\w*|dron\w*|lot\w*|bezzałogow\w*)\s+(?:ćwiczebn\w*|szkoleni\w*|szkoleniow\w*|"
    r"testow\w*|doświadczaln\w*)|"
    r"(?:ćwiczebn\w*|szkoleniow\w*|testow\w*)\s+(?:dron\w*|maszyn\w*|lot\w*|bezzałogow\w*)|"
    r"(?:lot\w*|loty)\s+(?:próbn\w*|testow\w*)|"
    # El dron que se usaba en unas maniobras o se estaba probando: «był to polski dron
    # wykorzystywany podczas ćwiczeń» (Żandarmeria Wojskowa, EODI-2026-01080), «fragment skrzydła
    # cywilnego drona, który był testowany na początku grudnia» (EODI-2026-01084).
    r"(?:używan\w*|wykorzystywan\w*|stosowan\w*)\s+(?:podczas|do|w\s+trakcie|w\s+czasie|na)\s+"
    r"(?:\w+\s+)?(?:ćwicze\w*|szkoleni\w*|test\w*|prób\w*)|"
    r"(?:który|która|które|którego)\s+(?:był\w*|była|było|były)\s+(?:\w+\s+)?testowan\w*|"
    r"(?:that|which)\s+(?:was|were|had\s+been)\s+(?:being\s+)?(?:tested|used\s+(?:in|during|for)"
    r"\s+(?:\w+\s+)?(?:exercises?|drills?|training|tests?|manoeuvres|maneuvers))|"
    r"(?:used|operated|flown)\s+(?:in|during|for)\s+(?:\w+\s+)?(?:exercises|drills|training|"
    r"tests|manoeuvres|maneuvers)|"
    r"(?:folosit\w*|utilizat\w*)\s+(?:în|la|pentru)\s+(?:\w+\s+)?(?:exerci[țţ]i\w*|"
    r"antrenament\w*|test\w*)|"
    r"(?:utilisé\w*|employé\w*)\s+(?:lors\s+d['’]|pendant\s+(?:les?\s+|des\s+)?|pour\s+(?:les?\s+|des\s+)?)"
    r"(?:\w+\s+)?(?:exercices?|essais?|entraînements?|manœuvres)|"
    r"(?:bei|während|für)\s+(?:einer|einem|der|den|des)?\s*(?:\w+\s+)?(?:Übung\w*|Manöver\w*|"
    r"Test\w*)\s+(?:eingesetzt|genutzt|verwendet)|"
    # Los drones eran suyos: los propios, los de la policía o los del ejército que los vuela.
    r"(?:own|egne|egna|eigene\w*|propios|propias|własn\w*|proprii|propres|propri)\s+drone?\w*|"
    r"drone?s?\s+(?:propios|propias|własn\w*|proprii|propres|propri)|"
    r"(?:were|was)\s+(?:our|the\s+police['’]?s?|police)\s+(?:own\s+)?drones?|"
    r"(?:belonged|belonging|belongs)\s+to\s+(?:the\s+)?(?:police|politi\w*|polizei)|"
    # Un permiso: autorizado, con permiso. La negación se mira aparte (`_PERMISO_NEGADO`).
    r"(?:had|has|with|held|obtained|holding)\s+(?:a\s+|the\s+|all\s+)?(?:\w+\s+)?"
    r"(?:permit|permission|authori[sz]ation|approval|clearance)|"
    r"(?:was|were|been|is|are)\s+(?:\w+\s+)?(?:authori[sz]ed|approved|permitted)\s+"
    r"(?:to\s+fly|flights?|drones?|operations?)|"
    r"(?:hadde|havde|hade|har|hatte|mit|med)\s+(?:\w+\s+)?(?:tillatelse|tilladelse|tillstånd|"
    r"genehmigung|erlaubnis)|"
    r"(?:contaba|tenía|con)\s+(?:\w+\s+)?(?:permiso|autorización)|"
    r"(?:avea|cu)\s+(?:\w+\s+)?(?:autoriza[țţ]ie|aviz|permis)|"
    r"(?:miał\w*|posiadał\w*|z)\s+(?:\w+\s+)?(?:zgod\w*|zezwoleni\w*|pozwoleni\w*))",
    re.IGNORECASE,
)
# Lo negado no es propio ni autorizado: «no es un dron de pruebas», «without permission», «nie
# miał zgody», «not our drones», «fără autorizație», «uten tillatelse».
_PROPIO_NEGADO = re.compile(
    r"(?<!\w)(?:no|not|n['’]t|never|without|sin|sans|senza|ohne|kein\w*|nicht|niet|geen|"
    r"ikke|inte|ingen|uten|utan|uden|nie|bez|fără|fara|nu|nici|nem|ei)\W+(?:\w+\W+){0,3}$",
    re.IGNORECASE,
)


_NEGACION_DENTRO = re.compile(
    r"(?<!\w)(?:no|not|any|without|sin|kein\w*|ingen|ikke|inte|nie|fără|fara|nici)(?!\w)",
    re.IGNORECASE,
)


def drones_propios(frase: str) -> bool:
    """La frase dice que los drones eran propios o estaban autorizados: un entrenamiento, unas
    pruebas, los de la policía o del ejército que los vuela, un permiso. Lo negado no cuenta."""
    for propio in _PROPIOS.finditer(frase or ""):
        antes = frase[max(0, propio.start() - 40) : propio.start()]
        if not _PROPIO_NEGADO.search(antes) and not _NEGACION_DENTRO.search(propio.group(0)):
            return True
    return False


def propios_de(fuente: Documento) -> bool:
    """La frase de la fuente, o su traducción inglesa, dice que los drones eran propios o
    estaban autorizados (`drones_propios`)."""
    if drones_propios(str(fuente.get("frase_origen") or "")):
        return True
    traducida = traduccion_inglesa(fuente) if en_otra_lengua(fuente) else None
    return traducida is not None and drones_propios(traducida)


# --- La frase en otra lengua: con su traducción ----------------------------------------------
#
# Las listas de avisos, sospechas y respuestas no pueden cubrir todas las lenguas que entran en el
# observatorio. EODI-2026-00821 (RAF Lakenheath) volvió a «dron confirmado» el 28/11/2026 con
# una frase griega de inewsgr.com, «καταγράφηκαν αναφορές για μη εξουσιοδοτημένη δραστηριότητα
# drones» («se registraron avisos de actividad no autorizada de drones»): «αναφορές» no estaba en
# la lista de avisos y, además, entre el aviso y el dron había cuatro palabras. Su traducción
# inglesa, guardada desde la primera publicación, decía «reports of unauthorised drone activity
# were recorded», que la regla ya no aceptaba en inglés. Desde entonces la frase en otra lengua
# confirma el dron solo si su traducción inglesa (la de la tabla traducciones, la misma que
# enseña la web) también lo afirma sin reserva; sin traducción todavía, espera a tenerla (el
# control de las fichas la pide y vuelve a decidir: recogida/control_fichas.py).

# Las traducciones guardadas por la huella de su texto, que fija el almacén al abrirse
# (almacen/base.Almacen), como las fusiones de proceso/decidir.fijar_fusiones.
_TRADUCCIONES: Callable[[], dict[str, Documento]] = dict


def fijar_traducciones(traducciones: Callable[[], dict[str, Documento]]) -> None:
    """El almacén abierto da sus traducciones vigentes (una función: las lee al pedirlas)."""
    global _TRADUCCIONES
    _TRADUCCIONES = traducciones


def huella_texto(texto: str) -> str:
    """La clave de una cita en la tabla traducciones (la de exportacion/citas.huella_texto)."""
    return hashlib.sha256(" ".join(texto.split()).encode("utf-8")).hexdigest()


def en_otra_lengua(fuente: Documento) -> bool:
    """La frase de la fuente no está en inglés (lo dice su idioma; sin idioma, como antes)."""
    idioma = str(fuente.get("idioma") or "").strip().lower()
    return bool(idioma) and idioma != "en"


def traduccion_inglesa(fuente: Documento) -> str | None:
    """La traducción inglesa de la frase de la fuente: la publicada junto a ella o la guardada en
    la tabla traducciones; None si aún no la hay."""
    publicada = fuente.get("traduccion")
    if isinstance(publicada, dict) and str(publicada.get("en") or "").strip():
        return str(publicada["en"])
    frase = str(fuente.get("frase_origen") or "")
    if not frase.strip():
        return None
    guardada = _TRADUCCIONES().get(huella_texto(frase)) or {}
    return str(guardada["en"]) if str(guardada.get("en") or "").strip() else None


# En la traducción, el dron sin identificar sigue siendo un dron («as a result of the observation
# of an unidentified drone», la traducción de «ca urmare a observării unei drone neidentificate»
# del IGSU, EODI-2026-01000): `dron_sin_identificar`, igual que en la frase original.
# Ni lo posible que es otra cosa: «It has not yet been possible to determine who it belonged to»
# (la traducción de lo que dijo la policía lituana en EODI-2025-00034): posible es averiguar de
# quién era el dron, no el dron.
_POSIBLE_HACER = re.compile(r"^\s+(?:to|for\s+\w+\s+to)\s", re.IGNORECASE)


def reserva_en_ingles(texto: str) -> bool:
    """La traducción inglesa deja el dron con reserva: lo deja abierto («possible», «suspected»,
    «not confirmed»), o lo nombra solo como aviso, sospecha, respuesta, amenaza o capacidad
    (`drones_afirmados`). Que la traducción no nombre el dron con una palabra que la regla conozca
    («unmanned aerial vehicles»), o lo niegue («not a Russian drone, but a training machine»,
    EODI-2026-00648), no es una reserva: eso lo decide la frase original."""
    for duda in ABIERTO.finditer(texto):
        if dron_sin_identificar(texto, duda):
            continue
        despues = texto[duda.end() : duda.end() + 40]
        if _POSIBLE_HACER.match(despues):
            continue
        if not any(r.search(despues) for r in (_INFRACCION, _AUTOR, _PROCEDENCIA)):
            return True
    limpia = _DRON_NEGADO.sub(" ", texto)
    return habla_de_drones(limpia) and not drones_afirmados(texto)


def espera_traduccion(fuente: Documento) -> bool:
    """Una frase en otra lengua que afirmaría el dron y aún no tiene traducción inglesa."""
    return (
        en_otra_lengua(fuente)
        and atribuye_dron(str(fuente.get("frase_origen") or ""))
        and traduccion_inglesa(fuente) is None
    )


def afirma_el_dron(fuente: Documento) -> bool:
    """La frase de la fuente atribuye lo que pasó a un dron (`atribuye_dron`) en cualquier lengua:
    la original lo afirma y, si no está en inglés, también su traducción inglesa
    (`reserva_en_ingles`). Avisos, sospechas, respuestas, lo posible y lo que cuenta la prensa
    no confirman un dron en ninguna lengua."""
    if not atribuye_dron(str(fuente.get("frase_origen") or "")):
        return False
    if not en_otra_lengua(fuente):
        return True
    traducida = traduccion_inglesa(fuente)
    return traducida is not None and not reserva_en_ingles(traducida)


def confirma_dron(declaracion: dict[str, Any], contexto: str = "") -> bool:
    """Si la autoridad da por hecho el dron: su frase lo nombra sin negarlo (atribuye_dron) y
    afirma que hubo drones (drones), o confirma o atribuye el suceso (incidente, autoria) una
    autoridad competente. Una medida o una confirmación que no nombra el dron no lo atribuye.
    No si la frase o el `contexto` (la frase de la noticia que la cita) lo dejan abierto."""
    if abierto(str(declaracion.get("frase", "")), contexto):
        return False
    if not atribuye_dron(str(declaracion.get("frase", ""))):
        return False
    if declaracion["afirma"] == "drones":
        return True
    return (
        declaracion["afirma"] in _CON_DRONES
        and declaracion.get("categoria") in AUTORIDADES_DEL_DRON
    )


def afirmacion_presencia(fuente_id: str) -> Documento:
    """Quién confirma la presencia del dron: queda en el incidente y en su historial."""
    return {
        "campo": "presencia_dron",
        "valor": "confirmada",
        "fuente_id": fuente_id,
        "confianza_extraccion": CONFIANZA_REGLA,
    }


def confirmar_presencia(incidente: Documento, fuente_id: str, expresa: bool = False) -> bool:
    """Deja la presencia confirmada por esa fuente. False si ya lo estaba, o si estaba
    descartada y la declaración no afirma expresamente los drones."""
    actual = incidente.get("presencia_dron")
    if actual == "confirmada" or (actual == "descartada" and not expresa):
        return False
    incidente["presencia_dron"] = "confirmada"
    afirmacion = afirmacion_presencia(fuente_id)
    if afirmacion not in incidente.get("afirmaciones", []):
        incidente["afirmaciones"] = [*incidente.get("afirmaciones", []), afirmacion]
    return True


def fuente(declaracion: dict[str, Any], noticia: Documento, numero: int) -> Documento:
    resultado = copy.deepcopy(noticia)
    resultado.update({
        "id": f"{noticia['id']}-declaracion-{numero}",
        "medio": f"{declaracion['autoridad']} (declaración oficial citada en {noticia['medio']})",
        "fiabilidad": FIABILIDAD,
        "credibilidad": int(Credibilidad.CONFIRMADO),
        "frase_origen": declaracion["frase"],
        "replicas": 0,
        "campos_respaldados": ["estado", "presencia_dron"],
        "es_autoridad": True,
    })  # fmt: skip
    return resultado


def _transitar(incidente: Documento, destino: Estado, origen: Documento) -> None:
    if incidente["estado"]["actual"] == destino:
        return
    fuentes = {f["id"]: f for f in incidente["fuentes"]}
    # Un cambio que la máquina de estados no permite (revertir un desmentido de más
    # fiabilidad, atribuir sin confirmar) se deja sin hacer.
    with contextlib.suppress(TransicionNoPermitida):
        incidente["estado"] = transitar(
            incidente["estado"], destino, origen["fecha"], origen["id"], fuentes
        )


def habla_de_lo_suyo(declaracion: dict[str, Any], incidente: Documento) -> bool:
    """La autoridad que declara es del país del suceso (o no dice de cuál es), o gestiona la
    instalación afectada aunque sea de otro país (`negacion.gestiona`): la Marina de EE. UU. en
    Sigonella, la USAF en Lakenheath, la fuerza de la OTAN en Geilenkirchen. La de otro país que no
    gestiona nada no cambia el incidente."""
    pais = str(declaracion.get("pais") or "").strip().upper()
    if not pais or pais == incidente["lugar"]["pais"]:
        return True
    return negacion.gestiona(
        str(declaracion.get("autoridad") or ""), incidente, declaracion.get("categoria")
    )


def aplicar(
    incidente: Documento, declaraciones: Sequence[dict[str, Any]], enviadas: Sequence[str]
) -> Documento:
    """El incidente con las declaraciones como fuentes y sus cambios de estado y presencia."""
    resultado = copy.deepcopy(incidente)
    por_enlace = {f["enlace"]: f for f in resultado["fuentes"]}
    nuevas: list[tuple[dict[str, Any], Documento]] = []
    for numero, declaracion in enumerate(declaraciones, 1):
        noticia = por_enlace.get(enviadas[declaracion["fuente"] - 1])
        if noticia is None:
            continue
        if not habla_de_lo_suyo(declaracion, resultado):
            continue
        nuevas.append((declaracion, fuente(declaracion, noticia, numero)))
    return _aplicar_nuevas(resultado, nuevas, por_enlace)


def aplicar_fuentes(
    incidente: Documento, pares: Sequence[tuple[dict[str, Any], Documento]]
) -> Documento:
    """El incidente con declaraciones que llegan ya con su fuente (una página oficial leída
    directamente, recogida/declaraciones_oficiales.py): las mismas reglas que las declaraciones
    que encuentra el extractor en las noticias. Una fuente que el incidente ya tiene no se vuelve
    a aplicar, salvo una autoría que el incidente no lleva: al unir dos fichas, la que queda recibe
    las fuentes oficiales de la otra pero no su atribución (EODI-2026-00211, atribuida por la
    Presidencia de Rumanía, unida el 14 de octubre de 2026 en la EODI-2026-00187, que quedó
    «confirmada»). Una autoridad de otro país no cambia el incidente."""
    resultado = copy.deepcopy(incidente)
    por_enlace = {f["enlace"]: f for f in resultado["fuentes"]}
    tiene = {f["id"] for f in resultado["fuentes"]}
    sin_autoria = resultado["estado"]["actual"] != atribucion.ESTADO_ATRIBUIDO
    nuevas = [
        (declaracion, fuente) for declaracion, fuente in pares
        if (fuente["id"] not in tiene or (declaracion["afirma"] == "autoria" and sin_autoria))
        and habla_de_lo_suyo(declaracion, resultado)
    ]  # fmt: skip
    return _aplicar_nuevas(resultado, nuevas, por_enlace)


def _negacion_que_cede(
    incidente: Documento,
    declaracion: dict[str, Any],
    origen: Documento,
    categorias: dict[str, str],
) -> Documento | None:
    """El incidente con la negación anotada si la niega una autoridad que cede ante la
    competente que lo confirmó; None si la negación vale como desmentido."""
    if not competencia.cede(str(declaracion.get("autoridad", "")), declaracion.get("categoria")):
        return None
    prevalece = competencia.confirmacion_que_prevalece(incidente, categorias)
    if prevalece is None:
        return None
    return competencia.anotar_negacion(incidente, origen, prevalece)


def _aplicar_nuevas(
    resultado: Documento,
    nuevas: Sequence[tuple[dict[str, Any], Documento]],
    por_enlace: dict[str, Documento],
) -> Documento:
    # Quien no es una autoridad no cambia nada: ni entra como declaración.
    nuevas = [(d, o) for d, o in nuevas if not no_es_autoridad(str(d.get("autoridad", "")))]
    tiene = {f["id"] for f in resultado["fuentes"]}
    resultado["fuentes"] = [*resultado["fuentes"], *(f for _, f in nuevas if f["id"] not in tiene)]
    # Primero lo que confirma y después lo que desmiente o atribuye.
    orden = {"incidente": 0, "drones": 0, "sin_drones": 1, "niega_incidente": 2, "autoria": 3}
    # La categoría de cada declaración nueva, para saber cuál es competente (competencia.py).
    categorias = {origen["id"]: str(d.get("categoria") or "") for d, origen in nuevas}
    por_frase: list[Documento] = []
    for declaracion, origen in sorted(nuevas, key=lambda n: orden[n[0]["afirma"]]):
        afirma = declaracion["afirma"]
        if afirma in CONFIRMAN and reconoce(origen, resultado):
            # Solo si la frase reconoce el suceso: no si solo cuenta que la autoridad lo
            # investiga o que la avisaron (EODI-2026-00937).
            _transitar(resultado, Estado.CONFIRMADO, origen)
        contexto = str(por_enlace.get(origen["enlace"], {}).get("frase_origen", ""))
        if afirma == "drones" and confirma_dron(declaracion, contexto):
            # Lo afirma expresamente: vale aunque la ficha lo hubiera descartado.
            confirmar_presencia(resultado, origen["id"], expresa=True)
        elif confirma_dron(declaracion, contexto):
            por_frase.append(origen)
        # Desmentir o descartar: solo la autoridad competente (o quien gestiona la instalación)
        # y nunca con una frase provisional (proceso/negacion.py, EODI-2026-01089).
        sin_base = afirma in ("sin_drones", "niega_incidente") and negacion.por_que_no_vale(
            str(declaracion.get("frase", "")), str(declaracion.get("autoridad", "")),
            resultado, declaracion.get("categoria"),
        )  # fmt: skip
        if afirma == "sin_drones" and not sin_base:
            resultado["presencia_dron"] = "descartada"
            # Quién lo descarta queda en la ficha, como quién lo confirma: la regla
            # (decidir.decidir_presencia) lo lee de esta afirmación.
            descarta = {**afirmacion_presencia(origen["id"]), "valor": "descartada"}
            if descarta not in resultado.get("afirmaciones", []):
                resultado["afirmaciones"] = [*resultado.get("afirmaciones", []), descarta]
        elif afirma == "niega_incidente" and not niega(str(declaracion.get("frase", ""))):
            # No niega nada (solo el peligro, o la atribución): no es un desmentido.
            pass
        elif afirma == "niega_incidente" and (
            anotado := _negacion_que_cede(resultado, declaracion, origen, categorias)
        ):
            # Lo niega quien no es competente y lo confirmó quien sí: sigue confirmado, con la
            # negación en el historial.
            resultado = anotado
        elif sin_base:
            # Una frase provisional, o quien no es la autoridad competente: ni desmiente ni
            # descarta.
            pass
        elif afirma == "niega_incidente":
            _transitar(resultado, Estado.DESMENTIDO, origen)
            if resultado["estado"]["actual"] == Estado.DESMENTIDO:
                resultado["control"]["motivo_desmentido"] = (
                    f"{declaracion['autoridad']}: «{declaracion['frase']}»"
                )
        elif afirma == "autoria" and declaracion["categoria"] in atribucion.CATEGORIAS:
            actor = str(declaracion.get("autor", "")).strip()
            # Solo si la autoridad lo afirma con sus propias palabras, sin duda ni investigación,
            # y el autor no es quien declara (proceso/atribucion.py); si no, no hay atribución.
            decision = atribucion.evaluar(
                actor, str(declaracion.get("frase", "")), declaracion.get("autor_tipo"),
                declaracion.get("autor_pais"), literal=declaracion.get("cita_literal"),
                situacion=declaracion.get("autor_situacion"),
                declarantes=[str(declaracion["autoridad"])],
            )  # fmt: skip
            clase = decision.clase
            if clase is not None and resultado["estado"]["actual"] == Estado.CONFIRMADO:
                _transitar(resultado, Estado.ATRIBUIDO, origen)
            if clase is not None and resultado["estado"]["actual"] == Estado.ATRIBUIDO:
                resultado["atribucion"] = {
                    "actor": actor,
                    "autoridad": declaracion["autoridad"],
                    "fecha": origen["fecha"],
                    **clase,
                }
    # Lo que las autoridades dicen que investigan va a la ficha como investigación en curso,
    # sin cambiar el estado.
    if encontradas := atribucion.investigaciones(resultado):
        resultado["investigacion"] = encontradas
    # La frase que nombra drones confirma su presencia si nadie los descartó y el incidente no
    # está desmentido: una autoridad que dice que no pasó nada pesa más que la que lo cuenta.
    if resultado["estado"]["actual"] != Estado.DESMENTIDO:
        for origen in por_frase:
            if confirmar_presencia(resultado, origen["id"]):
                break
    return resultado
