# Práctica 09: cierre automático de convocatorias

Función independiente de **Bolsa de Prácticas** que consulta y cierra convocatorias vencidas en Amazon RDS PostgreSQL. Se conserva la implementación Python existente; AWS Lambda permite ejecutar esta tarea semanal sin mantener un proceso adicional encendido y ofrecer una interfaz HTTP de consulta para la práctica.

El equipo informó que la función desplegada recupera las credenciales mediante Secrets Manager y fue validada con una invocación preview. Esta revisión no modifica AWS ni la base de datos; no se ha comparado byte por byte el paquete desplegado con este código.

## Arquitectura y relación con el repositorio

```text
EventBridge Scheduler -- invocación IAM {"action":"close"} --> Lambda
Function URL (AWS_IAM) -- GET preview autenticado ----------> Lambda
                                                            |
                                                       Secrets Manager (IAM) + VPC + TLS
                                                            |
                                                  RDS PostgreSQL
                                                  public.convocatoria
```

La función usa directamente PostgreSQL mediante `pg8000`. Comparte las entidades y estados del backend de Bolsa de Prácticas, pero su paquete y dependencias son independientes de Express/Prisma. La rama `feat/backend-bolsa-practicas` contiene el esquema PostgreSQL contrastado durante la revisión. El `index.js` existente en la raíz de `main` utiliza DynamoDB: **esta Lambda no actualiza esa tabla DynamoDB ni sincroniza ambas bases**.

## Configuración existente informada por el equipo

| Parámetro | Valor |
|---|---|
| Nombre Lambda | `bolsapracticas-cierre-convocatorias` |
| Región | `us-east-1` |
| Runtime / arquitectura | Python 3.13 / x86_64 |
| Memoria / timeout | 256 MB / 10 segundos |
| Handler | `lambda_function.lambda_handler` |
| Persistencia | Amazon RDS PostgreSQL |
| Red y registros | VPC privada y CloudWatch Logs |
| Interfaz pública | Function URL nueva con AWS_IAM, según el equipo |

Estos datos y el funcionamiento desplegado fueron reportados por el equipo. En esta integración solo se ejecutaron verificaciones locales, sin consultar la configuración de AWS.

## Archivos

```text
lambda/cierre-convocatorias/
├── lambda_function.py          # Handler, SQL y conexión TLS
├── requirements.txt            # Dependencias fijadas y hashes de wheels
├── build.ps1                   # Construye el ZIP desde Windows
├── .gitignore                  # Excluye entorno, secretos y artefactos
├── README.md
├── sql/01_diagnostico.sql       # Consultas de diagnóstico; no se ejecutan al iniciar
└── tests/test_lambda_function.py
```

`build/`, `.venv/`, cachés y `lambda_cierre_convocatorias.zip` son artefactos locales, no se versionan. El certificado público `global-bundle.pem` se descarga durante el build y queda dentro del ZIP; no es una llave privada.

## Requisitos y preparación

Para desarrollar o empaquetar: Windows PowerShell 5.1 o PowerShell 7, Python **3.13 de 64 bits** con pip y acceso HTTPS a PyPI y al trust store de RDS. Los tests usan solo la biblioteca estándar y no necesitan credenciales, AWS ni PostgreSQL.

