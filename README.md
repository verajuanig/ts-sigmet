# TS-SIGMET

Aplicación de procesamiento de datos satelitales GOES-19 para la identificación y caracterización de objetos convectivos, con almacenamiento analítico en Amazon Redshift.

El proyecto implementa una arquitectura de datos Medallion (**Bronze, Silver y Gold**) y utiliza Apache Airflow para orquestar el procesamiento y la carga de los productos generados.

## 1. Objetivo

El producto analítico principal es un conjunto de objetos convectivos representados mediante polígonos geográficos.

La granularidad es:

> Un registro representa un polígono convectivo detectado en una escena del satélite GOES-19.

Cada ejecución procesa un único timestamp. Esto permite identificar, ejecutar y reprocesar escenas de manera independiente.

## 2. Arquitectura

```mermaid
flowchart TD
    A["NOAA AWS S3<br/>GOES-19"] --> B["Bronze<br/>Adquisición"]
    B --> C["Silver<br/>Control de calidad"]
    C --> D["NetCDF"]
    D --> E["Gold<br/>Detección y caracterización"]
    E --> F["GeoParquet"]
    F --> G["Amazon Redshift<br/>Modelo dimensional"]

    H["Apache Airflow"] -.-> B
    H -.-> C
    H -.-> E
    H -.-> G

    I["Docker"] -.-> H
    I -.-> B
    I -.-> C
    I -.-> E
    I -.-> G
```

### Componentes

- **NOAA AWS S3:** origen de los productos satelitales.
- **Python:** implementa la descarga y transformación de los datos.
- **Almacenamiento local:** conserva los productos intermedios y finales.
- **Apache Airflow:** administra las ejecuciones, dependencias, reintentos y reprocesamientos.
- **Docker:** proporciona los entornos de ejecución.
- **PostgreSQL:** almacena los metadatos de Airflow.
- **Amazon Redshift:** almacena el modelo dimensional para consultas analíticas.

## 3. Procesamiento de datos

### Bronze: adquisición

Módulo: `src/ts_sigmet/bronze.py`

Obtiene los siguientes productos de los buckets públicos de NOAA:

| Producto | Información |
|---|---|
| GLM-L2-LCFA | Ubicación de flashes de rayos |
| ABI-L2-CMIPF, Channel 13 | Temperatura de brillo infrarroja |
| ABI-L2-CTPF | Presión de los topes nubosos |

La búsqueda selecciona el archivo C13 y CTPF temporalmente más cercano al timestamp objetivo, con una tolerancia de seis minutos. Para GLM se recuperan los archivos correspondientes a una ventana de cinco minutos.

Las descargas se realizan concurrentemente y utilizan escritura atómica para evitar conservar archivos incompletos.

Los tres productos son requeridos para continuar el procesamiento.

### Silver: control de calidad y consolidación

Módulo: `src/ts_sigmet/silver.py`

Lee los productos Bronze, aplica controles de calidad y recorta la información al dominio geográfico configurado.

Dominio espacial:

| Límite | Valor |
|---|---:|
| Longitud mínima | -75.5° |
| Longitud máxima | -37.5° |
| Latitud mínima | -47.0° |
| Latitud máxima | -18.5° |

Procesamiento:

- **GLM:** filtrado geográfico y conservación de flashes con `flash_quality_flag == 0`.
- **ABI C13:** recorte espacial, conversión de Kelvin a Celsius y filtrado mediante `DQF == 0`.
- **ABI CTPF:** recorte espacial y filtrado mediante `DQF == 0`. La presión se conserva en las unidades de origen, interpretadas como hPa.

Los tres productos se consolidan en un único archivo NetCDF con grupos `GLM`, `ABI_C13` y `ABI_CTPF`.

Convención de nombre:

`producto_GOES_YYYYMMDDHHMM.nc`

### Gold: detección y caracterización

Módulo: `src/ts_sigmet/gold.py`

Consume exclusivamente el producto Silver y genera objetos convectivos mediante el siguiente procedimiento:

1. Construcción de una grilla geográfica regular y cálculo de la densidad de flashes (FED, por su sigla en ingles, Flash Extent Density).
2. Suavizado espacial mediante un filtro gaussiano.
3. Estimación de una reflectividad proxy a partir de FED.
4. Segmentación de regiones convectivas y generación de polígonos.
5. Cálculo de métricas geométricas y radiométricas.
6. Clasificación morfológica de los objetos.

