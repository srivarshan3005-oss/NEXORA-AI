"""Search provider interface. DDG HTML is keyless; Brave is optional and explicit."""
from __future__ import annotations
import os, re, html, json
from dataclasses import dataclass, asdict
from html.parser import HTMLParser
from urllib.parse import urlencode, urlparse, parse_qs
import httpx

@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""
    published: str | None = None
    provider: str = "unknown"

class SearchError(RuntimeError): pass

class _DDGParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.items=[]; self.cur=None; self.in_snippet=False
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag=='a' and ('result__a' in a.get('class','') or 'result-link' in a.get('class','')):
            self.cur={'title':'','url':a.get('href',''),'snippet':''}
        elif self.cur and tag in ('a','div','span') and ('result__snippet' in a.get('class','') or 'result-snippet' in a.get('class','')): self.in_snippet=True
    def handle_data(self, data):
        if self.cur:
            if self.in_snippet: self.cur['snippet'] += data
            elif not self.cur['snippet']: self.cur['title'] += data
    def handle_endtag(self, tag):
        if self.cur and tag=='a' and self.cur['title'].strip():
            self.items.append(self.cur); self.cur=None; self.in_snippet=False
        elif tag in ('div','span'): self.in_snippet=False

class SearchProvider:
    name='base'
    def search(self, query: str, limit: int=8) -> list[SearchResult]: raise NotImplementedError

class DuckDuckGoHTML(SearchProvider):
    name='duckduckgo-html'
    def search(self, query, limit=8):
        try:
            with httpx.Client(timeout=httpx.Timeout(12,connect=4),follow_redirects=False,headers={'User-Agent':'NEXORA-AI-Research/1.0 (public web research)'}) as client:
                with client.stream('GET','https://html.duckduckgo.com/html/?'+urlencode({'q':query})) as r:
                    r.raise_for_status(); raw=bytearray()
                    for chunk in r.iter_bytes():
                        raw.extend(chunk)
                        if len(raw)>1_000_000: raise SearchError('search response exceeded size limit')
                    page=bytes(raw).decode(r.encoding or 'utf-8',errors='replace')
            p=_DDGParser(); p.feed(page)
            out=[]
            for x in p.items:
                u=html.unescape(x['url']); title=html.unescape(re.sub(r'\s+',' ',x['title'])).strip()
                if u.startswith('//'): u='https:'+u
                if 'uddg=' in u: u=parse_qs(urlparse(u).query).get('uddg',[u])[0]
                if u.startswith('http') and title: out.append(SearchResult(title,u,html.unescape(re.sub(r'\s+',' ',x['snippet'])).strip(),None,self.name))
                if len(out)>=limit: break
            return out
        except Exception as e: raise SearchError(f"DuckDuckGo search failed: {type(e).__name__}: {e}") from e

class BraveSearchAPI(SearchProvider):
    name='brave-search-api'
    def __init__(self, key=None): self.key=key or brave_key()
    def search(self, query, limit=8):
        if not self.key: raise SearchError('Brave Search requires BRAVE_SEARCH_API_KEY (environment) or a key saved in Provider Settings')
        try:
            with httpx.stream('GET','https://api.search.brave.com/res/v1/web/search',params={'q':query,'count':min(limit,20)},headers={'X-Subscription-Token':self.key,'Accept':'application/json'},timeout=httpx.Timeout(12,connect=4),follow_redirects=False) as r:
                r.raise_for_status(); raw=bytearray()
                for chunk in r.iter_bytes():
                    raw.extend(chunk)
                    if len(raw)>1_000_000:raise SearchError('Brave search response exceeded size limit')
            d=json.loads(bytes(raw)); out=[]
            for x in d.get('web',{}).get('results',[]): out.append(SearchResult(x.get('title',''),x.get('url',''),x.get('description',''),x.get('age'),self.name))
            return out
        except Exception as e: raise SearchError(f"Brave search failed: {type(e).__name__}: {e}") from e

def brave_key():
    """Env var first, then the key saved (encrypted) through Provider Settings."""
    k = os.getenv('BRAVE_SEARCH_API_KEY')
    if k: return k
    try:
        from ..core import _overrides
        return _overrides().get('brave_search_key') or ''
    except Exception: return ''

def available_providers():
    return [{'id':'duckduckgo-html','available':True,'requires_key':False,'description':'Keyless public HTML search; subject to provider availability and terms.'},{'id':'brave-search-api','available':bool(brave_key()),'requires_key':True,'description':'Optional Brave Search API; set BRAVE_SEARCH_API_KEY.'}]

def get_provider(name='duckduckgo-html'):
    if name=='duckduckgo-html': return DuckDuckGoHTML()
    if name=='brave-search-api': return BraveSearchAPI()
    raise SearchError('unsupported search provider')
