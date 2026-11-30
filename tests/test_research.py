"""Research Engine tests. Network/model behavior is tested with explicit provider doubles."""
import json,time
import pytest
from test_app import c,A,B
from nexora import core
from nexora.research import security,service
from nexora.research.evidence import evidence_for_claim,build_report
from nexora.research.providers import SearchResult

def test_ssrf_policy_blocks_local_targets():
    for u in ('http://127.0.0.1/','http://localhost/','http://169.254.169.254/latest/meta-data/','file:///etc/passwd','http://user:pw@example.com/'):
        with pytest.raises(security.UnsafeURL): security.validate_url(u)

def test_evidence_is_source_id_bound_and_unsupported_flagged():
    sources=[{'id':17,'text':'The annual report says the project served 120 schools in 2025. This figure is audited.'}]
    ev=evidence_for_claim('The project served 120 schools in 2025.',sources)
    assert ev and ev[0]['source_id']==17
    report=build_report('How many schools?',{'provider':'stub','queries':['q']},sources,'The project served 120 schools in 2025. A new moon base opened in 2030 with 900 staff.')
    assert report['findings'][0]['label']=='direct_evidence' and report['findings'][0]['evidence'][0]['source_id']==17
    assert report['findings'][1]['label']=='unsupported'

def test_research_auth_and_user_scoping():
    assert c.get('/api/research',headers=A).status_code==200
    assert c.get('/api/research',headers=B).status_code==200
    assert c.post('/api/research',headers=A,json={'question':'  '}).status_code==422
    assert c.get('/api/research/providers',headers=A).json()['providers'][0]['id']=='duckduckgo-html'

def test_research_worker_persists_provenance_and_exports(monkeypatch):
    class Provider:
        def search(self,q,limit=8):return [SearchResult('Official report','https://example.com/report','Annual report says 120 schools in 2025.','2025-01-01','stub')]
    monkeypatch.setattr(service,'get_provider',lambda name:Provider())
    monkeypatch.setattr(service,'validate_url',lambda url:url)
    monkeypatch.setattr(service,'fetch_page',lambda url:{'url':url,'title':'Official report','text':'The programme served 120 schools in 2025 according to the audited annual report. This report explains the programme.','content_hash':'abc','content_type':'text/html','status_code':200})
    monkeypatch.setattr(service.gateway,'generate',lambda *a,**k:{'text':'The programme served 120 schools in 2025. [S999] [fake](https://fake.example/citation) https://fake.example/raw','provider':'ollama','model':'test-model'})
    p=c.post('/api/research',headers=A,json={'question':'How many schools did the programme serve?','provider':'duckduckgo-html'})
    assert p.status_code==200,p.text; pid=p.json()['id']; deadline=time.time()+5
    while time.time()<deadline:
        p=c.get(f'/api/research/{pid}',headers=A).json()
        if p['status'] in ('completed','completed_with_limits','failed'):break
        time.sleep(.03)
    assert p['status']=='completed',p.get('error')
    assert p['sources'] and p['sources'][0]['url']=='https://example.com/report'
    assert p['report']['findings'][0]['label']=='direct_evidence'
    assert p['report']['findings'][0]['evidence'][0]['source_url']=='https://example.com/report'
    assert p['report']['sources'][0]['retrieved_full_text'] is True
    assert '[S999]' not in p['report']['summary'] and 'fake.example' not in p['report']['summary']
    assert c.get(f'/api/research/{pid}',headers=B).status_code==404
    assert c.get(f'/api/research/{pid}/export.md',headers=A).status_code==200
    assert c.get(f'/api/research/{pid}/export.pdf',headers=A).status_code in (200,503)
    assert c.get(f'/api/research/{pid}/events',headers=A).json()['events']

def test_research_provider_validation_and_followup_ownership():
    assert c.post('/api/research',headers=A,json={'question':'test','provider':'made-up'}).status_code==422
    assert c.post('/api/research/999999/follow-up',headers=A,json={'question':'follow-up'}).status_code==404

