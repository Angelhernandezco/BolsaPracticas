"""Práctica 09: cierre automático de convocatorias (Bolsa Prácticas).

Invocaciones:
  - HTTP GET por Function URL: consulta pública, sin escrituras.
  - EventBridge Scheduler: {"action": "close"}, actualización interna.
  - Consola Lambda: {"action": "preview"} o {"action": "close"}.

Requiere en PostgreSQL: convocatoria.estado, convocatoria.fecha_limite (date)
y convocatoria.fecha_cierre (timestamptz).
Estado abierto: ABIERTA. Estado cerrado: CERRADA (verificar restricciones).
"""

import json
import logging
import os
import ssl

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# La aplicacion guarda fecha_limite como DATE y la interpreta en
# America/Mazatlan. Se cierra al dia siguiente de la fecha limite.
# La expresion SQL usa la zona horaria explicita y deja sin cambios las fechas
# limite nulas.
CONDITION = """
    estado = 'ABIERTA'
    AND fecha_limite IS NOT NULL
    AND fecha_limite < (CURRENT_TIMESTAMP AT TIME ZONE 'America/Mazatlan')::date
"""

PREVIEW_SQL = f"SELECT COUNT(*) FROM public.convocatoria WHERE {CONDITION}"
CLOSE_SQL = f"""
    WITH cerradas AS (
        UPDATE public.convocatoria
        SET estado = 'CERRADA', fecha_cierre = CURRENT_TIMESTAMP
        WHERE {CONDITION}
        RETURNING 1
    )
    SELECT COUNT(*) FROM cerradas
"""


def _database_credentials():
    # El rol de ejecución de Lambda proporciona las credenciales AWS al SDK.
    import boto3

    try:
        response = boto3.client("secretsmanager").get_secret_value(
            SecretId=os.environ["DB_SECRET_NAME"]
        )
        secret = json.loads(response["SecretString"])
        if not isinstance(secret, dict):
            raise ValueError("Formato inválido")
        username, password = secret.get("username"), secret.get("password")
        if not all(isinstance(value, str) and value.strip() for value in (username, password)):
            raise ValueError("Credenciales inválidas")
        return username, password
    except Exception:
        # Nunca propagar el contenido ni las excepciones originales del SDK o JSON.
        raise RuntimeError("No se pudieron obtener las credenciales de base de datos") from None


def _connect():
    # Import dentro de la función para permitir pruebas unitarias sin instalar pg8000.
    import pg8000.dbapi

    required = ("DB_HOST", "DB_NAME", "DB_SECRET_NAME")
    missing = [key for key in required if not os.environ.get(key)]
    if missing:
        raise RuntimeError("Faltan variables de configuración: " + ", ".join(missing))

    username, password = _database_credentials()

    # El certificado raíz se descarga del trust store OFICIAL de Amazon RDS
    # y se coloca en la raíz del archivo ZIP de despliegue.
    certificate = os.environ.get("RDS_CA_BUNDLE", "/var/task/global-bundle.pem")
    tls = ssl.create_default_context(cafile=certificate)

    return pg8000.dbapi.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "5432")),
        database=os.environ["DB_NAME"],
        user=username,
        password=password,
        ssl_context=tls,
        timeout=5,
        application_name="practica09-cierre-convocatorias",
    )


def _execute(action):
    connection = _connect()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute(CLOSE_SQL if action == "close" else PREVIEW_SQL)
            amount = int(cursor.fetchone()[0])
            if action == "close":
                connection.commit()
            else:
                connection.rollback()  # Finaliza la transacción de solo lectura.
            return amount
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
    finally:
        connection.close()


def _http_response(code, data, headers=None):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json; charset=utf-8", **(headers or {})},
        "body": json.dumps(data, ensure_ascii=False),
    }


def lambda_handler(event, context):
    if not isinstance(event, dict):
        raise ValueError("El evento debe ser un objeto JSON")
    # Un evento con indicios HTTP incompletos nunca se considera interno.
    is_http = any(key in event for key in ("requestContext", "httpMethod", "rawPath")) or event.get("version") == "2.0"

    # NINGÚN evento HTTP permite escrituras: el usuario público solo ve un contador.
    if is_http:
        request_context = event.get("requestContext")
        http_context = request_context.get("http") if isinstance(request_context, dict) else None
        if not isinstance(http_context, dict) or not isinstance(http_context.get("method"), str):
            return _http_response(400, {"error": "Evento HTTP inválido"})
        if http_context.get("method") != "GET":
            return _http_response(405, {"error": "Método no permitido"}, {"Allow": "GET"})
        action = "preview"
    else:
        action = event.get("action", "preview")
        if action not in ("preview", "close"):
            raise ValueError("Acción no permitida")

    try:
        amount = _execute(action)
    except Exception:
        # No registrar el texto ni el traceback del driver: puede contener secretos.
        logger.error("Falló operación de convocatorias action=%s", action)
        if is_http:
            return _http_response(503, {"error": "Servicio temporalmente no disponible"})
        # Lambda registra las excepciones no controladas; suprimir también la causa.
        # Sigue siendo un fallo para que Scheduler conserve los reintentos.
        raise RuntimeError("Servicio temporalmente no disponible") from None

    result = {
        "status": "ok",
        "action": action,
        "convocatorias_cerradas" if action == "close" else "convocatorias_vencidas": amount,
    }
    logger.info("Práctica09 action=%s registros=%s", action, amount)
    return _http_response(200, result) if is_http else result
