"""Bounded HTTP retrieval that connects only to a previously validated IP."""
from __future__ import annotations
import hashlib, http.client, re, socket, ssl, time
from html.parser import HTMLParser
from urllib.parse import urljoin
from .security import resolve_public_target, UnsafeURL

MAX_BYTES = 1_500_000
MAX_REDIRECTS = 4
DEFAULT_TIMEOUT = 10

class RetrievalError(RuntimeError): pass

class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout); self._ip=ip
    def connect(self):
        self.sock=socket.create_connection((self._ip,self.port),self.timeout, self.source_address)

class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, port, ip, timeout, context):
        super().__init__(host,port,timeout=timeout,context=context); self._ip=ip
    def connect(self):
        raw=socket.create_connection((self._ip,self.port),self.timeout,self.source_address)
        try:
            self.sock=self._context.wrap_socket(raw,server_hostname=self.host)
        except Exception:
            raw.close(); raise

class _Text(HTMLParser):
    BLOCK={'script','style','noscript','svg','iframe','frame','object','embed','form','nav','footer','header','template'}
    def __init__(self):
        super().__init__(convert_charrefs=True); self.skip=0; self.parts=[]; self.title=[]; self.in_title=False; self.meta={}
    def handle_starttag(self,t,a):
        attrs={k.lower():v for k,v in a}
        if t in self.BLOCK:self.skip+=1
        if t=='title':self.in_title=True
        if t=='meta':
            key=(attrs.get('property') or attrs.get('name') or '').lower()
            val=attrs.get('content')
            if key and val:self.meta[key]=val[:500]
    def handle_endtag(self,t):
        if t in self.BLOCK and self.skip:self.skip-=1
        if t=='title':self.in_title=False
    def handle_data(self,d):
        if self.in_title:self.title.append(d)
        if not self.skip:self.parts.append(d)

def _request(target, ip, timeout, max_bytes):
    context=ssl.create_default_context()
    conn=(_PinnedHTTPSConnection(target.host,target.port,ip,timeout,context) if target.scheme=='https'
          else _PinnedHTTPConnection(target.host,target.port,ip,timeout))
    started=time.monotonic()
    try:
        conn.connect()
        conn.sock.settimeout(max(0.1,timeout-(time.monotonic()-started)))
        conn.putrequest('GET',target.path,skip_accept_encoding=True)
        host_header=f'[{target.host}]' if ':' in target.host else target.host
        conn.putheader('Host', host_header if target.port in (80,443) else f'{host_header}:{target.port}')
        conn.putheader('User-Agent','NEXORA-AI-Research/1.0 (+public source retrieval)')
        conn.putheader('Accept','text/html,application/xhtml+xml,text/plain;q=0.9')
        conn.putheader('Accept-Encoding','identity')
        conn.putheader('Connection','close')
        conn.endheaders()
        response=conn.getresponse()
        if response.status in (301,302,303,307,308):
            return response.status, response.getheader('Location'), response.getheader('Content-Type',''), b'', response.getheader('Date')
        if response.status < 200 or response.status >= 300: raise RetrievalError(f'HTTP status {response.status}')
        ctype=response.getheader('Content-Type','').lower()
        if not any(x in ctype for x in ('text/html','application/xhtml+xml','text/plain')): raise RetrievalError('unsupported content type')
        declared=response.getheader('Content-Length')
        if declared and declared.isdigit() and int(declared)>max_bytes: raise RetrievalError('source exceeds retrieval size limit')
        raw=bytearray()
        while True:
            remaining=timeout-(time.monotonic()-started)
            if remaining<=0:raise RetrievalError('source retrieval exceeded total timeout')
            conn.sock.settimeout(max(0.1,remaining))
            chunk=response.read(min(65536,max_bytes+1-len(raw)))
            if not chunk:break
            raw.extend(chunk)
            if len(raw)>max_bytes:raise RetrievalError('source exceeds retrieval size limit')
        return response.status,None,ctype,bytes(raw),response.getheader('Date')
    finally:
        conn.close()

def fetch_page(url: str, timeout: int=DEFAULT_TIMEOUT, max_bytes: int=MAX_BYTES):
    if timeout < 1 or timeout > 30: raise ValueError('timeout must be between 1 and 30 seconds')
    if max_bytes < 1024 or max_bytes > MAX_BYTES: raise ValueError('max_bytes outside allowed range')
    current=url
    deadline=time.monotonic()+timeout
    for hop in range(MAX_REDIRECTS+1):
        # Resolve once, reject any unsafe DNS answer, and connect directly to one
        # of those validated IPs. TLS still validates the original hostname.
        remaining=deadline-time.monotonic()
        if remaining<=0:raise RetrievalError('source retrieval exceeded total timeout')
        target=resolve_public_target(current)
        remaining=deadline-time.monotonic()
        if remaining<=0:raise RetrievalError('source retrieval exceeded total timeout')
        status,location,ctype,raw,http_date=_request(target,target.addresses[0],remaining,max_bytes)
        if status in (301,302,303,307,308):
            if hop>=MAX_REDIRECTS: raise RetrievalError('too many redirects')
            if not location: raise RetrievalError('redirect without Location')
            current=urljoin(target.url,location)
            continue
        enc='utf-8'; body=raw.decode(enc,errors='replace')
        published=None; title=target.url
        if 'text/plain' in ctype:
            text=re.sub(r'\s+',' ',body).strip()
        else:
            parser=_Text(); parser.feed(body); parser.close()
            title=' '.join(parser.title).strip() or parser.meta.get('og:title') or target.url
            text=re.sub(r'\s+',' ',' '.join(parser.parts)).strip()
            published=(parser.meta.get('article:published_time') or parser.meta.get('datepublished') or parser.meta.get('date') or parser.meta.get('pubdate'))
        if not text: raise RetrievalError('no readable text extracted')
        digest=hashlib.sha256(text.encode('utf-8')).hexdigest()
        return {'url':target.url,'title':title[:500],'text':text[:120000],'content_hash':digest,'content_type':ctype,'status_code':status,'published':published,'http_date':http_date}
    raise RetrievalError('too many redirects')
