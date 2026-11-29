import re, requests
from bs4 import BeautifulSoup
UA={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
B="https://www.yellowpages-uae.com"
for u in [B+"/uae/dubai/interior-decorators-and-designers", B+"/uae/dubai/interior-fitouts", B+"/uae/dubai/real-estate", B+"/uae/interior-design-and-decoration"]:
    r=requests.get(u,headers=UA,timeout=30); h=r.text; print("GET",u,r.status_code,len(h))
    if r.status_code!=200: continue
    m=re.search(r"(\d[\d,]*) results for",h); print("RESULTS",m.group(0) if m else None)
    i=h.find(">Website<");
    print("WEBSITE HTML:", h[max(0,i-700):i+100].replace("\n"," ") if i>0 else "none")
    s=BeautifulSoup(h,"html.parser")
    hrefs=[a.get("href","") for a in s.find_all("a")]
    print("PAGER", [x for x in hrefs if re.search(r"page|/p/\d|[?&]p=|\d+$",x) and "yellowpages-uae.com/uae" in x or x.startswith("/uae/") and re.search(r"\d",x)][:20])
    print("DATA ATTRS", re.findall(r'data-(?:url|href|website|link)="([^"]+)"',h)[:10])
    print("ONCLICK", re.findall(r'onclick="([^"]*(?:website|http)[^"]*)"',h,re.I)[:10])
    nxt=[a for a in s.find_all("a") if a.get_text(strip=True).lower() in ("next","»","›","2")]
    print("NEXT", [(a.get_text(strip=True),a.get("href")) for a in nxt][:5])
    break
# run2
