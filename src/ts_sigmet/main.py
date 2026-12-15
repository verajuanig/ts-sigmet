"""
Procesamiento entero del producto ts-sigmet a partir de
datos de GOES.
"""

from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from ts_sigmet.bronze import GOESBundle, download_goes_bundle
from ts_sigmet.gold import GoldProduct, procesar_gold
from ts_sigmet.silver import procesar_goes


def ejecutar_pipeline(
    target_time: datetime,
    bronze_dir: str | Path,
    silver_dir: str | Path,
    bounds: Mapping[str, float],
    satellite: str = "goes19",
    glm_window_minutes: int = 5,
    max_workers: int = 8,
    overwrite: bool = False,
) -> GoldProduct:
    """
    Ejecuta el pipeline completo para un timestamp.

    Flujo:
        Bronze -> Silver -> Gold
    """

    # BRONZE: descarga de productos GOES
    archivos: GOESBundle = download_goes_bundle(
        target_time=target_time,
        output_dir=bronze_dir,
        satellite=satellite,
        glm_window_minutes=glm_window_minutes,
        max_workers=max_workers,
        overwrite=overwrite,
    )

    # SILVER: procesamiento y generación del NetCDF
    archivo_silver = procesar_goes(
        archivos=archivos,
        bounds=bounds,
        output_dir=silver_dir,
    )

    # GOLD: extracción de objetos convectivos y métricas
    gold_product = procesar_gold(
        archivo_silver=archivo_silver,
    )

    return gold_product
