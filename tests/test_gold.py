"""Tests de la capa Gold.

Incluye tests unitarios de funciones específicas y tests de
integración utilizando un producto Silver de referencia.
"""
import numpy as np
import os
from pathlib import Path
import pytest
from shapely.geometry import Polygon


os.environ.setdefault("GOES_DATA_DIR", "/tmp/goes_test")

from ts_sigmet.gold import (calcular_reflectividad_proxy,
                            _classify_convective_morphology,
                            _compute_sigmet_convex_hull_properties,
                            extraer_objetos_convectivos,
                            leer_producto_silver, 
                            SilverScene
)

##=================================================##

# Test sobre la clasificacion de la conveccion. 
# Estos valores son ficticios, pero en funcion de los mismos 
# sabemos que resultado esperar.

def test_classify_convective_morphology():
    # Quasi-Linear convective system: QLCS
    qlcs = _classify_convective_morphology(
        area_km2=800,
        major_axis_km=150,
        minor_axis_km=30,
        max_dbz=45,
    )
    assert qlcs["codigo"] == "QLCS"

    # Mesoscale convective system: MCS
    mcs = _classify_convective_morphology(
        area_km2=1500,
        major_axis_km=80,
        minor_axis_km=50,
        max_dbz=45,
    )
    assert mcs["codigo"] == "MCS"

    # Cluster of cells: CC
    cc = _classify_convective_morphology(
        area_km2=500,
        major_axis_km=40,
        minor_axis_km=20,
        max_dbz=35,
    )
    assert cc["codigo"] == "CC"

    # Isolated cell: IC
    ic = _classify_convective_morphology(
        area_km2=100,
        major_axis_km=20,
        minor_axis_km=10,
        max_dbz=30,
    )
    assert ic["codigo"] == "IC"


##=================================================##

# Test de calculos de area. 
# Armamos un poligono sobre el Ecuador con area conocida.

def test_compute_convex_hull_properties():
    polygon = Polygon([
        (0.0, 0.0),
        (0.1, 0.0),
        (0.1, 0.05),
        (0.0, 0.05),
    ])

    result = _compute_sigmet_convex_hull_properties(
        polygon,
        simplify_deg=0.0,
    )

    assert result["vertices"] == 4
    assert result["major_axis_km"] == pytest.approx(11.1, abs=0.5)
    assert result["minor_axis_km"] == pytest.approx(5.6, abs=0.5)
    assert result["area_hull_km2"] == pytest.approx(61.9, abs=0.5)

##=================================================##

# Tests realizados con un archivo silver de ejemplo.
SILVER_FILE = Path(__file__).parent / "producto_GOES_202612170500.nc"

#Leemos una sola vez el archivo y lo compartimos entre los tests.
@pytest.fixture(scope="module")
def scene():
    return leer_producto_silver(SILVER_FILE)

# Tambien vamos a compartir algunas matrices
@pytest.fixture(scope="module")
def proxy(scene):
    return calcular_reflectividad_proxy(scene)

##=================================================##

# Test lectura de archivo silver. 
# Chequeamos metadatos y num de dimensiones.

def test_read_silver_scene(scene):

    assert isinstance(scene, SilverScene)
    assert scene.sat_label == "GOES-19"
    assert scene.timestamp.strftime("%Y%m%d%H%M") == "202612170500"

    assert scene.glm_lats.shape == scene.glm_lons.shape
    assert scene.ir_data.ndim == 2
    assert scene.ctp_data.ndim == 2

##=================================================##

# Test de calculo de reflectividad. 
# Chequeamos Flash Extent Density positivo e igualdad 
# de dimensiones entre las variables.

def test_calculate_reflectivity_proxy(proxy):

    fed, reflectivity, lon_mesh, lat_mesh = proxy

    assert fed.shape == (570,760)
    assert fed.shape == reflectivity.shape
    assert fed.shape == lon_mesh.shape
    assert fed.shape == lat_mesh.shape

    assert np.isfinite(fed).all()
    assert np.isfinite(reflectivity).all()

    assert fed.max() > 0
    assert np.all(fed >= 0)

##=================================================##

# Test de objetos convectivos sobre un tiempo conocido. 
# Chequeamos que haya poligonos y que por ejemplo, 
# el area sea mayor a 100 km y los ejes tomen valores positivos.

def test_extract_convective_objects(scene, proxy):

    fed, reflectivity, lon_mesh, lat_mesh = proxy

    polygons, metrics = extraer_objetos_convectivos(
        scene=scene,
        fed=fed,
        reflectivity=reflectivity,
        lon_mesh=lon_mesh,
        lat_mesh=lat_mesh,
    )
    
    assert len(polygons) == 8
    assert len(polygons) == len(metrics)

    assert metrics["Area"].gt(100).all()
    assert metrics["EjeMayor_km"].gt(0).all()
    assert metrics["EjeMenor_km"].gt(0).all()


##=================================================##

# Test sobre metricas de los objetos. 
# Chequeamos que sean los valores correctos 
# y que este bien clasificado.

def test_convective_object_geometry(scene, proxy):

    fed, reflectivity, lon_mesh, lat_mesh = proxy

    polygons, metrics = extraer_objetos_convectivos(
        scene=scene,
        fed=fed,
        reflectivity=reflectivity,
        lon_mesh=lon_mesh,
        lat_mesh=lat_mesh,
    )

    polygon = polygons[0]
    assert polygon.is_valid

    row = metrics.iloc[0]

    assert row["Tipo"] == "MCS"
    assert row["Area"] == pytest.approx(1023.8, abs=0.5)
    assert row["MaxRef"] == pytest.approx(41.6, abs=0.1)
    assert row["MaxFED"] == pytest.approx(0.89, abs=0.1)
    assert row["MaxFL"] == 380