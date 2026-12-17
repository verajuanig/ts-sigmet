# Decisiones de diseño — TS-SIGMET

Este documento registra las principales decisiones técnicas y metodológicas del proyecto, sus fundamentos y las limitaciones asociadas.

## 1. Granularidad del producto analítico

**Decisión:** un registro representa un objeto convectivo detectado en una escena de observación del satélite.

La identificación del objeto se realiza dentro de cada escena. El identificador secuencial `ID` no es una clave global independiente.

Para identificar un objeto de manera contextual deben considerarse:

- Satélite.
- Timestamp de referencia.
- Versión del algoritmo.
- Identificador del objeto dentro de la escena.

Esta granularidad permite estudiar la evolución temporal de la actividad convectiva y realizar agregaciones por hora, día u otros períodos.

## 2. Selección de productos satelitales

**Decisión:** utilizar tres productos GOES-19:

- GLM-L2-LCFA.
- ABI-L2-CMIPF, canal C13.
- ABI-L2-CTPF.

### Justificación

GLM proporciona información sobre la actividad eléctrica de las tormentas.

ABI C13 aporta información térmica de los topes nubosos.

ABI CTPF proporciona la presión de los topes nubosos.

La combinación permite caracterizar los objetos convectivos desde perspectivas complementarias: actividad eléctrica, temperatura y altura estimada.

Los tres productos son obligatorios para generar Gold. La ausencia de cualquiera de ellos impide completar el procesamiento.

### Selección temporal

C13 y CTPF se seleccionan buscando el archivo temporalmente más cercano al timestamp objetivo, dentro de una tolerancia de seis minutos.

GLM utiliza una ventana de cinco minutos a partir del timestamp solicitado.

La descarga se realiza desde los buckets públicos de NOAA mediante acceso anónimo.

## 3. Arquitectura Medallion

**Decisión:** separar el procesamiento en tres capas.

### Bronze

Responsable de la adquisición y persistencia de los archivos originales.

Se conservan los productos NetCDF descargados, sin aplicar transformaciones científicas sobre sus variables.

La descarga concurrente reduce el tiempo de adquisición. La escritura mediante archivos temporales `.part` evita considerar definitivos archivos incompletos.

### Silver

Responsable de la lectura, control de calidad, recorte espacial y consolidación.

Se conserva información original y procesada para facilitar la trazabilidad de los datos y de los filtros aplicados.

El formato NetCDF permite agrupar los productos relacionados dentro de un mismo archivo, manteniendo sus distintas resoluciones y metadatos.

### Gold

Responsable de la detección de objetos convectivos, caracterización geométrica, integración de variables ABI y clasificación morfológica.

Se utiliza GeoParquet porque permite almacenar atributos tabulares y geometrías geográficas en un formato columnar adecuado para análisis posteriores.

La separación de capas permite modificar los criterios de detección sin necesidad de repetir la adquisición de los datos originales cuando Silver ya está disponible.

## 4. Dominio geográfico y calidad

**Decisión:** utilizar un dominio geográfico fijo para el procesamiento.

```python
BOUNDS = {
    "data_lat_min": -47.0,
    "data_lat_max": -18.5,
    "data_lon_min": -75.5,
    "data_lon_max": -37.5,
}
```

El recorte espacial se aplica durante Silver.

Los filtros de calidad son:

- GLM: `flash_quality_flag == 0`.
- ABI: `DQF == 0`.

Se conservan las banderas y los valores originales necesarios para documentar los criterios de filtrado.

### Resoluciones diferentes

C13 y CTPF tienen distintas resoluciones espaciales.

Por este motivo, aunque se reutilizan los límites proyectados calculados para C13, los índices de recorte de CTPF se obtienen utilizando sus propias coordenadas.

Esta decisión evita asumir que ambos productos tienen dimensiones o índices equivalentes.

## 5. Construcción de objetos convectivos

### FED y reflectividad proxy

**Decisión:** utilizar la densidad de flashes GLM (FED) como variable de entrada para la identificación de regiones convectivas.

Se construye una grilla geográfica regular de 0.05° y se contabilizan los flashes mediante una distribución espacial bidimensional.

La distribución se suaviza mediante un filtro gaussiano con `sigma=1.5`.

A partir del FED suavizado se calcula una reflectividad proxy:

\[
Z = 42.2 + 12.4\log_{10}(FED)
\]

Se aplica un umbral de FED de 0.02 para determinar las celdas consideradas en la estimación.

**Limitación:** esta variable no representa una medición directa de reflectividad radar. Es una aproximación basada en la actividad eléctrica y debe interpretarse como tal.

### Segmentación

Se utiliza un umbral de 25 dBZ sobre la reflectividad proxy para identificar componentes conectados.

Los contornos resultantes se transforman en polígonos geográficos.

Se aplica un filtro inicial de área de 100 km² durante la generación de polígonos y un mínimo de 500 km² para conservar los objetos del producto SIGMET.

### Geometría y métricas

**Decisión:** caracterizar los objetos mediante su envolvente convexa simplificada y un rectángulo mínimo rotado.

Esto permite obtener medidas comparables de:

- Área.
- Eje mayor.
- Eje menor.
- Relación de aspecto.
- Orientación.
- Centroide.

Las conversiones de grados a kilómetros utilizan aproximaciones dependientes de la latitud.

La simplificación geométrica utiliza una tolerancia de 0.08°.

## 6. Clasificación morfológica

