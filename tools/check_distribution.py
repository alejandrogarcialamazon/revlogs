"""Prueba el wheel instalado en un venv nuevo, fuera del árbol fuente."""

import argparse
import csv
import gzip
import json
import subprocess
import tempfile
import venv
from pathlib import Path


def verify(directory: Path) -> None:
    wheels = list(directory.resolve().glob("revlogs-*.whl"))
    if len(wheels) != 1:
        raise ValueError("Se requiere exactamente un wheel de revlogs")
    with tempfile.TemporaryDirectory(prefix="revlogs-installed-") as temporary:
        root = Path(temporary)
        environment = root / "venv"
        venv.EnvBuilder(with_pip=True).create(environment)
        python = environment / "bin" / "python"
        cli = environment / "bin" / "revlogs"
        subprocess.run(
            [
                str(python),
                "-m",
                "pip",
                "install",
                "--no-index",
                "--no-deps",
                str(wheels[0]),
            ],
            cwd=root,
            check=True,
            timeout=120,
        )
        subprocess.run(
            [str(cli), "--help"], cwd=root, check=True, capture_output=True, timeout=30
        )
        logs = root / "logs"
        logs.mkdir()
        (logs / "app.log").write_text("ERROR ERROR WARN\n", encoding="utf-8")
        for name in ("first.md", "second.md"):
            result = subprocess.run(
                [str(cli), str(logs), "--fail-on", "error", "-o", str(logs / name)],
                cwd=root,
                text=True,
                capture_output=True,
                timeout=30,
            )
            if (
                result.returncode != 1
                or "Errores: 2" not in result.stdout
                or "Advertencias: 1" not in result.stdout
            ):
                raise RuntimeError("El wheel instalado no conserva conteos/umbrales")
        regex_log = root / "regex.log"
        regex_log.write_text("ERROR\n" + "a" * 10000 + "!\n", encoding="utf-8")
        regex_report = root / "regex.md"
        timed = subprocess.run(
            [
                str(cli),
                str(regex_log),
                "--error-pattern",
                "(a+)+$",
                "--regex-timeout",
                "0.05",
                "-o",
                str(regex_report),
            ],
            cwd=root,
            text=True,
            capture_output=True,
            timeout=8,
        )
        if timed.returncode != 2 or "regex_timeout" not in regex_report.read_text(
            encoding="utf-8"
        ).replace("\\_", "_"):
            raise RuntimeError("El wheel instalado no controla el timeout de regex")
        compressed = root / "events.gz"
        compressed.write_bytes(
            gzip.compress(
                '{"level":"INFO","message":"ERROR"}\n{"level":"WARN"}\n'.encode(
                    "utf-16"
                )
            )
        )
        structured = subprocess.run(
            [
                str(cli),
                str(compressed),
                "--format",
                "json",
                "--encoding",
                "utf-16",
                "-o",
                str(root / "structured.md"),
            ],
            cwd=root,
            text=True,
            capture_output=True,
            timeout=15,
        )
        if (
            structured.returncode != 0
            or "Errores: 0" not in structured.stdout
            or "Advertencias: 1" not in structured.stdout
        ):
            raise RuntimeError("El wheel instalado no integra gzip, UTF-16 y JSON")
        configuration = root / "settings.toml"
        configuration.write_text(
            '[revlogs]\npaths=["logs/app.log"]\nreport_format="json"\noutput="export.json"\ncsv_output="export.csv"',
            encoding="utf-8",
        )
        subprocess.run(
            [str(cli), "--config", str(configuration)],
            cwd=root,
            check=True,
            capture_output=True,
            timeout=15,
        )
        exported = json.loads((root / "export.json").read_text(encoding="utf-8"))
        if exported["metadata"]["summary"]["errors"] != 2:
            raise RuntimeError("JSON instalado inconsistente")
        with (root / "export.csv").open(encoding="utf-8", newline="") as stream:
            metrics = {
                row["metric"]: row["value"]
                for row in csv.DictReader(stream)
                if row["record_type"] == "summary"
            }
        if int(metrics["errors"]) != 2:
            raise RuntimeError("CSV instalado inconsistente")
        subprocess.run(
            [
                str(python),
                "-c",
                "from importlib.metadata import version; from revlogs import __version__; assert version('revlogs') == __version__",
            ],
            cwd=root,
            check=True,
            capture_output=True,
            timeout=15,
        )
        version = subprocess.run(
            [str(cli), "--version"],
            cwd=root,
            text=True,
            capture_output=True,
            check=True,
            timeout=15,
        )
        if not version.stdout.startswith("revlogs "):
            raise RuntimeError("El wheel no informa su versión")
        subprocess.run(
            [str(cli), "--config", str(configuration), "--check-config"],
            cwd=root,
            check=True,
            capture_output=True,
            timeout=15,
        )
        visible = subprocess.run(
            [str(cli), "--show-config", "--redact-literal", "SYNTHETIC_PRIVATE_VALUE"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        if "SYNTHETIC_PRIVATE_VALUE" in visible.stdout + visible.stderr:
            raise RuntimeError("El diagnóstico instalado expone literales")
        checkpoint = root / "checkpoint.json"
        incremental_log = root / "incremental.log"
        incremental_log.write_text("ERROR first\n", encoding="utf-8")
        for index, expected in enumerate((1, 0, 1)):
            if index == 2:
                with incremental_log.open("a", encoding="utf-8") as stream:
                    stream.write("ERROR next\n")
            target = root / f"incremental-{index}.json"
            subprocess.run(
                [
                    str(cli),
                    str(incremental_log),
                    "--state",
                    str(checkpoint),
                    "--report-format",
                    "json",
                    "-o",
                    str(target),
                ],
                cwd=root,
                check=True,
                capture_output=True,
                timeout=15,
            )
            counts = json.loads(target.read_text(encoding="utf-8"))["metadata"][
                "summary"
            ]
            if counts["errors"] != expected:
                raise RuntimeError("El wheel incremental repite u omite eventos")
        shown = subprocess.run(
            [str(cli), "--state", str(checkpoint), "--state-action", "show"],
            cwd=root,
            check=True,
            text=True,
            capture_output=True,
            timeout=15,
        )
        if json.loads(shown.stdout)["version"] != 2:
            raise RuntimeError("Checkpoint instalado incompatible")
        subprocess.run(
            [str(cli), "--state", str(checkpoint), "--state-action", "reset"],
            cwd=root,
            check=True,
            capture_output=True,
            timeout=15,
        )
        if json.loads(checkpoint.read_text(encoding="utf-8"))["files"]:
            raise RuntimeError("Reset instalado no vació el checkpoint")
        pipeline = root / "events.log"
        pipeline.write_text(
            "2026-12-01T10:00:00Z ERROR request_id=alpha token=SYNTHETIC_PRIVATE failed\n"
            'Traceback (most recent call last):\n  File "synthetic.py", line 1\nValueError: synthetic\n'
            "2026-12-01T10:05:00Z ERROR request_id=beta token=SYNTHETIC_OTHER failed\n"
            'Traceback (most recent call last):\n  File "synthetic.py", line 1\nValueError: synthetic\n'
            "2026-12-02T00:00:00Z ERROR excluded\n",
            encoding="utf-8",
        )
        pipeline_json, pipeline_csv = root / "events.json", root / "events.csv"
        subprocess.run(
            [
                str(cli),
                str(pipeline),
                "--multiline",
                "auto",
                "--since",
                "2026-12-01",
                "--until",
                "2026-12-02",
                "--group-similar",
                "--redact",
                "--report-format",
                "json",
                "-o",
                str(pipeline_json),
                "--csv-output",
                str(pipeline_csv),
            ],
            cwd=root,
            check=True,
            capture_output=True,
            timeout=15,
        )
        exported = json.loads(pipeline_json.read_text(encoding="utf-8"))
        metrics = exported["metadata"]["summary"]
        if (
            metrics["errors"] != 2
            or metrics["error_events"] != 2
            or metrics["events_filtered"] != 1
        ):
            raise RuntimeError("Multilínea/filtro instalado inconsistente")
        if len(exported["groups"]) != 1 or exported["groups"][0]["events"] != 2:
            raise RuntimeError("Agrupación instalada inconsistente")
        if (
            exported["files"][0]["categories"]["ERROR"]["evidence"][0][
                "end_line_number"
            ]
            != 4
        ):
            raise RuntimeError("El wheel no conserva rangos multilínea")
        if "SYNTHETIC_PRIVATE" in pipeline_json.read_text() + pipeline_csv.read_text():
            raise RuntimeError("La agrupación instalada expone secretos")
        with pipeline_csv.open(encoding="utf-8", newline="") as stream:
            group_rows = [
                row for row in csv.DictReader(stream) if row["record_type"] == "group"
            ]
        if len(group_rows) != 1 or group_rows[0]["events"] != "2":
            raise RuntimeError("CSV instalado no coincide con grupos JSON")
        identified_log = root / "identified.log"
        identified_log.write_text(
            "[error] synthetic nginx\ndatabase unavailable token=SYNTHETIC_PRIVATE request_id=alpha\ndatabase unavailable token=SYNTHETIC_OTHER request_id=beta\n",
            encoding="utf-8",
        )
        rule_config = root / "identified.toml"
        rule_config.write_text(
            '[revlogs]\npaths=["identified.log"]\nprofiles=["nginx"]\ngroup_similar=true\nredact=true\nreport_format="json"\noutput="identified.json"\ncsv_output="identified.csv"\n[[rules]]\nid="app.database"\ndescription="Synthetic database unavailable"\nseverity="ERROR"\npattern="database unavailable"\nexclude=["expected maintenance"]\n',
            encoding="utf-8",
        )
        subprocess.run(
            [str(cli), "--config", str(rule_config)],
            cwd=root,
            check=True,
            capture_output=True,
            timeout=20,
        )
        identified = json.loads((root / "identified.json").read_text(encoding="utf-8"))
        if (
            identified["metadata"]["summary"]["errors"] != 3
            or len(identified["groups"]) != 2
        ):
            raise RuntimeError("Reglas instaladas duplican totales o alteran grupos")
        stats = {rule["id"]: rule for rule in identified["rules"]}
        if stats["app.database"]["events"] != 2 or stats["nginx.error"]["events"] != 1:
            raise RuntimeError("Atribución instalada inconsistente")
        if (
            "app.database"
            not in identified["files"][0]["categories"]["ERROR"]["evidence"][1][
                "rule_ids"
            ]
        ):
            raise RuntimeError("El wheel no atribuye reglas a evidencias")
        with (root / "identified.csv").open(encoding="utf-8", newline="") as stream:
            rule_rows = [
                row for row in csv.DictReader(stream) if row["record_type"] == "rule"
            ]
        if (
            next(row["events"] for row in rule_rows if row["rule_id"] == "app.database")
            != "2"
        ):
            raise RuntimeError("CSV de reglas no coincide con JSON")
        if (
            "SYNTHETIC_PRIVATE"
            in (root / "identified.json").read_text()
            + (root / "identified.csv").read_text()
        ):
            raise RuntimeError("Las reglas instaladas exponen secretos")
        subprocess.run(
            [str(cli), "--config", str(rule_config), "--check-config"],
            cwd=root,
            check=True,
            capture_output=True,
            timeout=20,
        )
        subprocess.run(
            [str(python), "-m", "pip", "check"], cwd=root, check=True, timeout=30
        )
    print(
        "Wheel instalado: CLI, incremental, eventos, fechas, grupos y reglas identificadas OK"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    verify(args.directory)


if __name__ == "__main__":
    main()
