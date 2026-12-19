"""Fetch the citation count shown on each journal's website (Dimensions), with Crossref as backup.

Journal websites (Oxford, AAS/IOP, Springer Nature, ...) show a Dimensions badge with the citation
count and the field citation ratio. This script uses that count. If Dimensions has no record, it uses
the Crossref count (is-referenced-by-count) that publishers register. This script reads the DOIs that
scripts/update_pubs.py saved in data/ads.json, asks Crossref for each paper's count
and writes data/publisher_cites.json.
Preprints without a publisher DOI are looked up in Dimensions by their arXiv DOI. index.html
shows these counts, and keeps the NASA ADS count only when Dimensions has none.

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


def dimensions_metrics(doi):
    """Citation count and field citation ratio from Dimensions, the badge shown on journal websites
    (Oxford, IOP/AAS, Springer Nature). Free API, no token."""
    url = "https://metrics-api.dimensions.ai/doi/" + urllib.parse.quote(doi, safe="/")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                m = json.loads(r.read())
            return m.get("times_cited"), m.get("field_citation_ratio")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None, None
            if i == 2:
                raise
        except Exception:  # noqa: BLE001
            if i == 2:
                raise
        time.sleep(5 * (i + 1))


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
        rec = {"c": c, "publisher": pub, "crossref": c, "src": "crossref"}
        try:
            dc, fcr = dimensions_metrics(doi)
        except Exception as e:  # noqa: BLE001
            dc, fcr = None, None
            print(f"  {doi}: Dimensions failed ({e}); using Crossref")
        if dc is not None:
            rec.update({"c": dc, "dimensions": dc, "fcr": fcr, "src": "dimensions"})
        by_doi[doi] = rec
        print(f"  {doi}: {rec['c']} [{rec['src']}] crossref={c} fcr={fcr} ({pub})")
        time.sleep(0.2)
    if dois and len(failed) == len(dois):
        sys.exit("Crossref could not be reached for any paper. Nothing written.")
    # Preprints have no publisher DOI. Dimensions also tracks arXiv preprints by their arXiv DOI.
    ads = json.loads(ADS.read_text(encoding="utf-8"))
    old_ax = json.loads(OUT.read_text(encoding="utf-8")).get("by_arxiv", {}) if OUT.exists() else {}
    by_arxiv = {}
    pre = sorted(k for k, v in ads.get("by_arxiv", {}).items() if not v.get("doi"))
    pre += sorted(x["ax"] for x in ads.get("new", []) if x.get("ax") and not x.get("doi"))
    for ax in pre:
        try:
            dc, fcr = dimensions_metrics(f"10.48550/arXiv.{ax}")
        except Exception as e:  # noqa: BLE001
            print(f"  arXiv:{ax}: Dimensions failed ({e}); keeping last week's value")
            if ax in old_ax:
                by_arxiv[ax] = old_ax[ax]
            continue
        if dc is None:
            print(f"  arXiv:{ax}: not in Dimensions")
            continue
        by_arxiv[ax] = {"c": dc, "fcr": fcr, "src": "dimensions"}
        print(f"  arXiv:{ax}: {dc} [dimensions]")
        time.sleep(0.2)
    out = {"updated": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
           "by_doi": by_doi, "by_arxiv": by_arxiv}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {len(by_doi)} DOI counts and {len(by_arxiv)} preprint counts -> {OUT}")


if __name__ == "__main__":
    main()
