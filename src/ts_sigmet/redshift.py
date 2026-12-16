from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import redshift_connector
from dotenv import load_dotenv
from shapely.geometry.base import BaseGeometry

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = PROJECT_ROOT / ".env"

load_dotenv(dotenv_path=ENV_PATH, override=False)


def get_redshift_connection() -> Any:
    """Crea una conexión con Redshift"""

    variables = [
        "REDSHIFT_HOST",
        "REDSHIFT_PORT",
        "REDSHIFT_DATABASE",
        "REDSHIFT_USER",
        "REDSHIFT_PASSWORD",
        "REDSHIFT_SCHEMA",
    ]

    missing = [name for name in variables if not os.getenv(name)]

    if missing:
        raise ValueError(
            f"Faltan variables de entorno para Redshift: {', '.join(missing)}"
        )

    return redshift_connector.connect(
        host=os.environ["REDSHIFT_HOST"],
        port=int(os.environ["REDSHIFT_PORT"]),
        database=os.environ["REDSHIFT_DATABASE"],
        user=os.environ["REDSHIFT_USER"],
        password=os.environ["REDSHIFT_PASSWORD"],
    )


def _get_schema() -> str:
    """Obtiene y valida el nombre del schema."""

    schema = os.getenv("REDSHIFT_SCHEMA")

    if not schema:
        raise ValueError("Falta la variable REDSHIFT_SCHEMA.")

    # if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", schema):
    #    raise ValueError(f"Nombre de schema no válido: {schema!r}")

    return schema


def _normalize_timestamp(value: Any) -> datetime:
    """Convierte un timestamp a datetime sin zona horaria."""

    timestamp = pd.Timestamp(value)

    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_convert("UTC").tz_localize(None)

    return timestamp.to_pydatetime()


def _clean_value(value: Any) -> Any:
    """Convierte valores nulos de pandas/numpy a None."""

    if pd.isna(value):
        return None

    if hasattr(value, "item"):
        return value.item()

    return value


def _get_or_create_satellite(
    cursor: Any,
    satellite: str,
) -> int:
    """Obtiene o crea una dimensión satélite."""

    cursor.execute(
        """
        SELECT satellite_sk
        FROM dim_satellite
        WHERE satellite_code = %s
        """,
        (satellite,),
    )

    result = cursor.fetchone()

    if result is not None:
        return int(result[0])

    cursor.execute(
        """
        INSERT INTO dim_satellite (
            satellite_code,
            satellite_name
        )
        VALUES (%s, %s)
        """,
        (satellite, satellite),
    )

    cursor.execute(
        """
        SELECT satellite_sk
        FROM dim_satellite
        WHERE satellite_code = %s
        """,
        (satellite,),
    )

    return int(cursor.fetchone()[0])


