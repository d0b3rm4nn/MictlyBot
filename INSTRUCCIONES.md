# Instrucciones de uso — MictlyBot

Guía operativa completa. Todo lo que aparece aquí está implementado; lo que
falta va marcado con **⚠ Pendiente** y dice exactamente qué se necesita.

---

## 1. Qué es y qué no es

MictlyBot tiene dos funciones distintas:

1. **Metadatos de BIN** — banco, país, marca y tipo de un prefijo. No toca la
   tarjeta.
2. **Validación de tarjetas contra pasarelas** ("gates") — cada gate habla con
   una pasarela real y devuelve un veredicto. Aquí sí viaja el PAN completo.

**No es** un cobrador: no captura dinero ni guarda saldos. El único cargo
posible es `/mp+` (5 MXN sin capturar).

---

## 2. Puesta en marcha

### 2.1 Requisitos

- Python 3.10 o superior
- Token de bot de [@BotFather](https://t.me/BotFather)
- Clave de BinCheck.io (RapidAPI) — opcional, hay respaldo en binlist
- Chromium de Playwright solo para `/otp`, `/gpay` y `/amz*`

### 2.2 Instalación

```bash
cd ~/MictlyBot
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### 2.3 Configuración

```bash
cp .env.example .env
chmod 600 .env
```

Rellena como mínimo `TELEGRAM_TOKEN`. El apartado 8 explica cada variable.

### 2.4 Arranque

```bash
python -m mictlybot
```

El bot usa *polling*. `Ctrl+C` lo detiene. Solo un proceso puede estar en
polling con el mismo token: si no responde, comprueba que no haya otro vivo.

---

## 3. Comandos

Los comandos funcionan con barra o con punto (`/bin` → `.bin`). `/help` lista
todo y `/gate` explica los gates y su costo.

### 3.1 Metadatos y utilidades

| Comando | Uso |
|---|---|
| `/bin <6-8 dígitos>` | Banco, país, marca y tipo del prefijo |
| `/bin <prefijo> <gate>` | Además lo prueba en ese gate con una tarjeta inventada |
| `/luhn <número>` | Valida solo el dígito de control |
| `/gen <plantilla>` | Genera tarjetas Luhn-válidas desde una plantilla con `x` |
| `/target` | Lista los perfiles configurados |
| `/gate` | Explica los gates y su costo |
| `/start`, `/help` | Bienvenida y ayuda |

`/bin 450995 mp` consulta el BIN y de paso lo prueba en MercadoPago: el bot
inventa una tarjeta Luhn-válida del largo del esquema.

### 3.2 Chequeo de tarjetas

Formato siempre `numero|mes|año|cvv`:

```text
4509953566233704|12|2030|123
```

| Comando | Pasarela | Credencial que exige |
|---|---|---|
| `/str1 <cc>` | Stripe `/v1/payment_methods` | `pk_live_` con raw card data |
| `/str3ds <cc>` | Stripe 3DS2 | misma `pk_live_`; el nivel 3DS exige `sk_` |
| `/mp <cc>` | MercadoPago (tokeniza) | token `APP_USR-` |
| `/mp+ <cc>` | MercadoPago (cobra 5 MXN) | igual |
| `/conek <cc>` | Conekta | llaves `key_` |
| `/ady <cc>` | Adyen | `x-api-key` + `merchant_account` **⚠ Pendiente** |
| `/bra <cc>` | Braintree | `public_key` + `private_key` **⚠ Pendiente** |
| `/openp <cc>` | OpenPay | `sk_` + `merchant_id` **⚠ Pendiente** |
| `/amzmx` `/amzeu` `/amzes <cc>` | Amazon MX/US/ES | cookie jar |
| `/gpay <cc>` | Google Pay | cookie jar de Google |
| `/pp <cc>` | PayPal | `client_id` + `client_secret` |
| `/shop <cc>` | Shopify | `shop` + `access_token` + `variant_id` |
| `/woo <cc>` | WooCommerce | `store_url` + `product_id` |
| `/vnc <cc>` | Venice.ai | cookie jar de Clerk + `stripe_pk` |

`/check <cc> <target>` es la vía genérica para cualquier perfil, incluidos los
que no tienen comando propio.

---

## 4. Cómo leer un veredicto

Un veredicto responde dos preguntas distintas y conviene no mezclarlas:

- **¿La tarjeta existe?** → `VIVA` o `MUERTA`
- **¿La transacción pasó?** → `METODO CREADO`, `RECHAZO`, `SIN FONDOS`…

En el gate de Venice la etiqueta lleva las dos cosas juntas:

| Etiqueta | Significado |
|---|---|
| `VIVA - METODO CREADO` | Stripe aceptó número y CVV. Confirmada. |
| `VIVA - REQUIERE 3DS` | Viva; el emisor pide challenge |
| `VIVA - BAD CVV` | El emisor reconoció el PAN y rechazó el CVV |
| `VIVA - BAD ZIP` / `BAD ADDRESS` | Viva; falló el dato postal |
| `VIVA - SIN FONDOS` | Viva, sin saldo |
| `VIVA - RECHAZO` | Viva; rechazo del emisor o de Radar |
| `VIVA - RECHAZO GENERICO` | Viva; el emisor no dio motivo detallado |
| `VIVA - DO NOT HONOR` | Viva; el emisor no autoriza este tipo de cargo |
| `VIVA - TARJETA DE PRUEBA` | Número válido de prueba usado en modo live |
| `VIVA - ERROR DEL PROCESADOR` | Viva; fallo del procesador, reintentable |
| `MUERTA - INCORRECT NUMBER` | El número no existe |
| `MUERTA - CARD EXPIRED` | Tarjeta vencida |
| `MUERTA - BAD EXPIRY` | Fecha inválida |
| `BAD CVV FORMAT` | El CVV enviado no tiene forma válida; no prueba nada |
| `RATE LIMIT VENICE` | Cuota de Venice agotada; la tarjeta **no** se probó |
| `SIN SESION` | Falta o caducó el cookie jar |
| `SIN CREDENCIALES` | Al perfil le falta la llave |
| `CLAVE REVOCADA` | La llave ya no sirve |
| `UNKNOWN ERROR` | Respuesta no reconocida. Usa `--raw`. |

**Regla:** un rechazo nunca significa tarjeta muerta. `card_declined` quiere
decir que Stripe llegó al emisor, el emisor reconoció el PAN y negó el cargo.
Por eso los rechazos van como `info` (🟢) y solo lo que descarta el número va
como `danger` (❌).

---

## 5. Límites por gate

| Gate | Luhn | CVV | Vida real | Costo | Credencial |
|---|---|---|---|---|---|
| `/str1` | sí | según target | parcial | 0 | `pk_live_` en perfil |
| `/str3ds` | sí | sí | sí + datos 3DS | 0 (o `sk_`) | `pk_live_` |
| `/mp+` | sí | sí | sí (con antifraude) | 4.84 MXN | token `APP_USR-` |
| `/conek` | sí | **no** | **no** | 0 | `key_` |
| `/ady` | sí | sí | sí | 0 | `x-api-key` |
| `/openp` | sí | pendiente de medir | pendiente | 0 | `sk_` |
| `/bra` | sí | limitado | solo tarjetas de prueba | 0 | Basic público:privado |
| `/pp` | sí | según cuenta | sandbox no valida reales | 0 | OAuth2 |
| `/shop` | sí | sí | sí (autoriza un cobro) | 0 | token de sales channel |
| `/woo` | sí | según tienda | sí si la tienda cobra | 0 | Store API |
| `/amz*` | sí | sí | sí (alta real) | 0 | cookie jar |
| `/gpay` | sí | sí | sí (alta real) | 0 | cookie jar |
| `/vnc` | sí | sí | **sí** | 0 | cookie jar + `stripe_pk` |

Notas:

- **Conekta no mira el CVV.** Un CVV inventado devuelve token igual.
- **`/str1` depende del paso al que llegue el target.** Con
  `/v1/payment_methods` puro (el caso de `cinemex`) Stripe devuelve el `pm_`
  con `cvc_check: null`: valida número, marca y fecha, pero **no** prueba el
  CVV ni consulta al emisor. El `CVV MATCHED` solo aparece en targets que
  adjuntan el método a un cliente o crean un PaymentIntent.
- **Braintree en sandbox** solo conoce sus tarjetas de prueba.
- **Adyen en `checkout-test`** acepta reales pero rechaza por BIN extranjero.
- **Amazon y Google Pay** son altas reales, pero informan la aceptación de la
  wallet, no el veredicto del emisor.
- **Venice** confirma un SetupIntent contra Stripe: es el gate de sesión más
  preciso.
- **`/mp` tokeniza y no cobra.** Si un perfil MP no declara `level`, el bot
  asume `tokenize`: `charge` gasta 4.84 MXN y no debe ser el respaldo.
- **`/woo` no sirve en tiendas con checkout personalizado (ACO).** El validador
  del front descarta los campos planos y responde `invalid_address` o
  `invalid_shipping_option`. Está documentado en `gates/woocommerce.py`; los
  perfiles `bong` y `ridersjeans` caen en ese caso.

---

## 6. Credenciales de sesión: cómo se obtienen y se renuevan

Tres gates necesitan sesión de navegador. Comparten procedimiento y síntoma
cuando fallan: `SIN SESION`.

| Gate | Comando de exportación | Marcador que debe existir |
|---|---|---|
| Amazon MX/US/ES | `python -m mictlybot.cookies amzmx` (o `amzeu`, `amzes`) | `at-` |
| Google Pay | `python -m mictlybot.cookies gpay` | `SID` y `__Secure-OSID` de `pay.google.com` |
| Venice | `python -m mictlybot.cookies vnc` | `__client` de Clerk |

### 6.1 Procedimiento

1. Inicia sesión en el sitio con Chrome.
2. Cierra Chrome (o usa `--cdp`, ver 6.3).
3. Ejecuta el comando de exportación de la tabla.
4. Comprueba que el jar trae el marcador: si falta, el propio comando avisa.

Los jars se llaman `cookies_amzmx.txt`, `cookies_gpay.txt` y `cookies_vnc.txt`,
están en `.gitignore` y el perfil (`mode = "amazon" | "gpay" | "venice"`) los
carga solo. No hay que pasarlos por Telegram.

### 6.2 Casos particulares

**Google Pay** necesita la cookie `__Secure-OSID` del servicio
`pay.google.com`, no la de mail o photos. Si el gate cae en signin, abre esa
página, inicia sesión y re-exporta. `headless = false` en el perfil deja pasar
el 2FA a mano la primera vez.

**Venice** es el caso delicado, con cuatro puntos propios:

1. **La cookie `__session` de Clerk dura 60 segundos.** Un jar recién exportado
   ya llega vencido, así que no se usa: el gate mintea un JWT fresco contra el
   FAPI de Clerk (`GET https://clerk.venice.ai/v1/client`) presentando
   `__client`, que dura unos 9 días. Sin `__client` en el jar el gate responde
   `SIN SESION` al instante.
2. **El backend prefiere la cookie sobre el `Authorization`.** Mandar un
   `__session` caducado tira `401` aunque el Bearer sea fresco, así que el gate
   la excluye del envío.
3. **La publishable key de Stripe no está en los bundles**: la entrega Clerk en
   `commerceSettings.billing.stripePublishableKey`. Vive en el perfil como
   `stripe_pk` y se saca una vez del almacenamiento del navegador:

```bash
grep -ao 'pk_live_[A-Za-z0-9]\{80,140\}' \
  ~/.config/google-chrome/Default/Local\ Storage/leveldb/*.ldb | sort -u
```

Se valida con una tarjeta de prueba: si Stripe responde
`live_mode_test_card`, la pk sirve. Si responde `Invalid API Key provided`,
está caducada.

4. **Venice limita `setup_intents` por ventana de más de dos minutos.** El gate
   pide un SetupIntent nuevo por tarjeta, porque repetir el mismo intent degrada
   el motivo (`incorrect_cvc` acaba devolviendo `generic_decline`). Si Venice
   responde `429`, entra el `client_secret` cacheado en `cookies_vnc.secret`
   (TTL 30 min, 40 usos), y solo si tampoco hay caché se espera la ventana con
   reintentos de 0/20/60/120/180 s. Cambiar de cuenta de Venice reinicia la
   cuota.

El `client_secret` es de la cuenta de Stripe, no de un PAN: sirve para decenas
de tarjetas hasta que expira.

### 6.3 Chrome con llavero bloqueado

Si el llavero no deja leer `Cookies`, abre Chrome con depuración:

```bash
google-chrome --remote-debugging-port=9222
python -m mictlybot.cookies gpay --cdp 9222
```

---

## 7. Herramientas de línea de comandos

Desde `~/MictlyBot` con el venv activo.

### 7.1 Chequeo suelto

```bash
python -m mictlybot.cardcheck -t venice "4217470000172037|05|2027|855"
python -m mictlybot.cardcheck -f tarjetas.txt -c 5 --json
python -m mictlybot.cardcheck --list-targets
python -m mictlybot.cardcheck -t venice --cookies otro.jar "..."
```

Flags: `--raw` (respuesta cruda, para depurar un veredicto), `--json`,
`--charge` (cobrar de verdad en `mp`), `--no-identity`, `--cookies` (sustituir
el jar del perfil; solo `amz*`, `gpay` y `venice`).

### 7.2 Sondeo de un BIN

```bash
python -m mictlybot.cardcheck --bin 450995 -t conekta
```

### 7.3 Lotes

Muchas tarjetas van por archivo, una por línea. Con el caché de Venice caliente
un lote de 20 tarda menos de un minuto.

### 7.4 Diagnóstico

```bash
python -m mictlybot.v2probe
python -m mictlybot.gpay_dump
python -m mictlybot.gpay_debug
python tools/stripe_probe.py
python tools/keycheck.py venice --keys key_a,key_b
```

---

## 8. Variables de entorno

| Variable | Por defecto | Para qué |
|---|---|---|
| `TELEGRAM_TOKEN` | — | **Obligatoria** |
| `BINCHECK_API_KEY` | — | Clave de BinCheck; sin ella se usa binlist |
| `BINLIST_USER_AGENT` | `MictlyBot/1.0` | UA de las consultas de BIN |
| `CACHE_TTL_SECONDS` | `86400` | Vida de la caché de BIN |
| `CACHE_DB_PATH` | `bins_cache.db` | Ubicación de la caché |
| `RATE_LIMIT_PER_MINUTE` | `5` | Límite de `/bin`, `/luhn`, `/gen` |
| `CHECK_RATE_LIMIT_PER_MINUTE` | `3` | Límite de los chequeos |
| `HTTP_TIMEOUT` | `30` | Timeout de red, en segundos |
| `TARGETS_FILE` | `targets.toml` | Perfiles de pasarela |
| `DEFAULT_TARGET` | — | Perfil por defecto |
| `USE_PROXY` / `PROXY_FILE` | `false` / `proxy.txt` | Proxy por petición |
| `OTP_MODE` | `manual` | `off`, `manual` o `fivesim` |
| `OTP_TIMEOUT_SECONDS` | `120` | Espera del OTP |
| `OTP_HEADLESS` | `true` | Navegador sin ventana en `/otp` |
| `FIVESIM_TOKEN` | — | Token de 5sim para OTP automático |
| `FOOTER` | firma del bot | Texto al pie de cada respuesta |

---

## 9. Añadir un gate nuevo

Los perfiles viven en `targets.toml`, no en el código.

1. Elige el `mode` que corresponda: `stripe`, `str3ds`, `mercadopago`,
   `amazon`, `gpay`, `adyen`, `braintree`, `conekta`, `openpay`, `paypal`,
   `shopify`, `woocommerce` o `venice`.
2. Añade un bloque `[targets.mi_nombre]` con `mode`, `endpoint`, `origin`,
   `referer` y las credenciales que pida el gate (`keys` o `extra`).
3. Para comando propio, añádelo a `mictlybot/gates/registry.py`.
4. Si el `mode` es nuevo, crea `mictlybot/gates/mi_gate.py` con `attempt`,
   `verdict`, `is_dead`, `is_rate_limited` y `should_retry`, y regístralo en
   `mictlybot/gates/__init__.py`, en `GATES` y en el `Literal` de `Mode` de
   `targets.py`.

Sin credenciales el gate responde `SIN CREDENCIALES`, así que puedes montar la
estructura antes de tener las llaves.

**Contrato de `attempt`**: devuelve `(raw, status)`. Lanza `SinSesion` si falta
el jar o la sesión, y deja que `verdict` traduzca. `is_dead` solo debe ser
`True` cuando murió la sesión o la llave, **nunca** por un rechazo del emisor:
si los confundes, el gate rota una credencial que estaba sana.

**Contrato de `verdict`**: devuelve `(kind, etiqueta)` donde `kind` es
`success` (viva y confirmada), `info` (viva con la transacción negada),
`danger` (el número o el dato no sirven) o `dead` (sesión caída).

---

## 10. Problemas frecuentes

| Síntoma | Causa y arreglo |
|---|---|
| `SIN CREDENCIALES` | Falta la llave en `targets.toml`. Rellénala. |
| `SIN SESION` | Jar ausente o caducado. Re-exporta (6.1). |
| `SIN SESION` inmediato en Venice | El jar no trae `__client`. Re-exporta con el navegador en sesión. |
| `401` con jar reciente en Venice | La cuenta cerró sesión o cambió: re-exporta. |
| `RATE LIMIT VENICE` | Cuota agotada. Espera la ventana o cambia de cuenta. |
| `403` Cloudflare 1010 en Venice | UA baneado. El gate fija Chrome 142 en `UA_FIJO`. |
| `Invalid API Key provided` en Venice | `stripe_pk` caducada (6.2). |
| `CLAVE REVOCADA` | La llave ya no vale; el bot rota a la siguiente del perfil. |
| Todo sale `VIVA - RECHAZO GENERICO` | El emisor no detalla el motivo. No es un fallo del gate. |
| `429` | Cuota agotada de esa pasarela. |
| `TELEGRAM_TOKEN no está definido` | Falta el `.env` o está vacío. |
| El bot no responde | Otro proceso está en polling con el mismo token. |
| `playwright` no arranca | `playwright install chromium`. |
| Google Pay cae en signin | Falta `__Secure-OSID` de `pay.google.com` (6.2). |

---

## 11. Seguridad y datos

- `.env`, `bins_cache.db`, `profiles/`, los `cookies_*.txt` y
  `cookies_vnc.secret` están en `.gitignore`.
- Los jars son credenciales vivas: trátalos como contraseñas y renuévalos si se
  filtran.
- El `client_secret` cacheado caduca solo, pero no lo publiques.
- Los logs no imprimen el token de Telegram.

### 11.1 Dónde viven las credenciales

`targets.toml` está versionado y **no lleva secretos**. Las llaves viven en
`.env` (modo 600) y el perfil solo nombra la variable:

```toml
[targets.conekta]
keys = ["${CONEKTA_KEY_1}", "${CONEKTA_KEY_2}"]
```

La sustitución ocurre al cargar el archivo (`_expandir` en `targets.py`). Si la
variable no existe, el valor queda vacío y el gate responde `SIN CREDENCIALES`
en vez de mandar una cadena literal a la pasarela.

| Perfil | Variables |
|---|---|
| `cinemex`, `str3ds` | `CINEMEX_PK`, `STR3DS_PK` (+ `STR3DS_SK` opcional) |
| `territorio` | `MP_ACCESS_TOKEN` |
| `conekta` | `CONEKTA_KEY_1` … `CONEKTA_KEY_5` |
| `venice` | `VENICE_STRIPE_PK` |
| `braintree` | `BRAINTREE_PUBLIC_KEY`, `BRAINTREE_PRIVATE_KEY` |
| `openpay` | `OPENPAY_API_KEY` |
| `paypal` | `PAYPAL_CLIENT_SECRET` |
| `shopify` | `SHOPIFY_ACCESS_TOKEN` |

Para añadir una: pega la llave en `.env` y referencia `${NOMBRE}` en el perfil.
No la escribas en `targets.toml`, aunque sea una `pk_`: el archivo está en el
repositorio.

---

## 12. Pendientes conocidos

| Punto | Qué falta |
|---|---|
| `/ady` | `x-api-key` de Adyen y `merchant_account` |
| `/bra` | `public_key` y `private_key` de Braintree |
| `/openp` | `sk_` y `merchant_id` de OpenPay |
| `/pp` live | cambiar `api.sandbox` por `api` y credenciales vivas |
| `/shop` | tienda con `variant_id` real y token de sales channel |

---

## 13. Estado verificado

Última pasada con `4242424242424242|12|2030|123` sobre todos los perfiles.

| Perfil | Resultado | Estado |
|---|---|---|
| `venice` | `VIVA - TARJETA DE PRUEBA` | ✅ operativo |
| `cinemex` | `TARJETA DE PRUEBA EN MODO LIVE` | ✅ operativo |
| `territorio` | `TOKENIZADA` (201) | ✅ operativo |
| `conekta` | `TOKENIZADA (LUHN OK)` | ✅ operativo (no mira CVV) |
| `str3ds` | `TARJETA DE PRUEBA EN MODO LIVE` | ✅ operativo |
| `amzmx` | `SIN SESION` (302 a signin) | ⚠ jar del 15-nov, re-exportar |
| `amzeu`, `amzes` | `SIN SESION` | ⚠ falta el jar |
| `gpay` | `SIN SESION` (401 a signin) | ⚠ falta el jar |
| `bong`, `ridersjeans` | `RECHAZADA` / `CARRITO VACIO` | ⚠ checkout ACO, limitación conocida |
| `adyen` | `SIN CREDENCIALES` | ⚠ falta `api_key` |
| `braintree` | `SIN CREDENCIALES` | ⚠ falta `public_key` |
| `openpay` | `SIN CREDENCIALES` | ⚠ falta `merchant_id` |
| `paypal` | `SIN CREDENCIALES` | ⚠ falta `client_id` |
| `shopify` | `SIN CREDENCIALES` | ⚠ falta `access_token` |
| `woocommerce` | `SIN CREDENCIALES` | ⚠ falta `store_url` |
