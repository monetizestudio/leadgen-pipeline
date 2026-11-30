"""One-off live check (30 Nov 2026): the real UK/AU directory parsers, end to end."""
from pipeline import directory, scrape
for country, city in [("UK", "London"), ("UK", "Manchester"), ("Australia", "Sydney"), ("Australia", "Melbourne")]:
    got = directory.businesses(country, city)
    mob = [b for b in got if scrape.whatsapp_numbers(b["osm_whatsapp"], country)]
    print(f"### {country}/{city}: {len(got)} with website, {len(mob)} with a mobile on the listing")
    for b in got[:3] + [x for x in got if scrape.whatsapp_numbers(x["osm_whatsapp"], country)][:4]:
        print("   ", b["name"], b["website"], b["niche"], b["osm_whatsapp"][:2], scrape.whatsapp_numbers(b["osm_whatsapp"], country))
