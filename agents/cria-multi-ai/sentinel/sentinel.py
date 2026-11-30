#!/usr/bin/env python3
"""CRIA Sentinel: auditoria GET-only, sem inferência, sem alteração remota."""
import argparse
import base64
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

REPO = 'ringuemkt-rgb/.agents'
API = 'https://api.github.com'
ROOT = f'{API}/repos/{REPO}'
WEB = f'https://github.com/{REPO}'
WORKFLOW = '.github/workflows/cria-multi-ai.yml'
NAME = 'CRIA Multi-AI offline CI'
MODULE = 'agents/cria-multi-ai'
MODELS = ('Qwen/Qwen3.5-4B', 'BAAI/bge-m3')
STEPS = ('Install pinned offline test dependency', 'Unit tests (no remote inference)',
         'Health check (no remote inference)', 'Check health status')
UTC = dt.timezone.utc
OK = 'CRIA Multi-AI: verificações sem falhas detectadas'

class AuditError(Exception): pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise AuditError('redirecionamento recusado')

class Client:
    def __init__(self, token=None):
        self.token = token
        self.opener = build_opener(NoRedirect())
    def get(self, url):
        parts = urlsplit(url)
        if parts.scheme != 'https' or parts.netloc not in ('api.github.com', 'huggingface.co'):
            raise AuditError('destino fora da lista autorizada')
        if parts.netloc == 'huggingface.co' and parts.path not in {f'/api/models/{m}{suffix}' for m in MODELS for suffix in ('', '/discussions')}:
            raise AuditError('endpoint Hugging Face não permitido')
        if parts.netloc == 'api.github.com' and not (parts.path.startswith(f'/repos/{REPO}/') or parts.path == '/advisories'):
            raise AuditError('endpoint GitHub não permitido')
        headers = {'User-Agent': 'CRIA-Sentinel/0.2', 'Accept': 'application/json'}
        if parts.netloc == 'api.github.com':
            headers.update({'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'})
            if self.token: headers['Authorization'] = 'Bearer ' + self.token
        try:
            with self.opener.open(Request(url, headers=headers, method='GET'), timeout=12) as response:
                data = response.read(8_000_001)
                if len(data) > 8_000_000: raise AuditError('resposta excede limite')
            return json.loads(data)
        except HTTPError as e: raise AuditError(f'HTTP {e.code}') from None
        except (URLError, TimeoutError, ValueError, OSError) as e:
            raise AuditError(type(e).__name__) from None

def utc(value):
    d = dt.datetime.fromisoformat(value.replace('Z','+00:00'))
    if d.tzinfo is None: raise ValueError('timestamp sem fuso')
    return d.astimezone(UTC)

def query(url, **params): return url + '?' + urlencode(params)

def content(client, path):
    d = client.get(query(f'{ROOT}/contents/{path}', ref='main'))
    if d.get('encoding') != 'base64': raise AuditError('arquivo sem base64')
    return base64.b64decode(d['content']).decode('utf-8')

def select_runs(items):
    return sorted([r for r in items if r.get('name') == NAME and r.get('head_branch') == 'main'
                   and r.get('event') == 'schedule' and r.get('path','').split('@')[0] == WORKFLOW],
                  key=lambda r: utc(r['created_at']), reverse=True)

def collect_runs(client):
    # Endpoint geral é alternativa quando o endpoint filtrado é recusado.
    for base in (f'{ROOT}/actions/workflows/cria-multi-ai.yml/runs', f'{ROOT}/actions/runs'):
        try:
            found = {}
            for page in range(1,4):
                data = client.get(query(base, branch='main', event='schedule', per_page=50, page=page))
                items = data['workflow_runs']
                for r in select_runs(items): found[r['id']] = r
                if len(found) >= 5 or len(items) < 50: break
            if found: return select_runs(found.values())[:5]
        except (AuditError, KeyError, TypeError, ValueError): continue
    # Alguns conectores aceitam apenas o endpoint geral sem query string.
    try:
        found = select_runs(client.get(f'{ROOT}/actions/runs')['workflow_runs'])
        if found: return found[:5]
    except (AuditError, KeyError, TypeError, ValueError): pass
    raise AuditError('histórico indisponível ou sem execuções correspondentes')

