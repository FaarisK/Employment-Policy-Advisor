import os, uuid, zipfile
from pathlib import Path
from io import BytesIO
from sqlalchemy import select
from app.db.models import Document, User
from app.db.policy_repository import ValidationError, NotFoundError, WRITERS, required_text
from .extraction_service import extract

MAX_BYTES=10*1024*1024

def upload(repository,user,file,form):
    if file is None: raise ValidationError('file is required.')
    name=Path(file.filename or '').name
    required_text(name,'filename',300)
    ext=Path(name).suffix.lower()
    data=file.stream.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES:
        from werkzeug.exceptions import RequestEntityTooLarge
        raise RequestEntityTooLarge()
    if ext=='.pdf' and data.startswith(b'%PDF-'): pass
    elif ext=='.docx':
        try:
            with zipfile.ZipFile(BytesIO(data)) as z:
                if 'word/document.xml' not in z.namelist() or sum(i.file_size for i in z.infolist())>50*1024*1024: raise ValueError()
        except (ValueError,zipfile.BadZipFile): raise ValidationError('Invalid DOCX file.')
    else: raise ValidationError('Only PDF and DOCX files are accepted.')
    country=required_text(form.get('country'),'country',2)
    title=required_text(form.get('title'),'title',300)
    category=required_text(form.get('category'),'category',100)
    actor=repository._user(user,WRITERS)
    if country!=actor.country:
        from app.db.policy_repository import PermissionDataError
        raise PermissionDataError('Country is not visible.')
    repository._category(category)
    root=Path(os.getenv('POLICY_DOCUMENT_DIR','instance/private_documents')).resolve()
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    path=root/(uuid.uuid4().hex+ext)
    try:
        with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as out: out.write(data)
        doc=repository.create_pending_document(dict(file_name=name,file_type=ext[1:],uploaded_by=actor.id,country=country,title=title,category=category),str(path))
        try:
            fields=extract(data,ext)
            extraction_error=False
        except Exception:
            fields=[]
            extraction_error=True
        repository.save_extraction(doc.document_id,dict(fields=fields,extraction_failed=extraction_error),actor)
        return doc
    except Exception:
        path.unlink(missing_ok=True)
        raise

def get_document(repository,user,identifier,lock=False):
    actor=repository._user(user,WRITERS)
    stmt=select(Document).join(User,Document.uploaded_by==User.id).where(Document.document_id==identifier,User.country==actor.country)
    if lock: stmt=stmt.with_for_update(of=Document)
    doc=repository.session.scalar(stmt)
    if doc is None: raise NotFoundError('Document not found.')
    return doc
