"""Testes da ingestão (pipeline/ingest.py) com arquivos sintéticos, sem rede.

Rodar: python -m pytest -q
"""
from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))

import ingest  # noqa: E402

HEADER = ",".join(ingest.RAW_COLUMNS)
# Uma viagem inventada, com aspas dentro do nome da estação, como no arquivo publicado.
LINHA = (
    'ABC123,electric_bike,2026-01-05 08:00:00,2026-01-05 08:12:00,'
    '"Public Rack - Senka ""Edward Duke"" Park",,Estacao B,CHI00002,'
    "41.80,-87.60,41.81,-87.61,member"
)


def zip_bytes(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buffer.getvalue()


class FakeResponse(io.BytesIO):
    """Resposta mínima de urlopen: bytes e gerenciador de contexto."""


@pytest.fixture
def pastas(tmp_path, monkeypatch):
    """Aponta cache e bronze para uma pasta temporária e proíbe acesso à rede."""
    monkeypatch.setattr(ingest, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(ingest, "BRONZE", tmp_path / "bronze" / "trips")
    monkeypatch.setattr(ingest, "STATIONS", tmp_path / "bronze" / "stations")

    def sem_rede(*args, **kwargs):
        raise AssertionError("o teste tentou acessar a rede")

    monkeypatch.setattr(ingest, "urlopen", sem_rede)
    return tmp_path


def test_month_range_cruza_a_virada_do_ano():
    assert ingest.month_range("2025-11", "2026-02") == ["202511", "202512", "202601", "202602"]
    assert ingest.month_range("2026-01", "2026-01") == ["202601"]
    with pytest.raises(ValueError):
        ingest.month_range("2026-02", "2026-01")


def test_extract_csv_ignora_macosx_e_nao_confia_no_nome_interno(tmp_path):
    # O zip de janeiro de 2026 traz um CSV com nome de 2025.
    caminho = tmp_path / "202601-divvy-tripdata.zip"
    caminho.write_bytes(zip_bytes({
        "202501-divvy-tripdata.csv": HEADER + "\n",
        "__MACOSX/._202501-divvy-tripdata.csv": "lixo",
    }))
    nome, conteudo = ingest.extract_csv(caminho)
    assert nome == "202501-divvy-tripdata.csv"
    assert conteudo.decode() == HEADER + "\n"


def test_extract_csv_recusa_zip_com_dois_csv(tmp_path):
    caminho = tmp_path / "202601-divvy-tripdata.zip"
    caminho.write_bytes(zip_bytes({"a.csv": HEADER, "b.csv": HEADER}))
    with pytest.raises(ValueError, match="expected one CSV"):
        ingest.extract_csv(caminho)


def test_download_reaproveita_o_cache_sem_rede(pastas):
    ingest.CACHE.mkdir(parents=True)
    cache = ingest.CACHE / "202601-divvy-tripdata.zip"
    cache.write_bytes(zip_bytes({"x.csv": HEADER}))
    assert ingest.download("202601") == cache  # sem_rede levantaria erro se baixasse de novo


def test_download_baixa_e_grava_no_cache(pastas, monkeypatch):
    conteudo = zip_bytes({"202601-divvy-tripdata.csv": HEADER + "\n"})
    pedidos = []

    def falso_urlopen(url, timeout):
        pedidos.append(url)
        return FakeResponse(conteudo)

    monkeypatch.setattr(ingest, "urlopen", falso_urlopen)
    caminho = ingest.download("202601")
    assert pedidos == ["https://divvy-tripdata.s3.amazonaws.com/202601-divvy-tripdata.zip"]
    assert caminho.read_bytes() == conteudo


def test_download_baixa_de_novo_se_o_zip_do_cache_estiver_quebrado(pastas, monkeypatch):
    conteudo = zip_bytes({"202601-divvy-tripdata.csv": HEADER + "\n"})
    ingest.CACHE.mkdir(parents=True)
    cache = ingest.CACHE / "202601-divvy-tripdata.zip"
    cache.write_bytes(conteudo[: len(conteudo) // 2])  # sobra de uma execução interrompida
    monkeypatch.setattr(ingest, "urlopen", lambda url, timeout: FakeResponse(conteudo))
    assert ingest.download("202601") == cache
    assert ingest.extract_csv(cache) == ("202601-divvy-tripdata.csv", (HEADER + "\n").encode())


def test_gravacao_interrompida_nao_deixa_zip_quebrado_no_cache(pastas, monkeypatch):
    conteudo = zip_bytes({"202601-divvy-tripdata.csv": HEADER + "\n"})
    monkeypatch.setattr(ingest, "urlopen", lambda url, timeout: FakeResponse(conteudo))
    gravar = Path.write_bytes

    def disco_cheio(caminho, dados):
        gravar(caminho, dados[: len(dados) // 2])
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_bytes", disco_cheio)
    with pytest.raises(OSError):
        ingest.download("202601")
    monkeypatch.setattr(Path, "write_bytes", gravar)
    assert not (ingest.CACHE / "202601-divvy-tripdata.zip").exists()


def test_land_grava_texto_com_linhagem_e_e_idempotente(pastas):
    ingest.CACHE.mkdir(parents=True)
    (ingest.CACHE / "202601-divvy-tripdata.zip").write_bytes(
        zip_bytes({"202501-divvy-tripdata.csv": HEADER + "\n" + LINHA + "\n"})
    )
    con = duckdb.connect()
    assert ingest.land("202601", con) == 1
    assert ingest.land("202601", con) == 1  # rodar de novo sobrescreve, não duplica

    arquivos = list(ingest.BRONZE.rglob("*.parquet"))
    assert [p.relative_to(ingest.BRONZE).as_posix() for p in arquivos] == ["month=202601/trips.parquet"]
    linha = con.execute(f"SELECT * FROM '{arquivos[0]}'").fetchone()
    colunas = [d[0] for d in con.description]
    registro = dict(zip(colunas, linha))
    assert colunas[:13] == ingest.RAW_COLUMNS
    assert registro["start_station_name"] == 'Public Rack - Senka "Edward Duke" Park'
    assert registro["start_station_id"] is None  # campo vazio no CSV
    assert registro["start_lat"] == "41.80"  # bronze guarda texto, como publicado
    assert registro["source_zip"] == "202601-divvy-tripdata.zip"
    assert registro["source_file"] == "202501-divvy-tripdata.csv"
    assert registro["source_month"] == "202601"
    assert registro["loaded_at_utc"] is not None
    assert not (ingest.CACHE / "202601.csv").exists()  # o CSV temporário é apagado


def test_land_stations_le_arquivo_salvo(pastas, tmp_path):
    feed = {
        "last_updated": 1764806400,  # 2025-12-04 00:00:00 UTC
        "data": {"stations": [
            {"station_id": "g1", "short_name": "CHI00001", "name": "Estacao A", "capacity": 15, "lat": 41.8, "lon": -87.6},
            {"station_id": "g2", "name": "Suporte publico", "capacity": 0, "lat": 41.9, "lon": -87.7},
        ]},
    }
    arquivo = tmp_path / "station_information.json"
    arquivo.write_text(json.dumps(feed), encoding="utf-8")
    con = duckdb.connect()
    assert ingest.land_stations(str(arquivo), con) == 2
    linhas = con.execute(
        f"SELECT short_name, capacity, snapshot_utc FROM '{ingest.STATIONS / 'station_information.parquet'}' ORDER BY 1"
    ).fetchall()
    assert linhas == [("CHI00001", 15, "2025-12-04T00:00:00+00:00"), (None, 0, "2025-12-04T00:00:00+00:00")]


def test_apostrofo_no_nome_interno_e_nos_caminhos_nao_quebra_a_carga(pastas, monkeypatch, tmp_path):
    # Pasta de usuário com apóstrofo (C:\\Users\\D'Avila) ou nome estranho dentro do zip baixado.
    monkeypatch.setattr(ingest, "BRONZE", tmp_path / "D'Avila" / "bronze" / "trips")
    monkeypatch.setattr(ingest, "STATIONS", tmp_path / "D'Avila" / "bronze" / "stations")
    nome = "202601-divvy-tripdata (O'Hare).csv"
    ingest.CACHE.mkdir(parents=True)
    (ingest.CACHE / "202601-divvy-tripdata.zip").write_bytes(zip_bytes({nome: HEADER + "\n" + LINHA + "\n"}))
    con = duckdb.connect()
    assert ingest.land("202601", con) == 1
    arquivo = ingest.BRONZE / "month=202601" / "trips.parquet"
    linha = con.execute("SELECT source_zip, source_file, source_month, ride_id FROM read_parquet(?)", [str(arquivo)]).fetchone()
    assert linha == ("202601-divvy-tripdata.zip", nome, "202601", "ABC123")
    tipos = dict(con.execute("SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM read_parquet(?))", [str(arquivo)]).fetchall())
    assert tipos["loaded_at_utc"] == "TIMESTAMP" and tipos["source_file"] == "VARCHAR"

    feed = tmp_path / "station_information.json"
    feed.write_text(json.dumps({"last_updated": 1764806400, "data": {"stations": [
        {"station_id": "g1", "short_name": "CHI00001", "name": "Estacao A", "capacity": 15, "lat": 41.8, "lon": -87.6},
    ]}}), encoding="utf-8")
    assert ingest.land_stations(str(feed), con) == 1
