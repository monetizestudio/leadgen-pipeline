"""One-off probe (30 Nov 2026): which free UK/AU directories can GitHub Actions read, and do they show mobiles?"""
import re, sys, time
import requests
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
      "Accept-Language": "en-GB,en;q=0.9", "Accept": "text/html,application/xhtml+xml"}
URLS = [
 ("UK", "https://www.yell.com/ucs/UcsSearchAction.do?keywords=interior+designers&location=London"),
 ("UK", "https://www.freeindex.co.uk/categories/property/interior_design/london/"),
 ("UK", "https://www.hotfrog.co.uk/search/london/interior-designers"),
 ("UK", "https://www.cylex-uk.co.uk/london/interior%20designers.html"),
 ("UK", "https://www.scoot.co.uk/find/interior-designers-in-london"),
 ("UK", "https://www.thomsonlocal.com/search/interior-designers/london"),
 ("UK", "https://www.houzz.co.uk/professionals/interior-designers/london"),
 ("UK", "https://www.checkatrade.com/Search/Kitchen-Fitter/in/London"),
 ("UK", "https://www.misterwhat.co.uk/search?what=interior+designers&where=London"),
 ("UK", "https://www.yelp.co.uk/search?find_desc=interior+designers&find_loc=London"),
 ("UK", "https://www.192.com/businesses/london/interior-designers/"),
 ("UK", "https://www.brownbook.net/search/gb/london/interior-designers/"),
 ("AU", "https://www.yellowpages.com.au/search/listings?clue=interior+designers&locationClue=Sydney+NSW"),
 ("AU", "https://www.truelocal.com.au/find/interior-designers/sydney-nsw"),
 ("AU", "https://www.localsearch.com.au/find/interior-designers/sydney-nsw"),
 ("AU", "https://www.hotfrog.com.au/search/sydney-nsw/interior-designers"),
 ("AU", "https://www.startlocal.com.au/nsw/sydney/interior_designers.html"),
 ("AU", "https://www.houzz.com.au/professionals/interior-designers/sydney"),
 ("AU", "https://hipages.com.au/find/interior_designers/nsw/sydney"),
 ("AU", "https://www.aussieweb.com.au/search?q=interior+designers&l=Sydney"),
 ("AU", "https://www.cylex.com.au/sydney/interior%20designers.html"),
 ("AU", "https://www.yelp.com.au/search?find_desc=interior+designers&find_loc=Sydney"),
 ("AU", "https://www.brownbook.net/search/au/sydney/interior-designers/"),
]
MOB = {"UK": re.compile(r"(?:\+44\s?\(?0?\)?\s?7\d{3}|\b07\d{3})[\s-]?\d{3}[\s-]?\d{3}\b"),
       "AU": re.compile(r"(?:\+61\s?4\d{2}|\b04\d{2})[\s-]?\d{3}[\s-]?\d{3}\b")}
only = sys.argv[1:] 
for c, u in URLS:
    try:
        r = requests.get(u, headers=UA, timeout=30)
        t = r.text
        mobs = sorted(set(MOB[c].findall(t)))
        ext = len(set(re.findall(r'href="(https?://(?![^"]*(?:yell|freeindex|hotfrog|cylex|scoot|thomson|houzz|checkatrade|misterwhat|yelp|192\.com|brownbook|yellowpages|truelocal|localsearch|startlocal|hipages|aussieweb|google|facebook|twitter|instagram|linkedin))[^"]+)"', t)))
        title = re.search(r"<title[^>]*>(.*?)</title>", t, re.S)
        print(f"{c} {r.status_code} {len(t):>7}B mobiles={len(mobs):>3} extlinks={ext:>3} title={(title.group(1).strip()[:60] if title else '')!r} {u}")
        print("    sample mobiles:", mobs[:4])
    except Exception as e:
        print(f"{c} ERR {type(e).__name__} {u}")
    time.sleep(2)
