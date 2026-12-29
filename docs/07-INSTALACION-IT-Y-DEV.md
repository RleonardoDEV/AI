# 07 — Qué hay que pedir a IT y qué hace falta instalar

Para usar Atalaya no hace falta pedir nada: arranca en cualquier ordenador y tiene sus propias
cuentas. Este documento es para los dos casos en los que sí interviene IT: entrar con las cuentas de
Microsoft de la organización y ponerla en un servidor corporativo.

Los comandos de instalación están en [SETUP.md](SETUP.md).

---

## 1. Respuestas rápidas

| Pregunta | Respuesta |
| --- | --- |
| ¿Hace falta Azure? | **No.** Vale cualquier servidor con Docker; para probarla, un portátil |
| ¿Hace falta un registro en Entra ID? | Solo para entrar con cuentas de Microsoft. **Uno**, de tipo web (§2.1) |
| ¿Qué lee de Microsoft 365? | **Nada.** Solo pregunta a Microsoft quién es la persona que entra |
| ¿Hace falta una base de datos? | Para probarla, no: un fichero SQLite. En un servidor, PostgreSQL, que ya viene en `compose.yaml` |
| ¿Dónde se guardan los embeddings? | No hay. En los documentos se busca por palabras ([ADR-014](03-STACK-Y-DECISIONES.md#adr-014--buscar-en-los-documentos-por-palabras-sin-embeddings)) |
| ¿Salen datos de la organización? | Con el motor incluido, **ninguno**. Con un proveedor de IA, lo que hace falta para cada respuesta ([docs/04 §4](04-SEGURIDAD-Y-PERMISOS.md#qué-sale-del-servidor)) |
| ¿Hay que instalar algo en los puestos? | No: se usa en el navegador. La aplicación de escritorio es opcional |
| ¿Qué puertos abre? | En un servidor, 80 y 443. En un ordenador, el 8000, solo para esa máquina |

---

## 2. Lo que hay que pedir a IT

Preparado para copiarlo en un ticket.

### 2.1 · Registro en Microsoft Entra ID

Cualquier persona de la organización puede crear el registro, salvo que IT lo haya limitado; en ese
caso hace falta el rol *Application Developer*. Dar el consentimiento de la organización y asignar
personas le corresponde a quien tenga, al menos, *Cloud Application Administrator*.

Los nombres son los del [centro de administración](https://entra.microsoft.com) en inglés.

**1. Crear el registro.** *Entra ID › App registrations › New registration*.

- *Name*: `Atalaya`. Lo verá quien entre.
- *Supported account types*: **Single tenant only**. La aplicación no admite cuentas de otras
  organizaciones, y no arranca si se le pide.

**2. Decir adónde vuelve.** *Authentication › Add Redirect URI › Web*, con esta dirección exacta,
mayúsculas incluidas:

```
https://proyectos.ejemplo.com/api/v1/auth/entra/callback
```

Para probar en un ordenador, `http://localhost:8000/api/v1/auth/entra/callback`: Microsoft solo
admite `http` con `localhost`. No hay que marcar ninguna casilla de *implicit grant*.

**3. Ponerle una credencial.** Es con lo que el servidor demuestra a Microsoft quién es. Con un
certificado, la clave no sale nunca del servidor:

```bash
openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 365 -subj "/CN=atalaya" \
  -keyout clave.pem -out certificado.pem
cat clave.pem certificado.pem > entra.pem
# 10001 es la cuenta con la que corre la aplicación dentro del contenedor.
sudo install -D -o 10001 -m 400 entra.pem /etc/atalaya/entra.pem
rm clave.pem entra.pem
```

En *Certificates & secrets › Certificates › Upload certificate* se sube **solo `certificado.pem`**.
Este ejemplo es autofirmado, que basta para probar. Para producción, Microsoft pide uno firmado por
una autoridad reconocida; se usa igual, y también vale en formato `.pfx`.

La alternativa rápida es un secreto (*Client secrets › New client secret*). Microsoft desaconseja
usarlo en producción y no deja que dure más de 24 meses. Su valor solo se ve una vez, al crearlo.

**4. Dejar los permisos en lo justo.** En *API permissions*:

- quitar `User.Read`, que Microsoft añade a todos los registros y aquí no se usa;
- añadir `openid` y `profile`, de *Microsoft Graph › Delegated permissions*;
- pulsar *Grant admin consent*. Ninguno de los dos lo exige, pero así nadie ve la pantalla que pide
  permiso. Es obligatorio si se sigue el paso 6 o si la organización no deja que cada persona
  consienta por su cuenta.

**5. Decidir quién entra** (opcional). Sin más, se entra con una invitación hecha desde la
aplicación. Para que lo decida Entra ID, en *App roles › Create app role* se crean estos tres, con
*Allowed member types* en *Users/Groups*:

| *Value* | Qué puede hacer |
| --- | --- |
| `Admin` | Todo: personas, ajustes y todos los proyectos |
| `Member` | Crear proyectos y trabajar en los que tenga asignados |
| `Viewer` | Consultar los que tenga asignados |

Y se asignan en *Enterprise apps › Atalaya › Users and groups › Add user/group*. La cuenta se crea
sola la primera vez que la persona entra. Asignar un grupo entero exige Entra ID P1 o P2 y no
alcanza a los grupos que haya dentro.

**6. Cerrar la puerta en Microsoft** (opcional). *Enterprise apps › Atalaya › Properties ›
Assignment required* en *Yes*: quien no esté asignado no pasa de la página de Microsoft. Sin esto
llega hasta la aplicación, que le dice que no tiene acceso.

**7. Devolver los datos.** Van en el fichero `.env` del servidor ([SETUP §4](SETUP.md#con-cuentas-de-microsoft)):

| Dato, en *Overview* | Variable |
| --- | --- |
| *Directory (tenant) ID* | `AZURE_TENANT_ID` |
| *Application (client) ID* | `AZURE_API_CLIENT_ID` |
| La ruta del certificado en el servidor, o el valor del secreto | `AZURE_API_CERTIFICATE` o `AZURE_API_CLIENT_SECRET` |

El segundo factor y el resto de condiciones que la organización exija para entrar se aplican en la
página de Microsoft: aquí no hay que configurar nada.

**Cuando caduque.** Con certificado, la aplicación avisa a quienes la administran un mes antes, una
semana antes y el último día. De un secreto no puede saberlo: hay que apuntarlo. Para cambiarlo sin
cortes, sube el certificado nuevo a Entra ID, que admite varios a la vez, cambia el fichero y
reinicia con `docker compose restart app`.

### 2.2 · Permisos de Microsoft Graph

Hoy, ninguno. Cuando la aplicación lea SharePoint hará falta uno, y habrá que elegir entre dos formas
de darlo que son incompatibles. Está explicado en
[docs/04 §2](04-SEGURIDAD-Y-PERMISOS.md#2-permisos-de-microsoft-graph-para-cuando-se-lea-sharepoint).
No tiene sentido pedirlo antes.

### 2.3 · Lo que conviene acordar antes de meter datos reales

1. **Proveedor de IA.** Ninguno, o cuál, con qué contrato, en qué región y cuánto tiempo guarda las
   peticiones ([docs/03 §3](03-STACK-Y-DECISIONES.md#3-modelos-de-lenguaje-qué-elegir-y-qué-comprobar)).
   Con el motor incluido no hay nada que decidir.
2. **Qué documentos se pueden subir**: el nivel máximo de las etiquetas de sensibilidad.
3. **Dónde corre** y quién hace las copias de seguridad.
4. **Protección de datos.** La aplicación guarda nombres de personas, sus tareas, su carga de trabajo
   y sus ausencias. Quien lleve la protección de datos dirá si hace falta una evaluación de impacto.
5. **Inventario corporativo**: darla de alta con alguien que responda de ella.

La lista completa para Security, con lo que ya está decidido y lo que no, está en
[docs/04 §6](04-SEGURIDAD-Y-PERMISOS.md#6-puntos-que-it--security-deben-validar).

### 2.4 · Lo que IT no tiene que hacer

- Contratar una suscripción de Azure.
- Tocar los permisos de SharePoint, del correo o de Teams.
- Publicarla en Internet: funciona en la red interna. El certificado HTTPS automático sí necesita que
  se llegue al dominio desde fuera; si no, se pone delante el proxy de la organización
  ([SETUP §2](SETUP.md#con-otro-proxy-delante)).
- Instalar nada en los puestos ni dar permisos de administrador a nadie.

---

## 3. Qué hay que instalar

| Para | Hace falta |
| --- | --- |
| Usarla en un ordenador o en un servidor | Docker, con Compose 2.24.4 o posterior |
| Usarla sin Docker | Python 3.11 y Node 22.12, o posteriores. PostgreSQL es opcional |
| Desarrollarla | Lo anterior y Git |
| Generar la aplicación de escritorio o de Android | Además, Rust y lo que pide cada sistema ([SETUP §6](SETUP.md#6--como-aplicación)) |

Si la organización no permite Docker Desktop, la opción sin Docker no necesita permisos de
administrador.

---

## 4. Dónde vive cada cosa

**En un ordenador**

```
Navegador ──► http://localhost:8000
                    │
          ┌─────────▼─────────┐      ┌─────────────────┐
          │ app               │ ───► │ db              │
          │ interfaz, API,    │      │ PostgreSQL,     │
          │ cálculo, informes │      │ volumen pgdata  │
          └───────────────────┘      └─────────────────┘

Sin Docker: un solo proceso y un fichero, backend/data/atalaya.db
```

**En un servidor**

```
Navegadores y aplicaciones
          │ 443
┌─────────▼─────────┐      ┌───────────────────┐      ┌─────────────────┐
│ proxy (Caddy)     │ ───► │ app               │ ───► │ db (PostgreSQL) │
│ certificado HTTPS │      │ sin puerto        │      │ sin puerto      │
└───────────────────┘      │ público           │      │ público         │
                           └─────────┬─────────┘      └─────────────────┘
                                     │ solo lo que se haya configurado
                                     ├──► login.microsoftonline.com
                                     └──► el proveedor de IA
```

**Si la salida a Internet está filtrada**, estos son todos los destinos:

| Destino | Cuándo |
| --- | --- |
| `login.microsoftonline.com` | Entrar con Microsoft |
| `api.anthropic.com`, `api.openai.com` o el recurso de Azure OpenAI | Solo con ese proveedor de IA |
| Let's Encrypt | Pedir y renovar el certificado HTTPS automático |
| Docker Hub, npm y PyPI | Construir la imagen; la aplicación en marcha no los usa |

La aplicación no envía estadísticas de uso ni busca versiones nuevas por su cuenta. En los puestos,
el navegador puede hacer además sus propias llamadas a quien lo fabrica —Chrome y Android consultan
a Google qué pide cada formulario para ofrecer rellenarlo—: es cosa suya y se gobierna con sus
directivas.

---

## 5. Coste

| Concepto | Coste |
| --- | --- |
| La aplicación | Sin licencias por persona ni servicios de pago obligatorios |
| Servidor | Uno pequeño. En las pruebas, la aplicación ocupa unos 250 MB de memoria con tres espacios de ejemplo abiertos y exportando informes; falta sumar PostgreSQL y el proxy |
| Registro en Entra ID | Sin coste. Asignar roles a grupos exige P1 o P2 |
| Proveedor de IA | Cero con el motor incluido. Con uno externo, lo que cobre por uso; cada persona tiene un límite de 60 peticiones por hora |

---

## Fuentes

Consultadas en diciembre de 2026.

- [Registrar una aplicación](https://learn.microsoft.com/entra/identity-platform/quickstart-register-app)
  y [quién puede hacerlo](https://learn.microsoft.com/entra/identity-platform/how-applications-are-added#who-has-permission-to-add-applications-to-my-microsoft-entra-instance)
- [Añadir la dirección de vuelta](https://learn.microsoft.com/entra/identity-platform/how-to-add-redirect-uri)
  y [qué direcciones se admiten](https://learn.microsoft.com/entra/identity-platform/reply-url)
- [Certificados y secretos](https://learn.microsoft.com/entra/identity-platform/how-to-add-credentials)
- [Qué piden `openid` y `profile`](https://learn.microsoft.com/entra/identity-platform/scopes-oidc#openid-connect-scopes)
  y [dar el consentimiento de la organización](https://learn.microsoft.com/entra/identity/enterprise-apps/grant-admin-consent)
- [Roles de aplicación](https://learn.microsoft.com/entra/identity-platform/howto-add-app-roles-in-apps),
  [asignarlos](https://learn.microsoft.com/entra/identity/enterprise-apps/assign-user-or-group-access-portal)
  y [exigir asignación](https://learn.microsoft.com/entra/identity/enterprise-apps/what-is-access-management#requiring-user-assignment-for-an-app)
