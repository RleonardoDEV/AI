"""Laboratorio de ataques criptográficos (con fines exclusivamente educativos).

Cada módulo contiene tres piezas:

1. un sistema VULNERABLE de juguete (el "oráculo"), construido a propósito
   con un error real y frecuente;
2. el ATAQUE, que solo usa lo que un atacante vería (nunca lee la clave);
3. una `demo()` que lo narra paso a paso y explica la defensa correcta.

Todos los ataques se ejecutan contra objetos locales creados en el propio
proceso. No hay red ni objetivos externos: usar estas técnicas contra
sistemas ajenos sin autorización es ilegal.
"""
