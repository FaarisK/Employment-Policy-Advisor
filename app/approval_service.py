from sqlalchemy import select
from app.db.models import PolicyUpdate, Document, User
from app.db.policy_repository import NotFoundError, ValidationError

def get_update(repository,user,identifier):
    actor=repository._user(user,{'people_function_leader'})
    update=repository.session.get(PolicyUpdate,identifier)
    if update is None: raise NotFoundError('Update not found.')
    repository._policy(update.policy_id,actor)
    return update

def decide(repository,user,identifier,body):
    update=get_update(repository,user,identifier)
    decision=body.get('decision'); comment=body.get('comment')
    if decision=='approve':
        version=repository.publish_approved_version(identifier,user,comment).version_number
        status='approved'
    elif decision=='reject':
        repository.reject_proposed_update(identifier,user,comment)
        version=None; status='rejected'
    else: raise ValidationError('decision must be approve or reject.')
    actor=repository._user(user)
    docs=repository.session.scalars(select(Document).join(User,Document.uploaded_by==User.id).where(User.country==actor.country,Document.status=='extraction_review')).all()
    for doc in docs:
        if (doc.extracted_fields or {}).get('update_id')==identifier: doc.status=status
    return dict(update_id=identifier,status=status,published_version=version)