def test_research_startup_recovery_resubmits_persisted_jobs(monkeypatch):
    uid=c.get('/api/auth/me',headers=A).json()['id']
    pid=core.run('INSERT INTO research_projects(user_id,question,status,provider,plan,created,updated) VALUES(?,?,?,?,?,?,?)',(uid,'recover me','running','duckduckgo-html',json.dumps({'provider':'duckduckgo-html','queries':['recover me']}),core.now(),core.now()))
    class Pool:
        def __init__(self):self.calls=[]
        def submit(self,*args):self.calls.append(args)
    core.run("UPDATE research_projects SET status='failed' WHERE status='running' AND id<>?",(pid,))   # other modules may leave running rows in a shared database
    pool=Pool();monkeypatch.setattr(service,'_POOL',pool)
    assert service.recover_projects()==1 and len(pool.calls)==1
    assert core.rows('SELECT status,lease_until FROM research_projects WHERE id=?',(pid,))[0]['status']=='running' and core.rows('SELECT lease_until FROM research_projects WHERE id=?',(pid,))[0]['lease_until'] is None

def test_static_research_workspace_route():
    r=c.get('/research')
    assert r.status_code==200 and 'NEXORA Research Engine' in r.text and "'/research'" in r.text

def test_static_research_workspace_route():
    r=c.get('/research')
    assert r.status_code==200 and 'NEXORA Research Engine' in r.text and "'/research'" in r.text

def test_duckduckgo_html_parser_keeps_actual_result_url():
    from nexora.research.providers import _DDGParser
    parser=_DDGParser();parser.feed('<a class="result__a" href="https://example.org/report">Example report</a>')
    assert parser.items==[{'title':'Example report','url':'https://example.org/report','snippet':''}]

def test_follow_up_endpoint_links_to_parent_project(monkeypatch):
    uid=c.get('/api/auth/me',headers=A).json()['id']
    parent=core.run('INSERT INTO research_projects(user_id,question,status,provider,plan,created,updated) VALUES(?,?,?,?,?,?,?)',(uid,'parent','completed','duckduckgo-html','{}',core.now(),core.now()))
    class Pool:
        def submit(self,*args): return None
    monkeypatch.setattr(service,'_POOL',Pool())
    r=c.post(f'/api/research/{parent}/follow-up',headers=A,json={'question':'compare the limitations','provider':'duckduckgo-html'})
    assert r.status_code==200,r.text
    plan=json.loads(core.rows('SELECT plan FROM research_projects WHERE id=?',(r.json()['id'],))[0]['plan'])
    assert plan['parent_project_id']==parent

def _dns_answer(ip):
    import socket
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 443))]

def test_dns_policy_rejects_mixed_public_and_private_answers():
    import socket
    def mixed(host, port, type):
        return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('93.184.216.34',port)),(socket.AF_INET,socket.SOCK_STREAM,6,'',('10.0.0.8',port))]
    with pytest.raises(security.UnsafeURL):
        security.resolve_public_target('https://mixed.example/',resolver=mixed)

def test_dns_policy_accepts_public_and_returns_pinned_addresses():
    target=security.resolve_public_target('https://public.example/path?q=1#fragment',resolver=lambda h,p,type:_dns_answer('93.184.216.34'))
    assert target.addresses==('93.184.216.34',)
    assert target.path=='/path?q=1' and target.url=='https://public.example/path?q=1'

def test_url_policy_rejects_unsafe_schemes_ports_and_ipv4_mapped_private():
    for url in ('javascript:alert(1)','data:text/html,hi','https://example.com:8443/','http://[::ffff:127.0.0.1]/','http://a.local/','http://bad host/'):
        with pytest.raises(security.UnsafeURL): security.resolve_public_target(url,resolver=lambda *a,**k:_dns_answer('93.184.216.34'))