Desde este directorio:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: -r .\requirements.txt
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\build.ps1
```

No es necesario activar el entorno virtual. Si PowerShell bloquea scripts, usa el mecanismo de ejecución de scripts autorizado por tu equipo; no cambies la política global. Las instalaciones de dependencias quedan aisladas en `.venv` o `build`.

También puede indicarse otro intérprete aislado Python 3.13:

```powershell
.\build.ps1 -Python 'RUTA_AL_ENTORNO\Scripts\python.exe'
```

El build resuelve rutas desde su propia ubicación, no depende del directorio actual ni de rutas absolutas del autor.

## Variables de entorno y conexión RDS

Configurar externamente en Lambda, sin guardar valores reales en Git:

| Variable | Uso |
|---|---|
| `DB_HOST` | Endpoint DNS de RDS, sin puerto |
| `DB_PORT` | Puerto PostgreSQL; opcional, predeterminado `5432` |
| `DB_NAME` | Nombre de la base |
| `DB_SECRET_NAME` | Nombre o ARN del secreto de Secrets Manager |
| `RDS_CA_BUNDLE` | Opcional: ruta al bundle CA; predeterminado `/var/task/global-bundle.pem` |

`DB_HOST`, `DB_NAME` y `DB_SECRET_NAME` son obligatorias. El valor de `DB_SECRET_NAME` puede ser `bolsapracticas/lambda/cierre-convocatorias/db`. El secreto debe contener un objeto JSON con los campos `username` y `password` como cadenas no vacías; se permiten otros campos. No se usan `DB_USER` ni `DB_PASSWORD` como alternativa. El SDK boto3 invoca `GetSecretValue` con las credenciales del rol de ejecución y obtiene el secreto en cada conexión; no se escribe su contenido en logs. El secreto real no se consultó durante las pruebas locales. La conexión de PostgreSQL sigue autenticándose con ese usuario y contraseña, no mediante autenticación IAM de base de datos. La conexión usa TLS con verificación de certificado y hostname mediante `ssl.create_default_context`, timeout de conexión de cinco segundos y `application_name=practica09-cierre-convocatorias`. No se desactiva la validación TLS.

La red y los grupos de seguridad existentes deben permitir a Lambda llegar a RDS. El rol IAM de ejecución permite los accesos de AWS correspondientes; las operaciones SQL se autorizan con el usuario PostgreSQL, que necesita acceso al esquema, lectura de las columnas consultadas y actualización de `estado`. No se crean usuarios, permisos ni recursos mediante este código.

El archivo `sql/01_diagnostico.sql` es una herramienta opcional para inspección autorizada; no es una migración y no debe ejecutarse como requisito de las pruebas locales.

## Acciones y reglas SQL

Invocación directa de consulta:

```json
{"action": "preview"}
```

Respuesta, por ejemplo:

```json
{"status": "ok", "action": "preview", "convocatorias_vencidas": 0}
```

Ejecuta únicamente `SELECT COUNT(*)` y finaliza la transacción con rollback, sin modificar registros.

Invocación directa autorizada de cierre, usada por Scheduler:

```json
{"action": "close"}
```

Respuesta, por ejemplo:

```json
{"status": "ok", "action": "close", "convocatorias_cerradas": 1}
```

La operación utiliza un único UPDATE con CTE para contar las filas modificadas y confirma la transacción:

```sql
UPDATE public.convocatoria
SET estado = 'CERRADA', fecha_cierre = CURRENT_TIMESTAMP
WHERE estado = 'ABIERTA'
  AND fecha_limite IS NOT NULL
  AND fecha_limite < (CURRENT_TIMESTAMP AT TIME ZONE 'America/Mazatlan')::date;
