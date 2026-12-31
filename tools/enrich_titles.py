#!/usr/bin/env python3
"""Apply an audited ID-keyed source-English or AI translation map without changing IDs."""
import argparse, json, os, tempfile
from pathlib import Path
from common import compact, records, validate_pub, unique_list, ROOT, publications, write_publications, replace_publications

def apply(path, mapping_path):
    maps={}
    for r in records(mapping_path):
        rid=r['id']; assert rid not in maps, 'duplicate enrichment ID: '+rid
        maps[rid]=r
    seen=set();changed=0;skipped=0;rows=0
    path=Path(path)
    def transformed():
        nonlocal rows, changed, skipped
        for row in publications(path):
            rid=row['id'];rows+=1
            if rid in maps:
                seen.add(rid);m=maps[rid];en=m['english'];original=m.get('original');old=row.get('o');alts=row.get('alt',[]);source=[v for v in [old,*alts] if v]
                if row.get('t'):
                    skipped+=1
                else:
                    prov=m['provenance'];assert en and prov
                    if prov.startswith('source title'):
                        assert any(en in v for v in source),(rid,en)
                    if original:assert any(original in v for v in source),(rid,original)
                    row['t']=en;row['tr']=prov
                    if original:row['o']=original
                    else:row.pop('o',None)
                    extra=unique_list(v for v in [*source] if v not in {en,original})
                    if extra:row['alt']=extra
                    else:row.pop('alt',None)
                    validate_pub(row);changed+=1
            yield row
        assert seen==set(maps), f'{len(set(maps)-seen)} unmatched map IDs'
    if path.is_file():
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',newline='\n',dir=path.parent,delete=False) as out:
            tmp=Path(out.name)
            try:
                for row in transformed():out.write(compact(row)+'\n')
                out.flush();os.fsync(out.fileno())
            except BaseException:
                tmp.unlink(missing_ok=True);raise
        tmp.replace(path)
    else:
        with tempfile.TemporaryDirectory(prefix="title-enrichment-",dir=path) as d:
            write_publications(Path(d),transformed(),path)
            replace_publications(Path(d),path)
    print(f'{rows:,} rows, {changed:,} enriched, {skipped:,} already translated')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('map',type=Path);p.add_argument('--publications',type=Path,default=ROOT/'data');a=p.parse_args();apply(a.publications,a.map)
