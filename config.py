"""Configuración del buscador, basada en el perfil de Sofía. Todo lo ajustable está aquí.

Los patrones son expresiones regulares sobre texto en minúsculas y SIN tildes.
"""

# ============================================================== Qué buscar
TERMINOS_A = [
    "desarrollador",
    "programador",
    "analista de sistemas",
    "QA",
    "tester",
    "analista de datos",
    "automatizacion",
    "backend",
    "analista de pruebas",
    "soporte tecnico",
    "analista de soporte",
]
# Nota: "BPMN UML" (0 resultados en todas las zonas) se reemplazó por "BPMN";
# los términos con "junior" + varias palabras técnicas no devuelven nada en Indeed.
TERMINOS_B = [
    "analista",
    "analista de procesos",
    "analista funcional",
    "business analyst",
    "analista de negocio",
]
# Fuentes. Indeed busca con todos los términos; Google y Glassdoor con la lista
# corta (TERMINOS_SECUNDARIOS) para limitar peticiones y riesgo de bloqueo.
# Glassdoor: JobSpy no tiene dominio para Chile, así que se consulta glassdoor.com
# con la ubicación escrita ("Santiago, Chile"). Es un rodeo: ver probar_fuentes.py.
# Google está desactivado: JobSpy recibe "Google returned no job data" (probado 2026-10-10).
# Para reintentarlo, agrégalo a la lista: SITIOS = ["indeed", "glassdoor", "google"]
SITIOS = ["indeed", "glassdoor", "getonboard", "himalayas", "bne", "trabajando", "chiletrabajos", "chumi", "laborum", "linkedin", "weworkremotely", "arbeitnow"]   # jooble, jobicy, remotefirstjobs: fuera (no traen ofertas útiles)

# ---- Fuentes con riesgo aceptado (auditoría C1 + A1). Decisión explícita de Sofia, 2026-11-12: AMBAS QUEDAN ACTIVAS.
# Para apagar una fuente, pon su flag en False: deja de consultarse en la búsqueda y de leerse desde un enlace pegado, y
# la página la muestra «en pausa por decisión». Alternativa segura: abrir el aviso y pegar su texto a mano (pestaña
# «Sin texto»). Detalle y fecha de revisión en PRODUCT.md, «Decisiones de riesgo aceptado».
# LinkedIn: su robots.txt dice "Disallow: /" y aun así se consulta (listado y detalle de cada oferta).
# Riesgo que acepta quien lo deja en True: bloqueo de la IP o de la cuenta de LinkedIn. Responsable: Sofia (2026-11-12).
LINKEDIN_PESE_A_ROBOTS = True
# Chumi: su robots.txt lo permite, pero sus Condiciones de Uso (punto 2) no.
# Riesgo que acepta quien lo deja en True: infracción de esas condiciones. Responsable: Sofia (2026-11-12).
CHUMI_PESE_A_TOS = True

# himalayas / jobicy: APIs públicas de empleo remoto (ver himalayas.py y jobicy.py). Traen el listado reciente en una
# sola solicitud por corrida; el clasificador filtra por rol. Atribución: enlace a la fuente y postulación a la oferta.
# chumi y laborum: verificados contra el sitio real el 2026-10-20 (ver chumi.py y laborum.py; Laborum usa Playwright).
# Computrabajo, Buscojobs y Empleos Públicos rechazan (403) a la app aunque vaya en un navegador real: se buscan a
# mano desde la página (ver NOTAS.md, 20-10).
# getonboard: API oficial (ver getonboard.py). bne / trabajando / chiletrabajos: portales chilenos leídos sin JobSpy
# (módulos bne.py, trabajando.py, chiletrabajos.py), con las mismas reglas de la app "Busca Empleo": robots.txt,
# pausa de 3 a 5 s, y detención del sitio ante 401/403/429 o CAPTCHA (nunca se esquiva).
TERMINOS_SECUNDARIOS = [
    "analista funcional", "QA", "tester", "business analyst", "analista de sistemas",
    "desarrollador python", "desarrollador backend", "analista de procesos",
    "datos maestros", "analista de datos junior", "analista de datos jr",
    "informático junior", "informático jr",
    "data engineer junior", "data engineer jr", "analista BI junior", "analista BI jr",
    "devops junior", "devops jr",
    "analista de calidad", "analista de mejora",
    "analista de requerimientos junior", "analista de requerimientos jr",
    "soporte TI", "help desk",
    "automatizacion de procesos", "analista de pruebas", "soporte tecnico", "mesa de ayuda", "analista de negocio",
]

