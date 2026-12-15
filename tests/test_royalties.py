"""A statement is evidence to review, never a payment or ownership change."""
import csv
import json
from pathlib import Path

import pytest

from mimh import royalties as ry
from mimh.cli import main
from mimh.exports import artist_update
from mimh.records import read

EXAMPLES = Path(__file__).resolve().parents[1]/"examples"
REPORT = (EXAMPLES/"royalties.csv").read_text()
CATALOG = (EXAMPLES/"catalog.csv").read_text()
ARGS = {"catalog":CATALOG,"expected":["USD=244.21","EUR=25"]}
HEADER = "period,store,title,isrc,earnings,currency\n"
ITEM = "2026-03,Example,Song,USRC12600001,0.00000375,USD\n"


def test_exact_currency_totals_no_silent_dedupe_and_no_postings(act):
    before = read(act)
    r = ry.reconcile(act,REPORT,**ARGS)
    usd,eur = r["currencies"]["USD"],r["currencies"]["EUR"]
    assert (r["rows"], r["flagged"], r["reference_size"], r["linked_recordings"]) == (8,3,3,2)
    assert r["absent_codes"]==["USRC12600003"]
    assert (usd["earnings"],usd["review"],usd["difference"]) == ("318.6","75.21","74.39")
    assert (usd["linked"],usd["unmatched"],usd["adjustments"]) == ("316.38","2.22","-1.4")
    assert eur["earnings"] == "25" and eur["difference"] == "0"
    assert r["issues"][0]["line"]==5 and r["issues"][0]["same_as"]==4
    assert [it["reasons"][0] for it in r["issues"]]==["Possible repeat","Missing ISRC","Negative adjustment"]
    assert ry.recent(act)==[]
    dest=ry.save(act,r)
    assert dest.stat().st_mode & 0o077 == 0
    assert ry.save(act,r)==dest and len(ry.recent(act))==1
    assert read(act).revision==before.revision and read(act).data==before.data
    assert "318.6" not in artist_update(act) and r["source"] not in artist_update(act)


def test_statement_tsv_with_dollar_heading_and_subcent_amounts(act):
    txt = ("\ufeffSale Month\tStore\tArtist\tTitle\tISRC\tQuantity\tCountry of Sale\tEarnings (USD)\n"
           "03/2026\tOne\tHarbor Lights\tNight Swim\tUS-RC1-26-00001\t1\tNZ\t0.000000000000000013\n"
           "2026/3\tTwo\tHarbor Lights\tNight Swim\tUSRC12600001\t1\tUS\t0.000000000000000017\n")
    r = ry.reconcile(act,txt,catalog=CATALOG,expected=["usd=0.00000000000000003"])
    usd = r["currencies"]["USD"]
    assert not r["flagged"] and usd["earnings"] == "0.00000000000000003"
    assert usd["difference"]=="0" and usd["periods"]==[["2026-03",usd["earnings"]]]


def test_missing_catalog_unknown_title_and_receipt_adjustment_are_separate(act):
    r = ry.reconcile(act, HEADER+ITEM)
    assert r["artist_column"] is False and r["reasons"]=={"No reference catalog":1}
    assert r["currencies"]["USD"]["control"] is None
    r = ry.reconcile(act, HEADER+ITEM+ITEM.replace("00001","00004")+ITEM.replace("USRC12600001","bad"),
                     catalog=CATALOG)
    assert r["reasons"] == {"Title differs":1,"Invalid ISRC":1,"Unknown ISRC":1}
    assert r["currencies"]["USD"]["linked"]=="0.00000375"


def test_catalog_controls_are_part_of_identity_and_wrong_artist_stops(act):
    one = ry.reconcile(act, REPORT, **ARGS)
    two = ry.reconcile(act, REPORT, catalog=CATALOG)
    assert one["id"] != two["id"] and one["source"]==two["source"]
    with pytest.raises(ValueError,match="match"):
        ry.reconcile(act, REPORT.replace("Harbor Lights","Someone else",1))
    with pytest.raises(ValueError,match="match"):
        ry.reconcile(act, REPORT,catalog=CATALOG.replace("Harbor Lights","Another act"))
    with pytest.raises(ValueError,match="Duplicate"):
        ry.reconcile(act, REPORT,catalog=CATALOG+CATALOG.splitlines()[1]+"\n")
    with pytest.raises(ValueError,match="modified"):
        ry.save(act,{**one,"rows":99})
    dest=ry.save(act,one)
    obj=json.loads(dest.read_text())
    obj["act"]="unrelated"
    dest.write_text(json.dumps(obj))
    with pytest.raises(ValueError,match="saved royalty"):
        ry.recent(act)


@pytest.mark.parametrize("text, error",[
    (HEADER,"No statement"),
    (HEADER+ITEM.replace("0.00000375","NaN"),"signed decimal"),
    (HEADER+ITEM.replace("USD","XXX"),"currency"),
    (HEADER+ITEM.replace("2026-03","2026-13"),"YYYY-MM"),
    (HEADER+ITEM.replace("Example",""),"store"),
    (HEADER+ITEM.rstrip()+",extra","cells"),
    (HEADER.replace("currency","earnings")+ITEM,"distinct"),
    (HEADER.replace("isrc","id")+ITEM,"Missing"),
    (HEADER.replace("currency","amount")+ITEM,"single"),
    (HEADER.replace("currency","unused")+ITEM,"currency"),
    (HEADER.replace("earnings","Earnings (USD)")+ITEM.replace("USD","EUR"),"USD"),
    (HEADER+ITEM.replace("Song",'"broken'),"quoting"),
])
def test_invalid_reports_rejected_as_a_whole(act,text,error):
    with pytest.raises(ValueError,match=error):
        ry.reconcile(act,text)
    assert not (act.root/"royalty-reviews").exists()


def test_invalid_controls_rejected(act):
    for values in (["EUR=25"], ["USD=25","USD=2"], ["USD=1e5"]):
        with pytest.raises(ValueError):
            ry.reconcile(act,HEADER+ITEM,expected=values)


def test_full_exception_export_and_cli_preview(act,tmp_path,capsys):
    p, out = tmp_path/"input.csv",tmp_path/"review.csv"
    p.write_text(HEADER+ITEM.replace("Song","=sum(1)")*100)
    argv=["-a",act.slug,"royalties",str(p),"--json"]
    assert main(argv)==0 and not ry.recent(act)
    doc=json.loads(capsys.readouterr().out)
    assert doc["flagged"] == 100 and len(doc["issues"])==ry.SAMPLE
    assert doc["currencies"]["USD"]["earnings"]=="0.000375"
    assert main(argv+["--save","--exceptions",str(out)])==0
    assert len(ry.recent(act))==1
    with out.open() as f:
        issues=list(csv.DictReader(f))
    assert len(issues)==100 and issues[0]["title"]=="'=sum(1)"
    assert main(argv+["--exceptions",str(p)])!=0
    assert p.read_text().startswith(HEADER)
