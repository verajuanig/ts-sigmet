"""
Constantes del proyecto.
"""

# Nivel de severidad
NIVEL = {
    "Nivel 1" : "Leve. 20-30 dBZ",
    "Nivel 2" : "Moderado. 30-40 dBZ",
    "Nivel 3" : "Fuerte. 40-50 dBZ",
    "Nivel 4" : "Extremo. >50 dBZ"
}


# Recorte espacial
BOUNDS = {
    "data_lat_min" : -47.0,
    "data_lat_max" : -18.5,
    "data_lon_min" : -75.5,
    "data_lon_max" : -37.5
}

# Constantes de datos de GOES
GLM_ACUM = 5
ABI_TOLERANCE = 6

# Constantes de clasificacion de poligonos
dBZ = 25.0
MIN_AREA = 100.0


# Guardado de datos
OUTPUT_BRONZE = "" 
OUTPUT_SILVER = ""
OUTPUT_GOLD   = ""
