"""Generated SIM notices, not a provider or a simulated account."""

import json
from contextlib import closing
from pathlib import Path

from astra.database import connect
from astra.hermes.events import Document, ingest
from astra.scheduler import Conflict, status


def documents() -> tuple[Document, ...]:
    def sample(title: str, fact: str, inference: str) -> bytes:
        return json.dumps(
            {
                "title": title,
                "fact": fact,
                "inference": inference,
                "uncertainty": "仅虚构单期样本，缺少连续期间数据。",
                "priority": "D",
            },
            ensure_ascii=False,
        ).encode()

    original = sample(
        "模拟甲年度现金流披露", "模拟甲披露经营现金流 100 元。", "单期回款可能无法持续。"
    )
    return (
        Document(
            "SIM-ISSUER",
            1,
            "A-2023",
            "SIM-A",
            "FY2023",
            1,
            "2024-03-01T00:00Z",
            "2024-03-02T00:00Z",
            original,
            major=True,
        ),
        Document(
            "SIM-PRESS",
            1,
            "PRESS-A",
            "SIM-A",
            "FY2023",
            1,
            "2024-03-02T02:00Z",
            "2024-03-02T03:00Z",
            sample("转载：模拟甲现金流", "模拟甲披露经营现金流 100 元。", "转载并非独立验证。"),
        ),
        Document(
            "SIM-ISSUER",
            2,
            "A-2023",
            "SIM-A",
            "FY2023",
            2,
            "2024-04-01T00:00Z",
            "2024-04-02T00:00Z",
            sample("模拟甲修订现金流", "模拟甲将经营现金流修订为 80 元。", "需重查原有判断。"),
            revision=2,
        ),
    )


def replay(path: Path) -> bool:
    with closing(connect(path)) as db:
        if "emergency" in status(db)["scopes"]:
            return False
        for doc in documents():
            try:
                ingest(db, doc, frozenset({"SIM-A"}))
            except Conflict:
                if "emergency" in status(db)["scopes"]:
                    return False
            except ValueError:
                # A rejected item remains isolated; other feeds can still advance.
                continue
    return True
