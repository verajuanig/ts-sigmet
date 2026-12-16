# Script para procesamiento y generacion de la capa gold
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import cartopy.crs as ccrs
import geopandas as gpd
import numpy as np
import pandas as pd
from netCDF4 import Dataset
from scipy.ndimage import gaussian_filter, label
from shapely.geometry import Point, Polygon, box
from shapely.prepared import prep
from skimage.measure import find_contours

from ts_sigmet.constantes import (
    ALGORITHM_VERSION,
    GOLD_DBZ_THRESHOLD,
    GOLD_FED_THRESHOLD,
    GOLD_GAUSSIAN_SIGMA,
    GOLD_MIN_AREA_KM2,
    GOLD_RESOLUTION_DEG,
    GOLD_SIMPLIFY_DEG,
    OUTPUT_GOLD,
)


@dataclass
class SilverScene:
    sat_label: str
    timestamp: datetime
    abi_crs: Any

    bounds: dict[str, float]

    glm_lats: np.ndarray
    glm_lons: np.ndarray

    ir_data: np.ma.MaskedArray
    x: np.ndarray
    y: np.ndarray

    ctp_data: np.ma.MaskedArray
    x_ctp: np.ndarray
    y_ctp: np.ndarray
    ctp_units: str


@dataclass
class GoldProduct:
    sat_label: str
    timestamp: datetime

    fed: np.ndarray
    reflectivity: np.ndarray
    lon_mesh: np.ndarray
    lat_mesh: np.ndarray

    polygons: list[Any]
    metrics: pd.DataFrame
    output_path: Path


##===========================================================================##


def _pressure_to_flight_level(p_hpa: float) -> float:
    """Calcula el Nivel de Vuelo (FL) según la atmósfera estándar ISA."""
    if p_hpa <= 0 or np.isnan(p_hpa) or np.ma.is_masked(p_hpa):
        return np.nan

    if p_hpa > 226.32:
        alt_ft = 145366.45 * (1 - (p_hpa / 1013.25) ** 0.190284)
    else:
        alt_ft = 36089.24 - 20805.7 * np.log(p_hpa / 226.32)

    fl_exact = alt_ft / 100.0
    return int(round(fl_exact / 10.0) * 10)


##===========================================================================##


def _pressure_to_altitude_km(p_hpa: float) -> float:
    """Convierte la presión en hPa a altitud geopotencial en kilómetros (km)."""
    if p_hpa <= 0 or np.isnan(p_hpa) or np.ma.is_masked(p_hpa):
        return np.nan

    if p_hpa > 226.32:
        alt_ft = 145366.45 * (1 - (p_hpa / 1013.25) ** 0.190284)
    else:
        alt_ft = 36089.24 - 20805.7 * np.log(p_hpa / 226.32)

    return round((alt_ft * 0.3048) / 1000.0, 1)


##===========================================================================##


def _rumbo_to_arrow(angle_deg: float) -> str:
    """Genera una flecha y acrónimo azimutal a partir del ángulo con el Norte."""
    val = angle_deg % 180.0
    if val <= 22.5 or val > 157.5:
        return "↕ S-N"
    elif 22.5 < val <= 67.5:
        return "↗ SW-NE"
    elif 67.5 < val <= 112.5:
        return "↔ W-E"
    return "↘ NW-SE"


##===========================================================================##


def _cluster_and_get_polygons(
    reflectivity_data: np.ndarray,
    threshold_dbz: float,
    lon_mesh: np.ndarray,
    lat_mesh: np.ndarray,
    min_area_km2: float = 100.0,
) -> list[Polygon]:
    """Segmenta núcleos convectivos y los transforma en polígonos cerrados."""
    thresholded = reflectivity_data >= threshold_dbz
    labeled_arr, num_features = label(thresholded)
    polygons: list[Polygon] = []

    if num_features == 0:
        return polygons

    for i in range(1, num_features + 1):
        for contour in find_contours(labeled_arr == i, level=0.5):
            r = np.clip(
                np.round(contour[:, 0]).astype(int), 0, reflectivity_data.shape[0] - 1
            )
            c = np.clip(
                np.round(contour[:, 1]).astype(int), 0, reflectivity_data.shape[1] - 1
            )

            lons, lats = lon_mesh[r, c], lat_mesh[r, c]
            if len(lons) > 2:
                if lons[0] != lons[-1] or lats[0] != lats[-1]:
                    lons = np.append(lons, lons[0])
                    lats = np.append(lats, lats[0])

                poly = Polygon(zip(lons, lats))
                if not poly.is_valid:
                    poly = poly.buffer(0)

                if not poly.is_empty:
                    lat_rad = np.radians(poly.centroid.y)
                    area_km2 = poly.area * 111.32 * (111.32 * np.cos(lat_rad))
                    if area_km2 >= min_area_km2:
                        polygons.append(poly)
    return polygons


