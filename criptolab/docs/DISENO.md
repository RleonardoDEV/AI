# Decisiones de diseño de CriptoLab

Registro de decisiones (estilo ADR): qué se decidió, por qué y qué consecuencias
tiene. Los formatos concretos están en [FORMATO.md](FORMATO.md) y las amenazas
cubiertas, en [MODELO-DE-AMENAZAS.md](MODELO-DE-AMENAZAS.md).

Principio general: **las partes de uso real solo combinan primitivas
estándar y auditadas**; lo escrito desde cero vive en `edu/` y `attacks/`, está
marcado como LABORATORIO y nunca lo usa el resto del paquete.

---

### D-01. Una sola dependencia de ejecución: `cryptography`

**Decisión.** La única dependencia en tiempo de ejecución es
[`cryptography`](https://cryptography.io) (≥ 44, la primera con Argon2id).
Todo lo demás es biblioteca estándar de Python.

**Por qué.** Cada dependencia es superficie de ataque de la cadena de
suministro. `cryptography` es la biblioteca de referencia en Python, mantenida
por la PyCA y respaldada por OpenSSL/BoringSSL y Rust.

**Consecuencias.** Sin códigos QR en la terminal (bastaría `qrcode`), sin
colores, sin barras de progreso. Para un despliegue real conviene fijar
versiones con hashes (`pip install --require-hashes`).

### D-02. Nada de criptografía casera fuera del laboratorio

**Decisión.** `crypto/`, `passwords/`, `otp.py`, `integrity.py` y `scanner/` solo
usan primitivas de `cryptography`, `hashlib`, `hmac` y `secrets`. El SHA-256 y el
RSA escritos a mano (`edu/`) y los sistemas vulnerables (`attacks/`) existen para
aprender y no se importan desde el código de uso real.

**Por qué.** Implementar primitivas es fácil de hacer *funcionar* y muy difícil
de hacer *seguro* (canales laterales, casos límite, aleatoriedad). Lo que sí se
diseña aquí es la **composición** (formato, derivación de claves, orden de las
comprobaciones), que se documenta y se prueba contra manipulaciones.

### D-03. Argon2id según RFC 9106, con scrypt como respaldo

**Decisión.** Las contraseñas se derivan con Argon2id con la *segunda opción
recomendada* de [RFC 9106 §4](https://datatracker.ietf.org/doc/html/rfc9106#section-4):
t = 3, p = 4, m = 64 MiB. Si la build de OpenSSL no trae Argon2id, se usa
scrypt con N = 2¹⁷, r = 8, p = 1 (128 MiB; valores de la guía de OWASP).

**Por qué.** Son funciones *memory-hard*: cada intento cuesta memoria, lo que
encarece mucho los ataques con GPU y ASIC frente a PBKDF2 o un hash rápido.
La primera opción de RFC 9106 (2 GiB) es excesiva para una herramienta de
escritorio que también debe funcionar en equipos modestos.

**Consecuencias.** Cifrar o descifrar con contraseña tarda ~0,1 s y usa 64 MiB.
Los parámetros viajan en el archivo y se **validan antes de derivar**, con
límites duros (≤ 1 GiB, ≤ 64 iteraciones…): un archivo hostil no puede provocar
una denegación de servicio pidiendo 64 GiB de RAM.

### D-04. Cifrado de sobre al estilo de age (pero no compatible con age)

**Decisión.** Cada archivo tiene una clave aleatoria de 256 bits que se envuelve
para una contraseña o para uno o más destinatarios X25519
([FORMATO.md §1](FORMATO.md#1-contenedor-cifrado-clab-v1)).

**Por qué.** El contenido siempre se cifra con una clave de entropía completa;
varios destinatarios comparten un solo cifrado del contenido; la cabecera se
autentica con una clave derivada de la de archivo.

**Por qué no usar directamente el formato de age.** El objetivo es didáctico:
un formato pequeño, documentado en una página y probado contra manipulaciones.
**Para proteger datos reales a largo plazo, [age](https://age-encryption.org)
es la opción recomendada**: está especificado, tiene varias implementaciones
independientes y ha recibido mucho más escrutinio.

### D-05. ChaCha20-Poly1305 en lugar de AES-GCM

**Decisión.** AEAD = ChaCha20-Poly1305 ([RFC 8439](https://datatracker.ietf.org/doc/html/rfc8439)).

**Por qué.** Es rápido y de tiempo constante en software, sin depender de
instrucciones AES-NI. AES-256-GCM habría sido igual de válido en hardware
moderno. No hace falta XChaCha20 (nonces aleatorios de 192 bits) porque cada
clave de contenido es única por archivo y los nonces son un contador.

### D-06. STREAM para archivos grandes y escritura atómica

**Decisión.** El contenido se cifra en trozos de 64 KiB con la construcción
STREAM (contador + marca de último trozo en el nonce). La salida se escribe en
un temporal `0600` que solo se renombra al destino si todo ha ido bien.

**Por qué.** Un AEAD autentica un mensaje completo en memoria; trocear sin
cuidado permite reordenar, truncar o alargar el archivo. STREAM lo impide con
memoria constante. La escritura atómica evita dejar en disco texto claro de un
archivo manipulado (los trozos anteriores al manipulado sí eran auténticos,
pero el archivo en conjunto no).

### D-07. Los errores de descifrado no distinguen la causa

**Decisión.** «Contraseña incorrecta» y «archivo manipulado» producen el mismo
error, el mismo código de salida (1) y no dejan salida.

**Por qué.** Un sistema que revela *por qué* falla un descifrado se convierte
en un oráculo; es exactamente lo que explota el ataque de
[oráculo de relleno](ATAQUES.md#oráculo-de-relleno-oraculo-relleno).

### D-08. Una clave, un propósito; huellas para verificar

**Decisión.** X25519 solo cifra y Ed25519 solo firma; las funciones de carga
rechazan una clave del tipo equivocado. Cada clave pública tiene una huella
`SHA256:…` al estilo de OpenSSH.

**Por qué.** Reutilizar un par para dos protocolos abre interacciones que nadie
ha analizado. La criptografía de clave pública solo es tan buena como la
verificación de que la clave es de quien dice ser: la huella se compara por un
canal independiente (en persona, por teléfono).

### D-09. Claves privadas protegidas con Argon2id, no con PKCS#8 cifrado

**Decisión.** Una clave privada con frase de paso se guarda como un contenedor
`.clab` (modo contraseña) dentro de un bloque PEM
`CRIPTOLAB ENCRYPTED PRIVATE KEY`. Sin frase de paso, PKCS#8 estándar.

**Por qué.** El PKCS#8 cifrado que produce `cryptography`
(`BestAvailableEncryption`) usa PBES2 con **PBKDF2-HMAC-SHA256 de 2.048
iteraciones** y AES-256-CBC, y la biblioteca no permite subir las iteraciones
para PKCS#8 (solo para OpenSSH y PKCS#12; y el formato OpenSSH no admite X25519).
Con 2.048 iteraciones, quien robe el `.key` prueba frases de paso a un ritmo
miles de veces mayor que con Argon2id de 64 MiB. Lo detectamos al documentar
el formato e inspeccionar el ASN.1 de una clave con `openssl asn1parse`.

**Consecuencias.** Las claves cifradas no se pueden abrir con OpenSSL (las
públicas y las privadas sin cifrar, sí). Las claves PKCS#8 cifradas de otras
herramientas se siguen pudiendo leer.

### D-10. Los secretos nunca son argumentos de la línea de órdenes

**Decisión.** Ninguna opción de la CLI recibe una contraseña, frase de paso o
secreto TOTP. Se piden sin eco (`getpass`) o se leen de una variable de entorno
nombrada (`--contrasena-env VARIABLE`, `--secreto-env VARIABLE`). Un test
recorre todas las opciones para garantizarlo.

**Por qué.** Los argumentos quedan en el historial del shell y son visibles para
cualquier usuario del sistema en `ps` o `/proc/<pid>/cmdline`.

**Consecuencias.** Las variables de entorno tampoco son perfectas (las ve el
propio usuario en `/proc/<pid>/environ` y las heredan los procesos hijos), pero
son el mecanismo habitual en CI y no quedan en el historial.

### D-11. Política de contraseñas de NIST SP 800-63B-4

**Decisión.** `contrasena evaluar` aplica la política de
[NIST SP 800-63B-4 §3.1.1.2](https://pages.nist.gov/800-63-4/sp800-63b/passwords/):
mínimo de 15 caracteres si la contraseña es el único factor (8 con MFA), lista
de bloqueo comparada con la contraseña **entera**, y **ninguna** regla de
composición («al menos una mayúscula, un número…») ni caducidad periódica.

**Por qué.** Las reglas de composición producen contraseñas previsibles
(`P@ssw0rd2024`) sin aumentar de verdad el coste de adivinarlas; la longitud y
el rechazo de contraseñas conocidas sí lo hacen. La norma, en su versión 4, lo
prohíbe expresamente («SHALL NOT impose other composition rules»).

### D-12. Fortaleza estimada por patrones, con diccionarios en español

**Decisión.** El estimador sigue el enfoque de zxcvbn: busca patrones
(diccionarios, l33t, secuencias, repeticiones, teclado, fechas), calcula por
programación dinámica la descomposición más fácil de adivinar y la traduce a
tiempos en cuatro escenarios de ataque. Los diccionarios son en español: 375
contraseñas comunes y 1.366 palabras.

**Por qué.** La «entropía» por tipos de carácter dice que `Contraseña1!` es
fuerte; un atacante real la prueba de las primeras. Los fragmentos de la
contraseña (`Match.token`) nunca se imprimen ni aparecen en `repr`.

### D-13. Have I Been Pwned con k-anonimato y relleno

**Decisión.** `contrasena filtrada` envía a `api.pwnedpasswords.com` solo los 5
primeros caracteres hexadecimales del SHA-1 (1 de 2²⁰ prefijos) y la cabecera
`Add-Padding: true`; la comparación con los sufijos se hace en local.

**Por qué.** Así el servicio no puede saber qué contraseña se consulta, y el
relleno oculta cuántos sufijos tiene el prefijo. Es la única orden con red, y
solo se ejecuta cuando se pide explícitamente.

### D-14. TOTP: ventana completa y paso devuelto

**Decisión.** `verify_totp` recorre siempre toda la ventana (±1 periodo por
defecto) comparando en tiempo constante y devuelve el **paso temporal** que
coincide, no un booleano.

**Por qué.** Salir en la primera coincidencia revelaría por tiempo en qué
posición de la ventana estaba el código. Devolver el paso permite al servidor
rechazar la reutilización de un código ya aceptado (RFC 6238 §5.2), que es
cómo se roba un TOTP en un ataque de intermediario.

### D-15. Manifiesto de integridad firmado, exclusiones incluidas

**Decisión.** El manifiesto se firma con Ed25519 sobre un JSON canónico que
incluye la lista de exclusiones. La clave privada debe vivir **fuera** del
sistema vigilado; allí basta la pública. Si el manifiesto está dentro del
directorio vigilado, se excluye a sí mismo con un patrón anclado.

**Por qué.** El punto débil de cualquier FIM es el propio manifiesto: un intruso
que modifica archivos también puede regenerarlo, o añadir `*.php` a las
exclusiones para esconder su puerta trasera. Con la firma, cualquiera de las dos
cosas se detecta.

### D-16. Escáner de secretos: precisión antes que exhaustividad

**Decisión.** Reglas específicas (prefijos conocidos como `ghp_`, `AKIA`,
`sk-ant-`) más reglas genéricas filtradas por entropía de Shannon, detección de
marcadores de posición (`${VAR}`, `changeme`, `xxxx`) y de código. Los secretos
se muestran **censurados** salvo con `--revelar` (solo en texto). Salida SARIF
2.1.0 para GitHub Code Scanning y línea base con huellas, nunca con secretos.

**Por qué.** Un escáner con muchos falsos positivos acaba desactivado. Un
informe que copia los secretos en claro a los registros de CI crea la fuga que
pretendía evitar.

**Consecuencias.** Solo analiza el árbol de trabajo, no el historial de git:
un secreto borrado en un commit posterior sigue en el historial y hay que
**revocarlo**, no solo borrarlo.

### D-17. Laboratorio de ataques: objetivos simulados, locales y deterministas

**Decisión.** Cada demostración construye su propio sistema vulnerable dentro
del proceso. No hay red, ni objetivos configurables, ni utilidades pensadas para
apuntar a sistemas ajenos. El ataque de temporización usa un reloj simulado.

**Por qué.** Enseñar *por qué* falla una construcción es la mejor forma de
entender la defensa, sin convertir el proyecto en una herramienta ofensiva. La
simulación hace las demos reproducibles y comprobables en CI.

### D-18. Español en la interfaz, inglés en el código

**Decisión.** Mensajes, ayuda, documentación y comentarios en español;
identificadores en inglés, como el resto del repositorio. Las órdenes se
escriben sin tildes ni eñes (`contrasena`, `clasico`) para que se puedan teclear
en cualquier distribución de teclado.

### D-19. Códigos de salida y flujos pensados para scripts

**Decisión.** 0 = correcto; 1 = la comprobación ha fallado (firma no válida,
descifrado imposible, cambios de integridad, secretos encontrados, contraseña
débil o filtrada); 2 = error de uso, formato o E/S; 130 = interrumpido. Los
resultados van a la salida estándar y los avisos a la de errores.

**Por qué.** Permite `criptolab escanear . || exit 1` en CI o
`criptolab contrasena generar > archivo` sin mezclar avisos con la contraseña.
