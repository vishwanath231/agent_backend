"""Content-addressed artifact store (TL-PL-13 artifacts.put). Files live under DATA_DIR/artifacts."""
from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import NotFound
from app.models.platform import Artifact
from app.platform.ids import next_id


def put(db: Session, content: bytes, *, kind: str, filename: str, content_type: str, entity_type: str | None = None,
        entity_id: str | None = None, party_id: str | None = None, classification: str = "internal",
        actor: str = "system") -> Artifact:
    sha = hashlib.sha256(content).hexdigest()
    root = Path(get_settings().data_dir) / "artifacts" / sha[:2]
    root.mkdir(parents=True, exist_ok=True)
    path = root / sha
    if not path.exists():
        path.write_bytes(content)
    safe_name = "".join(c for c in filename if c.isalnum() or c in "._- ")[:200] or "file"
    art = Artifact(id=next_id(db, "ART"), kind=kind, filename=safe_name, content_type=content_type, sha256=sha,
                   size=len(content), storage_path=str(path), entity_type=entity_type, entity_id=entity_id,
                   party_id=party_id, classification=classification, created_by=actor)
    db.add(art)
    db.flush()
    return art


def read(db: Session, artifact_id: str) -> tuple[Artifact, bytes]:
    art = db.get(Artifact, artifact_id)
    if art is None:
        raise NotFound(f"artifact {artifact_id} not found")
    data = Path(art.storage_path).read_bytes()
    if hashlib.sha256(data).hexdigest() != art.sha256:
        raise NotFound("artifact content failed integrity check")
    return art, data