##===========================================================================##


def _compute_sigmet_convex_hull_properties(
    poly: Polygon, simplify_deg: float = GOLD_SIMPLIFY_DEG
) -> dict[str, Any]:
    """Calcula la envolvente convexa simplificada y dimensiones físicas en km."""
    hull = poly.convex_hull
    hull_simplified = hull.simplify(tolerance=simplify_deg, preserve_topology=True)
    if not hull_simplified.is_valid or hull_simplified.geom_type != "Polygon":
        hull_simplified = hull

    hull_simplified = cast(Polygon, hull_simplified)

    centroid_lat = hull_simplified.centroid.y
    km_per_deg_lat = 111.32
    km_per_deg_lon = 111.32 * np.cos(np.radians(centroid_lat))

    min_rect = cast(Polygon, hull_simplified.minimum_rotated_rectangle)
    rect_coords = list(min_rect.exterior.coords)[:-1]

    lados_km = []
    vectores = []
    for k in range(4):
        p1, p2 = rect_coords[k], rect_coords[(k + 1) % 4]
        dx_km = (p2[0] - p1[0]) * km_per_deg_lon
        dy_km = (p2[1] - p1[1]) * km_per_deg_lat
        lados_km.append(np.hypot(dx_km, dy_km))
        vectores.append((dx_km, dy_km))

    idx_major = int(np.argmax(lados_km[:2]))
    major_axis_km = max(lados_km[0], lados_km[1])
    minor_axis_km = min(lados_km[0], lados_km[1])

    dx_maj, dy_maj = vectores[idx_major]
    angle_deg = np.degrees(np.arctan2(dx_maj, dy_maj)) % 180.0
    area_hull_km2 = hull_simplified.area * km_per_deg_lon * km_per_deg_lat

    return {
        "hull_polygon": hull_simplified,
        "vertices": len(list(hull_simplified.exterior.coords)) - 1,
        "major_axis_km": round(major_axis_km, 1),
        "minor_axis_km": round(minor_axis_km, 1),
        "orientation_deg": round(angle_deg),
        "area_hull_km2": round(area_hull_km2, 1),
    }


##===========================================================================##


def _classify_convective_morphology(
    area_km2: float, major_axis_km: float, minor_axis_km: float, max_dbz: float
) -> dict[str, str]:
    """Clasifica el sistema convectivo siguiendo criterios morfológicos de radar (IC, CC, QLCS, MCS)."""
    minor_axis = max(minor_axis_km, 1.0)
    aspect_ratio = major_axis_km / minor_axis

    if major_axis_km >= 100.0 and aspect_ratio >= 3.0:
        return {
            "codigo": "QLCS",
            "tipo": "Quasi-Linear Convective System / Squall Line (Línea Convectiva)",
            "peligros": "Frentes de ráfagas violentos (*gust fronts*), cortante horizontal/vertical del viento (*low-level windshear*), turbulencia extrema a lo largo del frente y granizo que puede proyectarse varios kilómetros por delante del borde de ataque.",
            "impacto": "Bloqueo transversal total de aerovías. La penetración frontal está formalmente contraindicada. Se requieren desvíos de largo radio circunvalando los extremos de la línea o demoras en circuito de espera hasta el pasaje del sistema.",
        }
    elif area_km2 >= 1000.0 or (major_axis_km >= 100.0 and minor_axis_km >= 40.0):
        return {
            "codigo": "MCS",
            "tipo": "Mesoscale Convective System (Sistema Convectivo de Mesoescala)",
            "peligros": "Engelamiento severo generalizado en niveles de crucero, topes nubosos penetrantes (overshooting tops) que superan **FL400**, y actividad eléctrica intra-nube y nube-tierra continua.",
            "impacto": "Disrupción masiva del espacio aéreo (escala FIR). Colapso de rutas troncales y sectores de control. Exige reformulación de planes de vuelo, desvíos interprovinciales obligatorios y aplicación inmediata de procedimientos de contingencia y espaciamiento por flujo (ATFM).",
        }
    elif area_km2 >= 400.0 or major_axis_km >= 50.0:
        return {
            "codigo": "CC",
            "tipo": "Cluster of Cells (Clúster Convectivo Multicelular)",
            "peligros": "Turbulencia severa en aire claro (CAT), engelamiento fuerte en niveles medios y presencia de 'corredores engañosos' (*blind alleys*) entre núcleos activos.",
            "impacto": "Prohibida la penetración a través de brechas estrechas entre ecos con reflectividad >35 dBZ. Rutas de desvío estratégicas; requiere coordinación temprana con control de ruta para evitar atrapamiento entre celdas secundarias.",
        }
    return {
        "codigo": "IC",
        "tipo": "Isolated Cell (Celda Individual / Celda Aislada)",
        "peligros": "Microfrentes de ráfagas locales (*microbursts*), granizo localizado y turbulencia severa acotada al núcleo y su entorno inmediato (<5 NM)",
        "impacto": "Desvíos tácticos mínimos (5 a 10 NM a barlovento). Alta probabilidad de circunnavegación visual o con radar de a bordo (WXR) sin saturar los sectores terminales",
    }


