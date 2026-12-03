from __future__ import annotations

from pathlib import Path
from dataclasses import dataclass
from typing import TypedDict, Sequence, Mapping
from datetime import datetime, timezone
import warnings

import numpy as np
import cartopy.crs as ccrs
from netCDF4 import Dataset


class ArchivosGOES(TypedDict):
    glm: list[Path]
    c13: Path
    ctpf: Path


@dataclass
class GLMData:
    lat_raw: np.ndarray
    lon_raw: np.ndarray

    lat: np.ndarray
    lon: np.ndarray

    quality: np.ndarray
    quality_attributes: dict
    sources: list[str]


@dataclass
class ABIData:
    raw: np.ma.MaskedArray
    data: np.ma.MaskedArray
    dqf: np.ma.MaskedArray
    dqf_attributes: dict
    x: np.ndarray
    y: np.ndarray
    variable: str
    raw_units: str
    units: str
    long_name: str
    projection: dict
    projected_bounds: tuple[float, float, float, float]
    source: str


##===========================================================================##



def leer_glm(
    archivos: Sequence[Path],
    bounds: Mapping[str, float],
) -> GLMData:
    """
    Lee archivos GLM, recorta geográficamente los flashes
    y conserva sus banderas de calidad.

    Parameters
    ----------
    archivos : Sequence[Path]
        Archivos NetCDF GLM.
    bounds : Mapping[str, float]
        Límites geográficos del dominio.

    Returns
    -------
    GLMData
        Coordenadas y banderas de calidad de los flashes.
    """

    accum_lats, accum_lons, accum_quality = [], [], []
    
    quality_attributes = {}

    for i,fp in enumerate(archivos):

        with open(fp, "rb") as f:
            with Dataset("dummy", mode="r", memory=f.read()) as nc:
                
                if i == 0:
                    quality_info = nc.variables["flash_quality_flag"]

                    quality_attributes = {
                            name: getattr(quality_info, name)
                            for name in ["flag_values", "flag_meanings", "long_name"]
                            if hasattr(quality_info, name)
                    }

                lats = np.ma.asarray(nc.variables["flash_lat"][:])
                lons = np.ma.asarray(nc.variables["flash_lon"][:])
                quality = np.ma.asarray(
                    nc.variables["flash_quality_flag"][:]
                )
                

                valid = (
                    ~np.ma.getmaskarray(lats)
                    & ~np.ma.getmaskarray(lons)
                    & ~np.ma.getmaskarray(quality)
                )

                mask = (
                    valid
                    & (lats >= bounds["data_lat_min"])
                    & (lats <= bounds["data_lat_max"])
                    & (lons >= bounds["data_lon_min"])
                    & (lons <= bounds["data_lon_max"])
                )

                accum_lats.extend(lats[mask])
                accum_lons.extend(lons[mask])
                accum_quality.extend(quality[mask])

    all_lats = np.asarray(accum_lats)
    all_lons = np.asarray(accum_lons)
    all_quality = np.asarray(accum_quality)
    
    # Aplicamos filtro de calidad a los flashes
    good = all_quality == 0
    
    return GLMData(
        lat_raw=all_lats,
        lon_raw=all_lons,
        quality=all_quality,

        lat=all_lats[good],
        lon=all_lons[good],
        quality_attributes=quality_attributes,
        sources=[fp.name for fp in archivos],
    )


##===========================================================================##



def _obtener_slice(
    coordenada: np.ndarray,
    minimo: float,
    maximo: float,
) -> slice:
    """
    Obtiene el slice que contiene las coordenadas dentro del intervalo.
    La vamos a utilizar en el recorte de C13 y CTPF.

    Parameters
    ----------

    Returns
    -------

    """

    idx = np.where(
        (coordenada >= minimo) & (coordenada <= maximo)
    )[0]

    if len(idx) == 0:
        raise ValueError(
            f"No se encontraron coordenadas entre {minimo} y {maximo}."
        )

    return slice(idx[0], idx[-1] + 1)


##===========================================================================##



