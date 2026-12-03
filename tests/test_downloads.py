# Test para chequear la completitud de la descarga de datos


archivos = {
    "c13": (
        "../datos_goes/bronze/ABI-L2-CMIPF-C13/2026/11/15/18/OR_ABI-L2-CMIPF-M6C13_G19_s20263191850209_e20263191859528_c20263191900002.nc"
    ),
    "ctpf": (
        "../datos_goes/bronze/ABI-L2-CTPF/2026/11/15/18/OR_ABI-L2-CTPF-M6_G19_s20263191850209_e20263191859517_c20263191902185.nc"
    ),
    "glm": [
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191850000_e20263191850200_c20263191850218.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191850200_e20263191850400_c20263191850420.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191850400_e20263191851000_c20263191851016.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191851000_e20263191851200_c20263191851217.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191851200_e20263191851400_c20263191851418.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191851400_e20263191852000_c20263191852021.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191852000_e20263191852200_c20263191852219.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191852200_e20263191852400_c20263191852418.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191852400_e20263191853000_c20263191853017.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191853000_e20263191853200_c20263191853216.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191853200_e20263191853400_c20263191853416.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191853400_e20263191854000_c20263191854017.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191854000_e20263191854200_c20263191854217.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191854200_e20263191854400_c20263191854419.nc"
        ),
        (
            "../datos_goes/bronze/GLM-L2-LCFA/2026/11/15/18/OR_GLM-L2-LCFA_G19_s20263191854400_e20263191855000_c20263191855016.nc"
        ),
    ],
}


def test_descarga_abi(archivos: dict) -> None:
    assert "c13" in archivos, "no se descargaron datos de temperatura de brillo"
    assert "ctpf" in archivos, "no se descargaron datos de cloud top pressure"


def test_cant_glm(archivos: dict) -> None:
    cantidad = len(archivos["glm"])
    assert cantidad == 15, (
        f"Se esperaban 15 archivos de GLM (5 minutos), pero hay {cantidad}."
    )
