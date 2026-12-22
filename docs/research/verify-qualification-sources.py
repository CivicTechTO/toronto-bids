"""Locate the five frozen qualification cohorts' original evidence offline (#302)."""
import argparse
from collections import Counter
from pathlib import Path
import json
import re
import subprocess

from toronto_bids.qualification import digest, load_cohort
from toronto_bids.sources.waterfront import parse_publication

ROOT = Path(__file__).resolve().parents[1] / 'ground-truth/extraction-qualification'
FILES = ('cohort-2026-11-13-pretrial.json', 'cohort.json', 'cohort-comparison-2026-11-13.json',
         'followups/2026-11-15/cohort.json', 'followups/2026-11-22/cohort.json')
# The only supplementary recipient evidence belongs to this one publication block.
DEWATERING = '9d1e6afd47834cd33c2730452ecd3bcb4ed36769af63506defd7b1ec8987a203'


def cohorts():
    return {name: load_cohort(ROOT / name)['documents'] for name in FILES}


def inventory(groups):
    sources = {}
    for docs in groups.values():
        for doc in docs:
            if doc['corpus'] != 'waterfront':
                sources[doc['document_sha256']] = doc.get('url') or doc['source_url']
            for item in doc.get('additional_evidence', []):
                sources[item['original_document_sha256']] = item['url']
    if not all(re.fullmatch('[0-9a-f]{64}', h) for h in sources):
        raise ValueError('Invalid PDF digest')
    return sources


def pdf_text(path, sha):
    if digest(path.read_bytes()) != sha:
        raise ValueError(f'Wrong PDF digest for {path}')

    def pages(*args):
        raw = subprocess.check_output(['pdftotext', '-enc', 'UTF-8', *args, str(path), '-'])
        return [' '.join(s.split()) for s in raw.decode().removesuffix('\f').split('\f')]

    return list(zip(pages('-layout'), pages(), strict=True))


def matches(quote, pages, scope=None):
    return [i for i, versions in enumerate(pages, 1)
            if (scope is None or i in scope) and quote and any(quote in s for s in versions)]


def locate_publication(doc, key, quote, rows, books):
    row, = [r for r in rows if r['publication_month'] == doc['publication_month'] and r['source_key'] == key]
    if quote and quote in ' '.join(row['raw_text'].split()):
        return {'block': key}
    if key == DEWATERING and doc['publication_month'] == '2023-03' and 'WJ Groundwater' in quote:
        for supplement in doc.get('additional_evidence', []):
            sha, page = supplement['original_document_sha256'], supplement['page']
            if page in matches(quote, books[sha]):
                return {'supplement': sha, 'pages': [page]}
    raise ValueError(f'No matching publication evidence for {key}: {quote}')


def verify(groups, directory):
    books = {h: pdf_text(directory / f'{h}.pdf', h) for h in inventory(groups)}
    checks = []
    inputs = []
    for name, docs in groups.items():
        for doc in docs:
            source = doc['document_sha256']
            text = doc['text_sha256']
            base = (ROOT / name).parent
            if digest((base / doc['text_path']).read_bytes()) != text:
                raise ValueError(f"Changed input for {doc['id']}")
            record = dict(cohort=name, document=doc['id'], document_sha256=source, text_sha256=text)
            inputs.append({**record, 'labels': len(doc['relations'])})
            is_publication = doc['corpus'] == 'waterfront'
            if is_publication:
                publication = (base / doc['publication_path']).read_bytes()
                if digest(publication) != source:
                    raise ValueError(f"Changed award ledger for {doc['id']}")
                rows = parse_publication(publication)
            for field in ('relations', 'source_counts', 'reference_aliases', 'supplier_aliases'):
                for index, label in enumerate(doc.get(field, [])):
                    for passage in label['evidence']:
                        quote = ' '.join(passage.split())
                        if is_publication:
                            found = locate_publication(doc, label['contract'], quote, rows, books)
                        else:
                            numbers = matches(quote, books[source], doc.get('pages'))
                            if not numbers:
                                raise ValueError(f"Unlocated quotation in {doc['id']}: {quote}")
                            found = {'pages': numbers}
                        checks.append(dict(**record, field=field, index=index, quote=quote, **found))
    totals = dict(
        cohorts=len(groups), inputs=len(inputs), unique_inputs=len({d['text_sha256'] for d in inputs}),
        labels=sum(d['labels'] for d in inputs), pdfs=len(books), pages=sum(map(len, books.values())),
        passages=len(checks), by_field=Counter(c['field'] for c in checks),
        ledger=sum('block' in c for c in checks), supplements=sum('supplement' in c for c in checks),
        multiple_pages=sum(len(c.get('pages', [])) > 1 for c in checks),
    )
    return dict(totals=totals, inputs=inputs, checks=checks)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, nargs='?', help='Directory of <sha256>.pdf files. '
                        'Omit it to list expected original PDFs by digest and URL.')
    args = parser.parse_args()
    evidence = cohorts()
    result = verify(evidence, args.directory) if args.directory is not None else inventory(evidence)
    print(json.dumps(result, indent=2, ensure_ascii=False))
