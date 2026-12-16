
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from airflow.sdk import DAG, get_current_context, task
from airflow.providers.docker.operators.docker import DockerOperator


IMAGE = "ts-sigmet:latest"

DATA_DIR_HOST = os.environ["GOES_DATA_DIR"]
DATA_DIR_CONTAINER = "/datos_goes"
MOUNTS = [
    {
        "source": DATA_DIR_HOST,
        "target": DATA_DIR_CONTAINER,
        "type": "bind",
    }
]
PROCESSING_ENV = {
    "GOES_DATA_DIR": DATA_DIR_CONTAINER
}
REDSHIFT_ENV = {
    key: os.environ[key]
    for key in (
        "REDSHIFT_HOST",
        "REDSHIFT_PORT",
        "REDSHIFT_DATABASE",
        "REDSHIFT_USER",
        "REDSHIFT_PASSWORD",
        "REDSHIFT_SCHEMA",
    )
    if key in os.environ
}


BRONZE_CODE = """
import json
import sys
from datetime import datetime
from pathlib import Path

from ts_sigmet.bronze import download_goes_bundle
from ts_sigmet.constantes import OUTPUT_BRONZE

timestamp = datetime.fromisoformat(sys.argv[1])

archivos = download_goes_bundle(
    target_time=timestamp,
    output_dir=OUTPUT_BRONZE,
    satellite="goes19",
    glm_window_minutes=5,
)

resultado = {
    "glm": [str(p.resolve()) for p in archivos["glm"]],
    "c13": str(archivos["c13"].resolve()),
    "ctpf": str(archivos["ctpf"].resolve()),
}

print(json.dumps(resultado))
"""


SILVER_CODE = """
import json
import sys
from pathlib import Path

from ts_sigmet.constantes import BOUNDS, OUTPUT_SILVER
from ts_sigmet.silver import procesar_goes

datos = json.loads(sys.argv[1])

archivos = {
    "glm": [Path(p) for p in datos["glm"]],
    "c13": Path(datos["c13"]),
    "ctpf": Path(datos["ctpf"]),
}

archivo_silver = procesar_goes(
    archivos=archivos,
    bounds=BOUNDS,
    output_dir=OUTPUT_SILVER,
)

print(str(archivo_silver.resolve()))
"""


GOLD_CODE = """
import sys
from datetime import datetime
from pathlib import Path

from ts_sigmet.gold import procesar_gold

archivo_silver = Path(sys.argv[1])

producto = procesar_gold(
    archivo_silver=archivo_silver,
)

archivo_gold = producto.output_path

if not producto.output_path.is_file():
    raise FileNotFoundError(
        f"No se generó el producto Gold: {archivo_gold}"
    )

print(str(archivo_gold.resolve()))
"""


REDSHIFT_CODE = """
import sys
from pathlib import Path

from ts_sigmet.redshift import load_gold_to_redshift

archivo_gold = Path(sys.argv[1])
timestamp = sys.argv[2]

cantidad = load_gold_to_redshift(
    archivo_gold,
    "GOES-19",
    timestamp,
    "v1",
)

print(f"Objetos cargados en Redshift: {cantidad}")
"""


with DAG(
    dag_id="data_applications",
    description="Pipeline GOES: Bronze, Silver, Gold y Redshift",
    start_date=datetime(2026, 1, 1, tzinfo=UTC),
    schedule="10 * * * *",
    catchup=False,
    max_active_runs=1,
    default_args={
        "retries": 2,
        "retry_delay": timedelta(minutes=5),
    },
    tags=["GOES", "Data Engineering", "Redshift"],
) as dag:

    @task
    def obtener_timestamp() -> str:
        """
        Obtiene el timestamp de procesamiento.

        En ejecuciones programadas utiliza el inicio del intervalo.
        En ejecuciones manuales permite indicar dag_run.conf.timestamp.
        """

        context = get_current_context()
        dag_run = context["dag_run"]

        conf = dag_run.conf or {}
        valor = conf.get("timestamp")

        if valor:
            timestamp = datetime.fromisoformat(
                valor.replace("Z", "+00:00")
            )

            if timestamp.tzinfo is None:
                raise ValueError(
                    "El timestamp manual debe incluir zona horaria."
                )

            timestamp = timestamp.astimezone(UTC)

        else:
            timestamp = (
                context["data_interval_start"] - timedelta(minutes=10)
            ).astimezone(UTC)

        if (
            timestamp.minute
            or timestamp.second
            or timestamp.microsecond
        ):
            raise ValueError(
                "El timestamp debe estar alineado a una hora exacta."
            )

        return timestamp.isoformat()

    timestamp = obtener_timestamp()

    bronze = DockerOperator(
        task_id="bronze",
        image=IMAGE,
        command=["python", "-c", BRONZE_CODE, timestamp],
        mounts=MOUNTS,
        environment=PROCESSING_ENV,
        working_dir="/app",
        do_xcom_push=True,
        xcom_all=False,
        auto_remove="force",
        mount_tmp_dir=False,
    )

    silver = DockerOperator(
        task_id="silver",
        image=IMAGE,
        command=["python", "-c", SILVER_CODE, bronze.output],
        mounts=MOUNTS,
        environment=PROCESSING_ENV,
        working_dir="/app",
        do_xcom_push=True,
        xcom_all=False,
        auto_remove="force",
        mount_tmp_dir=False,
    )

    gold = DockerOperator(
        task_id="gold",
        image=IMAGE,
        command=[
            "python",
            "-c",
            GOLD_CODE,
            silver.output,
        ],
        mounts=MOUNTS,
        environment=PROCESSING_ENV,
        working_dir="/app",
        do_xcom_push=True,
        xcom_all=False,
        auto_remove="force",
        mount_tmp_dir=False,
    )

    redshift_load = DockerOperator(
        task_id="redshift_load",
        image=IMAGE,
        command=[
            "python",
            "-c",
            REDSHIFT_CODE,
            gold.output,
            timestamp,
        ],
        mounts=MOUNTS,
        environment={
            **PROCESSING_ENV,
            **REDSHIFT_ENV,
        },
        working_dir="/app",
        do_xcom_push=False,
        auto_remove="force",
        mount_tmp_dir=False,
    )

    bronze >> silver >> gold >> redshift_load