def leer_abi(
    archivo: Path,
    bounds: Mapping[str, float],
    variable: str,
    *,
    kelvin_to_celsius: bool = False,
    projected_bounds: tuple[float, float, float, float] | None = None,
) -> ABIData:
    """
    Lee y recorta una variable ABI junto con su DQF.

    Parameters
    ----------
    archivo : Path
        Archivo NetCDF ABI.
    bounds : Mapping[str, float]
        Límites geográficos del dominio.
    variable : str
        Variable que se desea extraer (CMI o PRES).
    kelvin_to_celsius : bool
        Convierte Kelvin a Celsius cuando corresponde.
    projected_bounds : tuple, optional
        Límites proyectados previamente calculados.
        Permite reutilizar los límites de C13 para CTPF.

    Returns
    -------
    ABIData
        Datos originales, filtrados, DQF, coordenadas y proyección.
    """

    with open(archivo, "rb") as f:
        with Dataset("dummy", mode="r", memory=f.read()) as nc:

            # Información de proyección
            proj_info = nc.variables["goes_imager_projection"]

            h = proj_info.perspective_point_height
            lon_origin = proj_info.longitude_of_projection_origin
            
            sweep_axis = getattr(proj_info, "sweep_angle_axis", "x")

            abi_crs = ccrs.Geostationary(
                central_longitude=lon_origin,
                satellite_height=h,
                sweep_axis=sweep_axis,
            )

            # Coordenadas proyectadas
            x_full = nc.variables["x"][:] * h
            y_full = nc.variables["y"][:] * h

            # Límites del dominio
            if projected_bounds is None:

                pt_ul = abi_crs.transform_point(
                    bounds["data_lon_min"],
                    bounds["data_lat_max"],
                    ccrs.PlateCarree(),
                )

                pt_lr = abi_crs.transform_point(
                    bounds["data_lon_max"],
                    bounds["data_lat_min"],
                    ccrs.PlateCarree(),
                )

                x_min, x_max = sorted((pt_ul[0], pt_lr[0]))
                y_min, y_max = sorted((pt_ul[1], pt_lr[1]))

                projected_bounds = (x_min, x_max, y_min, y_max)

            else:
                x_min, x_max, y_min, y_max = projected_bounds

            # Índices espaciales
            sx = _obtener_slice(x_full, x_min, x_max)
            sy = _obtener_slice(y_full, y_min, y_max)

            # Datos originales y DQF
            raw = np.ma.asarray(
                nc.variables[variable][sy, sx]
            )

            dqf = np.ma.asarray(
                nc.variables["DQF"][sy, sx]
            )
            
            dqf_info = nc.variables["DQF"]
            dqf_attributes = {
                    name: getattr(dqf_info, name)
                    for name in ["flag_values", "flag_meanings", "long_name"]
                    if hasattr(dqf_info, name)
            }

            # Conversión de unidades
            if kelvin_to_celsius:
                values = raw - 273.15
                units = "degree_Celsius"
            else:
                values = raw.copy()
                units = getattr(nc.variables[variable], "units", "")

            raw_units = getattr(nc.variables[variable], "units", "")

            # Filtrado DQF = 0
            good = (
                (np.ma.filled(dqf, -1) == 0)
                & ~np.ma.getmaskarray(raw)
            )

            data = np.ma.masked_where(~good, values)

            # Atributos de la variable
            var_info = nc.variables[variable]

            units = getattr(var_info, "units", "")
            long_name = getattr(var_info, "long_name", variable)

            if kelvin_to_celsius:
                units = "degree_Celsius"

            projection = {
                "perspective_point_height": h,
                "longitude_of_projection_origin": lon_origin,
                "latitude_of_projection_origin": (
                    proj_info.latitude_of_projection_origin
                ),
                "sweep_angle_axis": getattr(
                    proj_info, "sweep_angle_axis", "x"
                ),
            }

            return ABIData(
                raw=raw,
                data=data,
                dqf=dqf,
                dqf_attributes=dqf_attributes,
                x=x_full[sx],
                y=y_full[sy],
                variable=variable,
                raw_units=raw_units,
                units=units,
                long_name=long_name,
                source=archivo.name,
                projection=projection,
                projected_bounds=projected_bounds,
            )


##===========================================================================##



def _guardar_grupo_abi(
    nc_out: Dataset,
    group_name: str,
    abi: ABIData,
) -> None:
    """Guarda una matriz ABI, su DQF y sus coordenadas."""

    group = nc_out.createGroup(group_name)

    ny, nx = abi.raw.shape

    group.createDimension("y", ny)
    group.createDimension("x", nx)

    # Datos originales
    var = group.createVariable(
        f"{abi.variable}_raw",
        "f4",
        ("y", "x"),
        zlib=True,
        complevel=4,
        fill_value=np.float32(-9999),
    )

    var[:] = abi.raw
    var.units = abi.raw_units
    var.long_name = f"{abi.long_name} (original values)"

    # Datos filtrados
    var = group.createVariable(
        abi.variable,
        "f4",
        ("y", "x"),
        zlib=True,
        complevel=4,
        fill_value=np.float32(-9999),
    )

    var[:] = abi.data
    var.units = abi.units
    var.long_name = f"{abi.long_name} (DQF == 0)"

    # Bandera de calidad
    var = group.createVariable(
        "DQF", "u1", ("y", "x"), zlib=True, complevel=4,
    )
    
    var[:] = abi.dqf
    
    for name, value in abi.dqf_attributes.items():
        setattr(var, name, value)

    # Coordenadas proyectadas
    group.createVariable("x", "f8", ("x",))[:] = abi.x
    group.createVariable("y", "f8", ("y",))[:] = abi.y

    # Información de proyección
    for key, value in abi.projection.items():
        setattr(group, key, value)

    group.grid_mapping_name = "geostationary"
    group.projection_x_coordinate_units = "m"
    group.projection_y_coordinate_units = "m"


##===========================================================================##


