import json
import unittest
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
import server
import test_api

class AtomicDraftIssueTests(test_api.ApiTest):

    def prepare(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        config=Path(directory.name)/'company.json'
        config.write_text(json.dumps({
            'name':'Test BV','address':'Teststraat 1','kvk':'123',
            'vat':'NL123','email':'test@example.invalid',
            'iban':'NL00TEST','g_iban':'NL00GTEST'
        }),encoding='utf-8')
        env=patch.dict(os.environ,{'FTD_COMPANY_CONFIG':str(config)})
        env.start()
        self.addCleanup(env.stop)
        with server.db() as c:
            c.execute("INSERT INTO works(id,name) VALUES(1,'Testwerk')")

        self.headers=self.login('director')
        self.draft={
            'type':'regie',
            'work':1,
            'customer':'Testklant',
            'lines':[{'description':'Montage','amount':100}],
            'vat':'21',
            'g_percent':0,
            'term':30,
            'week':1,
            'year':2027
        }

        r=self.client.post(
            '/invoices/drafts',
            headers=self.headers,
            json=self.draft
        )
        self.assertEqual(r.status_code,200)
        self.ident=r.json['id']

    def issue(self,expected=None):
        return self.client.post(
            '/invoices/manual',
            headers=self.headers,
            json=dict(
                self.draft,
                draft_id=self.ident,
                expected_draft=self.draft if expected is None else expected
            )
        )

    def test_issue_once(self):
        self.prepare()

        r=self.issue()
        self.assertEqual(r.status_code,201)
        self.assertEqual(self.issue().status_code,409)

        with server.db() as c:
            self.assertEqual(
                c.execute('SELECT count(*) FROM invoices').fetchone()[0],
                1
            )
            row=c.execute(
                'SELECT archived,issued_number FROM invoice_drafts WHERE id=?',
                (self.ident,)
            ).fetchone()
            self.assertEqual(row['archived'],1)
            self.assertEqual(row['issued_number'],r.json['number'])

    def test_issued_pdf_available_for_download(self):
        self.prepare()
        result = self.issue()
        self.assertEqual(result.status_code, 201)
        number = result.json['number']
        with server.db() as c:
            archived = c.execute(
                'SELECT invoice,invoice_hash FROM invoice_documents WHERE number=?',
                (number,)
            ).fetchone()
            self.assertIsNotNone(archived)
            self.assertTrue(archived['invoice'].startswith(b'%PDF-'))
            import hashlib
            self.assertEqual(hashlib.sha256(archived['invoice']).hexdigest(), archived['invoice_hash'])
        with patch('documents.render', side_effect=AssertionError('Do not regenerate an archived PDF')):
            response = self.client.get('/invoices/'+number+'/documents/invoice', headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'application/pdf')
        self.assertEqual(response.data, archived['invoice'])
        self.assertIn(number+'.pdf', response.headers['Content-Disposition'])

    def test_stale_draft_blocked(self):
        self.prepare()
        self.assertEqual(
            self.issue(dict(self.draft,customer='Oude klant')).status_code,
            409
        )

        with server.db() as c:
            self.assertEqual(
                c.execute('SELECT count(*) FROM invoices').fetchone()[0],
                0
            )

    def test_issued_draft_restore_blocked(self):
        self.prepare()
        self.assertEqual(self.issue().status_code,201)

        r=self.client.post(
            f'/invoices/drafts/{self.ident}/restore',
            headers=self.headers,
            json={'expected_archived':1}
        )
        self.assertEqual(r.status_code,409)

    def test_changed_issue_amount_blocked(self):
        self.prepare()

        data=dict(
            self.draft,
            draft_id=self.ident,
            expected_draft=self.draft,
            lines=[{'description':'Montage','amount':999}]
        )

        r=self.client.post(
            '/invoices/manual',
            headers=self.headers,
            json=data
        )

        self.assertEqual(r.status_code,409)

        with server.db() as c:
            self.assertEqual(
                c.execute(
                    'SELECT count(*) FROM invoices'
                ).fetchone()[0],
                0
            )

    def test_manual_issue_without_draft_blocked(self):
        self.prepare()

        r=self.client.post(
            '/invoices/manual',
            headers=self.headers,
            json=self.draft
        )

        self.assertEqual(r.status_code,409)

        with server.db() as c:
            self.assertEqual(
                c.execute(
                    'SELECT count(*) FROM invoices'
                ).fetchone()[0],0
            )

    def test_document_failure_rolls_back_invoice(self):
        self.prepare()

        with patch(
            'documents.archive',
            side_effect=RuntimeError('Test document failure')
        ):
            response = self.issue()
            self.assertEqual(response.status_code,409)
            self.assertIn('Factuur-PDF',response.json['error'])

        with server.db() as c:
            self.assertEqual(
                c.execute(
                    'SELECT count(*) FROM invoices'
                ).fetchone()[0],0
            )

            row=c.execute(
                'SELECT archived,issued_number FROM invoice_drafts WHERE id=?',
                (self.ident,)
            ).fetchone()

            self.assertEqual(row['archived'],0)
            self.assertIsNone(row['issued_number'])

        self.assertEqual(self.issue().status_code,201)