def test_retrieval_pins_validated_address_and_revalidates_each_redirect(monkeypatch):
    from nexora.research import retrieval
    targets=[]
    def resolve(url):
        targets.append(url)
        return security.ResolvedTarget(url,'https','example.com',443,'/',('93.184.216.34',))
    calls=[]
    def request(target,ip,timeout,max_bytes):
        calls.append((target.url,ip))
        if len(calls)==1:return 302,'https://example.com/final','',b'',None
        return 200,None,'text/plain',b'A full verified source text is available from the page.',None
    monkeypatch.setattr(retrieval,'resolve_public_target',resolve)
    monkeypatch.setattr(retrieval,'_request',request)
    result=retrieval.fetch_page('https://example.com/start')
    assert len(targets)==2 and calls==[('https://example.com/start','93.184.216.34'),('https://example.com/final','93.184.216.34')]
    assert result['text'].startswith('A full verified source')

def test_evidence_never_uses_search_snippets_and_requires_numeric_agreement():
    from nexora.research.evidence import classify_claim
    sources=[{'id':1,'snippet':'The programme served 120 schools in 2025.'},{'id':2,'text':'The programme served 120 schools in 2025 according to the annual report. The figures were reviewed by auditors.'}]
    label,ev=classify_claim('The programme served 120 schools in 2025.',sources)
    assert label=='direct_evidence' and ev and {x['source_id'] for x in ev}=={2}
    label,ev=classify_claim('The programme served 900 schools in 2025.',sources)
    assert label!='direct_evidence' and not ev

def test_conflict_detector_requires_shared_subject_terms():
    from nexora.research.evidence import compare_sources
    sources=[{'id':1,'text':'The programme served 120 schools in 2025 according to annual report.'},{'id':2,'text':'The programme served 180 schools in 2025 according to annual report.'},{'id':3,'text':'The weather reached 35 degrees in July 2025.'}]
    conflicts=compare_sources(sources)
    assert conflicts and conflicts[0]['source_ids']==[1,2]
    assert all(3 not in x['source_ids'] for x in conflicts)

def test_duplicate_active_research_requests_reuse_existing_job(monkeypatch):
    uid=c.get('/api/auth/me',headers=A).json()['id']
    class Pool:
        def submit(self,*args): return None
    monkeypatch.setattr(service,'_POOL',Pool())
    one=service.create(uid,'dedupe this question','duckduckgo-html')
    two=service.create(uid,'dedupe this question','duckduckgo-html')
    assert one['id']==two['id']

def test_cancel_flag_is_persisted_for_other_worker_process():
    uid=c.get('/api/auth/me',headers=A).json()['id']
    pid=core.run('INSERT INTO research_projects(user_id,question,status,provider,plan,created,updated) VALUES(?,?,?,?,?,?,?)',(uid,'cancel persistence','queued','duckduckgo-html','{}',core.now(),core.now()))
    result=service.cancel(pid,uid)
    row=core.rows('SELECT cancel_requested FROM research_projects WHERE id=?',(pid,))[0]
    assert result['status']=='cancel_requested' and row['cancel_requested'] in (1,True)

def test_socket_connection_uses_pinned_ip_not_hostname(monkeypatch):
    import socket
    from nexora.research.retrieval import _PinnedHTTPConnection
    seen=[]
    class FakeSocket:
        def close(self): pass
    def connect(address,timeout,source_address):
        seen.append(address)
        return FakeSocket()
    monkeypatch.setattr(socket,'create_connection',connect)
    c=_PinnedHTTPConnection('rebind.example',80,'93.184.216.34',3)
    c.connect()
    assert seen==[('93.184.216.34',80)]
    c.close()

def test_redirect_to_private_destination_is_rejected(monkeypatch):
    from nexora.research import retrieval
    seen=[]
    def resolve(url):
        seen.append(url)
        if len(seen)>1: raise security.UnsafeURL('private destination blocked')
        return security.ResolvedTarget(url,'https','public.example',443,'/',('93.184.216.34',))
    monkeypatch.setattr(retrieval,'resolve_public_target',resolve)
    monkeypatch.setattr(retrieval,'_request',lambda *a:(302,'http://127.0.0.1/admin','',b'',None))
    with pytest.raises(security.UnsafeURL):retrieval.fetch_page('https://public.example/')
    assert len(seen)==2

