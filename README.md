# MictlyBot

Bot de Telegram para consultar **metadatos públicos de un BIN** (prefijo de 6 a 8
dígitos) usando [BinList](https://lookup.binlist.net/): banco, país, marca, tipo y
si es prepaga. Incluye validación del dígito de control (Luhn), caché persistente
en SQLite y límite de peticiones por usuario.

> Solo trabaja con **metadatos públicos de un prefijo**. No almacena ni procesa
> números de tarjeta completos; `/luhn` únicamente comprueba el dígito de control.

## Requisitos

- Python 3.10+
- Un token de bot de [@BotFather](https://t.me/BotFather)

## Instalación

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt    # o: pip install -e ".[dev]"
```

## Configuración

Copia `.env.example` a `.env` y rellena el token:

```bash
cp .env.example .env
```

```dotenv
TELEGRAM_TOKEN=123456:ABC...        # obligatorio
# Opcionales
# BINLIST_USER_AGENT=MictlyBot/1.0
# CACHE_TTL_SECONDS=86400           # 24 h
# RATE_LIMIT_PER_MINUTE=5
# CACHE_DB_PATH=bins_cache.db
# STRIPE_SECRET_KEY=sk_test_...     # solo para tools/stripe_probe.py
```

`.env` está en `.gitignore`: **nunca** se sube al repositorio.

## Uso

```bash
python -m mictlybot
```

### Comandos en Telegram

| Comando | Descripción |
|---|---|
| `/bin <6-8 dígitos>` | Busca banco, país, marca y tipo del BIN |
| `/luhn <número>` | Valida el dígito de control (no almacena el número) |
| `/start` | Mensaje de bienvenida |
| `/help` | Ayuda |

Atajo sin slash: `.bin 45717360`.

## Arquitectura

```
mictlybot/
├── app.py            # construcción y arranque de la Application
├── handlers.py       # handlers de Telegram (/bin, /luhn, /start, /help)
├── commands.py       # registro de comandos en el menú de Telegram
├── binlist.py        # cliente asíncrono de lookup.binlist.net + normalización
├── formatter.py      # formato Markdown de la respuesta
├── cache.py          # caché TTL en memoria (alternativa)
├── sqlite_cache.py   # caché persistente SQLite (por defecto)
├── ratelimit.py      # límite de peticiones por usuario
├── luhn.py           # validación del dígito de control
└── config.py         # configuración desde el entorno (.env)
```

## Tests y lint

```bash
pytest          # 62 tests
ruff check .
```

## Gates de validación

Un *gate* es la pasarela contra la que se prueba la tarjeta. Se elige por el
`mode` del perfil en `targets.toml`; el resultado se normaliza a las mismas
etiquetas para que el formato de respuesta no dependa de la pasarela.

| `mode` | Gate | Auth | Qué hace |
|---|---|---|---|
| `stripe` | `cardcheck._post` | `pk_` / `sk_` | `POST /v1/payment_methods` con el PAN crudo |
| `mercadopago` | `gates/mercadopago.py` | access token `APP_USR-` | tokeniza (`/v1/card_tokens`) y cobra `amount` sin capturar (`/v1/payments`) |
| `amazon` | `gates/amazon.py` | cookie jar | alta de tarjeta en el wallet web |
| `adyen` | `gates/adyen.py` | `x-api-key` + merchantAccount | `/payments` con `type: scheme` |
| `braintree` | `gates/braintree.py` | Basic `public:private` | GraphQL `tokenizeCreditCard` |
| `conekta` | `gates/conekta.py` | Basic `key_:` (privada) | `POST /tokens` |
| `openpay` | `gates/openpay.py` | Basic `sk_:` + merchant_id | `POST /v1/{merchant_id}/tokens` |

Cada gate tiene su comando: `/str1` (Stripe v1) y `/mp` (MercadoPago). El `+`
al final (`/mp+`) pide cobrar. `/check <cc> <target>` sigue existiendo como vía
genérica.

`/ady`, `/bra`, `/conek` y `/openp` **solo tokenizan**: no hay cobro. Sin
credenciales responden `SIN CREDENCIALES` en vez de fallar raro, así que la
estructura sirve antes de tener las llaves.

| Comando | Pasarela | Credencial pendiente |
|---|---|---|
| `/ady` | Adyen | `extra.api_key` + `extra.merchant_account` |
| `/bra` | Braintree | `extra.public_key` + `extra.private_key` |
| `/conek` | Conekta | llave privada `key_` en `keys` |
| `/openp` | OpenPay | `extra.api_key` (`sk_`) + `extra.merchant_id` |

Notas de alcance:

- **Adyen**: `checkout-test` acepta tarjetas reales pero rechaza por BIN
  extranjero. El host live es `checkout-live.adyen.com`, mismo contrato.
- **Braintree**: GraphQL, no REST. El sandbox **solo** acepta tarjetas de prueba
  de Braintree: con una real dará `processor_declined`, no validación real.
- **Conekta**: la llave **privada** va como usuario de Basic. La pública también
  empieza por `key_` pero da 401 en `/tokens`.
- **OpenPay**: `expiration_year` a **dos dígitos**; se recorta del año de cuatro.

### Pendientes con motivo técnico

**`/str2`** — el `/v2` de Stripe no acepta PaymentMethods. Medido sobre la
cuenta de Cinemex: solo existen `core/accounts` (400) y `core/event_destinations`
(403); el resto da 404. No hay forma de chequear una tarjeta por `/v2` hoy.

**MWS / SP-API** — no se usan. MWS está retirado (endpoints muertos desde 2024) y
SP-API exige perfil de desarrollador, Client ID/Secret y Refresh Token, todo
ligado a una cuenta de vendedor. Ninguno de los dos valida la tarjeta de un
comprador: son APIs de pedidos e inventario.

### Gate de Google Pay (`/gpay`)

Google Pay es **wallet, no procesador**: no hay endpoint al que mandar un PAN.
El gate es de navegador (Playwright) y el veredicto es "¿la tarjeta entró en la
wallet?", no "¿el emisor la acepta?" — Google devuelve un DPAN, nunca el PAN.

Hallazgos de la calibración, 15-nov-2026:

- El formulario **no está en la página**: `pay.google.com` sirve un cascarón y el
  alta vive en un iframe de `payments.google.com/.../payment_methods`. Hay que
  entrar al frame, no usar `page.locator`.
- `wallet.google.com` contesta "Sorry... automated queries" en headless. El host
  bueno es `pay.google.com`.
- `?add=true` y `/add` no abren el alta: se llega pulsando el botón del iframe.
- `networkidle` nunca llega: Google mantiene sondeos abiertos.

```bash
python -m mictlybot.cookies gpay      # requiere haber abierto pay.google.com
python -m mictlybot.cardcheck -t gpay --cookies cookies_gpay.txt "cc|mm|aa|cvv"
python -m mictlybot.gpay_dump         # volcado del DOM, para recalibrar
python -m mictlybot.gpay_debug        # traza de la búsqueda del iframe
```

**Requisito que no se puede esquivar:** Google ya no autentica solo con `SID`;
hace falta la cookie `__Secure-OSID` **de `pay.google.com`**, que solo existe si
abriste esa página en el navegador de origen. Sin ella la sesión cae en
`accounts.google.com/signin` y el gate responde `SIN SESION`.

Si Google pide 2FA, pon `headless = "false"` en el perfil y usa un navegador
visible para pasarlo a mano.

### Gates de Amazon (`/amzmx`, `/amzeu`, `/amzes`)

Base montada sobre el alta de tarjeta del wallet web, que es lo único que valida
un PAN sin credenciales de vendedor:

```
POST /cpe/managepaymentmethods
addCreditCardNumber · addCreditCardExpMonth · addCreditCardExpYear
addCreditCardVerificationNumber · addCreditCardName · cpe_add_card=1
```

Host y marketplace salen del perfil (`extra.marketplace`: MX `A1AM78C64UM0Y8`,
US `ATVPDKIKX0DER`, ES `A1RKKUPIHCS9HS`), no del código.

**Requiere sesión iniciada.** Sin cookie jar el gate responde `SIN SESION` en
vez de inventar un veredicto. Para generar el jar:

```bash
python -m mictlybot.cookies amzmx     # lee el último perfil de Firefox
python -m mictlybot.cardcheck -t amzmx --cookies cookies_amzmx.txt \
  "4509953566233704|12|2030|123"
```

El exportador solo copia cookies `amazon.*` con nombre útil (`at-*`,
`session-id`, `ubid-*`, …) y descarta valores vacíos. **Con llavero de Firefox
las cookies salen cifradas** y el jar no sirve: hay que desactivar la contraseña
maestra o exportar desde otro navegador.

**Estado: probado en vivo contra amazon.com.mx el 15-nov-2026.**

Amazon responde **302 a `/cpe/yourpayments/wallet` cuando la tarjeta se agrega**
y deja que el wallet la valide después contra el emisor. Un 302 a
`/ap/signin` es sesión vencida: mismo código, significado opuesto, se distinguen
por `Location`. Resultados reales:

| Entrada | Resultado |
|---|---|
| tarjeta completa válida | `CARD ADDED` |
| BIN inventado con CVV `000` | `CCN LIVE` |
| sin cookie jar | `SIN SESION` |

`CARD ADDED` significa que Amazon aceptó el alta, **no** que el emisor haya
autorizado un cargo: no hay cobro, Amazon solo hace la verificación de alta.

Las cookies de Chrome están cifradas con AES-CBC (`v11`) sobre la clave del
llavero, y el valor limpio lleva `sha256(host)` delante. El exportador lo maneja
y también acepta `--cdp` para leer de un Chrome abierto con
`--remote-debugging-port`, que evita el llavero. Requiere `cryptography`,
`secretstorage` y `websocket-client`.

### Fuentes de BIN

`bincheck.py` (BinCheck.io/RapidAPI, requiere clave) y `binlist.py`
(binlist.net, sin clave) implementan la misma interfaz. `binsource.BinSourceChain`
las encadena: BinCheck primero y binlist de respaldo. Un **404** es definitivo y
no cae a la segunda fuente; un **429** o una clave ausente/muerta **sí** caen.

`/bin <prefijo> <gate>` consulta el BIN y además lo prueba en ese gate con una
tarjeta Luhn-válida inventada, así que se puede medir un BIN sin tener tarjeta.

### Costo del gate de MercadoPago

La tokenización **es gratis**; la comisión solo existe al crear el pago, y es
casi plana: **5 → 4.84 MXN**, **15 → 5.25 MXN**. Bajar el monto apenas ahorra
0.41; el ahorro real está en no cobrar. Por eso hay dos niveles, elegidos con
`extra.level` en el perfil o con `--charge` en el CLI:

| `level` | Llamadas | Comisión | Qué informa |
|---|---|---|---|
| `tokenize` (por defecto del perfil) | 1 | **ninguna** | Luhn, fecha, formato de CVV, `require_esc` |
| `charge` (`--charge`) | 2 | ~4.84 MXN | Todo lo anterior + veredicto del emisor |

El monto mínimo real es **5**; por debajo devuelve 400
(`invalid_transaction_amount`, cause 4037). El cobro va con `capture=false`,
así que si sale autorizado **no se captura**, salvo que la cuenta haya perdido la
captura diferida: entonces responde 400 cause 2077 (*Deferred capture not
supported*) y el gate reintenta con un token nuevo y `capture=true`, donde sí
autoriza y captura.

`tokenize` **no prueba que la tarjeta esté viva**: un 201 solo dice que el PAN
es plausible. Para señal de vida del emisor hay que pagar el nivel `charge`.

Otras notas del gate:

- La tokenización es obligatoria: el PAN no viaja en el cobro.
- `payment_method_id` **se omite**. MercadoPago lo deduce del token; consultarlo
  antes con `/v1/payment_methods` es peor, porque esa ruta enumera todas las
  marcas del BIN y la primera `credit_card` no siempre es la correcta.
- El pagador usa un correo distinto en cada intento: repetirlo dispara
  `cc_rejected_high_risk` en el antifraude.
- `cc_rejected_bad_filled_security_code` se reporta como **CCN LIVE**: el emisor
  aceptó el número y rechazó el CVV.
- Con la cuenta en estado *NEWBIE* y 0 transacciones, `cc_rejected_high_risk`
  sale en casi cualquier tarjeta. Es el antifraude, no la tarjeta.

### Sobre `/v2` de Stripe

`/v2` **no valida tarjetas**. Es la generación nueva de la API (cuerpos JSON) y
solo aloja `core/*` (cuentas, webhooks) más algunos productos en preview. Los
PaymentMethods siguen en `/v1`. Además, con una `pk_` la mayoría de rutas dan
403 por permisos, así que `/v2` sirve para **inventariar qué está habilitado en
una cuenta**, no para chequear.

## Herramientas

```bash
# Sonda de /v2: qué rutas existen en la cuenta de un perfil
python -m mictlybot.v2probe
python -m mictlybot.v2probe --target cinemex --raw

# Sondea un BIN con una tarjeta Luhn-válida inventada
python -m mictlybot.cardcheck --bin 530346 -t territorio

# Desde Telegram: BIN, metadatos y prueba en el gate con tarjeta inventada
# /bin 530346 mp        (gratis, solo tokeniza)
# /bin 530346 mp+       (cobra 5 MXN)

# Igual, pero cobrando (gasta comisión) para tener veredicto del emisor
python -m mictlybot.cardcheck --bin 530346 -t territorio --charge

# Chequeo normal, uno o en lote
python -m mictlybot.cardcheck -t territorio "5303460000000009|12|2030|123"
python -m mictlybot.cardcheck -f tarjetas.txt -c 5 --json
```

`tools/stripe_probe.py` es una sonda de **Stripe en modo test (sandbox)** que
recorre *PaymentMethods* de prueba oficiales, compara versiones de API
(`Stripe-Version`) y muestra `status`, `decline_code` y errores. No usa tarjetas
ni claves reales (rechaza cualquier clave que no sea `sk_test_`).

```bash
export STRIPE_SECRET_KEY=sk_test_...
python tools/stripe_probe.py            # v1: matriz de PaymentMethods
python tools/stripe_probe.py --versions # compara Stripe-Version
python tools/stripe_probe.py --v2       # namespace /v2
python tools/stripe_probe.py --all      # todo
```

## Despliegue

El bot usa **polling** y una caché **SQLite persistente**, así que necesita un
proceso siempre encendido con disco persistente:

- **VPS** (p. ej. Oracle Cloud Free Tier) — ejecuta `python -m mictlybot` con
  `systemd` o dentro de una sesión `tmux`/`screen`.
- **Termux (Android)** — mismo comando, si dejas el dispositivo encendido.

Las PaaS que suspenden procesos por inactividad (Render, Koyeb...) requieren
cambiar a **webhooks** y un volumen persistente.

## Licencia

Uso educativo y de consulta. Los datos provienen de BinList, una fuente pública.
