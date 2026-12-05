# Laboratorio de ataques

Nueve demostraciones de errores criptográficos **reales y frecuentes**. Cada una
construye un sistema vulnerable de juguete dentro del propio proceso, lo ataca
usando solo lo que vería un atacante (nunca lee la clave) y explica la defensa.

```bash
criptolab ataque              # lista
criptolab ataque rsa          # una demostración
criptolab ataque todos        # las nueve (≈ 3 s)
```

| Id | Ataque | Debilidad | Defensa |
| --- | --- | --- | --- |
| `ecb` | Patrones y descifrado byte a byte | AES en modo ECB | AEAD con nonce único |
| `oraculo-relleno` | Oráculo de relleno | CBC sin autenticar + errores distintos | AEAD, o MAC verificado antes de descifrar |
| `cbc-volteo-bits` | Volteo de bits | Cifrar no es autenticar | AEAD |
| `reuso-nonce` | *Many-time pad* | Mismo nonce y clave en CTR | Nonce único por mensaje |
| `extension-longitud` | Extensión de longitud | MAC = SHA-256(secreto ‖ datos) | HMAC |
| `temporizacion` | Temporización | Comparación que sale al primer fallo | `hmac.compare_digest` |
| `mersenne` | Clonado de MT19937 | Tokens con `random` | `secrets` |
| `rsa` | Siete ataques a RSA | RSA de libro o mal parametrizado | OAEP/PSS, e = 65537, buenos primos |
| `hash-sin-sal` | Diccionario contra hashes | SHA-256 rápido y sin sal | Argon2id con sal |

---

## Uso ético y legal

Estas técnicas son de **doble uso**. Practícalas solo con este laboratorio, en
sistemas propios o con **autorización por escrito** (auditorías con alcance
definido, competiciones CTF). En España, el artículo 197 bis del Código Penal
castiga el acceso no autorizado a sistemas de información; la mayoría de países
tienen leyes equivalentes y muchos han ratificado el Convenio de Budapest sobre
ciberdelincuencia.