##===========================================================================##


def leer_producto_silver(archivo: Path) -> SilverScene:
    with Dataset(archivo, mode="r") as nc:
        sat_label = nc.getncattr("satellite")
        timestamp = datetime.strptime(
            nc.getncattr("reference_time"),
            "%Y%m%d%H%M",
        )

        bounds = {
            key: float(nc.getncattr(key))
            for key in (
                "data_lon_min",
                "data_lon_max",
                "data_lat_min",
                "data_lat_max",
            )
        }

        # GLM
        glm = nc.groups["GLM"]

        glm_lats = np.asarray(
            glm.variables["flash_lat"][:],
            dtype=np.float64,
        )
        glm_lons = np.asarray(
            glm.variables["flash_lon"][:],
            dtype=np.float64,
        )

        # ABI C13
        c13 = nc.groups["ABI_C13"]

        ir_data = np.ma.asarray(c13.variables["CMI"][:])
        x = np.asarray(c13.variables["x"][:])
        y = np.asarray(c13.variables["y"][:])

        abi_crs = ccrs.Geostationary(
            central_longitude=c13.longitude_of_projection_origin,
            satellite_height=c13.perspective_point_height,
            sweep_axis=getattr(c13, "sweep_angle_axis", "x"),
        )

        # ABI CTPF
        ctpf = nc.groups["ABI_CTPF"]

        ctp_data = np.ma.asarray(ctpf.variables["PRES"][:])
        x_ctp = np.asarray(ctpf.variables["x"][:])
        y_ctp = np.asarray(ctpf.variables["y"][:])
        ctp_units = ctpf.variables["PRES"].units

    # Validaciones estructurales
    if ir_data.shape != (len(y), len(x)):
        raise ValueError("Las dimensiones de CMI no coinciden con las coordenadas x/y.")

    if ctp_data.shape != (len(y_ctp), len(x_ctp)):
        raise ValueError(
            "Las dimensiones de PRES no coinciden con las coordenadas x/y."
        )

    if glm_lats.shape != glm_lons.shape:
        raise ValueError("Las coordenadas GLM tienen dimensiones diferentes.")

    return SilverScene(
        sat_label=sat_label,
        timestamp=timestamp,
        abi_crs=abi_crs,
        bounds=bounds,
        glm_lats=glm_lats,
        glm_lons=glm_lons,
        ir_data=ir_data,
        x=x,
        y=y,
        ctp_data=ctp_data,
        x_ctp=x_ctp,
        y_ctp=y_ctp,
        ctp_units=ctp_units,
    )


##===========================================================================##