def _get_or_create_time(
    cursor: Any,
    timestamp: datetime,
) -> int:
    """Obtiene o crea una dimensión temporal."""

    cursor.execute(
        """
        SELECT time_sk
        FROM dim_time
        WHERE full_timestamp = %s
        """,
        (timestamp,),
    )

    result = cursor.fetchone()

    if result is not None:
        return int(result[0])

    timestamp_date: date = timestamp.date()

    cursor.execute(
        """
        INSERT INTO dim_time (
            full_timestamp,
            full_date,
            year,
            quarter,
            month,
            day,
            hour,
            minute,
            day_of_week,
            day_of_year
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            timestamp,
            timestamp_date,
            timestamp.year,
            (timestamp.month - 1) // 3 + 1,
            timestamp.month,
            timestamp.day,
            timestamp.hour,
            timestamp.minute,
            timestamp.isoweekday(),
            timestamp.timetuple().tm_yday,
        ),
    )

    cursor.execute(
        """
        SELECT time_sk
        FROM dim_time
        WHERE full_timestamp = %s
        """,
        (timestamp,),
    )

    return int(cursor.fetchone()[0])


def _get_or_create_scene(
    cursor: Any,
    scene_bk: str,
    algorithm_version: str,
) -> int:
    """Obtiene o crea una dimensión de escena."""

    cursor.execute(
        """
        SELECT scene_sk
        FROM dim_scene
        WHERE scene_bk = %s
          AND algorithm_version = %s
        """,
        (scene_bk, algorithm_version),
    )

    result = cursor.fetchone()

    if result is not None:
        return int(result[0])

    cursor.execute(
        """
        INSERT INTO dim_scene (
            scene_bk,
            algorithm_version
        )
        VALUES (%s, %s)
        """,
        (scene_bk, algorithm_version),
    )

    cursor.execute(
        """
        SELECT scene_sk
        FROM dim_scene
        WHERE scene_bk = %s
          AND algorithm_version = %s
        """,
        (scene_bk, algorithm_version),
    )

    return int(cursor.fetchone()[0])


def _get_or_create_morphology(
    cursor: Any,
    code: str,
    description: str,
    hazards: str,
    impact: str,
    effective_time: datetime,
) -> int:
    """Obtiene o crea una versión vigente de la morfología (SCD tipo 2)."""

    cursor.execute(
        """
        SELECT
            morphology_sk,
            description,
            hazards,
            impact,
            valid_from
        FROM dim_morphology
        WHERE morphology_code = %s
          AND is_current = TRUE
        """,
        (code,),
    )

    result = cursor.fetchone()

    if result is not None:
        morphology_sk, old_description, old_hazards, old_impact, old_valid_from = result

        unchanged = (
            old_description == description
            and old_hazards == hazards
            and old_impact == impact
        )

        if unchanged:
            return int(morphology_sk)

        if effective_time <= old_valid_from:
            raise ValueError(
                "La nueva versión de morfología no puede tener "
                "una fecha efectiva anterior o igual a la versión vigente."
            )

        # Cierra la versión anterior.
        cursor.execute(
            """
            UPDATE dim_morphology
            SET
                valid_to = %s,
                is_current = FALSE
            WHERE morphology_sk = %s
            """,
            (effective_time, morphology_sk),
        )

    # Inserta la versión nueva.
    cursor.execute(
        """
        INSERT INTO dim_morphology (
            morphology_code,
            description,
            hazards,
            impact,
            valid_from,
            valid_to,
            is_current
        )
        VALUES (%s, %s, %s, %s, %s, NULL, TRUE)
        """,
        (code, description, hazards, impact, effective_time),
    )

    cursor.execute(
        """
        SELECT morphology_sk
        FROM dim_morphology
        WHERE morphology_code = %s
          AND is_current = TRUE
        """,
        (code,),
    )

    return int(cursor.fetchone()[0])


def _load_fact_objects(
    cursor: Any,
    metrics: gpd.GeoDataFrame,
    scene_sk: int,
    satellite_sk: int,
    time_sk: int,
    effective_time: datetime,
) -> int:
    """Inserta los objetos convectivos en la tabla de hechos."""

    if metrics.empty:
        return 0

    inserted = 0

    for _, row in metrics.iterrows():
        morphology_sk = _get_or_create_morphology(
            cursor=cursor,
            code=str(row["Tipo"]),
            description=str(row["Descripcion"]),
            hazards=str(row["Peligros"]),
            impact=str(row["Impacto"]),
            effective_time=effective_time,
        )

        geometry = row["geometry"]

        if not isinstance(geometry, BaseGeometry):
            raise TypeError(f"Geometría no válida para el objeto {row['ID']}.")

        cursor.execute(
            """
            INSERT INTO fact_convective_objects (
                source_object_id,
                scene_sk,
                satellite_sk,
                time_sk,
                morphology_sk,
                centroid_lon,
                centroid_lat,
                geometry,
                area,
                aspect_ratio,
                major_axis_km,
                minor_axis_km,
                orientation,
                max_ref,
                max_fed,
                min_ctt,
                min_pressure_hpa,
                max_fl,
                max_height_km
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                ST_GeomFromText(%s, 4326),
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                int(row["ID"]),
                scene_sk,
                satellite_sk,
                time_sk,
                morphology_sk,
                _clean_value(row["CenLon"]),
                _clean_value(row["CenLat"]),
                geometry.wkt,
                _clean_value(row["Area"]),
                _clean_value(row["Aspect_Ratio"]),
                _clean_value(row["EjeMayor_km"]),
                _clean_value(row["EjeMenor_km"]),
                _clean_value(row["Orientacion"]),
                _clean_value(row["MaxRef"]),
                _clean_value(row["MaxFED"]),
                _clean_value(row["MinCTT"]),
                _clean_value(row["MinPres_hPa"]),
                _clean_value(row["MaxFL"]),
                _clean_value(row["MaxH_km"]),
            ),
        )

        inserted += 1

    return inserted


