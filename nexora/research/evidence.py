"""Conservative claim/evidence alignment; only retrieved full-page text can support claims."""
from __future__ import annotations
import re
from collections import Counter

_STOP=set('about above after again against all also am an and any are as at be because been before being below between both but by can could did do does doing down during each few for from further had has have having he her here hers herself him himself his how i if in into is it its itself just me more most my myself no nor of off on once only or other our ours ourselves out over own same she should so some such than that the their theirs them themselves then there these they this those through to too under until up very was we were what when where which while who whom why will with would you your yours'.split())

def _tokens(text):
    return [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9'-]{2,}|\d+(?:[.,]\d+)?%?",text or '') if w.lower() not in _STOP]

def sentence_split(text):
    return [x.strip() for x in re.split(r'(?<=[.!?])\s+|(?<=[.!?])\n+',text or '') if len(x.strip())>24]

def _numbers(text):
    return {re.sub(r'\s+','',x) for x in re.findall(r'(?<!\w)\d+(?:[.,]\d+)?\s*(?:%|percent|million|billion|thousand|years?|days?)?',text.lower())}

def _negated(text):
    return bool(re.search(r"\b(?:not|no|never|without|neither|nor|cannot|can't|didn't|doesn't|isn't|wasn't|weren't|failed to)\b",text or '',re.I))

def _score(claim, sentence):
    cw, sw = Counter(_tokens(claim)), Counter(_tokens(sentence))
    if not cw or not sw:return 0.0
    overlap=sum((cw & sw).values())
    recall=overlap/max(1,sum(cw.values()))
    precision=overlap/max(1,sum(sw.values()))
    f=0.8*recall+0.2*precision
    cn,sn=_numbers(claim),_numbers(sentence)
    if cn and not cn.issubset(sn): f*=0.25
    if _negated(claim) != _negated(sentence): f=0.0
    return f

def evidence_for_claim(claim, sources):
    scored=[]
    for s in sources:
        body=s.get('text') or ''
        if not body: continue  # search snippets are leads, never verified evidence
        for sent in sentence_split(body):
            score=_score(claim,sent)
            if score>=0.42:
                scored.append({'source_id':s['id'],'source_url':s.get('url'),'source_title':s.get('title'),'quote':sent[:900],'score':round(score,3),'evidence_type':'direct_candidate','retrieved_full_text':True})
    return sorted(scored,key=lambda x:x['score'],reverse=True)[:5]

def classify_claim(claim,sources):
    ev=evidence_for_claim(claim,sources)
    if ev:return 'direct_evidence',ev
    words=set(_tokens(claim)); best=0.0; contradicted=False; claim_numbers=_numbers(claim)
    for s in sources:
        for sent in sentence_split(s.get('text') or ''):
            sw=set(_tokens(sent)); overlap=len(words & sw)/max(1,len(words)); best=max(best,overlap)
            sentence_numbers=_numbers(sent)
            if overlap>=0.45 and (_negated(claim)!=_negated(sent) or (claim_numbers and sentence_numbers and not claim_numbers.issubset(sentence_numbers))):
                contradicted=True
    if contradicted:return 'unsupported',[]
    if best>=0.18:return 'inference',[]
    return 'unsupported',[]

def compare_sources(sources):
    """Flag numeric or polarity disagreement candidates with shared subject terms."""
    findings=[]; extracted=[]; seen_pairs=set()
    for s in sources:
        if not s.get('text'):continue
        for sent in sentence_split(s['text']):
            terms=set(_tokens(sent))
            if len(terms)<2:continue
            extracted.append((s['id'],_numbers(sent),terms,sent[:1000],_negated(sent)))
    for i,a in enumerate(extracted):
        for b in extracted[i+1:]:
            if a[0]==b[0]:continue
            pair=tuple(sorted((a[0],b[0])))
            shared=a[2]&b[2]
            if len(shared)<2:continue
            ratio=len(shared)/max(1,min(len(a[2]),len(b[2])))
            differing_a=a[1]-b[1]; differing_b=b[1]-a[1]
            if differing_a and differing_b and ratio>=0.30:
                key=(pair,'numeric')
                if key not in seen_pairs:
                    findings.append({'type':'possible_numeric_conflict','source_ids':[a[0],b[0]],'values':[sorted(differing_a),sorted(differing_b)],'contexts':[a[3],b[3]],'shared_terms':sorted(shared),'note':'Heuristic contradiction candidate only; compare dates, definitions and source context manually.'});seen_pairs.add(key)
            elif a[4] != b[4] and ratio>=0.50:
                key=(pair,'polarity')
                if key not in seen_pairs:
                    findings.append({'type':'possible_polarity_conflict','source_ids':[a[0],b[0]],'values':['negated' if a[4] else 'affirmative','negated' if b[4] else 'affirmative'],'contexts':[a[3],b[3]],'shared_terms':sorted(shared),'note':'Heuristic polarity conflict candidate only; inspect context, scope and wording manually.'});seen_pairs.add(key)
            if len(findings)>=30:return findings
    return findings

def build_report(question,plan,sources,synthesis=''):
    claims=[]
    for sentence in sentence_split(synthesis):
        label,ev=classify_claim(sentence,sources)
        claims.append({'text':sentence,'label':label,'evidence':ev})
    source_rows=[]
    for s in sources:
        full=bool(s.get('text'))
        source_rows.append({'id':s['id'],'title':s.get('title','Untitled source'),'url':s.get('url',''),'published':s.get('published'),'provider':s.get('provider'),'retrieved_at':s.get('retrieved_at'),'retrieved_full_text':full,'evidence_eligible':full,'snippet':s.get('snippet',''),'content_excerpt':(s.get('text') or '')[:1200],'retrieval_error':s.get('error')})
    return {'title':f'Research: {question[:120]}','question':question,'summary':synthesis or 'No model synthesis was generated. Review retrieved evidence below.','summary_label':'model_synthesis_unverified','methodology':{'provider':plan['provider'],'queries':plan['queries'],'retrieved_sources':sum(1 for s in sources if s.get('text')),'search_results':len(sources),'note':'Only retrieved full-page text is eligible to support a claim. Matching is heuristic, not proof of truth.'},'findings':claims,'sources':source_rows,'conflicts':compare_sources(sources),'limitations':['Claim matching is heuristic and does not establish entailment or truth.','Search snippets are discovery leads and are never counted as full-page evidence.','Publication dates are reported only when extracted from source metadata or supplied by the provider.','Conflicting-source flags are candidates requiring human review.','Search coverage depends on the provider index and retrieval success.']}