def test_worker_lease_claim_is_atomic_and_expirable():
    uid=c.get('/api/auth/me',headers=A).json()['id']
    pid=core.run('INSERT INTO research_projects(user_id,question,status,provider,plan,created,updated) VALUES(?,?,?,?,?,?,?)',(uid,'lease claim','queued','duckduckgo-html','{}',core.now(),core.now()))
    assert service._claim(pid) is True
    assert service._claim(pid) is False
    core.run('UPDATE research_projects SET lease_until=? WHERE id=?',('2000-01-01 00:00:00',pid))
    assert service._claim(pid) is True

def test_retry_endpoint_only_allows_terminal_research(monkeypatch):
    uid=c.get('/api/auth/me',headers=A).json()['id']
    pid=core.run('INSERT INTO research_projects(user_id,question,status,provider,plan,created,updated) VALUES(?,?,?,?,?,?,?)',(uid,'retry api','failed','duckduckgo-html','{}',core.now(),core.now()))
    class Pool:
        def submit(self,*args):return None
    monkeypatch.setattr(service,'_POOL',Pool())
    r=c.post(f'/api/research/{pid}/retry',headers=A)
    assert r.status_code==200 and r.json()['status']=='queued'
    assert c.post(f'/api/research/{pid}/retry',headers=A).status_code==409

def test_markdown_export_separates_full_pages_from_search_leads():
    from nexora.research.reports import markdown
    report={'title':'Test','question':'Q','methodology':{'provider':'ddg','queries':['q'],'retrieved_sources':1,'note':'Only full pages support claims.'},'findings':[],'conflicts':[],'sources':[{'id':1,'title':'Retrieved','url':'https://example.org/a','retrieved_full_text':True,'published':None,'retrieved_at':'2026-01-01','provider':'stub'},{'id':2,'title':'Search lead','url':'https://example.org/b','retrieved_full_text':False,'retrieval_error':'timeout'}],'limitations':[]}
    md=markdown(report)
    assert 'Retrieved sources (citation eligible)' in md and '[S1] [Retrieved]' in md
    assert 'Search leads (not verified full-page evidence)' in md and '[S2]' not in md

def test_pdf_export_produces_pdf_header():
    pytest.importorskip('reportlab')
    from nexora.research.reports import pdf_bytes
    data=pdf_bytes('# NEXORA report\nEvidence [S1](https://example.org/report)\nPDF smoke test')
    assert data.startswith(b'%PDF-') and b'https://example.org/report' in data

def test_retry_reuses_failed_source_record_and_refetches_it(monkeypatch):
    uid=c.get('/api/auth/me',headers=A).json()['id']
    plan={'provider':'duckduckgo-html','queries':['retry source'],'assignments':[]}
    pid=core.run('INSERT INTO research_projects(user_id,question,status,provider,plan,created,updated) VALUES(?,?,?,?,?,?,?)',(uid,'retry source','queued','duckduckgo-html',json.dumps(plan),core.now(),core.now()))
    sid=core.run('INSERT INTO research_sources(project_id,user_id,title,url,provider,published,snippet,retrieved_at,error) VALUES(?,?,?,?,?,?,?,?,?)',(pid,uid,'Broken','https://example.com/report','stub',None,'lead',core.now(),'timeout'))
    class Provider:
        def search(self,q,limit=8):return [SearchResult('Recovered report','https://example.com/report','lead','2026-01-01','stub')]
    monkeypatch.setattr(service,'get_provider',lambda name:Provider())
    monkeypatch.setattr(service,'validate_url',lambda url:url)
    monkeypatch.setattr(service,'fetch_page',lambda url:{'url':url,'title':'Recovered report','text':'The recovered report contains enough complete source text to be reviewed and cited.','content_hash':'recovered','published':'2026-01-01'})
    monkeypatch.setattr(service.gateway,'generate',lambda *a,**k:{'text':'The recovered report contains enough complete source text to be reviewed and cited.','provider':'ollama','model':'test'})
    service._run(pid,uid,'retry source','duckduckgo-html',plan)
    rows=core.rows('SELECT id,text,error FROM research_sources WHERE project_id=?',(pid,))
    assert len(rows)==1 and rows[0]['id']==sid and rows[0]['text'] and rows[0]['error'] is None

