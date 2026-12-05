# Modelo de amenazas de CriptoLab

Qué protege cada herramienta, frente a quién, y —tan importante como eso— qué
**no** protege. Ninguna herramienta de seguridad es útil si no se conocen sus
límites.

> CriptoLab es un proyecto educativo **sin auditoría externa**. Las partes de uso
> real están construidas con cuidado sobre primitivas auditadas, pero para
> proteger datos de valor usa herramientas maduras y revisadas:
> [age](https://age-encryption.org) para cifrar archivos, un gestor de
> contraseñas para las contraseñas, AIDE para la integridad o gitleaks para los
> secretos en repositorios.

## Activos

| Activo | Dónde está |
| --- | --- |
| Contenido de los archivos cifrados | `*.clab` |
| Claves privadas X25519 / Ed25519 | `*.key` |
| Contraseñas y frases de paso | Memoria del proceso; nunca en disco ni en argumentos |
| Secretos TOTP | Los gestiona quien integra la biblioteca |
| Integridad de un directorio | Manifiesto firmado + clave pública |

## Adversarios considerados

| Adversario | Capacidad |
| --- | --- |
| **A1. Atacante fuera de línea** | Obtiene copias de `.clab`, `.key`, hashes o manifiestos (robo de portátil, copia de seguridad filtrada, base de datos filtrada). Tiene GPU y tiempo. |
| **A2. Atacante activo en el almacenamiento o en la red** | Puede modificar, truncar, reordenar o sustituir archivos y firmas que la víctima va a abrir. |
| **A3. Intruso en el sistema vigilado** | Puede modificar archivos de un servidor, sin ser root en la máquina donde se guarda la clave privada del FIM. |
| **A4. Desarrollador despistado** | Confirma por error una clave de API en el repositorio. |
| **A5. Otro usuario del mismo sistema** | Puede listar procesos (`ps`) y leer archivos con permisos laxos. |

## Por componente

### Cifrado de archivos (`cifrar`, `descifrar`)

| Amenaza | Mitigación |
| --- | --- |
| A1 adivina la contraseña | Argon2id (64 MiB, t = 3) por intento; aviso si la contraseña es débil. **Una contraseña débil sigue siendo débil**: usa `contrasena frase`. |
| A1 tiene la clave privada | Protegida con frase de paso y Argon2id (D-09). Sin frase de paso, solo la protegen los permisos `0600`. |
| A2 modifica un byte, trunca o reordena | Etiquetas Poly1305 por trozo, contador y marca de final en el nonce (STREAM), MAC de cabecera. Cualquier cambio → error y **nada** escrito en disco. |
| A2 trasplanta el contenido de otro archivo | El MAC de cabecera es la AAD de cada trozo. |
| A2 mide qué falla (oráculo) | El mismo error para contraseña incorrecta y manipulación (D-07). |
| A2 envía un archivo con parámetros de KDF absurdos | Límites validados antes de derivar (≤ 1 GiB). |

**No protege:** el nombre, las fechas ni el tamaño aproximado del archivo; el
número de destinatarios; un equipo comprometido (registrador de teclas,
malware que lee la memoria); copias en claro que queden en otros sitios
(papelera, copias de seguridad, archivos temporales de otras aplicaciones). No
ofrece secreto hacia delante: quien obtenga la clave privada X25519 descifra
todos los archivos pasados cifrados para ella.

### Firmas (`firmar`, `verificar`)

| Amenaza | Mitigación |
| --- | --- |
| A2 modifica el archivo o la firma | Ed25519 sobre `contexto ‖ SHA-512(archivo)`. |
| A2 sustituye la clave pública por la suya | **Ninguna técnica**: hay que comparar la huella por un canal independiente. Es el eslabón débil de toda la criptografía de clave pública. |
| Reutilizar una firma en otro protocolo | Prefijo de contexto `criptolab/v1/firma\0`. |

**No protege:** no hay sello de tiempo (no prueba *cuándo* se firmó), ni
revocación de claves, ni cadena de confianza.

### Contraseñas (`contrasena …`)

| Amenaza | Mitigación |
| --- | --- |
| A1 con una base de datos de hashes | Argon2id/scrypt con sal única por usuario, formato PHC y `needs_rehash` para migrar parámetros. |
| A5 lee la contraseña en `ps` o en el historial | Nunca se aceptan como argumentos (D-10). |
| Consultar filtraciones revela la contraseña | k-anonimato: solo se envían 20 bits del SHA-1 (D-13). |
| Reglas de composición que generan contraseñas previsibles | Política NIST SP 800-63B-4 (D-11). |

**No protege:** no implementa *pepper* (secreto del servidor añadido al hash),
ni limitación de intentos en línea, que corresponden a la aplicación que use
la biblioteca. El estimador de fortaleza es una **estimación**: subestima
contraseñas con palabras que no están en sus diccionarios y no conoce los
datos personales de la víctima salvo que se le pasen con `--dato-personal`.

### TOTP (`otp …`)

| Amenaza | Mitigación |
| --- | --- |
| Reutilizar un código interceptado | `verify_totp` devuelve el paso temporal para rechazar códigos ya usados. |
| Fuerza bruta en línea | 10⁶ combinaciones por paso: la aplicación **debe** limitar intentos. |
| Medir en qué posición de la ventana coincide | Se recorre toda la ventana con comparación en tiempo constante. |

**No protege:** frente al *phishing* en tiempo real (un proxy que reenvía el
código en el momento). NIST SP 800-63B-4 no considera los OTP resistentes al
phishing; para eso hacen falta WebAuthn/passkeys. El secreto compartido debe
guardarse cifrado en el servidor.

### Monitor de integridad (`integridad …`)

| Amenaza | Mitigación |
| --- | --- |
| A3 modifica, añade o borra archivos, o cambia permisos | SHA-256, tamaño, tipo y modo de cada archivo. |
| A3 regenera el manifiesto | Firma Ed25519 con la clave privada **fuera** del servidor. |
| A3 añade una exclusión para esconder un archivo | Las exclusiones están firmadas (D-15). |
| A3 sustituye un archivo por un enlace simbólico | Se registra el tipo y el destino; los enlaces no se siguen. |

**No protege:** cambios hechos *antes* de crear el manifiesto; un atacante con
root que modifique el propio `criptolab`, Python o el núcleo para mentir sobre
los archivos (ejecútalo desde un medio de solo lectura o desde otra máquina);
cambios que se revierten entre dos comprobaciones; las rutas excluidas.

### Escáner de secretos (`escanear`)

| Amenaza | Mitigación |
| --- | --- |
| A4 confirma una clave de API | 21 reglas con prefijos conocidos y reglas genéricas por entropía; código de salida 1 para bloquear la CI. |
| El informe filtra el secreto | Censurado por defecto en texto, JSON y SARIF; la línea base solo guarda huellas. |

**No protege:** es heurístico, así que habrá falsos negativos (formatos
desconocidos, secretos troceados o codificados) y algún falso positivo. No mira
el historial de git ni archivos binarios. Si un secreto llegó a publicarse,
**revócalo**: borrarlo no basta.

### Laboratorio (`clasico`, `ataque`, `edu/`)

Los cifrados clásicos, el RSA de libro y el SHA-256 propio son **inseguros o no
están endurecidos a propósito**. Las demostraciones solo atacan sistemas
simulados creados en el propio proceso, sin red (D-17).

## Limitaciones generales

* **Memoria.** Python no permite borrar de forma fiable contraseñas y claves de
  la memoria (las cadenas son inmutables y el recolector decide cuándo se
  liberan). Un volcado de memoria o la partición de intercambio pueden
  contenerlas.
* **Canales laterales.** Las operaciones criptográficas las hace
  `cryptography` (OpenSSL/Rust) en tiempo constante; el código Python que las
  rodea no se ha analizado frente a canales laterales locales finos (caché,
  consumo).
* **Cadena de suministro.** Depende de `cryptography` y del intérprete. En un
  despliegue real, fija versiones con hashes y verifica los paquetes.
* **Sin auditoría externa.** Las pruebas (vectores de los RFC, manipulación,
  truncado, parámetros hostiles) reducen el riesgo, pero no sustituyen una
  revisión independiente.
