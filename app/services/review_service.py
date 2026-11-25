from sqlalchemy import select
from app.db.models import Policy
from app.db.policy_repository import ConflictError, ValidationError
from .document_service import get_document
from .extraction_service import validate_fields

def review(repository,user,identifier,body):
    doc=get_document(repository,user,identifier,True)
    if doc.status!='extraction_review' or (doc.extracted_fields or {}).get('update_id'):
        raise ConflictError('Document is no longer editable.')
    fields=validate_fields(body.get('fields'))
    submit=body.get('submit_for_approval',False)
    if type(submit) is not bool: raise ValidationError('submit_for_approval must be boolean.')
    update=None
    if submit:
        if not fields: raise ValidationError('Reviewed fields are required.')
        meta=doc.document_metadata
        content='\n\n'.join(f['name']+'\n'+f['value'] for f in fields)
        sources=[dict(title=meta['title'],excerpt=f['value'],section=f['name'],source_type='document',storage_ref=doc.storage_ref,metadata={'document_id':identifier,'source_page':f['source_page']}) for f in fields]
        category=repository._category(meta['category'])
        matches=repository.session.scalars(select(Policy).where(Policy.title==meta['title'],Policy.country==meta['country'],Policy.category_id==category.id,Policy.is_archived.is_(False))).all()
        if len(matches)>1: raise ConflictError('Multiple matching policies; resolve duplicates first.')
        policy=matches[0] if matches else repository.create_policy(meta['title'],meta['country'],meta['category'],content,user,sources=sources)
        update=repository.save_proposed_update(policy.id,dict(content=content,sources=sources),user)
    repository.save_extraction(identifier,dict(fields=fields,reviewed=True,update_id=update.update_id if update else None),user)
    return dict(document_id=identifier,review_status='reviewed',update_id=update.update_id if update else None,update_status=update.status if update else None)