**Decisión:** implementar cuatro categorías morfológicas.

| Código | Clasificación |
|---|---|
| QLCS | Sistema convectivo cuasi lineal |
| MCS | Sistema convectivo de mesoescala |
| CC | Clúster convectivo multicelular |
| IC | Celda aislada |

La clasificación utiliza las métricas geométricas y la reflectividad proxy calculadas para cada objeto.

Las categorías incorporan descripciones, peligros e impactos asociados.

Estos atributos representan una clasificación implementada en el algoritmo y no sustituyen una validación meteorológica operacional.

Los criterios y umbrales deben mantenerse alineados con la implementación de `gold.py`.

## 7. Integración de variables ABI

**Decisión:** integrar las variables térmicas y de presión sobre los objetos detectados.

Para cada polígono se identifican los píxeles ABI más cercanos a las celdas FED contenidas en su geometría.

La transformación de coordenadas geográficas a la proyección geostacionaria permite relacionar las grillas.

Se calculan:

- Temperatura de brillo mínima.
- Presión mínima del tope nuboso.
- Nivel de vuelo máximo estimado.
- Altura máxima estimada.

La presión de CTPF se interpreta en hPa.

Las conversiones de presión a nivel de vuelo y altura utilizan una aproximación de atmósfera estándar ISA.

## 8. Modelo dimensional en Redshift

**Decisión:** utilizar un modelo dimensional para facilitar las consultas analíticas.

El modelo se organiza en cuatro dimensiones:

- `dim_satellite`
- `dim_time`
- `dim_scene`
- `dim_morphology`

Y una tabla de hechos:

- `fact_convective_objects`

La tabla de hechos tiene como granularidad un objeto convectivo detectado en una escena.

Las dimensiones permiten analizar los resultados por satélite, tiempo, escena y morfología.

### Dimensión de morfología y SCD2

Se utiliza una estrategia Slowly Changing Dimension tipo 2.

Cuando cambian la descripción, los peligros o el impacto de una morfología, se conserva la versión anterior y se genera una nueva versión.

Las fechas de vigencia se basan en el timestamp efectivo de la escena que origina la modificación.

Esta decisión permite mantener la historia de los atributos descriptivos.

**Consideración:** las cargas históricas fuera de orden requieren especial atención. La implementación actual no permite insertar una nueva versión con fecha efectiva anterior o igual a la versión vigente.

## 9. Identificación de escenas e idempotencia

**Decisión:** identificar las escenas mediante una clave de negocio construida con el satélite y el timestamp, y distinguir las versiones del algoritmo.

La combinación de escena y versión permite conservar resultados generados por diferentes versiones del procesamiento.

Antes de insertar los hechos de una escena, se eliminan los registros existentes asociados a su `scene_sk`.

De esta manera, una nueva carga reemplaza los objetos anteriores de esa misma escena y versión, evitando duplicaciones.

La operación se ejecuta dentro de una transacción con `commit` y `rollback`.

La idempotencia de la carga permite reintentar una operación sin acumular registros duplicados.

## 10. Orquestación con Airflow

**Decisión:** utilizar Airflow como responsable de la orquestación y mantener las transformaciones científicas dentro del paquete Python.

El DAG `data_applications` ejecuta cuatro tareas:

```text
bronze → silver → gold → redshift_load
```

Cada tarea ejecuta la función correspondiente dentro de un contenedor Docker.

Las tareas son secuenciales porque cada etapa depende del producto generado por la anterior.

### Granularidad de ejecución

Cada ejecución procesa un único timestamp.

Esto permite realizar reprocesamientos de escenas anteriores sin que la aplicación genere automáticamente una secuencia de horas.

Las ejecuciones programadas utilizan el intervalo de datos de Airflow. Las ejecuciones manuales permiten indicar el timestamp mediante `dag_run.conf`.

### Comunicación

Se utiliza XCom para transferir rutas de archivos entre tareas.

Los archivos propiamente dichos se conservan en un volumen compartido entre el host y los contenedores.

Esta estrategia evita transportar archivos NetCDF o GeoParquet completos mediante XCom.

## 11. Docker y persistencia

**Decisión:** mantener dos imágenes diferenciadas.

### Imagen de procesamiento

Construida a partir de Python 3.11 slim y administrada mediante uv.

Contiene las dependencias científicas y el paquete `ts_sigmet`.

Se utiliza para ejecutar Bronze, Silver, Gold y la carga a Redshift.

### Imagen de Airflow

Basada en Apache Airflow 3.4.0 con Python 3.11.

Incorpora el provider de Docker para ejecutar las tareas mediante `DockerOperator`.

### Persistencia

Los datos GOES se almacenan fuera de las imágenes Docker.

El host comparte su directorio de datos con los contenedores mediante un volumen bind mount.

El scheduler utiliza el socket Docker del host para administrar los contenedores de procesamiento.

Esta separación evita reconstruir imágenes cada vez que se generan nuevas escenas.

## 12. Versionado del algoritmo

**Decisión:** identificar los productos Gold mediante una versión explícita del algoritmo.

Actualmente se utiliza:

```python
ALGORITHM_VERSION = "v1"
```

La versión permite distinguir resultados obtenidos con diferentes criterios de segmentación, geometría o clasificación.

Cuando se modifique de manera significativa la metodología, deberá evaluarse el incremento de versión para preservar la trazabilidad de los productos y sus cargas analíticas.

