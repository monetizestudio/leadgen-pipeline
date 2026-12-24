"""Temporary: which page parameter really turns the page on True Local / Thomson Local. Prints counts only."""
import re, time, requests
from bs4 import BeautifulSoup
from pipeline import directory as d
def get(u):
    time.sleep(3)
    r = requests.get(u, headers=d.UA, timeout=30)
    return r
def show(label, u, parser, base):
    r = get(u)
    s = {b["website"] for b in parser(r.text, "x")} if r.status_code == 200 else set()
    print(f"{label:22} HTTP {r.status_code} len {len(r.text)} businesses {len(s)} new vs first page {len(s-base)} redirected {r.url != u}")
    return s, r
for slug, city in (("architects", "sydney-nsw"),):
    b = f"https://www.truelocal.com.au/find/{slug}/{city}"
    base, r = show("AU " + city, b, d.parse_truelocal, set())
    soup = BeautifulSoup(r.text, "html.parser")
    links = {a["href"] for a in soup.find_all("a", href=True) if re.search(r"(page|pg|start|offset)[=/-]?\d|/\d+/?$", a["href"])}
    print("  paging links:", sorted(l for l in links if "/find/" in l or l.startswith("?"))[:8])
    print("  pager classes:", sorted({" ".join(t.get("class")) for t in soup.find_all(class_=re.compile("pag", re.I))})[:10])
    m = re.search(r"([\d,]+)\s+(?:results|businesses|listings)", soup.get_text(" "))
    print("  total shown:", m.group(0) if m else None)
    for q in ("?page=2", "?page=3", "/2", "/page/2", "?p=2", "?pg=2", "?pageNumber=2", "?start=25", "?offset=25"):
        show("  " + q, b + q, d.parse_truelocal, base)
for c in ("newcastle-nsw", "canberra-act", "hobart-tas"):
    show("AU " + c, f"https://www.truelocal.com.au/find/architects/{c}", d.parse_truelocal, set())
b = "https://www.thomsonlocal.com/search/architects/leeds"
base, _ = show("UK leeds", b, d.parse_thomson, set())
for q in ("?page=2", "?page=3"):
    show("  " + q, b + q, d.parse_thomson, base)
