from pathlib import Path
import sys

import pytest

from sat_pipeline.cli import main

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "data" / "samples"


def _run_cli(monkeypatch, args):
    monkeypatch.setattr(sys, "argv", ["sat-pipeline", *args])
    main()


def test_cli_no_command_exits_zero_and_shows_help(monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        _run_cli(monkeypatch, [])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "ingest" in out and "kpis" in out and "screen-efos" in out


def test_cli_ingest_directory_and_kpis_summary(tmp_path, monkeypatch, capsys):
    lake = str(tmp_path / "lake")
    _run_cli(monkeypatch, ["ingest", str(SAMPLES_DIR), "--lake-dir", lake])
    ingest_out = capsys.readouterr().out
    assert "Encontrados 2 archivos XML" in ingest_out
    assert "2 comprobantes persistidos" in ingest_out

    _run_cli(monkeypatch, ["kpis", "--lake-dir", lake])
    kpis_out = capsys.readouterr().out
    assert "Total de Comprobantes : 2" in kpis_out
    assert "$11,600.00 MXN" in kpis_out
    assert "$2,320.00 MXN" in kpis_out


def test_cli_ingest_single_xml_and_kpis_rfc_filter(tmp_path, monkeypatch, capsys):
    lake = str(tmp_path / "lake")
    sample = SAMPLES_DIR / "sample_cfdi.xml"
    _run_cli(monkeypatch, ["ingest", str(sample), "--lake-dir", lake])
    assert "1 comprobantes persistidos" in capsys.readouterr().out

    _run_cli(monkeypatch, ["kpis", "--lake-dir", lake, "--rfc", "XAL240101ABC"])
    assert "Total de Comprobantes : 1" in capsys.readouterr().out

    _run_cli(monkeypatch, ["kpis", "--lake-dir", lake, "--rfc", "NOEXISTE00000"])
    assert "Total de Comprobantes : 0" in capsys.readouterr().out


def test_cli_ingest_missing_path_exits_nonzero(tmp_path, monkeypatch, capsys):
    lake = str(tmp_path / "lake")
    missing = tmp_path / "does_not_exist.xml"
    with pytest.raises(SystemExit) as exc:
        _run_cli(monkeypatch, ["ingest", str(missing), "--lake-dir", lake])
    assert exc.value.code == 1
    assert "no es un archivo XML" in capsys.readouterr().out


def test_cli_screen_efos_detects_matches_and_rejects_missing_file(tmp_path, monkeypatch, capsys):
    lake = str(tmp_path / "lake")
    _run_cli(monkeypatch, ["ingest", str(SAMPLES_DIR), "--lake-dir", lake])
    capsys.readouterr()

    blacklist = tmp_path / "efos.txt"
    blacklist.write_text("\nXAL240101ABC\nOTRO999999XXX\n", encoding="utf-8")
    _run_cli(monkeypatch, ["screen-efos", str(blacklist), "--lake-dir", lake])
    out = capsys.readouterr().out
    assert "Se encontraron 2 operaciones coincidentes" in out
    assert "9FA42E8B-19D4-490E-8547-A8E2E87BB429" in out
    assert "3B33D35B-0359-4E90-B8A5-D35F33342E10" in out

    missing = tmp_path / "missing_blacklist.txt"
    with pytest.raises(SystemExit) as exc:
        _run_cli(monkeypatch, ["screen-efos", str(missing), "--lake-dir", lake])
    assert exc.value.code == 1
    assert "No se encontró el archivo" in capsys.readouterr().out


def test_cli_ingest_uppercase_xml_and_lowercase_rfc(tmp_path, monkeypatch, capsys):
    lake = str(tmp_path / "lake")
    in_dir = tmp_path / "xmls"
    in_dir.mkdir()
    content = (SAMPLES_DIR / "sample_cfdi.xml").read_text(encoding="utf-8")
    (in_dir / "FACTURA.XML").write_text(content, encoding="utf-8")

    _run_cli(monkeypatch, ["ingest", str(in_dir), "--lake-dir", lake])
    assert "1 comprobantes persistidos" in capsys.readouterr().out

    _run_cli(monkeypatch, ["kpis", "--lake-dir", lake, "--rfc", "xal240101abc"])
    out = capsys.readouterr().out
    assert "Total de Comprobantes : 1" in out
    assert "$1,600.00 MXN" in out
