from sqlalchemy.orm import Session
from app.models import Assembly, AgendaItem, Document


def get_assembly(db: Session, name: str) -> Assembly | None:
    return (
        db.query(Assembly)
        .filter(Assembly.name == name)
        .first()
    )


def create_assembly(
        db: Session,
        name: str
) -> Assembly:
    assembly = Assembly(name=name)

    db.add(assembly)
    db.commit()
    db.refresh(assembly)

    return assembly


def get_agenda_item(
        db: Session,
        assembly_id,
        number: int
) -> AgendaItem | None:
    return (
        db.query(AgendaItem)
        .filter(AgendaItem.number == number,
                AgendaItem.assembly_id == assembly_id)
        .first()
    )


def create_agenda_item(
        db: Session,
        assembly_id: int,
        number: int,
        title: str
) -> AgendaItem:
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
) -> Document | None:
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
) -> Document:
    document = Document(
        agenda_item_id=agenda_item_id,
        filename=filename,
        storage_path=storage_path
    )

    db.add(document)
    db.commit()
    db.refresh(document)

    return document


def update_document_path(
        db: Session,
        agenda_item_id: int,
        filename: str,
        storage_path: str
) -> None:
    """Point an existing document row at where the file is stored now."""
    db.query(Document).filter(
        Document.agenda_item_id == agenda_item_id,
        Document.filename == filename
    ).update({"storage_path": storage_path})
    db.commit()
