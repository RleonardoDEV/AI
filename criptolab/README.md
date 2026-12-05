# CriptoLab

> Criptografía aplicada y laboratorio de ciberseguridad, en español.

CriptoLab reúne dos cosas en un mismo paquete de Python:

1. **Herramientas de uso real** construidas solo con primitivas auditadas
   (`cryptography`, `hashlib`, `secrets`): cifrado de archivos, firmas,
   contraseñas, TOTP, monitor de integridad y escáner de secretos.
2. **Un laboratorio para aprender** por qué la criptografía falla: cifrados
   clásicos y su criptoanálisis, SHA-256 y RSA escritos desde cero, y nueve
   ataques reales contra sistemas vulnerables simulados.

> **Aviso.** Es un proyecto educativo **sin auditoría externa**. Para proteger
> datos de valor usa herramientas maduras: [age](https://age-encryption.org)
> para cifrar archivos, un gestor de contraseñas, AIDE para la integridad o
> gitleaks para los secretos. Lo que CriptoLab protege y lo que no, en el
> [modelo de amenazas](docs/MODELO-DE-AMENAZAS.md).

## Instalación

Requiere Python 3.11 o posterior.

```bash
cd criptolab
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/criptolab --help
.venv/bin/python -m pytest -q      # 339 tests
```

## En cinco minutos

```bash
# Cifrar con contraseña (Argon2id + ChaCha20-Poly1305). Se pide sin eco, dos veces.
criptolab cifrar informe.pdf                       # → informe.pdf.clab
criptolab descifrar informe.pdf.clab               # → informe.pdf

# Cifrar para otra persona con su clave pública X25519
criptolab claves generar --tipo cifrado ana        # ana.key (privada) y ana.pub
criptolab claves huella ana.pub                    # compruébala con Ana por teléfono
criptolab cifrar informe.pdf --para ana.pub
criptolab descifrar informe.pdf.clab --identidad ana.key

# Firmar y verificar (Ed25519)
criptolab claves generar --tipo firma yo
criptolab firmar contrato.pdf --clave yo.key       # → contrato.pdf.firma
criptolab verificar contrato.pdf --clave yo.pub

# Contraseñas
criptolab contrasena frase                         # 7 palabras al azar, ~73 bits
criptolab contrasena evaluar                       # fortaleza + política NIST SP 800-63B-4
criptolab contrasena filtrada                      # Have I Been Pwned con k-anonimato

# Integridad de un directorio (detecta archivos modificados, añadidos o borrados)
criptolab integridad crear /var/www --firmar admin.key
criptolab integridad verificar /var/www --clave admin.pub

# Secretos filtrados en un repositorio (código de salida 1 si encuentra alguno)
criptolab escanear . --formato sarif -o secretos.sarif

# Laboratorio
criptolab clasico demo                             # cifra el Quijote con Vigenère y lo rompe
criptolab ataque todos                             # nueve ataques criptográficos reales
```

Las contraseñas **nunca** se pasan como argumentos (quedarían en el historial y
en `ps`): se piden sin eco o se leen de una variable de entorno con
`--contrasena-env VARIABLE`.

## Órdenes

| Orden | Qué hace |
| --- | --- |
| `claves generar` / `huella` | Pares X25519 (cifrado) o Ed25519 (firma); huella `SHA256:…` |
| `cifrar` / `descifrar` / `inspeccionar` | Contenedor `.clab`: contraseña o varios destinatarios, trozos autenticados, escritura atómica |
| `firmar` / `verificar` | Firma Ed25519 separada en un archivo `.firma` |
| `contrasena generar` / `frase` | Contraseñas aleatorias y frases de paso (lista de 1.366 palabras en español) |
| `contrasena evaluar` | Estimación de fortaleza por patrones (estilo zxcvbn) y política NIST SP 800-63B-4 |
| `contrasena filtrada` | Consulta a Have I Been Pwned enviando solo 20 bits del SHA-1 |
| `contrasena hash` / `verificar-hash` | Hash para almacenar contraseñas (Argon2id o scrypt, formato PHC) |
| `otp nuevo` / `codigo` / `verificar` | TOTP (RFC 6238) compatible con las apps de autenticación |
| `integridad crear` / `verificar` | Monitor de integridad con manifiesto firmado |
| `escanear` | 21 reglas de secretos; salida texto, JSON o SARIF; línea base |
| `clasico cifrar` / `descifrar` / `romper` / `demo` | César, Vigenère y afín con criptoanálisis (χ², índice de coincidencia, Kasiski) |
| `ataque` | Laboratorio de ataques ([catálogo](docs/ATAQUES.md)) |

Códigos de salida: **0** correcto · **1** la comprobación falló (firma no
válida, descifrado imposible, cambios, secretos, contraseña débil o filtrada) ·
**2** error de uso o de E/S · **130** interrumpido.

## Como biblioteca

```python
from pathlib import Path
from criptolab.crypto import container, keys
from criptolab.passwords import generator, hashing, strength

container.encrypt_file(Path("a.txt"), Path("a.txt.clab"), password=frase)
container.decrypt_file(Path("a.txt.clab"), Path("a.txt"), password=frase)

almacenado = hashing.hash_password(contrasena)          # "$argon2id$v=19$m=65536,t=3,p=4$…"
hashing.verify_password(contrasena, almacenado)         # True / False

informe = strength.estimate("P@ssw0rd2024")
print(informe.label, informe.crack_times[-1].display)   # débil · menos de un segundo

print(generator.generate_passphrase(words=7).value)
```

Las demostraciones también se pueden ejecutar desde Python:
`criptolab.attacks.registry.run("rsa").render()`.

## Estructura

```
src/criptolab/
├── crypto/        KDF (Argon2id/scrypt), STREAM, contenedor .clab, claves, firmas
├── passwords/     hash PHC, generador, estimador de fortaleza, Have I Been Pwned
├── otp.py         HOTP/TOTP (RFC 4226 y 6238)
├── integrity.py   monitor de integridad con manifiesto firmado
├── scanner/       reglas, motor e informes (texto, JSON, SARIF)
├── classical/     cifrados clásicos y criptoanálisis            ⚠ laboratorio
├── edu/           SHA-256, teoría de números y RSA desde cero   ⚠ laboratorio
├── attacks/       nueve ataques contra sistemas simulados       ⚠ laboratorio
└── cli.py         interfaz de línea de órdenes
```

## Decisiones de seguridad destacadas

* **Argon2id** con los parámetros de RFC 9106 (64 MiB, t = 3, p = 4), validados
  antes de derivar para que un archivo hostil no agote la memoria.
* **Cifrado de sobre** al estilo de age: clave de archivo aleatoria envuelta por
  contraseña o por X25519 + HKDF; cabecera autenticada con HMAC.
* **STREAM** con ChaCha20-Poly1305: detecta reordenación, truncado y extensión;
  la salida solo aparece en disco si todo es auténtico.
* **Errores indistinguibles**: «contraseña incorrecta o archivo manipulado», sin
  oráculos.
* **Claves privadas protegidas con Argon2id**: el PKCS#8 cifrado de
  `cryptography` usa PBKDF2 con solo 2.048 iteraciones ([D-09](docs/DISENO.md#d-09-claves-privadas-protegidas-con-argon2id-no-con-pkcs8-cifrado)).
* **Política de contraseñas NIST SP 800-63B-4**: longitud y lista de bloqueo,
  sin reglas de composición.

Todas las decisiones, con su porqué, en [DISENO.md](docs/DISENO.md).

## Documentación

| Documento | Contenido |
| --- | --- |
| [FORMATO.md](docs/FORMATO.md) | Especificación byte a byte de `.clab`, claves, firmas, manifiestos y hashes |
| [DISENO.md](docs/DISENO.md) | Decisiones de diseño (D-01 … D-19) |
| [MODELO-DE-AMENAZAS.md](docs/MODELO-DE-AMENAZAS.md) | Qué protege cada herramienta, frente a quién, y qué no |
| [ATAQUES.md](docs/ATAQUES.md) | Catálogo del laboratorio, casos reales y uso ético |

## Calidad

`ruff` (incluidas las reglas de seguridad de Bandit), `mypy --strict` y 339
tests en Python 3.11, 3.12 y 3.13: vectores oficiales (FIPS 180-4, RFC 4226,
RFC 6238), manipulación y truncado de archivos cifrados, parámetros hostiles,
todas las demos de ataques y la CLI completa. La CI también ejecuta el propio
escáner sobre el repositorio.

## Referencias

* NIST SP 800-63B-4, [Authenticators](https://pages.nist.gov/800-63-4/sp800-63b/authenticators/) y [Passwords](https://pages.nist.gov/800-63-4/sp800-63b/passwords/).
* [RFC 9106](https://datatracker.ietf.org/doc/html/rfc9106) (Argon2), [RFC 7914](https://datatracker.ietf.org/doc/html/rfc7914) (scrypt), [RFC 8439](https://datatracker.ietf.org/doc/html/rfc8439) (ChaCha20-Poly1305), [RFC 5869](https://datatracker.ietf.org/doc/html/rfc5869) (HKDF), [RFC 7748](https://datatracker.ietf.org/doc/html/rfc7748) (X25519), [RFC 8032](https://datatracker.ietf.org/doc/html/rfc8032) (Ed25519).
* [RFC 4226](https://datatracker.ietf.org/doc/html/rfc4226) (HOTP) y [RFC 6238](https://datatracker.ietf.org/doc/html/rfc6238) (TOTP).
* V. T. Hoang, R. Reyhanitabar, P. Rogaway y D. Vizár, *Online Authenticated-Encryption and its Nonce-Reuse Misuse-Resistance*, CRYPTO 2015 (construcción STREAM).
* [Especificación de age](https://age-encryption.org/v1), [formato de cadena PHC](https://github.com/P-H-C/phc-string-format), [SARIF 2.1.0](https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html).
* [API de rangos de Have I Been Pwned](https://haveibeenpwned.com/API/v3#PwnedPasswords).