# Puestos que efectivamente devuelven resultados en LinkedIn, para reducir el tiempo de búsqueda.
# Orden aprobado: los cuatro primeros en esa secuencia, después los restantes en su orden relativo.
TERMINOS_LINKEDIN = [
    "analista de sistemas",
    "desarrollador",
    "QA",
    "analista funcional",
    "programador",
    "tester",
    "analista de datos",
    "analista de procesos",
    "automatizacion",
]

TERMINOS_GLASSDOOR = [
    "analista de sistemas", "QA", "analista de procesos", "automatizacion de procesos",
    "analista de mejora", "business analyst", "analista funcional", "devops jr",
    "desarrollador backend",
]
# ---- Explorar remotos (botón aparte): roles fuera de tu perfil TI que podrían calzar, SOLO remotos ----
# Indeed los busca como "<término> remoto" en Chile (Himalayas y Jobicy, con TERMINOS_EXPLORAR_EN). Las fuentes remotas
# de la búsqueda normal también alimentan esta lista: el clasificador reconoce estos roles venga de donde venga la oferta.
TERMINOS_EXPLORAR = []   # «Explorar remotos» retirado (2-11): vacío, el clasificador ya no asigna la categoría «explorar»
# Las mismas familias en inglés, para las APIs remotas que buscan por texto (Himalayas y Jobicy; sus robots.txt lo
# permiten). Remote First Jobs no: su robots.txt prohíbe /api/search-jobs.
EXPLORAR_APIS = ()
TERMINOS_EXPLORAR_EN = []
# (etiqueta, patrón en el TÍTULO, prioridad). Solo se miran si ninguna regla de tu perfil reconoce el cargo (o si un
# rol puente no junta sus señales). Pasan los mismos filtros (estafa, práctica, senior, experiencia, empresas) y
# además deben ser remotos; si no, se descartan.
ROLES_EXPLORAR = []   # «Explorar remotos» retirado (2-11)
EXPLORAR_TIPO = "E: Explorar"

NOMBRE_FUENTE = {"indeed": "Indeed", "google": "Google", "glassdoor": "Glassdoor", "getonboard": "Get on Board",
                 "himalayas": "Himalayas", "jobicy": "Jobicy", "remotefirstjobs": "Remote First Jobs", "bne": "BNE", "trabajando": "Trabajando", "chiletrabajos": "Chiletrabajos", "laborum": "Laborum",
                 "chumi": "Chumi", "linkedin": "LinkedIn", "jooble": "Jooble",
                 "weworkremotely": "We Work Remotely", "arbeitnow": "Arbeitnow"}
# Fuentes cuyo listado puede llegar SIN descripción. Sin texto no hay nada que revisar: ni experiencia, ni nivel, ni
# contrato, ni sueldo, ni señales. Esas ofertas van a "sin_descripcion" (las revisa Sofia abriendo el aviso), nunca se
# muestran como si hubieran pasado los filtros. LinkedIn: el detalle se pide solo con
# LINKEDIN_PESE_A_ROBOTS en True (arriba); si no llega, la oferta queda aquí. Glassdoor sí lo trae desde el 21-10
# (fetch_description), pero sigue aquí por las ofertas guardadas antes de ese cambio.
FUENTES_SIN_TEXTO = ("linkedin", "glassdoor", "jooble")
AVISO_SIN_TEXTO = "⚠ la descripción del aviso no llegó a la app: experiencia y nivel sin verificar"
EXPERIENCIA_SIN_VERIFICAR = "Sin verificar"

# ---- Portales chilenos (términos validados por la app anterior; sin tildes porque van en la URL) ----
# BNE: "ocupacion:7643" = grupo TI "Desarrolladores y analistas de sistemas". Palabras de menos de 3 letras dan 0 ("qa").
TERMINOS_BNE = ["ocupacion:7643", "analista funcional", "analista de procesos", "tester", "testing",
                "calidad de software", "automatizacion de pruebas",
                "control de gestion", "analista de operaciones", "datos maestros", "mejora continua",
                "informatico junior", "automatizacion", "soporte tecnico", "analista de pruebas"]
