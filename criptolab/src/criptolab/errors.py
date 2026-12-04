"""Jerarquía de excepciones.

Regla de diseño: los errores de descifrado NUNCA distinguen entre "clave
incorrecta" y "datos manipulados". Diferenciarlos convierte al programa en un
oráculo que filtra información a un atacante (ver attacks/padding_oracle.py).
"""

from __future__ import annotations


class CriptoLabError(Exception):
    """Base de todos los errores del paquete."""


class FormatError(CriptoLabError):
    """El archivo o la cadena no tienen el formato esperado o no está soportado."""


class ParameterError(CriptoLabError):
    """Parámetros fuera de los límites admitidos (p. ej. un KDF absurdamente caro)."""


class DecryptionError(CriptoLabError):
    """Fallo de autenticación: clave o contraseña incorrecta, o datos manipulados."""


class KeyFileError(CriptoLabError):
    """No se pudo cargar o guardar una clave."""


class SignatureError(CriptoLabError):
    """La firma no es válida para estos datos y esta clave."""


class AttackError(CriptoLabError):
    """Un ataque del laboratorio no pudo completarse."""
