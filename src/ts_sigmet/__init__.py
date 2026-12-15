# Procesamiento de los datos.
from datetime import UTC, datetime

from ts_sigmet.bronze import download_goes_bundle
from ts_sigmet.constantes import BOUNDS as bounds
from ts_sigmet.gold import procesar_gold
from ts_sigmet.silver import procesar_goes


def main(dt_evento: datetime):  # Ejemplo de uso
    archivos = download_goes_bundle(
        target_time=dt_evento,
        output_dir="../../datos_goes/bronze/",
        satellite="goes19",
        glm_window_minutes=5,
    )
    archivo_silver = procesar_goes(
        archivos=archivos,
        bounds=bounds,
        output_dir="../../datos_goes/silver/",
    )
    gold = procesar_gold(archivo_silver=archivo_silver)
    print(gold)


"""
Podria ejecutarse de la siguiente manera
para un tiempo en especifico

if __name__ == "__main__":
    dt_event = datetime(2026, 11, 15, 1, 0, tzinfo=UTC)
    main(dt_event)

"""