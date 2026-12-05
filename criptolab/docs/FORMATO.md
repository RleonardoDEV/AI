# Formatos de archivo de CriptoLab

Especificación de todo lo que CriptoLab escribe en disco. Todos los enteros son
**big-endian** sin signo. `‖` es concatenación. Las etiquetas de separación de
dominios son cadenas ASCII exactas, sin terminador salvo que se indique `\0`.

| Archivo | Formato | Sección |
| --- | --- | --- |
| `*.clab` | Contenedor cifrado, versión 1 | [1](#1-contenedor-cifrado-clab-v1) |
| `*.key` / `*.pub` | Claves X25519 y Ed25519 | [2](#2-claves) |
| `*.firma` | Firma Ed25519 separada | [3](#3-firmas-separadas-firma) |
| `*.integridad.json` | Manifiesto del monitor de integridad | [4](#4-manifiesto-de-integridad) |
| hash de contraseña | Cadena PHC | [5](#5-hashes-de-contraseña-phc) |
| línea base del escáner | JSON | [6](#6-línea-base-del-escáner) |

---

## 1. Contenedor cifrado `.clab` v1

### 1.1 Esquema de claves

Inspirado en el diseño de [age](https://age-encryption.org/v1), **sin ser
compatible** con él:

```
clave_archivo    = 32 bytes aleatorios (os.urandom), distintos en cada archivo
sal_contenido    = 16 bytes aleatorios
clave_contenido  = HKDF-SHA256(ikm = clave_archivo, sal = sal_contenido,
                               info = "criptolab/v1/contenido", L = 32)
clave_mac        = HKDF-SHA256(ikm = clave_archivo, sal = —,
                               info = "criptolab/v1/cabecera", L = 32)
MAC              = HMAC-SHA256(clave_mac, cabecera_sin_MAC)
```

La `clave_archivo` se **envuelve** en una o varias *estrofas*: una con
contraseña, o una por destinatario X25519. Así el contenido siempre se cifra con
256 bits de entropía real, un archivo puede tener varios destinatarios y nunca
se cifra directamente con la salida de una contraseña.

### 1.2 Cabecera

| Desplazamiento | Tamaño | Campo |
| ---: | ---: | --- |
| 0 | 4 | Firma mágica `CLAB` (`43 4C 41 42`) |
| 4 | 1 | Versión: `1` |
| 5 | 1 | Modo: `1` = contraseña, `2` = X25519 |
| 6 | 4 | Tamaño de trozo en bytes, `16 … 16 777 216` (por defecto 65 536) |
| 10 | 16 | `sal_contenido` |
| 26 | 1 | Número de estrofas *n* (modo 1: exactamente 1; modo 2: 1 … 255) |
| 27 | … | *n* estrofas |
| … | 32 | `MAC` |

**Estrofa de contraseña** (77 bytes con Argon2id, 74 con scrypt):

| Tamaño | Campo |
| ---: | --- |
| 1 | KDF: `1` = Argon2id, `2` = scrypt |
| 12 / 9 | Argon2id: memoria en KiB (4), iteraciones (4), carriles (4) · scrypt: log₂N (1), r (4), p (4) |
| 16 | Sal del KDF |
| 48 | `clave_archivo` envuelta (32 + etiqueta de 16) |

```
clave_envoltura = KDF(NFC(contraseña) en UTF-8, sal, parámetros)          → 32 bytes
envuelta        = ChaCha20-Poly1305(clave_envoltura, nonce = 0¹², aad = "criptolab/v1/contrasena",
                                    clave_archivo)
```

**Estrofa X25519** (80 bytes):

| Tamaño | Campo |
| ---: | --- |
| 32 | Clave pública efímera X25519 `E` (nueva en cada cifrado) |
| 48 | `clave_archivo` envuelta |

```
compartido      = X25519(efímera_privada, destinatario_público)
clave_envoltura = HKDF-SHA256(ikm = compartido, sal = E ‖ destinatario_público,
                              info = "criptolab/v1/x25519", L = 32)
envuelta        = ChaCha20-Poly1305(clave_envoltura, nonce = 0¹², aad = —, clave_archivo)
```

El nonce fijo es seguro porque cada `clave_envoltura` cifra **un único**
mensaje: deriva de una sal aleatoria o de una clave efímera nuevas.

Al descifrar, un secreto compartido de orden bajo (todo ceros) se rechaza, y se
prueban todas las identidades contra todas las estrofas.

### 1.3 Contenido: STREAM con ChaCha20-Poly1305

Construcción STREAM de Hoang, Reyhanitabar, Rogaway y Vizár (CRYPTO 2015). El
texto claro se parte en trozos de `tamaño de trozo` bytes; todos van llenos salvo
el último, que solo puede ir vacío si el mensaje entero está vacío.

```
nonce_i   = i (11 bytes, big-endian) ‖ marca_final (1 byte: 0x00, o 0x01 en el último trozo)
cifrado_i = ChaCha20-Poly1305(clave_contenido, nonce_i, aad = MAC, trozo_i)      → |trozo_i| + 16
```

Propiedades:

* **Reordenar** trozos cambia su nonce → falla la etiqueta.
* **Truncar** el archivo deja como último un trozo cifrado con marca 0x00 → falla.
* **Añadir** trozos tras el final: el trozo final auténtico deja de ser el último → falla.
* La `aad` = `MAC` liga el contenido a **esta** cabecera: no se puede trasplantar el
  contenido de un archivo a la cabecera de otro.

### 1.4 Orden de las comprobaciones al descifrar

1. Estructura de la cabecera y **límites de los parámetros del KDF**, *antes* de
   derivar nada (un archivo hostil no puede pedir 64 GiB de RAM): Argon2id ≤ 1 GiB,
   ≤ 64 iteraciones, ≤ 16 carriles; scrypt log₂N ≤ 24, r ≤ 32, p ≤ 16 y ≤ 1 GiB.
2. Desenvolver `clave_archivo` (la etiqueta Poly1305 de la estrofa la autentica).
3. Recalcular y comparar el `MAC` de la cabecera en tiempo constante.
4. Descifrar trozo a trozo. La salida se escribe en un temporal `0600` del mismo
   directorio, que solo se renombra al destino si **todos** los trozos son
   auténticos: un fallo nunca deja texto claro sin verificar en disco.

Ante cualquier fallo de autenticación, el mensaje es siempre del tipo
«contraseña incorrecta o archivo manipulado»: distinguir ambos casos convertiría
el programa en un oráculo (ver `attacks/padding_oracle.py`).

### 1.5 Lo que la cabecera **no** oculta

El modo (contraseña o claves públicas), el número de destinatarios, los
parámetros del KDF y el tamaño aproximado del archivo (± un trozo). El nombre del
archivo y sus fechas no se cifran.

---

## 2. Claves

| Archivo | Contenido |
| --- | --- |
| `BASE.pub` | PEM `PUBLIC KEY` (SubjectPublicKeyInfo), legible con OpenSSL |
| `BASE.key` sin frase de paso | PEM `PRIVATE KEY` (PKCS#8), legible con OpenSSL |
| `BASE.key` con frase de paso | PEM `CRIPTOLAB ENCRYPTED PRIVATE KEY` |

El bloque `CRIPTOLAB ENCRYPTED PRIVATE KEY` contiene, en base64 con líneas de 64
caracteres, un contenedor `.clab` v1 **en modo contraseña** cuyo texto claro es
el DER PKCS#8 de la clave. Motivo: el PKCS#8 cifrado que genera `cryptography`
usa PBKDF2-HMAC-SHA256 con 2.048 iteraciones, fijas
([DISENO.md, D-09](DISENO.md#d-09-claves-privadas-protegidas-con-argon2id-no-con-pkcs8-cifrado)).
Las claves `ENCRYPTED PRIVATE KEY` estándar de otras herramientas se siguen
pudiendo **leer**.

Los archivos de clave se crean con `O_CREAT | O_EXCL | O_NOFOLLOW` y permisos
`0600` (privada); nunca se sobrescribe una clave existente.

**Huella**: `SHA256:` ‖ base64 sin relleno de SHA-256(DER SubjectPublicKeyInfo),
el mismo estilo que OpenSSH. Como el DER incluye el OID del algoritmo, una clave
X25519 y una Ed25519 con los mismos 32 bytes tienen huellas distintas.

---

## 3. Firmas separadas (`.firma`)

Archivo de texto UTF-8 de exactamente cuatro líneas:

```
criptolab-firma v1
algoritmo: Ed25519+SHA-512
clave: SHA256:<huella de la clave pública>
firma: <base64 de los 64 bytes de la firma>
```

Mensaje firmado:

```
"criptolab/v1/firma\0" ‖ SHA-512(contenido del archivo)
```

El prefijo de contexto impide reutilizar la firma en otro protocolo que firme
los mismos 64 bytes. Se firma el resumen (y no el archivo) para poder procesar
archivos de cualquier tamaño en flujo. Al verificar se comprueba primero que la
huella coincide con la clave indicada, para dar un error claro si se usa otra.

---

## 4. Manifiesto de integridad

JSON UTF-8:

```json
{
  "formato": "criptolab-integridad",
  "version": 1,
  "algoritmo": "SHA-256",
  "creado": "2026-12-05T10:00:00Z",
  "raiz": "web",
  "excluir": ["*.log", "/manifiesto.json"],
  "entradas": {
    "css/estilo.css": {"tipo": "archivo", "sha256": "…", "tamano": 24, "modo": "0644"},
    "actual": {"tipo": "enlace", "sha256": "<SHA-256 del destino del enlace>", "tamano": 9, "modo": "0000"}
  },
  "firma": {"algoritmo": "Ed25519", "clave": "SHA256:…", "valor": "<base64>"}
}
```

* Rutas relativas con `/`; se rechazan rutas absolutas, con `..`, `\` o NUL.
* Los enlaces simbólicos se registran (destino) pero **no se siguen**.
* Patrones de `excluir` al estilo `.gitignore`: `*.log` excluye ese nombre en
  cualquier carpeta; con `/` inicial, solo esa ruta desde la raíz.
* **Firma** (opcional): Ed25519 sobre

  ```
  "criptolab/v1/manifiesto\0" ‖ JSON canónico de todo salvo "firma"
  ```

  donde *canónico* = claves ordenadas, separadores `,` y `:` sin espacios,
  UTF-8 sin escapes. Las exclusiones están dentro de la parte firmada: añadir
  `"*.php"` para esconder una puerta trasera invalida la firma.

---

## 5. Hashes de contraseña (PHC)

Formato de cadena [PHC](https://github.com/P-H-C/phc-string-format), con sal y
resumen en base64 estándar sin relleno:

```
$argon2id$v=19$m=65536,t=3,p=4$<sal de 16 bytes>$<resumen de 32 bytes>
$scrypt$ln=17,r=8,p=1$<sal>$<resumen>
```

La contraseña se normaliza a Unicode NFC antes de derivar (la misma «ñ» puede
llegar compuesta o descompuesta). Los parámetros se validan con los mismos
límites que en §1.4 antes de derivar, y la comparación es en tiempo constante.

---

## 6. Línea base del escáner

```json
{"huellas": ["3f2a9c…", "…"]}
```

Cada huella son los primeros 16 caracteres hexadecimales de
`SHA-256(regla ‖ \0 ‖ ruta ‖ \0 ‖ secreto)`: identifica un hallazgo aunque se
mueva de línea, y **no contiene el secreto**. Los informes JSON y SARIF tampoco:
solo su versión censurada (`ghp_…[40]`).