# Trabajando: solo existen las páginas /trabajo-<término> que el sitio tiene; si no, 404 (se recuerda 30 días).
TERMINOS_TRABAJANDO = ["analista-funcional", "analista-qa", "analista-programador",
                       "desarrollador-backend", "programador", "devops", "informatico",
                       "soporte-tecnico", "automatizacion"]   # 2-11: 200; 16-11: soporte-tecnico y automatizacion 200, analista-de-pruebas 404 (no se agrega)
TERMINOS_CHILETRABAJOS = ["analista funcional", "analista de procesos", "analista qa", "tester",
                          "analista programador", "desarrollador junior", "desarrollador jr", "analista de datos",
                          "analista de reporteria", "control de gestion", "analista de operaciones", "datos maestros",
                          "informatico junior", "informatico jr",
                          "automatizacion", "soporte tecnico", "analista de pruebas"]
# Laborum: cada término abre un navegador sin ventana (~5 s) y trae los 20 más relevantes; van a la URL como slug
# (laborum.url_busqueda). Lista corta a propósito.
TERMINOS_LABORUM = ["analista funcional", "analista de procesos", "analista qa", "tester", "analista de sistemas",
                    "desarrollador python", "desarrollador backend", "desarrollador junior", "analista de datos",
                    "analista bi", "control de gestion", "datos maestros", "informatico junior",
                    "automatizacion", "soporte tecnico", "analista de pruebas"]
# Chumi: no tiene búsqueda en HTML; se leen las primeras páginas de su listado general (/trabajos?page=N, ~25 cada una)
# y el clasificador filtra como siempre.
TERMINOS_CHUMI = ["página 1", "página 2", "página 3"]
# Los listados de estos portales vienen recortados: el detalle de cada aviso se abre SOLO para ofertas nuevas que
# podrían servir (las más recientes primero), con este tope por corrida. Las que no alcanzan no se guardan: quedan
# para la próxima corrida.
MAX_DETALLES = {"bne": 5, "trabajando": 5, "chiletrabajos": 10, "chumi": 10, "laborum": 0}   # Laborum no abre detalles
DIAS_RECORDAR_404 = 30
ERRORES_SEGUIDOS_PARA_ABORTAR = 3
# Fuentes que no son Indeed no traen código de región fiable: la ubicación debe
# mencionar Chile o una de nuestras zonas, si no se descarta.
CUES_CHILE = r"chile|\bcl\b|metropolitana|valparaiso|vina del mar|\brm\b|\bvs\b"

# Viña del Mar cubre la Región de Valparaíso por el radio de búsqueda de Indeed
# (supuesto: si ves que faltan ofertas de Valparaíso, agrégalo aquí).
UBICACIONES = ["Santiago, Chile"]   # Viña del Mar fuera (3-11): casi siempre vacía, pedido de Sofía
INCLUIR_REMOTO = True
REGIONES_VALIDAS = {"RM", "VS"}   # presencial/híbrido solo en estas regiones

