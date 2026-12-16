"""Воспроизводимый набор односторонних выгрузок на две недели."""

import csv
import io
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).parent


def files(first, teacher="T001"):
    def snapshot(days, moved=False):
        result = io.StringIO(newline="")
        result.write((ROOT / "template.csv").read_text("utf8"))
        writer = csv.writer(result, lineterminator="\n")
        for i in days:
            times = ("14:00", "15:00") if moved and i == 1 else ("12:30", "13:30")
            writer.writerow(
                [
                    f"L{i + 1:03}",
                    teacher,
                    first + timedelta(days=i),
                    *times,
                    "Клиническая практика" if i % 2 else "Семинар, группа 14",
                    f"Корпус {i % 3 + 1}",
                ]
            )
        return result.getvalue().encode()

    days = range(14)
    base = snapshot(days)
    return {
        "01-original.csv": base,
        "02-moved.csv": snapshot(days, True),
        "03-deleted.csv": snapshot([i for i in days if i != 1]),
        "04-repeat.csv": base,
        "05-empty.csv": snapshot([]),
        "06-invalid.csv": base.replace(b"13:30", b"09:30", 1),
    }


def materialize(first):
    folder = ROOT / f"demo-{first}"
    folder.mkdir(exist_ok=True)
    for name, payload in files(first).items():
        target = folder / name
        if not target.exists():
            target.write_bytes(payload)
    return folder