def calcular_reflectividad_proxy(
    scene: SilverScene,
    res_deg: float = GOLD_RESOLUTION_DEG,
    sigma: float = GOLD_GAUSSIAN_SIGMA,
    fed_threshold: float = GOLD_FED_THRESHOLD,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:

    bounds = scene.bounds

    lat_bins = np.arange(
        bounds["data_lat_min"],
        bounds["data_lat_max"] + res_deg,
        res_deg,
    )

    lon_bins = np.arange(
        bounds["data_lon_min"],
        bounds["data_lon_max"] + res_deg,
        res_deg,
    )

    fed_raw, _, _ = np.histogram2d(
        scene.glm_lats,
        scene.glm_lons,
        bins=[lat_bins, lon_bins],
    )

    fed = gaussian_filter(fed_raw, sigma=sigma)

    reflectivity = np.zeros_like(fed, dtype=np.float32)

    mask_fed = fed > fed_threshold

    reflectivity[mask_fed] = 42.2 + 12.4 * np.log10(fed[mask_fed])

    lon_mesh, lat_mesh = np.meshgrid(
        (lon_bins[:-1] + lon_bins[1:]) / 2,
        (lat_bins[:-1] + lat_bins[1:]) / 2,
    )

    return fed, reflectivity, lon_mesh, lat_mesh


##===========================================================================##


def extraer_objetos_convectivos(
    scene: SilverScene,
    fed: np.ndarray,
    reflectivity: np.ndarray,
    lon_mesh: np.ndarray,
    lat_mesh: np.ndarray,
    plot_bounds: Mapping[str, float] | None = None,
    dbz_threshold: float = GOLD_DBZ_THRESHOLD,
    min_area_sigmet: float = GOLD_MIN_AREA_KM2,
    simplify_deg: float = GOLD_SIMPLIFY_DEG,
) -> tuple[list[Polygon], pd.DataFrame]:
    """Extrae objetos convectivos y calcula sus métricas."""

    if plot_bounds is None:
        plot_box = box(
            scene.bounds["data_lon_min"],
            scene.bounds["data_lat_min"],
            scene.bounds["data_lon_max"],
            scene.bounds["data_lat_max"],
        )
    else:
        plot_box = box(
            plot_bounds["plot_lon_min"],
            plot_bounds["plot_lat_min"],
            plot_bounds["plot_lon_max"],
            plot_bounds["plot_lat_max"],
        )

    raw_polys = _cluster_and_get_polygons(
        reflectivity,
        dbz_threshold,
        lon_mesh,
        lat_mesh,
    )

    # Vectores de coordenadas de la grilla FED.
    lon_vec = lon_mesh[0, :]
    lat_vec = lat_mesh[:, 0]

    polygons: list[Polygon] = []
    metrics: list[dict[str, Any]] = []

    for poly in raw_polys:
        if not isinstance(poly, Polygon) or not poly.is_valid:
            continue

        if not poly.intersects(plot_box):
            continue

        properties = _compute_sigmet_convex_hull_properties(
            poly,
            simplify_deg=simplify_deg,
        )

        area = properties["area_hull_km2"]

        if area < min_area_sigmet:
            continue

        # Celdas FED candidatas dentro del bounding box del polígono.
        minx, miny, maxx, maxy = poly.bounds

        col_mask = (lon_vec >= minx) & (lon_vec <= maxx)
        row_mask = (lat_vec >= miny) & (lat_vec <= maxy)

        rows, cols = np.where(np.outer(row_mask, col_mask))

        if rows.size == 0:
            continue

        # Verificación geométrica de pertenencia al polígono.
        prepared_poly = prep(poly)

        inside = np.array(
            [
                prepared_poly.contains(Point(lon_vec[col], lat_vec[row]))
                for row, col in zip(rows, cols, strict=True)
            ],
            dtype=bool,
        )

        rows = rows[inside]
        cols = cols[inside]

        if rows.size == 0:
            continue

        selected_fed = fed[rows, cols]
        selected_reflectivity = reflectivity[rows, cols]

        max_fed = float(np.nanmax(selected_fed))
        max_refl = float(np.nanmax(selected_reflectivity))

        # Transformación de las coordenadas geográficas a la proyección ABI.
        points_proj = scene.abi_crs.transform_points(
            ccrs.PlateCarree(),
            lon_vec[cols],
            lat_vec[rows],
        )

        x_proj = points_proj[:, 0]
        y_proj = points_proj[:, 1]

        # Índices del píxel C13 más cercano.
        ix_c13 = np.abs(scene.x[None, :] - x_proj[:, None]).argmin(axis=1)

        iy_c13 = np.abs(scene.y[None, :] - y_proj[:, None]).argmin(axis=1)

        # Índices del píxel CTPF más cercano.
        ix_ctp = np.abs(scene.x_ctp[None, :] - x_proj[:, None]).argmin(axis=1)

        iy_ctp = np.abs(scene.y_ctp[None, :] - y_proj[:, None]).argmin(axis=1)

        # Temperatura de brillo C13 en Celsius.
        ctt_values = np.ma.asarray(scene.ir_data[iy_c13, ix_c13]).compressed()

        ctt_values = ctt_values[np.isfinite(ctt_values)]

        min_ctt = float(ctt_values.min()) if ctt_values.size else np.nan

        # Presión CTPF convertida a hPa.
        pressure_values = np.ma.asarray(scene.ctp_data[iy_ctp, ix_ctp]).compressed()

        pressure_values = pressure_values[
            np.isfinite(pressure_values) & (pressure_values > 0)
        ]

        if pressure_values.size:
            min_pres = float(pressure_values.min())

            max_fl = _pressure_to_flight_level(min_pres)
            max_h_km = _pressure_to_altitude_km(min_pres)
        else:
            min_pres = np.nan
            max_fl = np.nan
            max_h_km = np.nan

        morphology = _classify_convective_morphology(
            area_km2=area,
            major_axis_km=properties["major_axis_km"],
            minor_axis_km=properties["minor_axis_km"],
            max_dbz=max_refl,
        )

        hull = properties["hull_polygon"]
        centroid = hull.centroid

        polygon_id = len(polygons)

        polygons.append(hull)

        metrics.append(
            {
                "ID": polygon_id,
                "CenLon": centroid.x,
                "CenLat": centroid.y,
                "Area": area,
                "Tipo": morphology["codigo"],
                "Descripcion": morphology["tipo"],
                "Peligros": morphology["peligros"],
                "Impacto": morphology["impacto"],
                "Aspect_Ratio": (
                    properties["major_axis_km"] / max(properties["minor_axis_km"], 1.0)
                ),
                "EjeMayor_km": properties["major_axis_km"],
                "EjeMenor_km": properties["minor_axis_km"],
                "Orientacion": properties["orientation_deg"],
                "MaxRef": max_refl,
                "MaxFED": max_fed,
                "MinCTT": min_ctt,
                "MinPres_hPa": min_pres,
                "MaxFL": max_fl,
                "MaxH_km": max_h_km,
                "geometry": hull,
            }
        )
    columns = [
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
    ]

    metrics_df = pd.DataFrame(metrics, columns=columns)

    # output_file = f"{output_dir}/sigmet_{scene.timestamp:%Y%m%d%H%M}.csv"
    # metrics_df.to_csv(output_file, index=False)

    return polygons, metrics_df


##===========================================================================##


def guardar_gold(
    metrics: pd.DataFrame,
    scene: SilverScene,
    output_dir: Path,
    algorithm_version: str = ALGORITHM_VERSION,
) -> Path:
    """Guarda los objetos convectivos como GeoParquet."""

    output_dir.mkdir(parents=True, exist_ok=True)

    metrics_df = metrics.copy()

    metrics_df["satellite"] = scene.sat_label
    metrics_df["reference_time"] = scene.timestamp
    metrics_df["algorithm_version"] = algorithm_version

    gdf = gpd.GeoDataFrame(
        metrics_df,
        geometry="geometry",
        crs="EPSG:4326",
    )

    output_file = (
        output_dir / f"sigmet_{scene.timestamp:%Y%m%d%H%M}_{algorithm_version}.parquet"
    )

    gdf.to_parquet(output_file, index=False)

    return output_file


##===========================================================================##


def procesar_gold(
    archivo_silver: Path,
    plot_bounds: Mapping[str, float] | None = None,
    res_deg: float = GOLD_RESOLUTION_DEG,
    sigma: float = GOLD_GAUSSIAN_SIGMA,
    fed_threshold: float = GOLD_FED_THRESHOLD,
    dbz_threshold: float = GOLD_DBZ_THRESHOLD,
    min_area_sigmet: float = GOLD_MIN_AREA_KM2,
    simplify_deg: float = GOLD_SIMPLIFY_DEG,
) -> GoldProduct:
    """Genera el producto Gold a partir de una escena Silver."""

    scene = leer_producto_silver(archivo_silver)

    fed, reflectivity, lon_mesh, lat_mesh = calcular_reflectividad_proxy(
        scene=scene,
        res_deg=res_deg,
        sigma=sigma,
        fed_threshold=fed_threshold,
    )

    polygons, metrics_df = extraer_objetos_convectivos(
        scene=scene,
        fed=fed,
        reflectivity=reflectivity,
        lon_mesh=lon_mesh,
        lat_mesh=lat_mesh,
        plot_bounds=plot_bounds,
        dbz_threshold=dbz_threshold,
        min_area_sigmet=min_area_sigmet,
        simplify_deg=simplify_deg,
    )

    output_path = guardar_gold(
        metrics=metrics_df,
        scene=scene,
        output_dir=Path(OUTPUT_GOLD),
        algorithm_version=ALGORITHM_VERSION,
    )

    return GoldProduct(
        sat_label=scene.sat_label,
        timestamp=scene.timestamp,
        fed=fed,
        reflectivity=reflectivity,
        lon_mesh=lon_mesh,
        lat_mesh=lat_mesh,
        polygons=polygons,
        metrics=metrics_df,
        output_path=output_path,
    )