RESULTADOS_POR_BUSQUEDA = 30
# Tope de ofertas que UNA corrida guarda (B2). Medido en las 10 corridas del volumen de este PC (13-11-2026): una corrida
# normal ENCUENTRA entre 275 y 631 ofertas (y guarda todas; solo 0-13 son «relevantes nuevas»). 300, el punto de partida
# sugerido, recortaría corridas normales. 1000 queda ~60% sobre la más grande observada: no se nota en el uso diario y
# frena la avalancha de una ventana ampliada (DIAS_MAXIMOS = 14 tras días sin buscar). Al llegar al tope se deja de
# guardar, se avisa en la página y en el log, y lo que falta queda para la próxima búsqueda. 0 = sin tope.
MAX_OFERTAS_POR_CORRIDA = 1000
# LinkedIn pide el detalle de cada oferta (una petición extra por oferta): con 30 por consulta una corrida tardó 30 min
# (961 ofertas en 45 consultas, 2-11). Con 10 se mantiene el detalle y baja el tiempo (ver NOTAS.md, 03-11).
RESULTADOS_LINKEDIN = 10
# Fuentes que no amplían su ventana cuando pasan días sin buscar (ver buscar.ventanas_efectivas)
SIN_AMPLIAR_VENTANA = ("linkedin",)
# Fuentes que solo buscan en estas ubicaciones (en vez de todas las de la página). Glassdoor: en la corrida de 03-11
# casi 4 de cada 5 consultas volvieron vacías en Viña y Remoto, y cada una espera 3-5 s (ver NOTAS.md, 03-11).
UBICACIONES_SOLO = {"glassdoor": ["Santiago, Chile"]}
PAUSA_ENTRE_BUSQUEDAS = 1.5       # segundos, para no gatillar bloqueos
# Pausa aleatoria (mínimo, máximo en segundos) entre consultas JobSpy de las fuentes que limitan más: LinkedIn
# respondió 429 el 19-10 con 1,5 s. Si igual responde 429, esa fuente se deja por el resto de la corrida.
PAUSA_JOBSPY = {"linkedin": (4.0, 6.0), "glassdoor": (3.0, 5.0)}
# Fuentes que se reparten a lo largo de la corrida, intercaladas con las demás (buscar._intercalar), en vez de
# pedir todas sus consultas seguidas: LinkedIn respondió 429 en las corridas 55-57.
DISTANCIAR = ("linkedin",)

# ---- Antigüedad: solo se recolectan ofertas recientes (las más antiguas no se guardan ni cuentan) ----
# Días hacia atrás por fuente: 1 = "hoy y ayer". Fuentes con hora (Get on Board, Trabajando, y el filtro de Indeed)
# usan un corte exacto de 24 h por día. BNE publica con desfase, por eso 3. Las ofertas sin fecha pasan siempre.
MAX_ANTIGUEDAD_DIAS = {"indeed": 1, "glassdoor": 1, "getonboard": 1, "himalayas": 1, "jobicy": 1, "remotefirstjobs": 2, "bne": 3, "trabajando": 1, "chiletrabajos": 1, "laborum": 1, "chumi": 1, "linkedin": 1, "jooble": 7, "weworkremotely": 2, "arbeitnow": 2}
# Si pasan días sin buscar, la ventana crece sola (días desde el fin de la última búsqueda + 1), hasta este tope.
DIAS_MAXIMOS = 14
ZONA_HORARIA = "America/Santiago"   # "hoy" se calcula en hora de Chile, no con la hora del equipo o contenedor
# Trabajando entrega la hora sin zona (se supone hora de Chile): margen extra por si fuera UTC (Chile es UTC-3/-4).
MARGEN_HORAS_SIN_ZONA = {"trabajando": 4}

import os
# fuera de OneDrive: la nube sincroniza el .db y puede corromper un SQLite abierto. En Docker: /datos/ofertas.db (volumen)
DB_PATH = os.environ.get("JT_DB") or os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "job-tracker", "ofertas.db")
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
# carpeta de respaldos (en Docker: /respaldos, montada desde el equipo; "" = respaldo desactivado)
RESPALDOS_DIR = os.environ.get("JT_RESPALDOS", "")
PUERTO = int(os.environ.get("JT_PUERTO", "8765"))
HOST = os.environ.get("JT_HOST", "127.0.0.1")        # en Docker: 0.0.0.0 dentro del contenedor (el puerto se publica solo en 127.0.0.1)
# Token de autenticación local (A3): si está vacío, servidor.py genera uno aleatorio al arrancar y lo deja en stderr.
JT_TOKEN = os.environ.get("JT_TOKEN", "")

# ============================================================== Exclusiones absolutas
EXCLUIR_EMPRESAS = ["accenture", "bairesdev", "baires dev"]
EXCLUIR_PRACTICA_TITULO = [r"practic", r"pasant", r"\bintern\b", r"estudiante",
                           r"memorista", r"alumno"]
EXCLUIR_PRACTICA_DESC = [r"practica profesional", r"practicante", r"memorista",
                         r"alumno regular", r"estudiante en practica"]
# "Trainee" solo entra si la descripción habla de egresados/titulados.