def load_gold_to_redshift(
    parquet_path: Path,
    satellite: str,
    timestamp: datetime,
    algorithm_version: str,
) -> int:
    """
    Carga un producto Gold GeoParquet en el esquema estrella de Redshift.

    Reemplaza los objetos de la escena y versión del algoritmo para
    permitir reprocesamientos sin duplicar registros.

    Returns
    -------
    int
        Cantidad de objetos convectivos insertados.
    """

    parquet_path = Path(parquet_path)

    if not parquet_path.is_file():
        raise FileNotFoundError(f"No se encontró el archivo Gold: {parquet_path}")

    metrics = gpd.read_parquet(parquet_path)

    required_columns = {
        "ID",
        "CenLon",
        "CenLat",
        "Area",
        "Tipo",
        "Descripcion",
        "Peligros",
        "Impacto",
        "Aspect_Ratio",
        "EjeMayor_km",
        "EjeMenor_km",
        "Orientacion",
        "MaxRef",
        "MaxFED",
        "MinCTT",
        "MinPres_hPa",
        "MaxFL",
        "MaxH_km",
        "geometry",
    }

    missing_columns = required_columns - set(metrics.columns)

    if missing_columns:
        raise ValueError(
            "Faltan columnas en el GeoParquet: " + ", ".join(sorted(missing_columns))
        )

    satellite = str(satellite)
    timestamp = _normalize_timestamp(timestamp)
    algorithm_version = str(algorithm_version)

    if not metrics.empty:
        if "satellite" in metrics.columns:
            if metrics["satellite"].nunique() != 1:
                raise ValueError("El GeoParquet debe contener un único satélite.")
            if str(metrics["satellite"].iloc[0]) != satellite:
                raise ValueError("El satélite del GeoParquet no coincide.")

        if "reference_time" in metrics.columns:
            if metrics["reference_time"].nunique() != 1:
                raise ValueError("El GeoParquet debe contener un único timestamp.")

            file_timestamp = _normalize_timestamp(metrics["reference_time"].iloc[0])
            if file_timestamp != timestamp:
                raise ValueError("El timestamp del GeoParquet no coincide.")

        if "algorithm_version" in metrics.columns:
            if metrics["algorithm_version"].nunique() != 1:
                raise ValueError(
                    "El GeoParquet debe contener una única versión del algoritmo."
                )
            if str(metrics["algorithm_version"].iloc[0]) != algorithm_version:
                raise ValueError("La versión del algoritmo del GeoParquet no coincide.")

    scene_bk = f"{satellite}_{timestamp:%Y%m%d%H%M}"

    conn = get_redshift_connection()
    cursor = None

    try:
        cursor = conn.cursor()

        schema = _get_schema()

        cursor.execute(f'SET search_path TO "{schema}"')

        satellite_sk = _get_or_create_satellite(
            cursor,
            satellite,
        )

        time_sk = _get_or_create_time(
            cursor,
            timestamp,
        )

        scene_sk = _get_or_create_scene(
            cursor,
            scene_bk,
            algorithm_version,
        )

        # Reemplaza los hechos de esta escena y versión.
        cursor.execute(
            """
            DELETE FROM fact_convective_objects
            WHERE scene_sk = %s
            """,
            (scene_sk,),
        )

        inserted = _load_fact_objects(
            cursor=cursor,
            metrics=metrics,
            scene_sk=scene_sk,
            satellite_sk=satellite_sk,
            time_sk=time_sk,
            effective_time=timestamp,
        )

        conn.commit()

        return inserted

    except Exception:
        conn.rollback()
        raise

    finally:
        if cursor is not None:
            cursor.close()

        conn.close()