Se calculan, entre otras, las siguientes métricas:

- Área y dimensiones geométricas.
- Relación de aspecto y orientación.
- Centroide.
- FED máximo.
- Reflectividad proxy máxima.
- Temperatura de brillo mínima.
- Presión mínima del tope nuboso.
- Nivel de vuelo y altura estimados.

Las categorías morfológicas implementadas son QLCS (Quasi-Linear Convective System), MCS (Mesoescale Convective System), CC (Cluster of Cells) e IC (Isolated Cell).

La reflectividad estimada es una aproximación basada en actividad eléctrica y no una medición directa de radar. Las estimaciones de nivel de vuelo y altura se basan en una aproximación de atmósfera estándar ISA.

El resultado es un GeoParquet con CRS `EPSG:4326`.

Convención de nombre:

`sigmet_YYYYMMDDHHMM_v1.parquet`

Cada registro incluye el satélite, timestamp de referencia, versión del algoritmo, geometría y métricas del objeto.

## 4. Almacenamiento analítico

Módulo: `src/ts_sigmet/redshift.py`

Los productos Gold se cargan en Amazon Redshift mediante un modelo dimensional.

### Dimensiones

| Tabla | Contenido |
|---|---|
| `dim_satellite` | Identificación del satélite |
| `dim_time` | Atributos temporales |
| `dim_scene` | Identificación de escena y versión del algoritmo |
| `dim_morphology` | Clasificación, descripción, peligros e impacto |

La dimensión de morfología implementa una estrategia SCD tipo 2 para conservar el historial de cambios en sus atributos.

### Tabla de hechos

`fact_convective_objects` almacena un registro por objeto convectivo detectado, con las claves de las dimensiones y sus métricas geométricas, radiométricas y de clasificación.

La geometría se transfiere como WKT y se construye mediante las funciones espaciales de Redshift.

La carga reemplaza los registros de hechos correspondientes a la escena y versión del algoritmo, permitiendo reprocesamientos sin acumular duplicados.

> **Importante:** Las tablas deben existir previamente en Redshift. Podés crearlas ejecutando el siguiente script SQL:

<details>
<summary><b>Ver script SQL para crear las tablas en Redshift</b></summary>


```sql
-- 1. DIMENSION: MORPHOLOGY
CREATE TABLE IF NOT EXISTS dim_morphology (
    morphology_sk BIGINT IDENTITY(1,1),
    morphology_code VARCHAR(20) NOT NULL,
    description VARCHAR(1000),
    hazards VARCHAR(8000),
    impact VARCHAR(8000),

    valid_from TIMESTAMP NOT NULL,
    valid_to TIMESTAMP,
    is_current BOOLEAN NOT NULL DEFAULT TRUE
)
DISTSTYLE AUTO
SORTKEY AUTO;

-- 2. DIMENSION: SATELLITE
CREATE TABLE IF NOT EXISTS dim_satellite (
    satellite_sk INTEGER IDENTITY(1,1),
    satellite_code VARCHAR(30) NOT NULL,
    satellite_name VARCHAR(100)
)
DISTSTYLE AUTO
SORTKEY AUTO;

-- 3. DIMENSION: TIME
CREATE TABLE IF NOT EXISTS dim_time (
    time_sk BIGINT IDENTITY(1,1),
    full_timestamp TIMESTAMP NOT NULL,
    full_date DATE NOT NULL,

    year SMALLINT,
    quarter SMALLINT,
    month SMALLINT,
    day SMALLINT,
    hour SMALLINT,
    minute SMALLINT,
    day_of_week SMALLINT,
    day_of_year SMALLINT
)
DISTSTYLE AUTO
SORTKEY AUTO;

-- 4. DIMENSION: SCENE
CREATE TABLE IF NOT EXISTS dim_scene (
    scene_sk BIGINT IDENTITY(1,1),
    scene_bk VARCHAR(150) NOT NULL,
    algorithm_version VARCHAR(50) NOT NULL
)
DISTSTYLE AUTO
SORTKEY AUTO;

-- 5. FACT TABLE
CREATE TABLE IF NOT EXISTS fact_convective_objects (
    object_sk BIGINT IDENTITY(1,1),

    -- Identificador original del GeoParquet
    source_object_id INTEGER NOT NULL,

    -- Claves de las dimensiones
    scene_sk BIGINT NOT NULL,
    satellite_sk INTEGER NOT NULL,
    time_sk BIGINT NOT NULL,
    morphology_sk BIGINT NOT NULL,

    -- Geometría y posición
    centroid_lon DOUBLE PRECISION,
    centroid_lat DOUBLE PRECISION,
    geometry GEOMETRY,

    -- Métricas geométricas
    area DOUBLE PRECISION,
    aspect_ratio DOUBLE PRECISION,
    major_axis_km DOUBLE PRECISION,
    minor_axis_km DOUBLE PRECISION,
    orientation INTEGER,

    -- Métricas meteorológicas
    max_ref DOUBLE PRECISION,
    max_fed DOUBLE PRECISION,
    min_ctt DOUBLE PRECISION,
    min_pressure_hpa DOUBLE PRECISION,
    max_fl INTEGER,
    max_height_km DOUBLE PRECISION
)
DISTSTYLE AUTO
SORTKEY AUTO;
``` 

