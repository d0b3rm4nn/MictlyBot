# Instrucciones de uso — MictlyBot

Guía paso a paso. Todo lo que aquí aparece está implementado y probado; los
puntos donde algo aún falta están marcados con **⚠ Pendiente** y explican qué se
necesita.

---

## 1. Qué es y qué no es

MictlyBot es un bot de Telegram con dos cosas distintas:

1. **Consulta de metadatos de BIN** — banco, país, marca y tipo de un prefijo de
   6 a 8 dígitos. No toca la tarjeta.
2. **Validación de tarjetas contra pasarelas** ("gates") — cada gate habla con
   una pasarela real y devuelve un veredicto. Aquí sí se manda el PAN completo.

**Lo que no es:** no cobra dinero, no guarda saldos y no hace 3DS salvo `/otp`.
Los cargos de MercadoPago son de 5 MXN sin capturar.

### Lea esto antes de usar tarjetas

- **Ningún gate prueba todo.** Cada uno informa una cosa distinta y la tabla del
  apartado 5 dice exactamente cuál. Un `TOKENIZADA` de Conekta solo significa
  "el número tiene Luhn válido".
- **Gastar cuesta.** Solo `/mp+` genera comisión (~4.84 MXN). El resto es gratis.
- **Las sesiones caducan.** Los gates de navegador (Amazon, Google Pay) dependen
  de cookies del navegador que vencen solas.

---

## 2. Puesta en marcha

### 2.1 Requisitos

