from flask import Blueprint, request, jsonify, g
from access_control import require_roles
from app.db import get_db, PolicyRepository
from app.services.document_service import upload,get_document
from app.services.review_service import review
from app.services.approval_service import get_update,decide
from .policy_routes import _body
from .workflow_errors import install_errors

upload_bp=Blueprint('documents_updates',__name__,url_prefix='/api')
install_errors(upload_bp)
writers=('people_operations','people_function_leader')

@upload_bp.post('/documents/upload')
@require_roles(*writers)
def upload_document():
    with get_db() as session:
        doc=upload(PolicyRepository(session),g.current_user,request.files.get('file'),request.form)
        return jsonify(document_id=doc.document_id,status='pending_review'),201

@upload_bp.get('/documents/<int:document_id>/extraction')
@require_roles(*writers)
def extraction(document_id):
    with get_db() as session:
        doc=get_document(PolicyRepository(session),g.current_user,document_id)
        data=doc.extracted_fields or {}
        return jsonify(document_id=doc.document_id,status='pending_review' if doc.status=='extraction_review' else doc.status,original_filename=doc.file_name,fields=data.get('fields',[]),extraction_failed=data.get('extraction_failed',False))

@upload_bp.put('/documents/<int:document_id>/review')
@require_roles(*writers)
def review_document(document_id):
    with get_db() as session:
        return jsonify(review(PolicyRepository(session),g.current_user,document_id,_body()))

@upload_bp.get('/updates/<int:update_id>')
@require_roles('people_function_leader')
def update_details(update_id):
    with get_db() as session:
        update=get_update(PolicyRepository(session),g.current_user,update_id)
        changes=dict(update.changes)
        if 'sources' in changes: changes['sources']=[{k:v for k,v in s.items() if k!='storage_ref'} for s in changes['sources']]
        return jsonify(update_id=update.update_id,policy_id=update.policy_id,status=update.status,proposed_changes=changes)

@upload_bp.post('/updates/<int:update_id>/decision')
@require_roles('people_function_leader')
def decision(update_id):
    with get_db() as session:
        return jsonify(decide(PolicyRepository(session),g.current_user,update_id,_body()))
