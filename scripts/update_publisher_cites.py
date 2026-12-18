"""Fetch the citation count that each publisher reports, through Crossref.

Journals (AAS/IOP, Oxford, Springer Nature, ...) register references with Crossref, and the
"cited by" count on their article pages comes from there. This script reads the DOIs that
scripts/update_pubs.py saved in data/ads.json, asks Crossref for each paper's count
(is-referenced-by-count), and writes data/publisher_cites.json.
index.html shows this count for every paper that has a publisher DOI. Papers without one
(preprints) keep the NASA ADS count.

Runs once a week from .github/workflows/update-publisher-cites.yml. No token is needed.
Optional: set CROSSREF_MAILTO to a contact address to use Crossref's "polite" pool.
Only the Python standard library is needed.
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADS = ROOT / "data" / "ads.json"
OUT = ROOT / "data" / "publisher_cites.json"
UA = "homepage-publication-updater/1.0"
if os.environ.get("CROSSREF_MAILTO"):
    UA += f" (mailto:{os.environ['CROSSREF_MAILTO']})"


def dois_from_ads(ads):
    recs = list(ads.get("by_arxiv", {}).values()) + list(ads.get("by_title", {}).values()) + ads.get("new", [])
    return sorted({r["doi"].lower() for r in recs if r.get("doi")})


def crossref_count(doi):
    url = "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="/")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                msg = json.loads(r.read())["message"]
            return msg.get("is-referenced-by-count"), (msg.get("publisher") or "")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None, ""
            if i == 2:
                raise
        except Exception:  # noqa: BLE001
            if i == 2:
                raise
        time.sleep(5 * (i + 1))


def main():
    if not ADS.exists():
        sys.exit("data/ads.json is missing. Run scripts/update_pubs.py first.")
    dois = dois_from_ads(json.loads(ADS.read_text(encoding="utf-8")))
    print(f"{len(dois)} papers with a publisher DOI")
    old = {}
    if OUT.exists():
        old = json.loads(OUT.read_text(encoding="utf-8")).get("by_doi", {})
    by_doi, failed = {}, []
    for doi in dois:
        try:
            c, pub = crossref_count(doi)
        except Exception as e:  # noqa: BLE001
            failed.append(doi)
            print(f"  {doi}: failed ({e}); keeping last week's value")
            if doi in old:
                by_doi[doi] = old[doi]
            continue
        if c is None:
            print(f"  {doi}: not in Crossref")
            continue
        by_doi[doi] = {"c": c, "publisher": pub}
        print(f"  {doi}: {c} ({pub})")
        time.sleep(0.2)
    if dois and len(failed) == len(dois):
        sys.exit("Crossref could not be reached for any paper. Nothing written.")
    out = {"updated": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(), "by_doi": by_doi}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {len(by_doi)} counts -> {OUT}")


if __name__ == "__main__":
    main()
