from unittest.mock import patch
from tempfile import TemporaryDirectory
from io import BytesIO
from werkzeug.datastructures import FileStorage
from tests.test_policy_repository import RepositoryTestCase
from app.services.search_service import search
from app.services.question_service import ask
from app.services.document_service import upload
from app.services.review_service import review
from app.services.approval_service import decide
from app.db import PermissionDataError, ConflictError

class AdvisorDocumentTests(RepositoryTestCase):
    def test_search_and_citations(self):
        self.assertEqual(len(search(self.repo,self.employee,'leave','US','leave')),1)
        self.assertEqual(search(self.repo,self.employee,country='GB'),[])
        body={'question':'leave policy','country':'US'}
        source=self.repo.get_approved_policy_passages(self.employee,'leave')[0]['sources'][0]
        with patch('app.services.question_service.complete',return_value={'source_ids':[source.source_id]}):
            result=ask(self.repo,self.employee,body)
            self.assertEqual(result['answer'],source.excerpt)
            self.assertEqual(result['sources'][0]['version'],3)
        with patch('app.services.question_service.complete',return_value={'source_ids':[-1]}):
            self.assertEqual(ask(self.repo,self.employee,body)['status'],'insufficient_information')
        self.assertEqual(ask(self.repo,self.employee,{'question':'leave'})['status'],'needs_clarification')

    def test_upload_review_approval(self):
        with TemporaryDirectory() as directory, patch.dict('os.environ',{'POLICY_DOCUMENT_DIR':directory}), patch('app.services.document_service.extract',side_effect=RuntimeError):
            file=FileStorage(stream=BytesIO(b'%PDF-1.4 synthetic'),filename='demo.pdf')
            doc=upload(self.repo,self.writer,file,{'country':'US','category':'leave','title':'Example US Leave Policy'})
            self.assertTrue(doc.extracted_fields['extraction_failed'])
            fields=[{'name':'Eligibility','value':'New synthetic leave text','source_page':1}]
            proposal=review(self.repo,self.writer,doc.document_id,{'fields':fields,'submit_for_approval':True})
            self.assertEqual(search(self.repo,self.employee,'New synthetic'),[])
            with self.assertRaises(PermissionDataError):
                decide(self.repo,self.writer,proposal['update_id'],{'decision':'approve'})
            result=decide(self.repo,self.leader,proposal['update_id'],{'decision':'approve'})
            self.assertEqual(result['published_version'],4)
            self.assertEqual(len(search(self.repo,self.employee,'New synthetic')),1)
            self.assertEqual(doc.status,'approved')
            with self.assertRaises(ConflictError):
                decide(self.repo,self.leader,proposal['update_id'],{'decision':'approve'})