def test_claim_matcher_does_not_mark_negated_or_numeric_mismatch_as_direct_evidence():
    from nexora.research.evidence import classify_claim
    negated=[{'id':1,'text':'The programme did not serve 120 schools in 2025 according to the annual report.'}]
    numeric=[{'id':2,'text':'The programme served 120 schools in 2025 according to the annual report.'}]
    assert classify_claim('The programme served 120 schools in 2025.',negated)[0]=='unsupported'
    assert classify_claim('The programme served 900 schools in 2025.',numeric)[0]=='unsupported'

def test_conflict_detector_flags_opposing_polarity():
    from nexora.research.evidence import compare_sources
    sources=[{'id':1,'text':'The programme served 120 schools in 2025 according to annual report.'},{'id':2,'text':'The programme did not serve 120 schools in 2025 according to annual report.'}]
    result=compare_sources(sources)
    assert result and result[0]['type']=='possible_polarity_conflict'

def test_idna_host_is_canonicalized_before_dns_lookup():
    seen=[]
    target=security.resolve_public_target('https://münich.example/path',resolver=lambda host,port,type:(seen.append(host) or _dns_answer('93.184.216.34')))
    assert seen==['xn--mnich-kva.example'] and target.host=='xn--mnich-kva.example'

def test_http_retrieval_enforces_declared_and_streamed_size_limits(monkeypatch):
    from nexora.research import retrieval
    class Sock:
        def settimeout(self,value):pass
    class Response:
        status=200
        def __init__(self,declared,body):self.declared=declared;self.body=body;self.sent=False
        def getheader(self,name,default=None):return {'Content-Type':'text/plain','Content-Length':self.declared}.get(name,default)
        def read(self,size):
            if self.sent:return b''
            self.sent=True;return self.body
    class Conn:
        response=None
        def __init__(self,*a,**k):self.sock=Sock()
        def connect(self):pass
        def putrequest(self,*a,**k):pass
        def putheader(self,*a,**k):pass
        def endheaders(self):pass
        def getresponse(self):return self.response
        def close(self):pass
    target=security.ResolvedTarget('http://example.org/','http','example.org',80,'/',('93.184.216.34',))
    Conn.response=Response('2048',b'x')
    monkeypatch.setattr(retrieval,'_PinnedHTTPConnection',Conn)
    with pytest.raises(retrieval.RetrievalError,match='size limit'):retrieval._request(target,'93.184.216.34',2,1024)
    Conn.response=Response(None,b'x'*1025)
    with pytest.raises(retrieval.RetrievalError,match='size limit'):retrieval._request(target,'93.184.216.34',2,1024)

def test_http_retrieval_enforces_total_read_deadline(monkeypatch):
    from nexora.research import retrieval
    class Sock:
        def settimeout(self,value):pass
    class Response:
        status=200
        def getheader(self,name,default=None):return {'Content-Type':'text/plain'}.get(name,default)
        def read(self,size):return b''
    class Conn:
        def __init__(self,*a,**k):self.sock=Sock()
        def connect(self):pass
        def putrequest(self,*a,**k):pass
        def putheader(self,*a,**k):pass
        def endheaders(self):pass
        def getresponse(self):return Response()
        def close(self):pass
    ticks=iter([0.0,0.0,2.0])
    monkeypatch.setattr(retrieval,'_PinnedHTTPConnection',Conn)
    monkeypatch.setattr(retrieval.time,'monotonic',lambda:next(ticks))
    target=security.ResolvedTarget('http://example.org/','http','example.org',80,'/',('93.184.216.34',))
    with pytest.raises(retrieval.RetrievalError,match='total timeout'):retrieval._request(target,'93.184.216.34',1,1024)

def test_ip_policy_rejects_reserved_and_non_global_ranges():
    for address in ('10.0.0.1','127.0.0.1','169.254.1.1','192.0.2.10','224.0.0.1','::1','fe80::1','fc00::1','ff02::1','2001:db8::1'):
        with pytest.raises(security.UnsafeURL):security._public_ip(address)