</details>


## 5. Estructura del proyecto

```text
ts-sigmet/
├── .github/
│   └── workflows/
│       └── CICD.yml
├── orchestration/
│   ├── airflow/
│   │   └── dags/
│   │       └── sigmet.py
│   ├── Dockerfile.airflow
│   └── docker-compose.yml
|   └──.env.example
├── src/
│   └── ts_sigmet/
│       ├── __init__.py
│       ├── bronze.py
│       ├── silver.py
│       ├── gold.py
│       ├── redshift.py
│       └── constantes.py
├── tests/
│   └── test_gold.py
    └──producto_GOES_202612170500.nc
├── .dockerignore
├── .env.example
├── .gitignore
├── Dockerfile
├── pyproject.toml
├── README.md
├── DECISION.md
└── uv.lock
```

## 6. Instalación y configuración

### Requisitos

- Python 3.11 o superior.
- uv.
- Docker y Docker Compose.
- Acceso de red a los buckets públicos de NOAA.
- Acceso y credenciales de Amazon Redshift para realizar las cargas.

### Instalación local

Desde la raíz del repositorio:

```bash
uv sync --locked
```

### Variables de entorno

El proyecto utiliza dos archivos de configuración:

- `.env` en la raíz: configuración de Redshift.
- `orchestration/.env`: configuración de Airflow y Docker.

Las variables de Redshift son:

```dotenv
REDSHIFT_HOST=
REDSHIFT_PORT=5439
REDSHIFT_DATABASE=
REDSHIFT_USER=
REDSHIFT_PASSWORD=
REDSHIFT_SCHEMA=
```

Airflow requiere, entre otras, las siguientes variables:

```dotenv
AIRFLOW_FERNET_KEY=
AIRFLOW_API_SECRET_KEY=
AIRFLOW_JWT_SECRET=
AIRFLOW_ADMIN_USERNAME=
AIRFLOW_ADMIN_PASSWORD=
AIRFLOW_UID=
GOES_DATA_DIR=
DOCKER_SOCKET_PATH=
```

'AIRFLOW_FERNET_KEY' se debe generar corriendo 
```bash
docker run --rm --entrypoint python ts-sigmet-airflow:3.4.0 \
  -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
'AIRFLOW_API_SECRET_KEY'
```bash
openssl rand -hex 32
```
'AIRFLOW_JWT_SECRET'
```bash
openssl rand -hex 32
```

`GOES_DATA_DIR` debe indicar una ruta absoluta del host donde se almacenarán los productos Bronze, Silver y Gold.

`DOCKER_SOCKET_PATH` debe apuntar al socket Docker disponible en el host.


## 7. Ejecución con Docker

### Construcción de imágenes

Desde la raíz del repositorio:

```bash
docker build -t ts-sigmet:latest .
```

Construcción de la imagen de Airflow:

```bash
docker build \
  -t ts-sigmet-airflow:3.4.0 \
  -f orchestration/Dockerfile.airflow \
  orchestration/