# ============================================================== Soporte TI / helpdesk (categoría propia)
# Es un cargo más ("S: Soporte TI", prioridad Baja) que pasa por los mismos filtros que el resto. Se puede ocultar
# desde la página (ajuste "soporte"): entonces se ve en "Fuera de perfil", como antes, sin reclasificar nada.
SOPORTE_TIPO = "S: Soporte TI"
SOPORTE_PRIORIDAD = "Baja"
SOPORTE_TITULO = [r"soporte", r"help ?desk", r"mesa de (ayuda|servicios?)",
                  r"service ?desk", r"\bnoc\b", r"nivel 1\b", r"\bn1\b", r"\bl1\b"]
SOPORTE_EXCEPCION = r"funcional|\bqa\b|tester|desarrollador|developer|programador|\bsap\b"   # "Soporte SAP": cargo SAP / ERP

# ============================================================== Ofertas sospechosas
SOSPECHOSA_DESC = {
    "pide un pago": r"pagar\w* (una |la |el |un )?(inscripcion|capacitacion|material|kit|uniforme|cuota)|(pago|cobro|costo|cuota) (de|por) (inscripcion|capacitacion|material|kit|uniforme|postulacion)|inversion inicial|deposito previo|transferencia previa",
    "pide datos bancarios": r"datos bancarios|numero de cuenta|clave bancaria",
    "contacto solo por WhatsApp": r"solo (por )?whatsapp|unicamente (por )?whatsapp|contactar? .{0,30}whatsapp",
}

# ============================================================== Tipo A: roles TI (se mira el TÍTULO)
ROLES_A_ALTA = [
    ("analista funcional", r"analista funcional|analista de requerimientos|analisis de requerimientos"),
    ("QA / testing", r"\b(qa|tester|testing|sdet)\b|analista de pruebas"),
    ("analista de sistemas / TI", r"analista de sistemas|analista (de )?ti\b|analista de plataformas|soluciones ti\b"),
    ("desarrollador junior / backend / Python",
     r"backend|back-end|back end|python|\bjunior\b.*(desarrollador|developer|programador)|(desarrollador|developer|programador).*\b(junior|jr)\b"),
]
ROLES_A_MEDIA = [
    ("desarrollo", r"desarrollador|developer|programador|full ?stack"),
    ("frontend", r"front-?end|react"),
    ("análisis + desarrollo", r"analista (programador|desarrollador)"),
    ("datos / BI", r"analista de datos|data analyst|business intelligence|\bbi\b|reporteria|analista de reportes|power ?bi"),
    # SAP con un cargo reconocible (en cualquier orden). Si el título dice "funcional" no aplica: sigue por
    # "analista funcional" (A, Alta) o "analista funcional ERP" (B, Alta), sin rebajarse a Media.
    ("SAP / ERP", r"^(?!.*funcional)(?=.*\bsap\b).*\b(analista|consultora?|soporte|especialista|administradora?)\b"),
    # analista de automatización que el propio título declara TI ("... y datos", "... TI", "digital", "software").
    # Sin esa palabra, "analista de automatización" es ambiguo (ver ROLES_AMBIGUOS): puede ser industrial o de planta.
    ("automatización TI / datos", r"analista (de )?automatizacion\b.*\b(datos|ti|digital|software)\b"),
]
ROLES_A_BAJA = [
    ("ciberseguridad / devops / sistemas",
     r"ciberseguridad|seguridad (informatica|de la informacion)|(ingeniero|analista|administrador|especialista|arquitecto)a? de redes|devops|\bsre\b|sysadmin|administrador de (sistemas|redes|servidores)|cloud"),
]
# Último recurso (solo si NINGUNA otra regla coincide): "informático/a junior" a secas -> A: TI, Baja. El tallo es
# "informatic" (sin tildes), así "información" no coincide. El nivel senior lo descarta el filtro de siempre (es_senior).
INFORMATICO_JUNIOR = ("informático junior", r"\binformatic\w*\b.*\b(junior|jr)\b|\b(junior|jr)\b.*\binformatic")

