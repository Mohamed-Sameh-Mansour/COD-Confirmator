#!/usr/bin/env python3
"""Seeds default Egyptian e-commerce policies and Upsell offers into Store_Knowledge."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db.session import db_manager
from app.db.repositories.knowledge_repo import KnowledgeRepository


def main():
    db_manager.init_schema()
    repo = KnowledgeRepository(db_manager)
    seeded = repo.seed_default_egyptian_store_policies()
    print(f"Successfully seeded {len(seeded)} Store_Knowledge topics for Hybrid RAG.")
    for item in seeded:
        print(f" - [{item.category}] {item.topic}")


if __name__ == "__main__":
    main()
