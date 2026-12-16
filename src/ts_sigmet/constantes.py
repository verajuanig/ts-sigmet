"""
Constantes del proyecto.
"""

import os
from pathlib import Path

# Nivel de severidad
NIVEL = {
    "Nivel 1": "Leve. 20-30 dBZ",
    "Nivel 2": "Moderado. 30-40 dBZ",
    "Nivel 3": "Fuerte. 40-50 dBZ",
    "Nivel 4": "Extremo. >50 dBZ",
}


# Recorte espacial
BOUNDS = {
    "data_lat_min": -47.0,
    "data_lat_max": -18.5,
    "data_lon_min": -75.5,
    "data_lon_max": -37.5,
}

DATA_DIR = Path(os.environ["GOES_DATA_DIR"])

# Constantes para la capa BRONZE
BRONZE_GLM_ACUM = 5
BRONZE_ABI_TOLERANCE = 6
OUTPUT_BRONZE = DATA_DIR / "bronze"

# Constantes para la capa SILVER
OUTPUT_SILVER = DATA_DIR / "silver"

# Constantes para la capa GOLD
GOLD_RESOLUTION_DEG = 0.05
GOLD_GAUSSIAN_SIGMA = 1.5
GOLD_FED_THRESHOLD = 0.02
GOLD_DBZ_THRESHOLD = 25.0
GOLD_MIN_AREA_KM2 = 500.0
GOLD_SIMPLIFY_DEG = 0.08
ALGORITHM_VERSION = "v1"
OUTPUT_GOLD = DATA_DIR / "gold"