class Report:
    def __init__(self, now):
        self.data = {'schema':1,'at':now.isoformat(),'findings':[], 'runs':[], 'models':{},
                     'inference_executed':False,'remote_writes':False}
    def add(self, level, check, detail, link, action=''):
        self.data['findings'].append(dict(level=level,check=check,detail=detail,link=link,action=action))
    def status(self):
        levels = {x['level'] for x in self.data['findings']}
        return 'alerta' if 'alerta' in levels else 'parcial' if 'parcial' in levels else 'normal'

def audit_runs(client, report, now, grace):
    runs = collect_runs(client)
    latest = runs[0]
    if len(runs)<5: report.add('parcial','CI','Menos de cinco execuções recuperadas',f'{WEB}/actions','Verificar cobertura do histórico.')
    for r in runs:
        started = utc(r.get('run_started_at') or r['created_at'])
        expected = started.replace(hour=8,minute=23,second=0,microsecond=0)
        # Início antes do cron do dia é ambíguo; não atribuir automaticamente ao dia anterior.
        delay = (started-expected).total_seconds()/60 if started >= expected else None
        report.data['runs'].append(dict(id=r['id'],started=started.isoformat(),status=r.get('status'),
                                       conclusion=r.get('conclusion'),approx_delay_minutes=delay))
        link=f'{WEB}/actions/runs/{r["id"]}'
        if r.get('status') == 'completed' and r.get('conclusion') != 'success':
            report.add('alerta','CI',f'Run {r["id"]}: {r.get("conclusion")}',link,'Examinar jobs e corrigir a causa em branch.')
        elif r.get('status') != 'completed': report.add('parcial','CI','Execução ainda não concluída',link)
        if delay is None: report.add('parcial','cron','Atribuição da data agendada ambígua',link)
        elif delay > grace: report.add('alerta','cron',f'Atraso estimado de {delay:.0f} min em {started.date()}',link,'Investigar fila do GitHub; não disparar automaticamente.')
    deadline=now.replace(hour=8,minute=23,second=0,microsecond=0)+dt.timedelta(minutes=grace)
    if now >= deadline and not any(utc(r['created_at']).date()==now.date() for r in runs):
        report.add('alerta','cron','Nenhuma execução criada hoje após a tolerância',f'{WEB}/actions','Consultar novamente; avaliar atraso ou omissão do cron.')
    elif not any(utc(r['created_at']).date()==now.date() for r in runs) and now >= now.replace(hour=8,minute=23,second=0,microsecond=0):
        report.add('parcial','cron','Execução de hoje ainda não observada, dentro da tolerância',f'{WEB}/actions')
    jobs=client.get(query(f'{ROOT}/actions/runs/{latest["id"]}/jobs',per_page=100))
    link=f'{WEB}/actions/runs/{latest["id"]}'
    items=jobs['jobs']
    for version in ('3.11','3.13'):
        matches=[j for j in items if re.search(r'\('+re.escape(version)+r'\)',j.get('name',''))]
        if len(matches)!=1: report.add('parcial','jobs',f'Matriz {version} não comprovada',link); continue
        j=matches[0]; status={s['name']:s.get('conclusion') for s in j.get('steps',[])}
        report.data.setdefault('jobs',{})[version]={'conclusion':j.get('conclusion'),'steps':{s:status.get(s) for s in STEPS}}
        for s in STEPS:
            c=status.get(s)
            if c=='success': continue
            level='alerta' if c in ('failure','cancelled','timed_out') else 'parcial'
            report.add(level,'jobs',f'{version}: {s}: {c or "não observado"}',link,'Consultar logs do passo; não reexecutar sem aprovação.')
        if j.get('conclusion') is None: report.add('parcial','jobs',f'{version}: conclusão do job não observada',link)
        elif j.get('conclusion') != 'success': report.add('alerta','jobs',f'{version}: {j.get("conclusion")}',link)

