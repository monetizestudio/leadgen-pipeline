"""One-off probe (30 Nov 2026): HTML structure of Thomson Local (UK) and True Local (AU) listings."""
import re, time
import requests
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
      "Accept-Language": "en-GB,en;q=0.9", "Accept": "text/html,application/xhtml+xml"}
MOB = re.compile(r"(?:07\d{3}\s?\d{6}|04\d{2}\s?\d{3}\s?\d{3}|\+614\d{8})")
def show(u, deep=True):
    r = requests.get(u, headers=UA, timeout=30); t = r.text
    print(f"\n===== {r.status_code} {len(t)}B {u}")
    if not deep:
        print("  mobiles:", len(set(MOB.findall(t))), "ext:", len(set(re.findall(r'href="(https?://[^"]+)"', t)))); return
    m = MOB.search(t)
    if m:
        s = max(0, m.start() - 2500); print(re.sub(r"\s+", " ", t[s:m.end() + 1500]))
    print("--- ext links:", sorted(set(re.findall(r'href="(https?://[^"]+)"', t)))[:60])
    print("--- data-* attrs:", sorted(set(re.findall(r'(data-[a-z-]+)="', t)))[:60])
    print("--- pagination:", sorted(set(re.findall(r'href="([^"]*(?:page|pg)=?\d[^"]*)"', t)))[:10])
for u in ["https://www.thomsonlocal.com/search/interior-designers/london",
          "https://www.truelocal.com.au/find/interior-designers/sydney-nsw"]:
    show(u); time.sleep(2)
for u in ["https://www.thomsonlocal.com/search/architects/manchester",
          "https://www.thomsonlocal.com/search/kitchen-planners-and-furnishers/leeds",
          "https://www.thomsonlocal.com/search/estate-agents/bristol",
          "https://www.thomsonlocal.com/search/interior-designers/london?page=2",
          "https://www.truelocal.com.au/find/architects/melbourne-vic",
          "https://www.truelocal.com.au/find/kitchen-renovations/brisbane-qld",
          "https://www.truelocal.com.au/find/real-estate-agents/perth-wa",
          "https://www.truelocal.com.au/find/interior-designers/sydney-nsw/2"]:
    show(u, False); time.sleep(2)