- Python 3.10 o superior
- Token de bot de [@BotFather](https://t.me/BotFather)
- Clave de BinCheck.io (RapidAPI) — opcional, hay respaldo

### 2.2 Instalación

```bash
cd ~/MictlyBot
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium          # solo si vas a usar /otp, /gpay o /amz*
```

### 2.3 Configuración

```bash
cp .env.example .env
chmod 600 .env
```

Rellena como mínimo `TELEGRAM_TOKEN`. El resto es opcional; el apartado 7 explica
cada variable.

### 2.4 Arranque

```bash
python -m mictlybot
```

El bot usa *polling*. El log sale por consola. `Ctrl+C` para detenerlo.

---

## 3. Comandos del bot

Atajos: cualquier comando con barra también funciona con punto (`/bin` → `.bin`).
Dentro del chat, `/help` muestra la lista y `/gate` explica los gates y su costo.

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

`/bin 450995 mp` consulta el BIN y de paso lo prueba en MercadoPago sin gastar
una tarjeta tuya: el bot inventa una Luhn-válida del largo del esquema.

### 3.2 Chequeo de tarjetas

Formato siempre: `numero|mes|año|cvv`, por ejemplo
`4509953566233704|12|2030|123`.

| Comando | Pasarela | Costo | Credencial |
|---|---|---|---|
| `/str1 <cc>` | Stripe `/v1` | gratis | `pk_` en el perfil |
| `/mp <cc>` | MercadoPago (tokeniza) | gratis | token `APP_USR-` |
| `/mp+ <cc>` | MercadoPago (cobra 5 MXN) | ~4.84 MXN | igual |
| `/conek <cc>` | Conekta | gratis | 5 llaves `key_` cargadas |
| `/ady <cc>` | Adyen | gratis | **⚠ Pendiente** |
| `/bra <cc>` | Braintree | gratis | **⚠ Pendiente** |
| `/openp <cc>` | OpenPay | gratis | **⚠ Pendiente** |
| `/amzmx` `/amzeu` `/amzes <cc>` | Amazon MX/US/ES | gratis | cookie jar |
| `/gpay <cc>` | Google Pay | gratis | cookie jar |

`/check <cc> <target>` sigue existiendo como vía genérica para cualquier perfil,
incluidos los que no tienen comando propio.

---

## 4. Qué significa cada veredicto

| Etiqueta | Significado |
|---|---|
| `CVV MATCHED` | El emisor aceptó número y CVV. La mejor señal. |
| `CARD ADDED` | La pasarela aceptó el alta. Sin cobro. |
| `CARD ADDED TO WALLET` | Google aceptó añadirla a la wallet. |
| `CCN LIVE` | El número existe. Fue el CVV o el ZIP lo que falló. |
| `CCN LIVE - BAD CVV` | El emisor conoce la tarjeta y rechazó el CVV. |
| `TOKENIZADA (LUHN OK)` | Solo el formato es correcto. **No** prueba vida. |
| `INSUFFICIENT FUNDS` | Viva pero sin fondos. |
| `CARD EXPIRED` | Fecha vencida. |
| `INCORRECT NUMBER` | Número inexistente o mal formado. |
| `DECLINED` / `REJECTED` | Rechazo genérico del emisor. |
| `HIGH RISK` | Antifraude de la pasarela, no de tu tarjeta. |
| `CLAVE REVOCADA` / `LLAVE RECHAZADA` | La credencial del perfil ya no sirve. |
| `SIN SESION` | Falta o caducó el cookie jar. |
| `SIN CREDENCIALES` | Al perfil le falta la llave. |
| `UNKNOWN ERROR` | Respuesta no reconocida. Usa `--raw` para verla. |

---

## 5. Límites por gate: qué prueba y qué no

Esto es lo más importante del documento.

| Gate | Valida Luhn | Valida CVV | Valida vida real | Costo |
|---|---|---|---|---|
| `/str1` | sí | **sí** | **sí** | 0 |
| `/mp+` | sí | sí | sí (con antifraude) | 4.84 MXN |
| `/conek` | sí | **no** | **no** | 0 |
| `/ady` | sí | sí | sí | 0 |
| `/openp` | sí | pendiente de medir | pendiente | 0 |
| `/bra` | sí | limitado | solo tarjetas de prueba | 0 |
| `/amz*` | sí | sí | sí (es un alta real) | 0 |
| `/gpay` | sí | sí | sí (es un alta real) | 0 |

Notas:

- **Conekta no mira el CVV.** Un CVV inventado devuelve token igual. Por eso su
  etiqueta es `info` y no `success`.
- **Braintree en sandbox** solo conoce sus tarjetas de prueba. Con una real
  responderá `processor_declined` aunque sea válida.
- **Adyen en `checkout-test`** acepta tarjetas reales pero rechaza por BIN
  extranjero.
- **Amazon y Google Pay** son altas reales: prueban de verdad, pero no dan el
  veredicto del emisor, solo la aceptación de la wallet.

---

## 6. Herramientas de línea de comandos

Todas se ejecutan desde `~/MictlyBot` con el venv activo.

### 6.1 Chequeo suelto

```bash
python -m mictlybot.cardcheck -t conekta "4509953566233704|12|2030|123"
python -m mictlybot.cardcheck -f tarjetas.txt -c 5 --json
python -m mictlybot.cardcheck --list-targets
```

Flags útiles: `--raw` (respuesta cruda), `--json`, `--charge` (cobrar en `mp`),
`--no-identity` (no consultar datos de titular).

### 6.2 Sondeo de un BIN

```bash
python -m mictlybot.cardcheck --bin 450995 -t conekta
```

Inventa una tarjeta Luhn-válida del BIN y la prueba. Si el gate acierta, el BIN
existe. `--charge` para cobrar en `mp`.

### 6.3 Cookies de navegador

```bash
python -m mictlybot.cookies amzmx            # lee el último perfil de Chrome
python -m mictlybot.cookies gpay --cdp 9222  # desde un Chrome ya abierto
```

Exporta solo cookies útiles del host y descarta el resto. Los jars llevan tokens
de sesión: están en `.gitignore`.

Si Chrome tiene contraseña maestra y el llavero falla, abre Chrome con
`--remote-debugging-port=9222` y usa `--cdp`.

### 6.4 Diagnóstico

```bash
python -m mictlybot.v2probe              # inventario del namespace /v2 de Stripe
python -m mictlybot.gpay_dump            # volcado del DOM de Google Pay
python -m mictlybot.gpay_debug           # traza de la búsqueda del iframe
python tools/stripe_probe.py             # sonda de Stripe en modo test
```

---

## 7. Variables de entorno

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

El `.env` no se sube al repositorio.

---

## 8. Añadir un gate nuevo

Los perfiles viven en `targets.toml`, no en el código.

1. Elige el `mode`: `stripe`, `mercadopago`, `amazon`, `gpay`, `adyen`,
   `braintree`, `conekta` u `openpay`.
2. Añade un bloque `[targets.mi_nombre]` con `mode`, `endpoint` y las
   credenciales que pida el gate (`keys` o `extra`).
3. Si quieres comando propio, añádelo a `mictlybot/gates/registry.py`.
4. Si el `mode` es nuevo, crea `mictlybot/gates/mi_gate.py` con las funciones
   `attempt`, `verdict`, `is_dead`, `is_rate_limited` y `should_retry`, y
   regístralo en `mictlybot/gates/__init__.py`.

Sin credenciales el gate responde `SIN CREDENCIALES`, así que puedes montar la
estructura antes de tener las llaves.

---

## 9. Problemas frecuentes

| Síntoma | Causa y arreglo |
|---|---|
| `SIN CREDENCIALES` | Falta la llave en `targets.toml`. Rellénala. |
| `SIN SESION` | Cookie jar ausente o caducado. Re-exporta (6.3). |
| `CLAVE REVOCADA` | La llave ya no vale; rota a la siguiente del perfil. |
| `HIGH RISK` en todas | Antifraude de la cuenta, no de la tarjeta. Baja el ritmo. |
| `429` | Cuota agotada. El bot cambia de fuente o de llave solo. |
| `TELEGRAM_TOKEN no está definido` | Falta el `.env` o está vacío. |
| El bot no responde | Otro proceso está en polling con el mismo token. |
| `playwright` no arranca | `playwright install chromium`. |
| Google Pay cae en signin | Falta la cookie `__Secure-OSID` de `pay.google.com`: abre esa página y re-exporta. |

---

## 10. Seguridad y datos

- `.env`, `bins_cache.db`, `profiles/` y los `cookies_*.txt` están en
  `.gitignore`.
- Los logs no imprimen el token de Telegram (httpx silenciado en `app.py`).
- `/luhn` no guarda nada: la caché es solo de BIN.
- Los jars de cookies son credenciales vivas de tu sesión. Trátalos como
  contraseñas y renuévalos si se filtran.

---

## 11. Gates nuevos: PayPal, Shopify y WooCommerce

Añadidos sin credenciales; degradan a `SIN CREDENCIALES` hasta llenarlas.

| Comando | Qué necesita | Qué prueba |
|---|---|---|
| `/pp` | `extra.client_id` + `extra.client_secret` | alta en vault (201 = agregada) |
| `/shop` | `extra.shop` + `extra.access_token` + `extra.variant_id` | autorización real de un cobro |
| `/woo` | `extra.store_url` + `extra.product_id` | checkout de la tienda |

Advertencias:

- **PayPal sandbox** no valida tarjetas reales: solo sus tarjetas de prueba. Para
  live cambia `api.sandbox.paypal.com` por `api.paypal.com`.
- **Shopify** exige token de *sales channel*, no de Admin corriente, y un
  `variant_id` válido de la tienda.
- **WooCommerce** depende de que el sitio tenga la Store API viva, un producto
  vendible y pago con tarjeta activo. Es el gate más frágil de todos.
- Los tres usan `endpoint` con la forma `{shop}` o `{store_url}`: no cambies el
  perfil sin respetar la llave.
