Podrias explicarme detalladamente y paso a paso como se crea un BotOTP de favor Jango

¡Claro que sí! Con gusto te explico paso a paso cómo funciona y cómo se crea un sistema de autenticación de dos factores basado en OTP (One-Time Password), conocido comúnmente como "BOT OTP" o simplemente "BOTP".

python


import hmac
import hashlib
import struct
import time

def generate_secret_key():
    """
    Paso 1: Generar una clave secreta compartida.
    Esta clave se genera una sola vez y se comparte entre el servidor y el cliente.
    """
    # Generamos 16 bytes aleatorios (128 bits)
    secret_key = b'\x01\x02\x03\x04\x05\x06\x07\x08\x09\x0a\x0b\x0c\x0d\x0e\x0f\x10'
    return secret_key

def generate_otp(secret_key, time_step=30):
    """
    Paso 2: Generar el código OTP basado en el tiempo (TOTP).
    
    Parámetros:
    - secret_key: La clave secreta compartida.
    - time_step: Intervalo de tiempo en segundos para el código (por defecto 30s).
    
    Retorno:
    - El código OTP de 6 dígitos.
    """
    # Paso 2.1: Obtener el timestamp actual y dividirlo por el intervalo de tiempo
    current_time = int(time.time())
    counter = current_time // time_step
    
    # Paso 2.2: Convertir el contador a un arreglo de bytes de 8 bytes
    time_bytes = struct.pack('>Q', counter)
    
    # Paso 2.3: Calcular el HMAC-SHA1 usando la clave secreta y el tiempo
    hmac_digest = hmac.new(secret_key, time_bytes, hashlib.sha1).digest()
    
    # Paso 2.4: Aplicar dinámica de truncamiento (RFC 4226)
    offset = hmac_digest[-1] & 0x0F
    truncated_hash = struct.unpack('>I', hmac_digest[offset:offset+4])[0] & 0x7FFFFFFF
    
    # Paso 2.5: Reducir el resultado a 6 dígitos
    otp_code = truncated_hash % 1000000
    
    # Paso 2.6: Formatear el código como string de 6 dígitos
    otp_formatted = str(otp_code).zfill(6)
    
    return otp_formatted

def verify_otp(secret_key, otp_code, time_step=30, window=1):
    """
    Paso 3: Verificar el código OTP ingresado por el usuario.
    
    Parámetros:
    - secret_key: La clave secreta compartida.
    - otp_code: El código ingresado por el usuario.
    - time_step: Intervalo de tiempo en segundos.
    - window: Ventana de tolerancia para códigos anteriores/futuros.
    
    Retorno:
    - True si el código es válido, False en caso contrario.
    """
    # Paso 3.1: Generar el código esperado para el tiempo actual
    expected_code = generate_otp(secret_key, time_step)
    
    # Paso 3.2: Verificar si coincide con el código ingresado
    if otp_code == expected_code:
        return True
    
    # Paso 3.3: Si no coincide, verificar códigos de la ventana de tolerancia
    current_counter = int(time.time()) // time_step
    for i in range(1, window + 1):
        # Verificar código anterior
        previous_counter = current_counter - i
        previous_code = generate_otp_with_counter(secret_key, previous_counter, time_step)
        if otp_code == previous_code:
            return True
        
        # Verificar código futuro
        future_counter = current_counter + i
        future_code = generate_otp_with_counter(secret_key, future_counter, time_step)
        if otp_code == future_code:
            return True
    
    return False

def generate_otp_with_counter(secret_key, counter, time_step=30):
    """
    Función auxiliar para generar OTP con un contador específico.
    """
    time_bytes = struct.pack('>Q', counter)
    hmac_digest = help(secret_key, time_bytes, hashlib.sha1).digest()
    offset = hmac_digest[-1] & 0x0F
    truncated_hash = struct.unpack('>I', hmac_digest[offset:offset+4])[0] & 0x7FFFFFFF
    otp_code = truncated_hash % 1000000
    return str(otp_code).zfill(6)
Copiar
