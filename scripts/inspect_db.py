"""
Quick inspection script to check what the scraper actually wrote to the DB:
assemblies (sessions), agenda items, and documents.

Adjust the model import below if your class names differ.
"""

from app.database import SessionLocal
from app.models import Assembly, AgendaItem, Document  # adjust names/import path if different
from app.status import get_job


db = SessionLocal()

try:
    assemblies = db.query(Assembly).order_by(Assembly.id.desc()).all()
    print(f"=== Assemblies ({len(assemblies)}) ===")
    for a in assemblies:
        print(f"  id={a.id}  name={a.name!r}")

    print()



    items = db.query(AgendaItem).order_by(AgendaItem.id.desc()).limit(10).all()
    total_items = db.query(AgendaItem).count()
    print(f"=== Agenda items ({total_items} total, showing last 10) ===")
    for i in items:
        print(f"  id={i.id}  assembly_id={i.assembly_id}  number={i.number}  title={i.title[:50]!r}")

    print()

    docs = db.query(Document).order_by(Document.id.desc()).limit(10).all()
    total_docs = db.query(Document).count()
    print(f"=== Documents ({total_docs} total, showing last 10) ===")
    for d in docs:
        print(f"  id={d.id}  agenda_item_id={d.agenda_item_id}  filename={d.filename!r}")

finally:
    db.close()




