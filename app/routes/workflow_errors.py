from flask import jsonify
from werkzeug.exceptions import HTTPException
from sqlalchemy.exc import SQLAlchemyError
from app.db.policy_repository import RepositoryError, ValidationError, NotFoundError, ConflictError, PermissionDataError
from app.services.ai_service import AIUnavailable

def install_errors(bp):
    def error(code,message,status):
        return jsonify(error=dict(code=code,message=message)),status
    @bp.errorhandler(RepositoryError)
    def repository_error(exc):
        for cls,code,status in [(ValidationError,'VALIDATION_ERROR',422),(NotFoundError,'NOT_FOUND',404),(ConflictError,'CONFLICT',409),(PermissionDataError,'FORBIDDEN',403)]:
            if isinstance(exc,cls): return error(code,str(exc),status)
        return error('INTERNAL_ERROR','Operation failed.',500)
    @bp.errorhandler(HTTPException)
    def http_error(exc):
        return error(exc.name.upper().replace(' ','_'),exc.description,exc.code)
    @bp.errorhandler(AIUnavailable)
    def ai_error(exc):
        return error('AI_UNAVAILABLE',str(exc),503)
    @bp.errorhandler(SQLAlchemyError)
    def db_error(exc):
        return error('DATABASE_UNAVAILABLE','Database operation failed.',503)
