"""Read-only, paginated views of the existing local security master."""
from contextlib import closing
import json
from secmaster import connect, normalize


def browse(path, query='', currency='', board='', offset=0, limit=50):
    if not isinstance(query,str) or len(query)>200:
        raise ValueError('Search must contain at most 200 characters')
    if not 0<=offset<=1_000_000 or not 1<=limit<=100:
        raise ValueError('Invalid page range')
    with closing(connect(path)) as db:
        metadata=json.loads(db.execute('SELECT value FROM metadata').fetchone()[0])
        total=db.execute('SELECT COUNT(*) FROM securities').fetchone()[0]
        currencies=dict(db.execute("SELECT json_extract(record,'$.currency'),COUNT(*) FROM securities GROUP BY 1 ORDER BY 1"))
        boards=dict(db.execute("SELECT json_extract(record,'$.subcategory'),COUNT(*) FROM securities GROUP BY 1 ORDER BY 1"))
        if currency and currency not in currencies:
            raise ValueError('Unknown currency filter')
        if board and board not in boards:
            raise ValueError('Unknown board filter')
        aliases=db.execute('SELECT COUNT(*) FROM aliases').fetchone()[0]
        curated=db.execute("SELECT COUNT(*) FROM aliases WHERE kind='curated_alias'").fetchone()[0]
        clauses=[]; values=[]
        exact=db.execute('SELECT 1 FROM securities WHERE LOWER(security_id)=?',(query.strip().casefold(),)).fetchone() if query.strip() else None
        if exact:
            clauses.append('LOWER(s.security_id)=?');values.append(query.strip().casefold())
        elif query.strip():
            # LIKE wildcards in user text are literal. Values are bound, never SQL.
            term=normalize(query).replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
            if not term:
                clauses.append('0')
            else:
                clauses.append("(LOWER(s.security_id) LIKE ? ESCAPE '\\' OR LOWER(json_extract(s.record,'$.isin')) LIKE ? ESCAPE '\\' OR s.security_id IN (SELECT a.security_id FROM aliases a WHERE a.normalized LIKE ? ESCAPE '\\'))")
                values.extend(['%'+query.strip().casefold().replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%',
                               '%'+query.strip().casefold().replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%', '%'+term+'%'])
        if currency:
            clauses.append("json_extract(s.record,'$.currency')=?");values.append(currency)
        if board:
            clauses.append("json_extract(s.record,'$.subcategory')=?");values.append(board)
        where=' WHERE '+' AND '.join(clauses) if clauses else ''
        count=db.execute('SELECT COUNT(*) FROM securities s'+where,values).fetchone()[0]
        offset=min(offset,((max(1,count)-1)//limit)*limit)
        rows=db.execute('SELECT s.record FROM securities s'+where+" ORDER BY json_extract(s.record,'$.ticker'),s.security_id LIMIT ? OFFSET ?",[*values,limit,offset]).fetchall()
    return dict(metadata=metadata,total=total,filtered_total=count,offset=offset,limit=limit,
                records=[json.loads(row[0]) for row in rows],currencies=currencies,boards=boards,
                alias_count=aliases,curated_alias_count=curated,
                note='Read-only reference snapshot. Search results are for browsing; they are not automatically accepted lookup candidates or evidence of trading eligibility.')


def record(path, security_id):
    if not isinstance(security_id,str) or not security_id or len(security_id)>64:
        raise ValueError('Provide a security identifier')
    with closing(connect(path)) as db:
        found=db.execute('SELECT record FROM securities WHERE security_id=?',(security_id,)).fetchone()
        if not found:
            raise ValueError('Security identifier not found in this snapshot')
        aliases=[dict(normalized=row[0],label=row[1],kind=row[2]) for row in db.execute(
            'SELECT normalized,label,kind FROM aliases WHERE security_id=? ORDER BY kind,normalized,label',(security_id,))]
        metadata=json.loads(db.execute('SELECT value FROM metadata').fetchone()[0])
    return dict(record=json.loads(found[0]),aliases=aliases,metadata=metadata)
