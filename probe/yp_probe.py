import re, requests, time
from bs4 import BeautifulSoup
UA={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}
B="https://www.yellowpages-uae.com"
PROF=re.compile(r"^(?:https://www\.yellowpages-uae\.com)?/[a-z0-9-]+-\d{4,}$")
MOB=re.compile(r"\b0?5[024568][\s-]?\d{3}[\s-]?\d{4}\b")
def get(u):
    return requests.get(u,headers=UA,timeout=30)
r=get(B+"/uae/dubai/interior-fitouts"); s=BeautifulSoup(r.text,"html.parser")
a=next(a for a in s.find_all("a",href=True) if PROF.match(a["href"]) and a.get_text(strip=True))
box=a
for i in range(9):
    box=box.parent
    print(i, box.name, box.get("class"), box.get("id"), len(box.get_text(" ",strip=True)), len(box.find_all("a",href=PROF)))
# print the card html at level where profile anchors count==1 maximal
box=a
best=None
for i in range(9):
    box=box.parent
    if len({x['href'] for x in box.find_all('a',href=True) if PROF.match(x['href'])})==1: best=box
print(str(best)[:4000])
# all-category links from a category page
cats=sorted({x['href'] for x in s.find_all('a',href=True) if re.match(r'^(https://www\.yellowpages-uae\.com)?/uae/[a-z0-9-]+$',x['href'])})
print("CATS",len(cats)); print(" ".join(c.rsplit('/',1)[1] for c in cats))
for slug in ["interior-fitouts","interior-designers-and-consultants","interior-decorators-and-designers","fitout-contractors","joinery","carpenters-and-joiners","kitchens","kitchen-cabinets","villa-renovation","architects","landscaping","swimming-pool-contractors","real-estate-broker","real-estate","furniture","custom-made-furniture","gypsum-works","flooring","building-contractors","curtains","blinds","marble","bathroom-accessories","decoration-materials","property-management","renovation-contractors","home-renovation","wallpaper"]:
    seen=set(); pages=0; mob=0; site=0
    for p in range(1,16):
        rr=get(B+f"/uae/dubai/{slug}"+(f"?page={p}" if p>1 else ""))
        if rr.status_code!=200: break
        ss=BeautifulSoup(rr.text,"html.parser")
        profs={x['href'] for x in ss.find_all('a',href=True) if PROF.match(x['href'])}
        new=profs-seen
        if not new: break
        seen|=new; pages+=1
        time.sleep(1)
    print(f"{slug}: final={rr.url.rsplit('/',1)[-1][:40]} pages={pages} listings={len(seen)}")