def audit_config(client, report):
    w=content(client,WORKFLOW)
    checks=[r"cron:\s*['\"]23 8 \* \* \*['\"]",r'(?m)^permissions:\s*\n\s+contents: read\s*$',r"python-version:\s*\['3\.11', '3\.13'\]",r'python -m unittest discover',r'python -m cria_multi_ai health']
    if not all(re.search(pattern,w) for pattern in checks):
        report.add('alerta','workflow','Contrato textual esperado não encontrado',f'{WEB}/blob/main/{WORKFLOW}','Revisar YAML e política; não alterar automaticamente.')
    if re.search(r'(?im)^\s*(?:[\w-]+:\s*write\b|CRIA_ENABLE_HF_INFERENCE:\s*[\'"]?YES\b)',w):
        report.add('alerta','workflow','Permissão de escrita ou inferência remota observada',f'{WEB}/blob/main/{WORKFLOW}','Inspecionar permissões e variáveis.')
    report.data['workflow_contract']='checagem textual, não análise semântica de YAML'

def audit_security(client, report):
    req=content(client,f'{MODULE}/requirements-cloud.txt')
    for line in req.splitlines():
        line=line.strip()
        if not line or line.startswith('#'): continue
        m=re.fullmatch(r'([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!-]+)',line)
        if not m: report.add('parcial','dependências','Entrada não suportada na lista de requisitos',f'{WEB}/blob/main/{MODULE}/requirements-cloud.txt'); continue
        pkg,ver=m.groups()
        advisories=client.get(query(f'{API}/advisories',ecosystem='pip',affects=f'{pkg}@{ver}',per_page=100))
        if not isinstance(advisories,list): raise AuditError('formato de avisos inesperado')
        for a in advisories:
            if not a.get('withdrawn_at'):
                report.add('alerta','dependências',f'{pkg}=={ver}: {a.get("ghsa_id")} ({a.get("severity")})',a.get('html_url') or 'https://github.com/advisories','Validar aplicabilidade e versão corrigida; testar atualização.')
        if len(advisories)>=100: report.add('parcial','dependências','Limite de avisos alcançado','https://github.com/advisories')
    for suffix,label in [('dependabot/alerts','Dependabot'),('code-scanning/alerts','Code Scanning')]:
        try:
            alerts=client.get(query(f'{ROOT}/{suffix}',state='open',per_page=100))
            if not isinstance(alerts,list): raise AuditError('formato inesperado')
            for a in alerts:
                report.add('alerta',label,f'Alerta aberto #{a.get("number","?")}',a.get('html_url') or f'{WEB}/security','Revisar aplicabilidade e prioridade.')
            if len(alerts)>=100: report.add('parcial',label,'Limite de resultados alcançado',f'{WEB}/security')
        except AuditError as e: report.add('parcial',label,str(e),f'{WEB}/security','Consultar com acesso de leitura autorizado; não ampliar permissões automaticamente.')
    report.data['security_scope']='Dependências diretas fixadas e alertas acessíveis; não cobre transitivas ou vulnerabilidades desconhecidas.'

def audit_model(client, report, model, baseline):
    url=f'https://huggingface.co/api/models/{model}'
    info=client.get(url)
    if not info.get('sha') or not info.get('lastModified'): raise AuditError('metadados incompletos')
    current={'sha':info['sha'],'lastModified':info['lastModified']}
    report.data['models'][model]=current
    old=baseline.get('models',{}).get(model,{})
    if not isinstance(old,dict): raise AuditError('linha de base inválida')
    if not old.get('sha'): report.add('parcial','modelos',f'{model}: primeira linha de base',f'https://huggingface.co/{model}','Guardar JSON para comparação futura.')
    elif old['sha']!=current['sha']: report.add('alerta','modelos',f'{model}: revisão mudou; criticidade não determinada',f'https://huggingface.co/{model}/commits/main','Revisar commits e documentação antes de atualizar pesos.')
    discussions=client.get(url+'/discussions')
    entries=discussions.get('discussions')
    if not isinstance(entries,list): raise AuditError('discussões indisponíveis')
    for d in entries:
        title=d.get('title','')
        if re.search(r'\b(CVE[- ]\d+|vulnerabilit\w*|security|malware|critical|RCE)\b',title,re.I):
            report.add('alerta','modelos',f'{model}: discussão merece revisão (não comprova falha)',f'https://huggingface.co/{model}/discussions/{d.get("num", "")}','Validar o relato e seu impacto.')
    report.data['models'][model]['discussions_screened']=len(entries)

