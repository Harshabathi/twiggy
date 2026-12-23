"""Seed the DB from backend/dataset/*.json. Idempotent: re-running upserts by id.

Usage (from project root):  python -m backend.seed
"""
import json
import logging
from pathlib import Path

from .database import Base, SessionLocal, engine
from . import models

logger = logging.getLogger(__name__)
DATASET_DIR = Path(__file__).parent / "dataset"


def _load(name: str) -> list[dict]:
    with open(DATASET_DIR / name, encoding="utf-8") as f:
        return json.load(f)


def seed() -> None:
    Base.metadata.create_all(engine)
    restaurants = _load("restaurants.json")
    dishes = _load("dishes.json")

    with SessionLocal() as db:
        for r in restaurants:
            db.merge(models.Restaurant(**r))
        db.flush()  # restaurants must exist before dishes (FK)
        for d in dishes:
            db.merge(models.Dish(**d))
        db.commit()
        logger.info(
            "Seeded %d restaurants and %d dishes",
            db.query(models.Restaurant).count(),
            db.query(models.Dish).count(),
        )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    seed()