```

Las columnas y estados coinciden con el esquema PostgreSQL actual: `id_convocatoria`, `titulo`, `estado`, `fecha_limite DATE` y `fecha_cierre TIMESTAMPTZ`; estados `BORRADOR`, `ABIERTA`, `CERRADA`. La comparación usa `America/Mazatlan` y cierra la convocatoria al día siguiente de su fecha límite, igual que el backend. No actualiza borradores, fechas futuras, fechas nulas ni filas ya cerradas. Si no hay coincidencias, devuelve cero. Una segunda ejecución no vuelve a actualizar las filas que ya cerró, salvo cambios externos posteriores.

Un objeto vacío conserva el comportamiento predeterminado `preview`. Acciones desconocidas o eventos directos que no sean objetos se rechazan con `ValueError`, sin consultar la base. No se interpolan entradas de la solicitud en el SQL.

## Interfaz HTTP pública

AWS construye el evento de Function URL con `requestContext.http`. El handler distingue ese contexto de la invocación directa:

- GET siempre ejecuta `preview`, incluso si el cuerpo, la acción superior o la query piden `close`.
- POST, PUT, PATCH, DELETE, HEAD y OPTIONS devuelven **405**, con `Allow: GET`, sin conexión a PostgreSQL.
- Eventos con indicios HTTP pero contexto incompleto devuelven **400** y nunca se convierten en cierre interno.
- GET devuelve **200** con JSON; un fallo de base devuelve **503** con un mensaje genérico.

El cuerpo y la query no se interpretan como comandos. Tampoco existe una ruta HTTP de cierre. La autorización de invocaciones directas depende de los permisos IAM externos; el campo `action` no sustituye esa autorización.

Durante las primeras pruebas se usó una Function URL con autorización NONE, que después se eliminó. Según el equipo se creó una nueva URL con AWS_IAM: una solicitud anónima recibió 403 y un GET firmado respondió 200 con preview. La autorización y los permisos IAM deben mantenerse controlados para reducir el riesgo de invocaciones no deseadas y costos.

## EventBridge Scheduler existente

| Campo | Valor informado |
|---|---|
| Nombre | `cierre-semanal-convocatorias` |
| Estado | Deshabilitado después de las pruebas, según el equipo |
| Expresión | `cron(0 8 ? * MON *)` |
| Zona horaria | `America/Mazatlan` |
| Ejecución | Lunes a las 08:00 de esa zona |
| Target | `bolsapracticas-cierre-convocatorias` |
| Payload | `{"action":"close"}` |

Se documenta la programación existente: **no se crea ni se modifica**. Su rol de invocación requiere los permisos externos correspondientes. Un fallo directo se propaga como error genérico para que no se convierta en un éxito ficticio; los reintentos y su política siguen dependiendo de la configuración externa de Scheduler.

## Empaquetado

`build.ps1` verifica Python 3.13 de 64 bits y limpia únicamente los artefactos de este módulo, rechazando destinos que sean enlaces. Instala wheels para Linux x86_64/Python 3.13 con `--require-hashes` y `--no-compile`; instala versiones fijadas de pg8000, boto3 y todas sus dependencias transitivas. Después copia el handler, descarga el CA oficial y verifica su SHA-256 antes de comprimir.

Si AWS actualiza el bundle público, el build falla hasta revisar el nuevo archivo y actualizar su huella mediante un cambio versionado. No se debe omitir esa verificación. Las versiones y hashes permiten reconstruir el mismo conjunto de fuentes y dependencias; el ZIP no se promete idéntico byte por byte debido a los timestamps del archivo.

Salida: `lambda_cierre_convocatorias.zip`, con `lambda_function.py`, `global-bundle.pem`, paquetes y metadatos/licencias en la raíz. No incluye tests, README, `.env`, `.venv` ni bytecode. El script **no sube el ZIP ni despliega la función**.

## Pruebas y seguridad

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

La batería cubre acciones, cero resultados, intentos de cierre HTTP, métodos rechazados, eventos malformados, SQL esperado, commit/rollback, limpieza de recursos, fallos de conexión/ejecución/commit y parámetros TLS mediante mocks. Se verifica que un secreto ficticio no aparezca en respuestas, logs ni el traceback visible de un fallo directo.

Los errores operativos no registran el texto o traceback del driver; las invocaciones directas reciben un `RuntimeError` genérico con la causa suprimida. Los logs de éxito solo incluyen acción y cantidad. No se registran eventos, contraseñas ni filas de la base. No publicar `.env`, llaves privadas o credenciales. El CA público es necesario para verificar RDS.

Las pruebas con mocks verifican las interacciones y el SQL enviado; **no demuestran su ejecución real en PostgreSQL, concurrencia, conectividad o permisos desplegados**. No ejecutar `close` contra producción para verificar esta integración.

## Resultados reales reportados por el equipo

El equipo informó que `preview` detectó una convocatoria vencida, `close` la cerró, PostgreSQL confirmó el cambio, la URL respondió JSON y Scheduler se habilitó durante la práctica y posteriormente se deshabilitó. Estas pruebas preceden a esta integración y **no fueron ejecutadas por el agente durante la revisión**.

| Memoria | Cinco duraciones preview (ms) | Promedio (ms) | Máxima memoria usada |
|---|---|---:|---:|
| 256 MB | 148.15, 153.41, 141.76, 140.07, 147.54 | 146.19 | 62 MB |
| 128 MB | 242.52, 260.20, 261.41, 277.52, 285.18 | 265.37 | 62 MB |

Ejecuciones reportadas con inicialización:

| Memoria | Duration (ms) | Init Duration (ms) |
|---|---:|---:|
| 128 MB | 4582.96 | 97.66 |
| 256 MB | 2183.45 | 91.61 |

La configuración final elegida por el equipo fue **256 MB** por su mejor latencia observada. Las duraciones totales incluyen ejecución y comunicación con RDS; no se atribuyen íntegramente al arranque en frío. Son muestras pequeñas, no pruebas de carga ni garantía de rendimiento.

## Cambios respecto del fuente original

- Se conserva la lógica de vencimiento, `pg8000`, TLS, handler, GET de consulta y payload de Scheduler.
- Las credenciales PostgreSQL se obtienen desde Secrets Manager mediante el rol de ejecución, sin alternativa con variables de contraseña.
- Se fija `public.convocatoria` para evitar depender de `search_path`.
- Se suprimen mensajes sensibles de errores tanto en logs propios como en el error directo propagado.
- Los eventos malformados y acciones desconocidas ahora se rechazan; antes podían convertirse silenciosamente en consulta o tratarse como directos.
- Se fijan versiones y hashes, se valida Python 3.13, se verifica el CA y se excluye bytecode del paquete.
- Se actualizan documentación y pruebas sin reconfigurar infraestructura.

Los rechazos de eventos inválidos y el texto de error directo cambian el comportamiento de esos casos. Los mensajes detallados del driver dejan de estar disponibles en logs: el diagnóstico operativo debe apoyarse en comprobaciones autorizadas de configuración y conectividad, sin publicar secretos. No se ha verificado que el ZIP generado sea idéntico al paquete desplegado en AWS.

## Limitaciones y evidencias académicas

La ejecución semanal permite que una convocatoria permanezca ABIERTA desde su vencimiento hasta la siguiente ejecución. La función no reemplaza validaciones del backend ni sincroniza DynamoDB. Los cinco segundos de conexión no constituyen un límite SQL completo; bloqueos o consultas lentas pueden agotar el timeout total de Lambda. No se añadieron pools ni nuevas capas de infraestructura. Las pruebas locales no verifican el formato real del secreto, los permisos IAM ni la conectividad de la VPC.

Para el reporte: adjuntar las capturas existentes de preview/close, confirmación SQL, GET público, configuración de Scheduler, registros CloudWatch de duración/inicialización y memoria; ocultar secretos e identificadores sensibles. Complementar con el enlace al Pull Request/commit, resultados de pruebas locales y listado del ZIP. No presentar pruebas locales como ejecución AWS ni fabricar mediciones.

Referencias oficiales: [eventos Function URL](https://docs.aws.amazon.com/lambda/latest/dg/urls-invocation.html), [certificados RDS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.SSL.html), [horarios Scheduler](https://docs.aws.amazon.com/scheduler/latest/UserGuide/schedule-types.html).

## Estado informado del despliegue

Según el equipo, la Lambda desplegada utiliza DB_SECRET_NAME y Secrets Manager, y preview funcionó después de retirar DB_USER y DB_PASSWORD. CloudTrail registró GetSecretValue mediante el rol de ejecución. Estas evidencias muestran el mecanismo en funcionamiento, pero no prueban por sí solas la identidad byte por byte entre el código publicado y el paquete desplegado. Para cualquier actualización posterior, respaldar antes el paquete y la configuración, verificar el acceso al secreto y probar preview sin exponer credenciales.

Formato oficial: [estructura JSON de secretos para RDS y Aurora](https://docs.aws.amazon.com/secretsmanager/latest/userguide/reference_secret_json_structure.html).