# Roles ambiguos: pueden ser TI o no. Son tipo A solo si la DESCRIPCIÓN tiene
# al menos CONTEXTO_MIN señales de TI; si no, se evalúan como tipo B.
ROLES_AMBIGUOS = [
    ("calidad", r"calidad|quality", "Alta"),
    ("procesos / business analyst", r"analista de procesos|business analyst|analista de negocio", "Alta"),
    ("infraestructura / redes", r"infraestructura|\bredes?\b", "Baja"),
    # "automatización" a secas puede ser industrial o logística: solo se acepta la forma TI
    # "analista (de) automatización" a secas también: solo es TI si la descripción trae señales TI (la de planta, no)
    ("automatización TI", r"\brpa\b|automatizacion de (procesos|pruebas)|test automation|automation (engineer|tester)|automatizador"
                          r"|analista (de )?automatizacion\b", "Media"),
]
CONTEXTO_MIN = 2
# Si el TÍTULO habla de atención al cliente o personas/RR.HH., el cargo no es TI aunque
# la descripción mencione Python o SQL ("Analista de Calidad, Gerencia SAC"). Solo se
# salva si el título trae una palabra claramente técnica.
NO_TI_TITULO = r"\bsac\b|servicio al cliente|atencion (al|de) cliente|experiencia (de|del) cliente|recursos humanos|\brrhh\b|gestion de personas|seleccion de personal|capital humano|talento"
# Si la DESCRIPCIÓN describe un oficio técnico no TI, el cargo no es TI aunque el título calce un rol A (p. ej.
# "Analista Funcional" de un técnico eléctrico). Solo oficios concretos: "tableros de control" de BI no cuenta.
NO_TI_DESC = (r"tecnico (electric|mecanic|en electricidad|de mantenimiento industrial)|electricista|mecanico (de|industrial)"
              r"|soldador|maquinaria pesada|instalaciones electricas|tableros? electric|montaje electromecanico")
TI_EN_TITULO = r"\bqa\b|tester|testing|software|desarrollador|programador|developer|python|\bsql\b|\bti\b|sistemas|\bdatos\b.*\b(bi|etl)\b"
CONTEXTO_TI = {
    "software": r"software", "bases de datos": r"bases? de datos",
    "Python": r"python", "SQL": r"\bsql\b", "API": r"\bapis?\b",
    "pruebas": r"pruebas (funcionales|de software|automatizadas|de regresion|unitarias)|casos de prueba",
    "testing/QA": r"testing|\bqa\b|selenium", "historias de usuario": r"historias de usuario",
    "desarrollo": r"desarrollo de (software|sistemas|aplicaciones)|programacion",
    "ágil": r"scrum|agil", "UML/BPMN": r"\buml\b|\bbpmn\b",
}

# ============================================================== Tipo B: roles puente
ROLES_B_ALTA = [
    ("analista de procesos", r"analista de procesos"),
    ("business analyst", r"business analyst|analista de negocio"),
    ("analista funcional ERP", r"funcional.*\b(erp|sap|softland|defontana|dynamics)\b|\b(erp|sap|softland|defontana|dynamics)\b.*funcional"),
    ("datos maestros", r"datos maestros|master data"),
]
ROLES_B_MEDIA = [
    ("ingeniero de procesos", r"ingeniero de procesos"),
    ("mejora continua / excelencia operacional", r"mejora continua|excelencia operacional"),
    ("datos / reportería / control de gestión", r"analista de reporteria|control de gestion|analista de datos|reporteria|analista de reportes|data analyst"),
    ("calidad de datos", r"calidad de datos"),
    ("usuario clave", r"usuario clave|key user"),
    ("implementación / onboarding", r"analista de implementacion|implementacion|onboarding"),
    ("operaciones / planificación", r"analista de operaciones|analista de planificacion|planificacion"),
    ("proyectos / PMO", r"asistente de proyectos|\bpmo\b|analista de proyectos"),
    ("calidad / control interno", r"analista de calidad|control interno|aseguramiento de calidad|analista de control"),
    ("documentación técnica", r"documentacion tecnica|redactor tecnico"),
]
B_EXCLUIR_TITULO = [r"\btecnic[oa]", r"mantenimiento", r"operari[oa]", r"bodega", r"call ?center", r"telemarketing", r"\bventas?\b", r"vendedor",
                    r"atencion (al|de) (publico|cliente)", r"digitador", r"digitacion",
                    r"cajer", r"promotor", r"ejecutivo (comercial|de (ventas|cobranza|atencion))"]
