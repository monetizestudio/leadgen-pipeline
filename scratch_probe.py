import re, requests, sys
from bs4 import BeautifulSoup
UA={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
B="https://www.yellowpages-uae.com"
def get(u):
    r=requests.get(u,headers=UA,timeout=30); print("GET",u,r.status_code,len(r.text)); return r.text
idx=get(B+"/sitemap.xml")
kw=re.findall(r"<loc>([^<]+keyword[^<]+)</loc>",idx)
hits=[]
for u in kw[:259]:
    t=get(u) if len(hits)<60 else ""
    hits+= [x for x in re.findall(r"<loc>([^<]+)</loc>",t) if re.search(r"interior|fit-?out|real-estate|kitchen|architect|renovat|joinery",x)]
    if len(hits)>=60: break
print("KEYWORD HITS",len(hits)); print("\n".join(hits[:60]))
page=next((h for h in hits if "dubai" in h and "interior" in h), hits[0] if hits else None)
if page:
    html=get(page); s=BeautifulSoup(html,"html.parser")
    ext=[a.get("href") for a in s.find_all("a") if a.get("href","").startswith("http") and "yellowpages-uae" not in a.get("href")]
    print("EXTERNAL LINKS",len(ext),ext[:40])
    prof=[a.get("href") for a in s.find_all("a") if re.search(r"-\d{5,}$",a.get("href",""))]
    print("PROFILE LINKS",len(set(prof)),list(dict.fromkeys(prof))[:20])
    print("PAGINATION",[a.get("href") for a in s.find_all("a") if re.search(r"page|\?p=|/\d+$",a.get("href",""))][:15])
    print("MAILTO",re.findall(r"mailto:[^\"']+",html)[:10], "CFEMAIL", html.count("cf_email") + html.count("data-cfemail"))
    print("TEXT SAMPLE", " ".join(s.get_text(" ").split())[:3000])
    if prof:
        p=prof[0] if prof[0].startswith("http") else B+prof[0]
        h=get(p); s2=BeautifulSoup(h,"html.parser")
        print("PROFILE EXT",[a.get("href") for a in s2.find_all("a") if a.get("href","").startswith("http") and "yellowpages-uae" not in a.get("href")][:30])
        print("PROFILE MAILTO",re.findall(r"mailto:[^\"']+",h)[:5], "cfemail", re.findall(r'data-cfemail="([0-9a-f]+)"',h)[:3])
        print("PROFILE TEXT", " ".join(s2.get_text(" ").split())[:2500])
# run