def audit_plugin(report, folder, verified=False):
    if folder is None: raise AuditError('release privada não fornecida; consulta do plugin requer conector autorizado')
    manifest=json.loads((folder/'plugin.json').read_text(encoding='utf-8'))
    readme=(folder/'README.md').read_text(encoding='utf-8')
    skill=(folder/'skills/cria-multi-ai/SKILL.md').read_text(encoding='utf-8')
    version=manifest['version']; count=len(list((folder/'skills').glob('*/SKILL.md')))
    report.data['plugin']={'version':version,'skills':count,'source':'export local; correspondência à release ativa declarada pelo operador' if verified else 'export local; atualidade não certificada'}
    if version not in readme.splitlines()[0] or (count==9 and re.search(r'\boito skills\b',readme,re.I)):
        report.add('alerta','plugin','README divergente do manifesto ou inventário','CRIA SkillOS: README.md','Atualizar cabeçalho e inventário após aprovação.')
    for term in ('ringuemkt-rgb/.agents','SQLite FTS5','retrieval_only','CRIA_ENABLE_HF_INFERENCE','GitHub Actions'):
        if term not in skill: report.add('alerta','plugin',f'Contrato textual ausente: {term}','CRIA SkillOS: skills/cria-multi-ai/SKILL.md','Revisar alinhamento com o README oficial.')
    if not verified: report.add('parcial','plugin','Export local não comprova que corresponde à release privada ativa','CRIA SkillOS','Conferir release ativa no conector antes de certificar.')

def run(client, now, grace=120, baseline=None, plugin=None, plugin_verified=False):
    report=Report(now)
    checks=[('workflow',lambda:audit_config(client,report),f'{WEB}/blob/main/{WORKFLOW}'),
            ('CI',lambda:audit_runs(client,report,now,grace),f'{WEB}/actions'),
            ('segurança',lambda:audit_security(client,report),f'{WEB}/security'),
            ('plugin',lambda:audit_plugin(report,plugin,plugin_verified),'CRIA SkillOS')]
    checks += [(m,lambda m=m:audit_model(client,report,m,baseline or {}),f'https://huggingface.co/{m}') for m in MODELS]
    for name,fn,link in checks:
        try: fn()
        except (AuditError, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            report.add('parcial',name,str(e) if isinstance(e,AuditError) else type(e).__name__,link,'Restabelecer a leitura e repetir a verificação.')
    report.data['status']=report.status()
    return report.data

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--json',action='store_true',help='Emitir JSON no stdout; nenhum arquivo criado pelo programa')
    p.add_argument('--baseline',type=Path,help='Relatório JSON anterior, opcional')
    p.add_argument('--plugin-dir',type=Path,help='Export local da release privada, opcional')
    p.add_argument('--plugin-release-verified',action='store_true',help='Declaração do operador de que conferiu a release ativa e o export hoje')
    p.add_argument('--grace-minutes',type=int,default=120)
    p.add_argument('--github-auth',action='store_true',help='Usar GH_TOKEN somente em api.github.com')
    args=p.parse_args()
    if not 0<=args.grace_minutes<=1440: p.error('tolerância deve ficar entre 0 e 1440 minutos')
    if args.plugin_release_verified and not args.plugin_dir: p.error('informe --plugin-dir')
    if args.github_auth and not os.environ.get('GH_TOKEN'): p.error('GH_TOKEN não fornecido')
    try:
        baseline=json.loads(args.baseline.read_text(encoding='utf-8')) if args.baseline else {}
        if not isinstance(baseline,dict) or not isinstance(baseline.get('models',{}),dict): raise ValueError('estrutura inválida')
    except (OSError, ValueError): p.error('linha de base ilegível ou inválida')
    result=run(Client(os.environ.get('GH_TOKEN') if args.github_auth else None),dt.datetime.now(UTC),args.grace_minutes,baseline,args.plugin_dir,args.plugin_release_verified)
    if args.json: print(json.dumps(result,ensure_ascii=False,indent=2))
    elif result['status']=='normal': print(OK)
    else:
        print(f'CRIA Multi-AI: {result["status"]}')
        for f in result['findings']: print(f'- [{f["level"]}] {f["check"]}: {f["detail"]} | {f["link"]} | {f["action"]}')
        print('CI offline não comprova inferência real. Nenhuma escrita remota ou inferência executada.')
    return {'normal':0,'alerta':1,'parcial':2}[result['status']]

if __name__=='__main__': sys.exit(main())
