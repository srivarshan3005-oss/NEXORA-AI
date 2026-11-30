"""Orchestration contract tests. Provider-independent tests do not prove live model behavior."""
import os, tempfile, pytest
from fastapi.testclient import TestClient
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading, json
from test_app import c, A, B, Stub
from nexora import agents, core

def test_agent_catalog_dependencies_and_permissions():
    aa=agents.catalog(); assert len(aa)==12 and len({x['id'] for x in aa})==12
    ids={x['id'] for x in aa}
    for a in aa: assert set(a['deps']) <= ids and isinstance(a['tools'],list)
    assert 'sandbox_run' in next(x for x in aa if x['id']=='tester')['tools']

def test_job_user_isolation_and_controls():
    # Create a durable job while deliberately pointing to unavailable Ollama; it will fail honestly.
    j=c.post('/api/agents/jobs',headers=A,json={'task':'Test isolation','provider':'ollama'}).json(); jid=j['id']
    assert c.get(f'/api/agents/jobs/{jid}',headers=B).status_code==404
    assert c.get(f'/api/agents/jobs/{jid}/events',headers=B).status_code==404
    assert c.get('/api/agents/jobs',headers=A).status_code==200
    assert c.post(f'/api/agents/jobs/{jid}/control',headers=A,json={'action':'pause'}).status_code in (200,409)
    c.post(f'/api/agents/jobs/{jid}/control',headers=A,json={'action':'cancel'})

def test_invalid_job_action_and_input():
    assert c.post('/api/agents/jobs',headers=A,json={'task':' '}).status_code==422
    assert c.post('/api/agents/jobs/999999/control',headers=A,json={'action':'pause'}).status_code==404
    assert c.post('/api/agents/jobs/1/control',headers=A,json={'action':'delete'}).status_code==422

def test_event_payload_is_structured_and_user_scoped():
    j=agents.create_job(core.rows('SELECT id FROM users WHERE username=?',('alice',))[0]['id'],'event test','ollama')
    ev=c.get(f"/api/agents/jobs/{j['id']}/events",headers=A).json()['events']
    assert ev and all(isinstance(json.loads(x['payload']),dict) for x in ev)

@pytest.mark.skipif(os.getenv('NEXORA_LIVE_OLLAMA_TEST')!='1',reason='live Ollama test requires NEXORA_LIVE_OLLAMA_TEST=1 and a running model')
def test_live_ollama_model_generates_real_response(monkeypatch):
    from nexora import gateway
    monkeypatch.setenv('OLLAMA_URL',os.getenv('OLLAMA_URL','http://127.0.0.1:11434'))
    result=gateway.generate([{'role':'system','content':'Reply with one word.'},{'role':'user','content':'Say exactly NEXORA'}],'ollama')
    assert result['provider']=='ollama' and result['model'] and 'NEXORA' in result['text'].upper()

def test_simulated_provider_exercises_dag_and_structured_agent_messages(monkeypatch):
    """Simulation-only orchestration contract test; not evidence of live AI quality."""
    import time, threading
    from nexora import agents
    monkeypatch.setattr(agents.memory,'enabled',lambda uid:False)
    active={'n':0,'peak':0}; lock=threading.Lock()
    def simulated(msgs,provider=None,timeout=None):
        with lock: active['n']+=1; active['peak']=max(active['peak'],active['n'])
        time.sleep(.03)
        with lock: active['n']-=1
        return {'text':'SIMULATED TEST OUTPUT','provider':'ollama','model':'simulation-only','prompt_tokens':1,'completion_tokens':1}
    monkeypatch.setattr(agents.gateway,'generate',simulated)
    uid=c.get('/api/auth/me',headers=A).json()['id']; job=agents.create_job(uid,'exercise dependency graph','ollama'); deadline=time.time()+10
    while time.time()<deadline:
        job=agents.get_job(job['id'],uid)
        if job['status'] in ('completed','failed'): break
        time.sleep(.05)
    assert job['status']=='completed',job.get('error')
    result=job['result']; assert len(result['agents'])==12 and result['verification']['passed']
    assert active['peak']>1
    events=c.get(f"/api/agents/jobs/{job['id']}/events",headers=A).json()['events']
    payloads=[json.loads(x['payload']) for x in events if x['kind']=='agent_message']
    assert len(payloads)==12 and all(x['message_type']=='agent_result' for x in payloads)
