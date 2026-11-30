"""One-off probe (30 Nov 2026): listing card HTML of Thomson Local (UK) and True Local (AU)."""
import re, time
import requests
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
      "Accept-Language": "en-GB,en;q=0.9", "Accept": "text/html,application/xhtml+xml"}
def ctx(t, needle, before, after, n=1):
    i = 0
    for _ in range(n):
        i = t.find(needle, i + 1)
        if i < 0: return
        print("....", re.sub(r"\s+", " ", t[max(0, i - before):i + after]))
r = requests.get("https://www.thomsonlocal.com/search/interior-designers/london", headers=UA, timeout=30)
t = r.text
i = t.find('href="http://www.adassociates.london"'); print("TL website anchor:", re.sub(r"\s+", " ", t[i-600:i+200]))
time.sleep(2)
r = requests.get("https://www.truelocal.com.au/find/interior-designers/sydney-nsw", headers=UA, timeout=30)
t = r.text
print("\nTRUELOCAL count data-business-name:", t.count("data-business-name"), "data-listing-id:", t.count("data-listing-id"))
ctx(t, "data-business-name", 300, 3500, 2)
i = t.find("prestonhunterinteriors"); print("\nTL-AU website ctx:", re.sub(r"\s+", " ", t[max(0,i-1500):i+300]))
for m in re.finditer(r"04\d{2}\s?\d{3}\s?\d{3}", t):
    print("\nmobile ctx:", re.sub(r"\s+", " ", t[max(0, m.start()-700):m.end()+100])); break
