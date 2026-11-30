import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
import sentinel as s

NOW=dt.datetime(2026,11,30,12,6,tzinfo=s.UTC)

def record(id=10, date='2026-11-30T08:30:00Z', conclusion='success', **kw):
    return dict(id=id,name=s.NAME,head_branch='main',event='schedule',path=s.WORKFLOW,
                created_at=date,run_started_at=date,status='completed',conclusion=conclusion)|kw

def jobs(bad=None):
    return {'jobs':[{'name':f'offline ({v})','conclusion':'success',
                     'steps':[{'name':step,'conclusion':'failure' if step==bad else 'success'} for step in s.STEPS]} for v in ('3.11','3.13')]}

class Fake:
    def __init__(self, runs=None, bad=None): self.runs=runs or [record()]+[record(i,date=f'2026-11-{d}T08:30:00Z') for i,d in enumerate(range(29,25,-1),11)];self.bad=bad;self.calls=[]
    def get(self,url):
        self.calls.append(url)
        if '/actions/workflows/' in url: raise s.AuditError('HTTP 400')
        if '/actions/runs?' in url: return {'workflow_runs':self.runs}
        if '/jobs?' in url: return jobs(self.bad)
        raise s.AuditError('unavailable')

class TestSentinel(unittest.TestCase):
    def test_fallback(self):
        c=Fake(); self.assertEqual(s.collect_runs(c)[0]['id'],10);self.assertEqual(len(c.calls),2)
    def test_wrong_branch_and_manual_ignored(self):
        self.assertEqual([x['id'] for x in s.select_runs([record(),record(2,head_branch='dev'),record(3,event='workflow_dispatch'),record(4,path='other.yml')])],[10])
    def test_healthy_ci(self):
        r=s.Report(NOW);s.audit_runs(Fake(),r,NOW,120);self.assertEqual(r.status(),'normal');self.assertEqual(len(r.data['jobs']),2)
    def test_late_previous(self):
        r=s.Report(NOW);s.audit_runs(Fake([record(date='2026-11-29T16:59:43Z')]),r,NOW,120)
        self.assertEqual(r.status(),'alerta');self.assertEqual(len(r.data['findings']),3)
    def test_job_conclusion_missing(self):
        class Missing(Fake):
            def get(self,url):
                if '/jobs?' in url:
                    data=jobs();data['jobs'][0]['conclusion']=None;return data
                return super().get(url)
        r=s.Report(NOW);s.audit_runs(Missing(),r,NOW,120);self.assertEqual(r.status(),'parcial')
    def test_failed_dependency(self):
        r=s.Report(NOW);s.audit_runs(Fake(bad=s.STEPS[0]),r,NOW,120);self.assertEqual(r.status(),'alerta')
    def test_failed_run(self):
        r=s.Report(NOW);s.audit_runs(Fake([record(conclusion='failure')]),r,NOW,120);self.assertEqual(r.status(),'alerta')
    def test_no_access_never_normal(self):
        class Denied:
            def get(self,url):raise s.AuditError('HTTP 403')
        r=s.run(Denied(),NOW);self.assertEqual(r['status'],'parcial');self.assertFalse(r['inference_executed']);self.assertFalse(r['remote_writes'])
    def test_model_changed_not_claimed_critical(self):
        class Model:
            def get(self,url):return {'discussions':[]} if url.endswith('/discussions') else {'sha':'new','lastModified':'2026-11-30'}
        r=s.Report(NOW);s.audit_model(Model(),r,s.MODELS[0],{'models':{s.MODELS[0]:{'sha':'old'}}});self.assertEqual(r.status(),'alerta');self.assertIn('não determinada',r.data['findings'][0]['detail'])
    def test_model_baseline_missing(self):
        class Model:
            def get(self,url):return {'discussions':[]} if url.endswith('/discussions') else {'sha':'new','lastModified':'2026-11-30'}
        r=s.Report(NOW);s.audit_model(Model(),r,s.MODELS[0],{});self.assertEqual(r.status(),'parcial')
    def test_plugin_mismatch(self):
        with tempfile.TemporaryDirectory() as p:
            p=Path(p);(p/'plugin.json').write_text('{"version":"1.1.0"}');(p/'README.md').write_text('# SkillOS 1.0.0');(p/'skills/cria-multi-ai').mkdir(parents=True);(p/'skills/cria-multi-ai/SKILL.md').write_text('ringuemkt-rgb/.agents SQLite FTS5 retrieval_only CRIA_ENABLE_HF_INFERENCE GitHub Actions')
            r=s.Report(NOW);s.audit_plugin(r,p);self.assertEqual(r.status(),'alerta')
    def test_forbidden_network(self):
        c=s.Client('secret');
        for u in ('https://example.com','https://huggingface.co/api/jobs','http://api.github.com','https://api.github.com.evil.com','https://api.github.com/user','https://huggingface.co/api/models/other/model'):
            with self.assertRaises(s.AuditError):c.get(u)
    def test_token_not_sent_to_hf(self):
        c=s.Client('secret')
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,n):return b'{}'
        with patch.object(c.opener,'open',return_value=Response()) as mock:
            c.get('https://huggingface.co/api/models/Qwen/Qwen3.5-4B'); req=mock.call_args.args[0];self.assertIsNone(req.get_header('Authorization'));self.assertEqual(req.get_method(),'GET')
    def test_redirect_refused(self):
        with self.assertRaises(s.AuditError):s.NoRedirect().redirect_request(None,None,None,None,None,'https://example.com')
    def test_private_alerts_inaccessible(self):
        class Security:
            def get(self,url):
                if '/contents/' in url:return {'encoding':'base64','content':'Y3J5cHRvZ3JhcGh5PT00Ni4wLjQK'}
                if '/advisories?' in url:return []
                raise s.AuditError('HTTP 403')
        r=s.Report(NOW);s.audit_security(Security(),r);self.assertEqual(r.status(),'parcial');self.assertEqual(len(r.data['findings']),2)
    def test_security_advisory(self):
        class Security:
            def get(self,url):
                if '/contents/' in url:return {'encoding':'base64','content':'Y3J5cHRvZ3JhcGh5PT00Ni4wLjQK'}
                if '/advisories?' in url:return [{'ghsa_id':'GHSA-example','severity':'high'}]
                return []
        r=s.Report(NOW);s.audit_security(Security(),r);self.assertEqual(r.status(),'alerta')

if __name__=='__main__':unittest.main()