Si encuentras una vulnerabilidad en un sistema real, comunícala de forma
responsable a quien lo mantiene y dale tiempo para corregirla; muchas
organizaciones publican cómo hacerlo en `/.well-known/security.txt`
([RFC 9116](https://www.rfc-editor.org/rfc/rfc9116)).

---

### ECB (`ecb`)

**Debilidad.** En ECB cada bloque de 16 bytes se cifra por separado con la misma
clave: bloques iguales dan cifrados iguales.

**Ataque.** (1) Una imagen cifrada conserva su forma: la demo dibuja un candado
cifrado en ECB (se sigue viendo) y en CBC (ruido). (2) Si el atacante puede
anteponer datos a un secreto antes del cifrado, alinea cada byte desconocido al
final de un bloque y lo compara con un diccionario de 256 bloques: recupera el
secreto byte a byte, sin la clave (~128 consultas por byte).

**Casos reales.** La filtración de Adobe (2013) expuso contraseñas cifradas con
3DES-ECB: las iguales se veían iguales y las pistas hacían el resto. En 2020,
Citizen Lab descubrió que Zoom cifraba con AES-128 en modo ECB.

### Oráculo de relleno (`oraculo-relleno`)

**Debilidad.** Un servidor descifra AES-CBC sin autenticar y responde distinto
si el relleno PKCS#7 es incorrecto (otro error, otro código HTTP u otro tiempo).

**Ataque (Vaudenay, 2002).** Como `P[i] = D(C[i]) ⊕ C[i−1]`, el atacante
manipula `C[i−1]` hasta que el servidor acepta el relleno; entonces sabe que el
último byte descifrado vale `0x01` y despeja el valor intermedio. Repitiendo con
`02 02`, `03 03 03`… descifra cualquier mensaje con ≤ 256 consultas por byte.

**Casos reales.** ASP.NET (2010), POODLE contra SSL 3.0 (2014) y Lucky Thirteen
(2013, por tiempo) contra TLS. Es una de las razones por las que TLS 1.3 eliminó
los modos CBC.

### Volteo de bits en CBC (`cbc-volteo-bits`)

**Debilidad.** Un token cifrado pero no autenticado. El servicio «escapa» `;` y
`=` para que nadie inyecte `;admin=true;`.

**Ataque.** Cambiar un bit de `C[i−1]` cambia exactamente ese bit de `P[i]` (y
destroza el bloque `i−1`, que a menudo da igual). El atacante pide un token con
`_admin_true_` y convierte los `_` en `;` y `=` con un XOR sobre el bloque
anterior. **La confidencialidad no impide la manipulación.**

### Reutilización de nonce (`reuso-nonce`)

**Debilidad.** Varios mensajes cifrados con AES-CTR (o ChaCha20, o AES-GCM) con
la misma clave **y** el mismo nonce: `C1 ⊕ C2 = P1 ⊕ P2`.

**Ataque.** Con un texto claro conocido, el otro sale al instante. Sin conocer
nada, cada columna es un XOR de un solo byte que se resuelve eligiendo el valor
que hace que la columna «parezca español»: la demo recupera ~99 % de 25 refranes.
En AES-GCM, además, repetir nonce revela la clave de autenticación y permite
falsificar mensajes.

**Casos reales.** El proyecto VENONA descifró mensajes soviéticos porque se
reutilizaron libretas de un solo uso; WEP (2001) repetía su IV de 24 bits;
KRACK (2017) forzaba la reutilización de nonces en WPA2; en 2016 se encontraron
servidores TLS que repetían nonces de AES-GCM.

### Extensión de longitud (`extension-longitud`)

**Debilidad.** Un MAC casero `SHA-256(secreto ‖ mensaje)`. En SHA-256, SHA-1 o
MD5 (Merkle–Damgård) el resumen *es* el estado interno del hash.

**Ataque.** Partiendo del resumen, el atacante sigue hasheando y obtiene un MAC
válido para `secreto ‖ mensaje ‖ relleno ‖ "&rol=admin"` sin conocer el secreto
(solo su longitud, que prueba hasta acertar). La demo usa el SHA-256 escrito
desde cero de `edu/sha256.py`, que admite fijar el estado inicial. El mismo
ataque contra HMAC fracasa.

**Caso real.** La API de Flickr (2009).

### Temporización (`temporizacion`)

**Debilidad.** Comparar un token o un MAC con `==` o con un bucle que sale en el
primer byte distinto: cuanto más largo el prefijo correcto, más tarda.

**Ataque.** Midiendo muchas veces cada candidato (mediana), se adivina el token
byte a byte: 16 candidatos por posición en lugar de 16¹² combinaciones. Para que
la demo sea reproducible, el tiempo se **simula** (coste fijo + coste por byte +
ruido gaussiano); con medidas reales hacen falta más muestras, pero el principio
es el mismo y se ha explotado a través de la red (Crosby, Wallach y Riedi, 2009).

**Casos reales.** La consola Xbox 360 (2007) y la biblioteca Keyczar (2009)
comparaban HMAC sin tiempo constante.

### Mersenne Twister (`mersenne`)

**Debilidad.** Tokens de sesión o de restablecimiento de contraseña generados con
`random`, que usa MT19937: excelente para simulaciones, inútil para secretos.

**Ataque.** El estado son 624 palabras de 32 bits y cada salida es una palabra
«templada» con una función invertible. Tras observar 624 salidas consecutivas
se destemplan, se reconstruye el estado y se predicen **todas** las salidas
futuras, incluido el token de la víctima.

**Caso real.** Argyros y Kiayias (USENIX Security 2012) robaron cuentas de
aplicaciones PHP prediciendo los tokens de «he olvidado mi contraseña».

### RSA de libro (`rsa`)

Siete formas de romper RSA mal usado sin factorizar a lo bruto:

| # | Error | Ataque |
| --- | --- | --- |
| 1 | e = 3 sin relleno y mensaje corto | `mᵉ < n`: el cifrado es una potencia entera → raíz cúbica |
| 2 | El mismo mensaje a 3 destinatarios con e = 3 | Håstad: teorema chino del resto + raíz cúbica |
| 3 | Dos exponentes sobre el mismo módulo | Bézout: `m = c₁ᵃ · c₂ᵇ mod n` |
| 4 | Exponente privado pequeño (para descifrar más rápido) | Wiener: `d` aparece en la fracción continua de `e/n` si `d < n^¼/3` |
| 5 | Primos demasiado cercanos | Fermat: `n = a² − b²` |
| 6 | Dos claves comparten un primo | `mcd(n₁, n₂)` |
| 7 | Sin relleno: maleable | `c · 10ᵉ` se descifra como `10 · m` |

**Casos reales.** En 2012, Heninger et al. («Mining Your Ps and Qs») y Lenstra
et al. factorizaron miles de claves de Internet que compartían primos por falta
de entropía al generarlas. En 2022 se encontraron claves de impresoras
factorizables con el método de Fermat (CVE-2022-26320). El relleno PKCS#1 v1.5
tiene sus propios ataques (Bleichenbacher 1998, ROBOT 2017): usa OAEP para
cifrar y PSS para firmar, o mejor X25519/Ed25519.

### Hashes de contraseña sin sal (`hash-sin-sal`)

**Debilidad.** Contraseñas guardadas como `SHA-256(contraseña)`: rápido, sin sal
y sin coste de memoria.

**Ataque.** Dos usuarios con la misma contraseña tienen el mismo hash (se ve a
simple vista). Un diccionario de contraseñas comunes con reglas típicas
(mayúscula inicial, año al final) se prueba a millones de hashes por segundo
incluso en Python; una GPU va miles de veces más rápido. La demo compara el
coste con Argon2id: horas **por usuario** para el mismo diccionario, y hashes
distintos para la misma contraseña.

**Caso real.** LinkedIn (2012) guardaba las contraseñas con SHA-1 sin sal.

---

## Para seguir aprendiendo

* [Cryptopals](https://cryptopals.com): retos prácticos en los que se inspiran
  varias de estas demos.
* Dan Boneh y Victor Shoup, *A Graduate Course in Applied Cryptography* (libro
  libre en [toc.cryptobook.us](https://toc.cryptobook.us)).
* Jean-Philippe Aumasson, *Serious Cryptography* (No Starch Press).
