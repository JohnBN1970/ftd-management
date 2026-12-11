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

    def test_credit_preserves_original_and_creates_editable_replacement(self):
        self.prepare()
        result = self.issue()
        self.assertEqual(result.status_code, 201)
        number = result.json['number']
        original = self.client.get('/invoices/'+number+'/documents/invoice', headers=self.headers).data
        response = self.client.post('/invoices/'+number+'/credit', headers=self.headers,
                                    json={'reason':'Bedrag corrigeren','replacement':True})
        self.assertEqual(response.status_code, 201)
        credit = response.json['number']
        self.assertNotEqual(number, credit)
        self.assertIsNotNone(response.json['draft_id'])
        listing = self.client.get('/invoices', headers=self.headers).json
        self.assertEqual(listing[0]['credited_by'], credit)
        self.assertEqual(listing[1]['credit_for'], number)
        self.assertEqual(listing[1]['total_cents'], -result.json['total_cents'])
        ledger = self.client.get('/finance/ledger', headers=self.headers).json
        self.assertEqual([r['status'] for r in ledger], ['gecrediteerd','creditnota'])
        self.assertEqual(sum(r['open_cents'] for r in ledger), 0)
        self.assertEqual(sum(r['paid_cents'] for r in ledger), 0)
        self.assertEqual(sum(r['net_cents'] for r in ledger), 0)
        self.assertEqual(self.client.get('/invoices/'+number+'/documents/invoice', headers=self.headers).data, original)
        self.assertTrue(self.client.get('/invoices/'+credit+'/documents/invoice', headers=self.headers).data.startswith(b'%PDF-'))
        drafts = self.client.get('/invoices/drafts', headers=self.headers).json
        replacement = next(d for d in drafts if d['id']==response.json['draft_id'])
        self.assertIn(number, replacement['lines'][0]['description'])
        self.assertEqual(replacement['lines'][0]['amount'], '100.00')
        self.assertEqual(self.client.post('/invoices/'+number+'/credit', headers=self.headers,
                         json={'reason':'Nogmaals'}).status_code, 409)
        self.assertEqual(self.client.post('/invoices/'+credit+'/credit', headers=self.headers,
                         json={'reason':'Nogmaals'}).status_code, 409)
        # Issue the edited replacement through the normal guarded draft chain.
        edited = {k:v for k,v in replacement.items() if k not in ('id','archived','issued_number')}
        edited['lines'][0].update(amount='80.00',rate='80.00')
        self.assertEqual(self.client.post('/invoices/drafts',headers=self.headers,
                         json=dict(edited,id=replacement['id'])).status_code,200)
        issued = self.client.post('/invoices/manual',headers=self.headers,
                                  json=dict(edited,draft_id=replacement['id'],expected_draft=edited))
        self.assertEqual(issued.status_code,201)
        ledger = self.client.get('/finance/ledger',headers=self.headers).json
        self.assertEqual(sum(r['open_cents'] for r in ledger),9680)

    def test_paid_invoice_cannot_be_credited_by_simple_correction(self):
        self.prepare()
        number = self.issue().json['number']
        from datetime import date
        payment = self.client.post('/finance/payments',headers=self.headers,json={
            'number':number,'reference':'TEST-PAYMENT','day':date.today().isoformat(),
            'amount_cents':100,'account':'regular'})
        self.assertEqual(payment.status_code,200)
        response = self.client.post('/invoices/'+number+'/credit',headers=self.headers,
                                    json={'reason':'Correctie'})
        self.assertEqual(response.status_code,409)
        self.assertEqual(len(self.client.get('/invoices',headers=self.headers).json),1)

    def test_credit_document_failure_rolls_back(self):
        self.prepare()
        number = self.issue().json['number']
        with patch('documents.render',side_effect=RuntimeError('PDF failure')):
            response=self.client.post('/invoices/'+number+'/credit',headers=self.headers,
                                      json={'reason':'Test','replacement':True})
        self.assertEqual(response.status_code,409)
        with server.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM invoices').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT count(*) FROM invoice_credits').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM invoice_drafts').fetchone()[0],1)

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
