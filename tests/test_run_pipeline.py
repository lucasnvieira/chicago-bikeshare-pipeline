"""Confere que run_pipeline.sh analisa no dbt os mesmos meses que baixa.

Troca python e dbt por scripts falsos que só anotam os argumentos: nada é baixado.
Rodar: python -m pytest -q   (precisa de bash; pulado no Windows sem WSL)
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")
FALSO = '#!/bin/sh\n{ basename "$0"; for a in "$@"; do echo "$a"; done; echo "--fim--"; } >> "$CHAMADAS"\n'

pytestmark = pytest.mark.skipif(os.name == "nt" or BASH is None, reason="precisa de bash e sh")


def roda(tmp_path: Path, *args: str) -> dict[str, list[str]]:
    copia = tmp_path / "repo"
    (copia / "dbt").mkdir(parents=True)
    shutil.copy(ROOT / "run_pipeline.sh", copia / "run_pipeline.sh")
    falsos = tmp_path / "bin"
    falsos.mkdir()
    for nome in ("python", "dbt"):
        (falsos / nome).write_text(FALSO)
        (falsos / nome).chmod(0o755)
    log = tmp_path / "chamadas.txt"
    env = dict(os.environ, PATH=f"{falsos}{os.pathsep}{os.environ['PATH']}", CHAMADAS=str(log))
    subprocess.run([BASH, str(copia / "run_pipeline.sh"), *args], env=env, check=True, capture_output=True, timeout=60)
    chamadas, atual = {}, []
    for linha in log.read_text().splitlines():
        if linha != "--fim--":
            atual.append(linha)
            continue
        programa, *argumentos = atual
        chave = "dbt" if programa == "dbt" else argumentos[0]  # python: pelo script chamado
        chamadas[chave] = argumentos
        atual = []
    return chamadas


def janela_efetiva(argumentos_dbt: list[str]) -> tuple[str, str]:
    """Janela que o dbt usa: a de --vars, se houver, senão a de dbt_project.yml."""
    projeto = (ROOT / "dbt" / "dbt_project.yml").read_text(encoding="utf-8")
    janela = dict(re.findall(r'^\s*(window_start|window_end):\s*"([^"]+)"', projeto, re.M))
    if "--vars" in argumentos_dbt:
        texto = argumentos_dbt[argumentos_dbt.index("--vars") + 1]
        janela.update(re.findall(r'(window_start|window_end):\s*"?([0-9-]+)"?', texto))
    return janela["window_start"], janela["window_end"]


def test_sem_argumentos_usa_a_janela_publicada(tmp_path):
    chamadas = roda(tmp_path)
    assert chamadas["pipeline/ingest.py"] == ["pipeline/ingest.py", "--start", "2025-11", "--end", "2026-10"]
    assert janela_efetiva(chamadas["dbt"]) == ("2025-11-01", "2026-11-01")
    assert "analysis/build_report.py" in chamadas


@pytest.mark.parametrize(
    ("inicio", "fim", "esperado"),
    [
        ("2026-01", "2026-06", ("2026-01-01", "2026-07-01")),
        ("2025-11", "2025-12", ("2025-11-01", "2026-01-01")),  # virada do ano
        ("2026-01", "2026-01", ("2026-01-01", "2026-02-01")),  # um mês, como no CI
    ],
)
def test_periodo_escolhido_chega_ao_dbt(tmp_path, inicio, fim, esperado):
    chamadas = roda(tmp_path, inicio, fim)
    assert chamadas["pipeline/ingest.py"][1:] == ["--start", inicio, "--end", fim]
    assert janela_efetiva(chamadas["dbt"]) == esperado


def test_periodo_mal_escrito_para_antes_de_baixar(tmp_path):
    with pytest.raises(subprocess.CalledProcessError):
        roda(tmp_path, "2026-1", "2026-02")
    assert not (tmp_path / "chamadas.txt").exists()  # nem python nem dbt foram chamados