# «Explorar remotos»: las mismas exclusiones salvo "técnico/a" (un "redactor técnico" remoto sí se explora)
EXPLORAR_EXCLUIR_TITULO = [p for p in B_EXCLUIR_TITULO if "tecnic" not in p]
B_MIN_SENALES = 3
SENALES_B = {  # señal -> patrón (se busca en título + descripción)
    "datos": r"\bsql\b|excel (avanzado|intermedio)|tablas dinamicas|reporteria|reportes? (de gestion|gerenciales|ejecutivos)|\bkpis?\b|dashboard|power ?bi|tableau|bases? de datos|analisis de datos",
    "procesos": r"levantamiento de procesos|modelado de procesos|\bbpmn\b|\buml\b|documentacion de procesos|mapeo de procesos|diagramas? de (flujo|procesos)|(mejora|optimizacion) de procesos",
    "sistema": r"\berp\b|\bcrm\b|\bsap\b|softland|defontana|dynamics|oracle|salesforce|sistemas? de gestion",
    "usuarios": r"areas? usuarias?|usuarios? (clave|finales)|stakeholders|clientes internos|levantamiento de requerimientos|requerimientos (funcionales|de negocio|de usuarios?)",
    "control": r"calidad de datos|deteccion de errores|validacion de (datos|informacion)|auditoria|conciliacion|control de calidad|testing|pruebas (funcionales|uat|de aceptacion)",
}
APORTA = {  # qué habilidad de TI suma cada señal
    "datos": "SQL / Python", "procesos": "UML / BPMN / documentación funcional",
    "sistema": "ERP y APIs", "usuarios": "análisis de requerimientos", "control": "QA / testing",
}

# ============================================================== Nivel, contrato, sueldo
# Se DESCARTAN las ofertas de nivel semi senior o superior (título o descripción).
SENIORITY_TITULO = r"semi[ -]?senior|\bssr\b|\bsemi ?sr\b|\bsenior\b|\bsr\b|\blead\b|\blider\b|\bjefe\b|\bgerente\b|\barquitecto\b|\bmanager\b|\bsupervisor\b|\bcoordinador"
SENIORITY_DESC = r"(perfil|nivel|cargo|rol|posicion) (de )?(semi[ -]?)?senior|(semi[ -]?senior|senior) (developer|engineer|analyst|desarrollador|ingeniero|analista)"
EXPERIENCIA_DESCARTA_DESDE = 2    # si el mínimo exigido es este (o más), se descarta ("2 años", "2 a 4")
EXPERIENCIA_MAXIMA = 2            # si el rango supera este máximo, se descarta ("1 a 3", "3 años")
                                  # se mantienen "1 año", "0 a 2", "1 a 2" y sin experiencia
PLAZO_TITULO = [r"reemplazo", r"temporal", r"\d+ meses", r"pre y post natal",
                r"\btemporary\b", r"\d+ months?"]                      # avisos en inglés (Indeed los trae)
PLAZO_DESC = [r"plazo fijo", r"por obra", r"faena", r"temporada", r"contrato temporal",
              r"vacante temporal", r"pre y post natal|prenatal|postnatal",
              r"(proyecto|contrato|duracion)[^.]{0,25}\b\d+ meses", r"reemplazo de (licencia|vacaciones|permiso)",
              r"fixed[ -]term", r"(project|contract|duration|assignment)[^.]{0,25}\b\d+ months?",
              r"\b\d+[ -]months? (contract|project|assignment)"]
SUELDO_ALERTA = 800000
# Remoto: una mención suelta de "remoto" no basta (puede ser "monitoreo remoto").
REMOTO_EN_TITULO = r"remot[oa]|teletrabajo|home office"
REMOTO_FUERTE = r"100% ?remot\w*|full ?remot\w*|totalmente remot\w*|trabajo remoto|remoto 100|modalidad remot\w*|teletrabajo|home office|work from home|\bremote\b"            # nota en roles puente que parezcan superarlo

# Tecnologías tuyas que se muestran cuando aparecen en la oferta
STACK = {
    "Python": r"python", "SQL": r"\bsql\b|sql server|postgres|sqlite",
    "JavaScript/React": r"javascript|react", "Flask": r"flask", "APIs": r"\bapis?\b|\brest\b",
    "UML/BPMN": r"\buml\b|\bbpmn\b", "Git": r"\bgit\b|github", "Flutter": r"flutter|dart",
}
