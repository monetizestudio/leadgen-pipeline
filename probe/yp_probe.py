import re, requests
from bs4 import BeautifulSoup
UA={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}
B="https://www.yellowpages-uae.com"
PROF=re.compile(r"^/[a-z0-9-]+-\d{4,}$")
MOB=re.compile(r"\b0?5[024568][\s-]?\d{3}[\s-]?\d{4}\b")
def get(u):
    try:
        r=requests.get(u,headers=UA,timeout=30); return r
    except Exception as e: print("ERR",u,e); return None
def summary(u):
    r=get(u)
    if r is None: return set()
    s=BeautifulSoup(r.text,"html.parser")
    profs=sorted({a["href"] for a in s.find_all("a",href=True) if PROF.match(a["href"])})
    sites=[b.get("data-url") for b in s.select("[data-url]")]
    mobs=MOB.findall(s.get_text(" "))
    print(f"{u} -> {r.status_code} final={r.url} len={len(r.text)} profiles={len(profs)} data-url={len(sites)} mobiles={len(set(mobs))}")
    return set(profs), s, r
r1=summary(B+"/uae/dubai/interior-fitouts")
p1,s,_=r1
print("first profiles:",list(p1)[:5])
print("PAGING LINKS:",sorted({a['href'] for a in s.find_all('a',href=True) if re.search(r'page|[?&]p=|/\d+$',a['href'])})[:40])
for f in s.find_all("form"): print("FORM",f.get("action"),[i.get("name") for i in f.find_all(["input","select"])])
for v in ["?page=2","/page-2","/2","?p=2","/page/2","?pg=2"]:
    res=summary(B+"/uae/dubai/interior-fitouts"+v)
    if res: print("  new vs p1:",len(res[0]-p1))
# all-UAE category (no city)
summary(B+"/uae/interior-fitouts")
summary(B+"/uae/dubai/real-estate-agents")
summary(B+"/uae/dubai/real-estate-brokers")
# cards: how many listings have mobile but no website
cards=0; nosite_mob=0
for a in s.find_all("a",href=True):
    if PROF.match(a["href"]) and a.get_text(strip=True):
        box=a
        for _ in range(6):
            box=box.parent
            if box is None: break
            if box.select("[data-url]") or len(box.get_text())>300: break
        if box is None: continue
        cards+=1
        has_site=any((b.get("data-url") or "").startswith("http") for b in box.select("[data-url]"))
        if not has_site and MOB.search(box.get_text(" ")): nosite_mob+=1
print("cards",cards,"no-site-with-mobile",nosite_mob)
# a profile page
if p1:
    pr=get(B+sorted(p1)[0]); ps=BeautifulSoup(pr.text,"html.parser")
    t=re.sub(r"\s+"," ",ps.get_text(" "))
    print("PROFILE",pr.status_code,len(t)); print(t[:2500])
    print("PROFILE mobiles",set(MOB.findall(t))); print("wa links",[a['href'] for a in ps.find_all('a',href=True) if 'wa.me' in a['href'] or 'whatsapp' in a['href']][:5])
# category list on homepage / sitemap
h=get(B+"/sitemap.xml"); print("sitemap",h.status_code if h else None, (h.text[:1500] if h else ""))
r=get(B+"/robots.txt"); print(r.text[:1500] if r else "")