```

### Inicialización y arranque

```bash
cd orchestration

docker compose up airflow-init
docker compose up -d
```

Consultar servicios:

```bash
docker compose ps
```

Consultar logs:

```bash
docker compose logs -f airflow-scheduler
```

La interfaz de Airflow estará disponible en:

`http://localhost:8080`

### Persistencia

El directorio `GOES_DATA_DIR` del host se monta en `/datos_goes` dentro de los contenedores de procesamiento.

Los archivos se comparten entre las etapas mediante este volumen. XCom transporta las rutas de los archivos, no sus contenidos.

## 8. Orquestación y reprocesamiento

DAG: `orchestration/airflow/dags/sigmet.py`

Identificador: `data_applications`

El flujo está compuesto por cuatro tareas secuenciales:

```text
bronze → silver → gold → redshift_load
```

La programación es horaria:

```python
schedule = "10 * * * *"
```

Cada ejecución procesa un único timestamp. El DAG permite indicar un timestamp específico mediante `dag_run.conf`:

```json
{
  "timestamp": "2026-12-15T17:00:00+00:00"
}
```

El valor debe incluir zona horaria y estar alineado a una hora exacta. Se normaliza a UTC.

La configuración incluye dos reintentos, cinco minutos entre reintentos y un máximo de una ejecución activa simultánea.

`catchup=False` evita la generación automática de ejecuciones históricas pendientes. Los reprocesamientos pueden solicitarse explícitamente mediante backfill.

## 9. Calidad de código y CI/CD

Workflow: `.github/workflows/CICD.yml`

Se ejecuta ante `push` y `pull_request` hacia `main`.

La integración continua incluye:

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest -v
```
Las pruebas automatizadas se describen en la sección Tests.

Si CI finaliza correctamente en `main`, se construye el paquete mediante `uv build` y se publica como artifact del workflow.

## 10. Tests

El proyecto incorpora pruebas automatizadas mediante **pytest**, orientadas principalmente a verificar los cálculos y resultados de la capa Gold, responsable de la identificación y caracterización de objetos convectivos.

Las pruebas se dividen en dos grupos:

**1. Tests unitarios**

Se utilizan datos geométricos y métricos controlados para comprobar el comportamiento de funciones específicas, independientemente de los productos satelitales de entrada.

Se verifican:
- La clasificación morfológica de los sistemas convectivos, contemplando las categorías QLCS, MCS, CC e IC.
- El cálculo de propiedades geométricas de los objetos, incluyendo área y dimensiones de sus ejes principales.

**2. Tests de integración sobre datos Silver**

Se utiliza un archivo NetCDF de referencia, correspondiente a un producto Silver de GOES-19, seleccionado por su tamaño reducido y por contener algunos objetos convectivos detectados.

A partir de este archivo se comprueba:
- La correcta lectura del producto y sus metadatos.
- La generación de la reflectividad proxy y la consistencia dimensional de las variables calculadas.
- La extracción de objetos convectivos y la generación de sus métricas.
- La validez geométrica de los polígonos y la consistencia de sus principales atributos, incluyendo área, reflectividad máxima, densidad de descargas eléctricas y clasificación morfológica.

El archivo de referencia se almacena en `tests/`, permitiendo ejecutar estas pruebas de manera reproducible sin necesidad de descargar nuevamente los productos satelitales.

**Ejecución**

Con las dependencias instaladas en el entorno del proyecto, se pueden ejecutar todas las pruebas mediante:

```bash
uv run pytest
```

Para obtener un resumen más detallado de los resultados:

```bash
uv run pytest -v
```

Las pruebas permiten detectar regresiones en los cálculos y transformaciones de la capa Gold ante modificaciones futuras del código.


## 11. Workflow
![Resumen de flujo del producto ts-sigmet](diagrama_ts_sigmet.png)

## 12. Link al video de presentación 
https://drive.google.com/file/d/1xSmr5t-5qyysRGFmG3QD2i-k5Yhsr8Hg/view?usp=sharing 
---

Para conocer las decisiones de diseño, los criterios de procesamiento, las limitaciones y las justificaciones técnicas, consultar [DECISION.md](DECISION.md).
