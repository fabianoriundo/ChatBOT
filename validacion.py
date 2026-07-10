"""Normalizacion y validacion de entradas del cliente.

Aislado de la interfaz para que sea verificable sin abrir una ventana.
"""

import re
import unicodedata

# Errores del original que este modulo corrige:
#
#  1. `"si" in texto` daba verdadero para "neceSIto", "caSI", "analiSIs", "viSItar".
#     Aqui se exige la palabra completa y se detecta la negacion explicita primero.
#  2. `telefono.isdigit()` aceptaba digitos arabigo-indicos ("٩٩٩٩٩٩٩٩٩") y
#     rechazaba numeros legitimos como "+51 987 654 321".
#  3. Los nombres se guardaban crudos y openpyxl los interpretaba como formulas.

_AFIRMATIVO = re.compile(
    r"\b(si|sí|claro|correcto|afirmativo|ok|okey|dale|dalee|dele|dime|dime más|"
    r"por supuesto|dsps|dps|dale pues|yes|dale nomas)\b",
    re.IGNORECASE,
)

_NEGATIVO = re.compile(
    r"\b(no|nop|nel|negativo|todavia no|todavía no|aun no|aún no|ahora no|"
    r"despues|después|luego|nunca|cancelar|cancela|salir)\b",
    re.IGNORECASE,
)

_SOLO_DIGITOS_ASCII = re.compile(r"^\+?[0-9]{9,15}$")
_SEPARADORES_TELEFONO = re.compile(r"[\s\-().]")
_ESPACIOS = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class ErrorValidacion(ValueError):
    """La entrada del cliente no es utilizable; el mensaje es apto para mostrarse."""


def interpretar_confirmacion(texto: str) -> bool | None:
    """Devuelve True (si), False (no) o None (ambiguo, hay que repreguntar).

    La negacion gana sobre la afirmacion: "no, todavia no" es un no aunque
    contenga palabras que podrian leerse como aceptacion.
    """
    if not texto:
        return None
    if _NEGATIVO.search(texto):
        return False
    if _AFIRMATIVO.search(texto):
        return True
    return None


def normalizar_nombre(bruto: str) -> str:
    """Colapsa espacios y valida longitud. Lanza ErrorValidacion si no sirve."""
    nombre = _ESPACIOS.sub(" ", _CONTROL.sub("", bruto or "")).strip()
    if len(nombre) < 2:
        raise ErrorValidacion("El nombre debe tener al menos 2 caracteres.")
    if len(nombre) > 120:
        raise ErrorValidacion("El nombre no puede superar los 120 caracteres.")
    if not any(c.isalpha() for c in nombre):
        raise ErrorValidacion("El nombre debe contener al menos una letra.")
    return nombre


def normalizar_telefono(bruto: str) -> str:
    """Acepta '+51 987 654 321', '987-654-321', '(01) 4567890'.

    Rechaza digitos no ASCII: unicodedata considera '٩' un digito y
    str.isdigit() devuelve True, pero Postgres y SUNAT no lo aceptan.
    """
    tel = _SEPARADORES_TELEFONO.sub("", (bruto or "").strip())

    for caracter in tel:
        if caracter != "+" and not caracter.isascii():
            nombre_unicode = unicodedata.name(caracter, "caracter desconocido")
            raise ErrorValidacion(
                f"El telefono contiene un caracter no valido ({nombre_unicode}).\n"
                "Use unicamente digitos del 0 al 9."
            )

    if not _SOLO_DIGITOS_ASCII.match(tel):
        raise ErrorValidacion(
            "El telefono debe tener entre 9 y 15 digitos.\n"
            "Ejemplos validos: 987654321, +51 987 654 321"
        )
    return tel


def sanear_para_excel(valor: object) -> object:
    """Neutraliza inyeccion de formulas en hojas de calculo (OWASP CSV Injection).

    openpyxl marca como formula cualquier celda de texto que empiece con '=',
    y Excel tambien evalua las que empiezan con '+', '-' o '@'. El nombre del
    cliente es texto no confiable, asi que se le antepone un apostrofe.
    """
    if not isinstance(valor, str):
        return valor
    if valor[:1] in ("=", "+", "-", "@") or valor[:1] in ("\t", "\r", "\n"):
        return "'" + valor
    return valor