def guardar_producto_goes(
    glm: GLMData,
    c13: ABIData,
    ctpf: ABIData | None,
    bounds: Mapping[str, float],
    output_dir: Path,
) -> Path:
    """Guarda los productos GOES en un único archivo NetCDF."""

    # Timestamp de referencia: archivo C13
    a = c13.source.split("_")[3][1:12]
    date = datetime.strptime(a, "%Y%j%H%M").strftime("%Y%m%d%H%M")

    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"producto_GOES_{date}.nc"

    with Dataset(output_file, "w", format="NETCDF4") as nc_out:

        # ----------------------------------
        # Metadatos globales
        # ----------------------------------

        nc_out.title = "GOES-19 GLM and ABI processed data"
        nc_out.satellite = "GOES-19"
        nc_out.date_created = datetime.now(timezone.utc).isoformat()
        nc_out.reference_time = date

        nc_out.data_lon_min = bounds["data_lon_min"]
        nc_out.data_lon_max = bounds["data_lon_max"]
        nc_out.data_lat_min = bounds["data_lat_min"]
        nc_out.data_lat_max = bounds["data_lat_max"]

        nc_out.source_glm = ", ".join(glm.sources)
        nc_out.source_c13 = c13.source
        nc_out.source_ctpf = ctpf.source if ctpf is not None else "Not available"

        nc_out.quality_criteria = (
            "GLM: flash_quality_flag == 0 to filtered flashes; "
            "ABI: DQF == 0 applied to filtered variables"
        )

        # ----------------------------------
        # Grupo GLM
        # ----------------------------------

        group = nc_out.createGroup("GLM")

        group.createDimension("n_flash_raw", len(glm.lat_raw))
        group.createDimension("n_flash", len(glm.lat))
        
        variables = [
                ("flash_lat_raw", glm.lat_raw, "n_flash_raw", "degrees_north"),
                ("flash_lon_raw", glm.lon_raw, "n_flash_raw", "degrees_east"),
                ("flash_quality_flag", glm.quality, "n_flash_raw", ""),
                ("flash_lat", glm.lat, "n_flash", "degrees_north"),
                ("flash_lon", glm.lon, "n_flash", "degrees_east"),
        ]
        for name, values, dimension, units in variables:

            var = group.createVariable(
                name, values.dtype, (dimension,), zlib=True
            )

            var[:] = values

            if units:
                var.units = units
            
            #Atributos originales de la bandera de calidad
            if name == "flash_quality_flag":
                for attr, value in glm.quality_attributes.items():
                    setattr(var, attr, value)


        # ----------------------------------
        # Grupo ABI C13
        # ----------------------------------

        _guardar_grupo_abi(nc_out, "ABI_C13", c13)

        # ----------------------------------
        # Grupo ABI CTPF
        # ----------------------------------

        if ctpf is not None:
            _guardar_grupo_abi(nc_out, "ABI_CTPF", ctpf)

    return output_file


##===========================================================================##


def validar_archivos(archivos: ArchivosGOES) -> None:
    """Verifica que estén disponibles todos los archivos requeridos."""

    faltantes = []

    if not archivos["glm"]:
        faltantes.append("No se encontraron archivos GLM")

    for fp in archivos["glm"]:
        if not fp.is_file():
            faltantes.append(str(fp))

    for producto in ["c13", "ctpf"]:
        fp = archivos[producto]

        if not fp.is_file():
            faltantes.append(str(fp))

    if faltantes:
        raise FileNotFoundError(
            "No se puede generar el producto Silver. "
            "Faltan archivos requeridos:\n- "
            + "\n- ".join(faltantes)
        )


##===========================================================================##



def procesar_goes(
    archivos: ArchivosGOES,
    bounds: Mapping[str, float],
    output_dir: Path,
) -> Path:
    """
    Procesa GLM, ABI C13 y ABI CTPF y guarda un único NetCDF.

    Parameters
    ----------
    archivos : ArchivosGOES
        Diccionario con las rutas de los archivos satelitales.
    bounds : Mapping[str, float]
        Límites geográficos del dominio.
    output_dir : Path
        Directorio de salida.

    Returns
    -------
    Path
        Ruta del archivo NetCDF generado.
    """
    
    validar_archivos(ArchivosGOES)

    # GLM
    glm = leer_glm(
        archivos=archivos["glm"],
        bounds=bounds,
    )

    # ABI C13
    c13 = leer_abi(
        archivo=archivos["c13"],
        bounds=bounds,
        variable="CMI",
        kelvin_to_celsius=True,
    )

    # ABI CTPF
    ctpf = leer_abi(
            archivo=archivos["ctpf"],
            bounds=bounds,
            variable="PRES",
            projected_bounds=c13.projected_bounds,
    )

    # Guardado
    output_file = guardar_producto_goes(
        glm=glm,
        c13=c13,
        ctpf=ctpf,
        bounds=bounds,
        output_dir=output_dir,
    )

    return output_file


##===========================================================================##


"""
Para correrlo 

output_file = procesar_goes(
    archivos=archivos,
    bounds=bounds,
    output_dir=Path("./productos_GOES"),
)

print(f"Producto generado: {output_file}")

"""

