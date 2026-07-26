from sqlalchemy.orm import Session
from app.models import Assembly, AgendaItem, Document


def get_assembly(db: Session, name: str):
    return (
        db.query(Assembly)
        .filter(Assembly.name == name)
        .first()
    )


def create_assembly(db: Session, name: str):
    assembly = Assembly(name=name)

    db.add(assembly)
    db.commit()
    db.refresh(assembly)

    return assembly


def get_agenda_item(
        db: Session,
        assembly_id,
        number: int
):
    return (
        db.query(AgendaItem)
        .filter(number == AgendaItem.number,
                assembly_id == AgendaItem.assembly_id)
        .first()
    )


def create_agenda_item(
        db: Session,
        assembly_id: int,
        number: int,
        title: str
):
    agenda = AgendaItem(
        assembly_id=assembly_id,
        number=number,
        title=title
    )

    db.add(agenda)
    db.commit()
    db.refresh(agenda)

    return agenda


# noinspection PyTypeChecker
def document_exists(
        db: Session,
        agenda_item_id: int,
        filename: str
):
    return (
            db.query(Document)
            .filter(
                Document.agenda_item_id == agenda_item_id,
                Document.filename == filename
            )
            .first()
            is not None
    )


def create_document(
        db: Session,
        agenda_item_id: int,
        filename: str,
        storage_path: str
):
    document = Document(
        agenda_item_id=agenda_item_id,
        filename=filename,
        storage_path=storage_path
    )

    db.add(document)
    db.commit()
    db.refresh(document)

    return document
