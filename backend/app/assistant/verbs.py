"""De «Marta enviará» a «Enviar»: infinitivo de los verbos con que se reparte trabajo.

No es un conjugador general. Reconoce el presente, el subjuntivo y el futuro de un
centenar largo de verbos; con cualquier otro no toca nada, porque un título con el verbo
mal puesto es peor que la frase tal como se escribió.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from functools import lru_cache

from app.intelligence.rag.search import normalize

# «infinitivo» o «infinitivo/raíz», con la raíz que cambia: cerrar → cierr-.
_AR = """
    aclarar activar actualizar adaptar adelantar adjuntar ajustar ampliar analizar anotar
    aplazar aportar apoyar aprobar/aprueb apuntar arrancar arreglar auditar autorizar avisar
    ayudar buscar calcular cambiar cargar cerrar/cierr cobrar colaborar comenzar/comienz
    comparar completar comprar comprobar/comprueb comunicar concretar configurar confirmar
    consultar contactar contratar controlar convocar coordinar cotejar crear cuantificar
    cumplimentar depurar desactivar desarrollar descargar desplegar/despliegu detallar dibujar
    diseñar documentar ejecutar elaborar eliminar empezar/empiez encargar entregar entrevistar
    enviar escalar especificar estimar estudiar etiquetar evaluar explicar facilitar facturar
    finalizar firmar formar generar gestionar grabar habilitar implantar implementar informar
    iniciar inspeccionar instalar integrar lanzar levantar liderar limpiar llamar localizar
    mandar maquetar mejorar migrar modelar modificar monitorizar montar negociar notificar
    optimizar organizar pagar pasar planificar preguntar preparar presentar priorizar
    probar/prueb programar publicar realizar recabar reclamar recopilar recortar redactar
    reemplazar reforzar/refuerz registrar rellenar renovar/renuev reparar reportar reservar
    retirar revisar seleccionar solicitar solucionar supervisar terminar testear trabajar
    tramitar trasladar traspasar validar valorar verificar visitar
"""
_ER = """
    atender/atiend conocer establecer extender/extiend leer mover/muev ofrecer proteger recoger
    resolver/resuelv responder restablecer vender
"""
_IR = """
    abrir añadir asistir asumir compartir conseguir/consigu construir/construy convertir/conviert
    corregir/corrig cubrir cumplir decidir definir describir distribuir/distribuy dividir
    elegir/elig emitir escribir impartir incluir/incluy introducir medir/mid pedir/pid producir
    recibir reducir reescribir remitir resumir reunir seguir/sigu sugerir/sugier subir
    sustituir/sustituy traducir transferir/transfier transmitir unir
"""
# Los que no siguen la norma, con todas sus formas.
_IRREGULAR = {
    "hacer": "hago hace hacen hacemos haga hagan hare hara haran haremos",
    "rehacer": "rehace rehacen rehacemos rehaga rehagan rehara reharan reharemos",
    "poner": "pone ponen ponemos ponga pongan pondre pondra pondran pondremos",
    "proponer": "propone proponen proponemos proponga propongan propondra propondran propondremos",
    "exponer": "expone exponen exponga expongan expondra expondran",
    "obtener": "obtiene obtienen obtenemos obtenga obtengan obtendra obtendran obtendremos",
    "mantener": "mantiene mantienen mantenemos mantenga mantengan mantendra mantendran",
    "traer": "trae traen traemos traiga traigan traera traeran traeremos",
    "ver": "ve ven vemos vea vean vera veran veremos",
    "dar": "da dan damos den dara daran daremos",
}


def _soft(stem: str, ending: str) -> str:
    """La consonante final cambia de letra para sonar igual: organiz- + e → organice."""
    if ending[0] == "e":
        for old, new in (("c", "qu"), ("g", "gu"), ("z", "c")):
            if stem.endswith(old):
                return f"{stem[: -len(old)]}{new}{ending}"
    return stem + ending


def _forms(verb: str, changed: str | None) -> Iterator[str]:
    plain = normalize(verb)
    kind, stem = plain[-2:], plain[:-2]
    strong = changed or stem
    yield from (f"{plain}{ending}" for ending in ("e", "a", "an", "emos"))
    # «Despliegu-e» pero «despliega»: la u solo acompaña a la e.
    before_a = strong[:-1] if strong.endswith("gu") else strong
    if kind == "ar":
        yield from (f"{before_a}a", f"{before_a}an", f"{stem}amos")
        yield from (_soft(before_a, ending) for ending in ("e", "en"))
        return
    yield from (f"{strong}e", f"{strong}en", f"{stem}{'emos' if kind == 'er' else 'imos'}")
    if plain.endswith(("ecer", "ocer", "ucir")):
        before_a = f"{stem[:-1]}zc"
    elif strong.endswith("g") and plain.endswith(("ger", "gir")):
        before_a = f"{strong[:-1]}j"
    yield from (f"{before_a}a", f"{before_a}an")


@lru_cache(maxsize=1)
def _table() -> dict[str, str]:
    table = {f: verb for verb, forms in _IRREGULAR.items() for f in forms.split()}
    for item in (_AR + _ER + _IR).split():
        verb, _, changed = item.partition("/")
        table |= dict.fromkeys(_forms(verb, changed or None), verb)
    return table


@lru_cache(maxsize=1)
def infinitives() -> frozenset[str]:
    return frozenset(normalize(v) for v in _table().values())


# Futuros de verbos que no reparten trabajo: «estará», «habrá», «podrá».
_STATES = frozenset(["ser", "estar", "haber", "poder", "querer", "saber", "tener", "deber"])
_FUTURE = re.compile(r"(\w+[aeií]r)(?:é|á|án)")
_ODD_FUTURE = re.compile(r"(?:ha|po|que|sa|te|ca|va|sal|ven)(?:br|dr|rr)(?:é|á|án)", re.IGNORECASE)


def infinitive(word: str) -> str | None:
    """«Enviará» → «enviar». None si no se reconoce como una acción."""
    known = _table().get(normalize(word))
    if known is not None:
        return known
    # El futuro regular se forma sobre el infinitivo entero: basta con quitarle el final.
    future = _FUTURE.fullmatch(word.lower())
    if future is None or _ODD_FUTURE.fullmatch(word) or normalize(future[1]) in _STATES:
        return None
    return future[1]


def is_future(word: str) -> bool:
    return word.lower().endswith(("á", "án", "emos")) and infinitive(word) is not None
