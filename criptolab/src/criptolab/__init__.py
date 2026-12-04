"""CriptoLab — laboratorio de criptografía y ciberseguridad aplicada.

El paquete tiene dos mitades con reglas opuestas:

* Herramientas (`crypto`, `passwords`, `otp`, `integrity`, `scanner`): solo
  usan primitivas auditadas de la biblioteca `cryptography` y están pensadas
  para usarse de verdad.
* Laboratorio (`classical`, `edu`, `attacks`): implementaciones desde cero y
  construcciones rotas A PROPÓSITO para entender por qué fallan. Nunca deben
  usarse para proteger nada.
"""

__version__ = "0.1.0"
